"""Provider-neutral visual generation, visual styles, and deterministic SVG graphics.

Photographic generation is delegated to a local ComfyUI instance. The adapter
accepts a user-owned API workflow and never contacts a hosted image service.
SVG diagrams and infographics are generated locally.
"""

import html
import ipaddress
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import UUID

from wanger_academy_engine.visual_models import (
    RightsStatus,
    VisualAssetType,
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class VisualGenerationError(RuntimeError):
    """A visual-generation provider failed or returned invalid output."""


@dataclass(frozen=True, slots=True)
class VisualStyle:
    style_id: str
    label: str
    palette: tuple[str, ...]
    visual_language: str
    negative_prompt: str


VISUAL_STYLES = {
    "documentary": VisualStyle(
        "documentary",
        "Documentary realism",
        ("#17212b", "#d9c7a3", "#f4f1e8"),
        "photorealistic documentary photography, natural light, realistic materials, credible construction details, restrained color grading",  # noqa: E501
        "cartoon, illustration, fantasy architecture, exaggerated proportions, text, watermark, logo",  # noqa: E501
    ),  # noqa: E501
    "architectural": VisualStyle(
        "architectural",
        "Architectural visualization",
        ("#263746", "#b8c6cc", "#f2eee5"),
        "professional architectural visualization, physically plausible materials, accurate scale, controlled daylight, clean composition",  # noqa: E501
        "distorted perspective, impossible structure, malformed geometry, text, watermark",  # noqa: E501
    ),  # noqa: E501
    "technical": VisualStyle(
        "technical",
        "Technical editorial",
        ("#16324f", "#2f6690", "#f4f7f9"),
        "precise engineering editorial graphic, clean linework, legible hierarchy, consistent symbols, restrained palette",  # noqa: E501
        "decorative clutter, inaccurate symbols, illegible text, watermark",
    ),
    "minimal": VisualStyle(
        "minimal",
        "Minimal editorial",
        ("#202a35", "#e0a458", "#f5f2eb"),
        "minimal editorial composition, generous negative space, crisp geometry, limited palette, clear focal point",  # noqa: E501
        "busy background, excessive gradients, random labels, watermark",
    ),
}


@dataclass(frozen=True, slots=True)
class VisualPrompt:
    category: str
    prompt: str
    negative_prompt: str
    style_id: str
    aspect_ratio: str


def build_visual_prompt(
    *,
    category: str,
    subject: str,
    context: str,
    style_id: str = "documentary",
    language: str = "en",
    aspect_ratio: str = "16:9",
) -> VisualPrompt:
    """Build a traceable prompt brief; factual accuracy still needs editorial review."""
    if category not in {"architecture", "documentary"}:
        raise ValueError("category must be architecture or documentary")
    if style_id not in VISUAL_STYLES:
        raise ValueError("unknown visual style")
    if language not in {"fa", "en"}:
        raise ValueError("language must be fa or en")
    if aspect_ratio not in {"16:9", "4:3", "1:1", "9:16", "3:2"}:
        raise ValueError("unsupported aspect ratio")
    subject = _required(subject, "subject", 500)
    context = _required(context, "context", 2000)
    style = VISUAL_STYLES[style_id]
    kind = (
        "architectural visualization of a plausible, buildable structure"
        if category == "architecture"
        else "documentary photograph illustrating a real-world engineering subject"
    )
    prompt = (
        f"{kind}. Subject: {subject}. Context: {context}. "
        f"Visual direction: {style.visual_language}. "
        f"Palette: {', '.join(style.palette)}. "
        f"Composition: {aspect_ratio}, no embedded captions or logos. "
        "Preserve engineering plausibility; do not invent dimensions, labels, or factual claims."  # noqa: E501
    )  # noqa: E501
    if language == "fa":
        prompt += (
            " Any requested visible text must be Persian and separately proofread."  # noqa: E501
        )
    return VisualPrompt(category, prompt, style.negative_prompt, style_id, aspect_ratio)


class ImageGenerationProvider(Protocol):
    """Replaceable adapter contract for photographic/raster image generation."""

    def generate(self, prompt: VisualPrompt) -> bytes:
        """Return encoded PNG or JPEG bytes."""


class ComfyUIProvider:
    """Local ComfyUI adapter using a caller-supplied API workflow JSON.

    Configure WANGER_COMFYUI_URL (loopback only), WANGER_COMFYUI_WORKFLOW,
    and WANGER_COMFYUI_PROMPT_NODE. Optionally set
    WANGER_COMFYUI_NEGATIVE_PROMPT_NODE. Selected nodes need inputs.text and
    the workflow needs at least one SaveImage output node.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        workflow_path: str | Path | None = None,
        prompt_node_id: str | None = None,
        negative_prompt_node_id: str | None = None,
        timeout: int = 180,
    ) -> None:
        self.base_url = (
            base_url or os.environ.get("WANGER_COMFYUI_URL", "http://127.0.0.1:8188")
        ).rstrip("/")
        self.workflow_path = Path(
            workflow_path or os.environ.get("WANGER_COMFYUI_WORKFLOW", "")
        )
        self.prompt_node_id = prompt_node_id or os.environ.get(
            "WANGER_COMFYUI_PROMPT_NODE", ""
        )
        self.negative_prompt_node_id = negative_prompt_node_id or os.environ.get(
            "WANGER_COMFYUI_NEGATIVE_PROMPT_NODE", ""
        )
        if type(timeout) is not int or not 1 <= timeout <= 900:
            raise ValueError("timeout must be an integer from 1 to 900 seconds")
        self.timeout = timeout
        _validate_loopback_url(self.base_url)
        if not self.workflow_path.is_file():
            raise VisualGenerationError(
                "Set WANGER_COMFYUI_WORKFLOW to an existing API workflow JSON."
            )
        if not self.prompt_node_id:
            raise VisualGenerationError("WANGER_COMFYUI_PROMPT_NODE is required.")

    def generate(self, prompt: VisualPrompt) -> bytes:
        try:
            workflow = json.loads(self.workflow_path.read_text(encoding="utf-8"))
            node = workflow[self.prompt_node_id]
            if not isinstance(node.get("inputs"), dict) or "text" not in node["inputs"]:
                raise ValueError("prompt node must expose inputs.text")
            node["inputs"]["text"] = prompt.prompt
            if self.negative_prompt_node_id:
                negative_node = workflow[self.negative_prompt_node_id]
                if "text" not in negative_node.get("inputs", {}):
                    raise ValueError("negative prompt node must expose inputs.text")
                negative_node["inputs"]["text"] = prompt.negative_prompt
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise VisualGenerationError(f"Invalid ComfyUI workflow: {exc}") from exc
        response = self._request(
            "/prompt", {"prompt": workflow, "client_id": str(uuid.uuid4())}
        )
        prompt_id = response.get("prompt_id")
        if not isinstance(prompt_id, str):
            raise VisualGenerationError("ComfyUI did not return a prompt_id.")
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            history = self._request(f"/history/{urllib.parse.quote(prompt_id)}")
            record = history.get(prompt_id)
            if record:
                for output in record.get("outputs", {}).values():
                    for image in output.get("images", []):
                        filename = image.get("filename")
                        subfolder = image.get("subfolder", "")
                        image_type = image.get("type", "output")
                        safe_subfolder = (
                            subfolder.replace("\\", "/")
                            if isinstance(subfolder, str)
                            else None
                        )
                        if (
                            not isinstance(filename, str)
                            or Path(filename).name != filename
                            or "/" in filename
                            or "\\" in filename
                            or ":" in filename
                            or safe_subfolder is None
                            or safe_subfolder.startswith("/")
                            or any(
                                part in {"", ".", ".."} or ":" in part
                                for part in safe_subfolder.split("/")
                                if safe_subfolder
                            )
                            or not isinstance(image_type, str)
                            or image_type not in {"output", "temp", "input"}
                        ):
                            continue
                        subfolder = safe_subfolder
                        query = urllib.parse.urlencode(
                            {
                                "filename": filename,
                                "subfolder": subfolder,
                                "type": image_type,
                            }
                        )  # noqa: E501
                        data = self._request_bytes(f"/view?{query}")
                        if data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(
                            b"\xff\xd8\xff"
                        ):  # noqa: E501
                            return data
                        raise VisualGenerationError(
                            "ComfyUI returned an unsupported image."
                        )  # noqa: E501
                if record.get("status", {}).get("status_str") == "error":
                    raise VisualGenerationError("ComfyUI workflow execution failed.")
            time.sleep(0.5)
        raise VisualGenerationError("Timed out waiting for ComfyUI image generation.")

    def _request(self, path: str, payload: dict | None = None) -> dict:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers={"Content-Type": "application/json"} if data else {},
        )
        try:
            with urllib.request.build_opener(_NoRedirectHandler()).open(
                request, timeout=min(self.timeout, 30)
            ) as response:  # noqa: E501
                result = json.loads(response.read(5_000_001))
        except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
            raise VisualGenerationError(
                f"ComfyUI request failed: {type(exc).__name__}"
            ) from exc
        if not isinstance(result, dict):
            raise VisualGenerationError("ComfyUI returned invalid JSON.")
        return result

    def _request_bytes(self, path: str) -> bytes:
        request = urllib.request.Request(self.base_url + path)
        try:
            with urllib.request.build_opener(_NoRedirectHandler()).open(
                request, timeout=min(self.timeout, 30)
            ) as response:  # noqa: E501
                data = response.read(30_000_001)
        except (OSError, urllib.error.URLError) as exc:
            raise VisualGenerationError("Could not retrieve generated image.") from exc
        if not data or len(data) > 30_000_000:
            raise VisualGenerationError("Generated image is empty or exceeds 30 MB.")
        return data


def render_technical_diagram(
    *,
    title: str,
    nodes: list[str],
    connections: list[tuple[int, int]],
    style_id: str = "technical",
) -> str:
    """Render a deterministic, editable SVG flow diagram."""
    style = _style(style_id)
    title = _required(title, "title", 160)
    if not 1 <= len(nodes) <= 12:
        raise ValueError("diagrams require between 1 and 12 nodes")
    clean_nodes = [_required(item, "node", 120) for item in nodes]
    for start, end in connections:
        if type(start) is not int or type(end) is not int:
            raise ValueError("connection indexes must be integers")
        if not (0 <= start < len(nodes) and 0 <= end < len(nodes)) or start == end:
            raise ValueError(
                "connection indexes must reference distinct existing nodes"
            )  # noqa: E501
    width, height = 1200, max(260, 150 + 125 * len(clean_nodes))
    positions = [(600, 90 + i * 125) for i in range(len(clean_nodes))]
    parts = _svg_start(width, height, title, style)
    for start, end in connections:
        x1, y1 = positions[start]
        x2, y2 = positions[end]
        parts.append(
            f'<path d="M{x1} {y1 + 28} L{x2} {y2 - 28}" '
            f'stroke="{style.palette[1]}" stroke-width="4" fill="none" marker-end="url(#arrow)"/>'  # noqa: E501
        )  # noqa: E501
    for index, (x, y) in enumerate(positions):
        parts.append(
            f'<rect x="{x - 250}" y="{y - 30}" width="500" height="60" rx="14" '  # noqa: E501
            f'fill="{style.palette[2]}" stroke="{style.palette[0]}" stroke-width="3"/>'
            f'<text x="{x}" y="{y + 8}" text-anchor="middle" font-family="sans-serif" '
            f'font-size="24" fill="{style.palette[0]}">{html.escape(clean_nodes[index])}</text>'  # noqa: E501
        )  # noqa: E501
    parts.append("</svg>")
    return "".join(parts)


def render_infographic(
    *, title: str, facts: list[tuple[str, str]], style_id: str = "minimal"
) -> str:
    """Render fact cards; supplied facts are not independently verified."""
    style = _style(style_id)
    title = _required(title, "title", 160)
    if not 1 <= len(facts) <= 8:
        raise ValueError("infographics require between 1 and 8 fact cards")
    width, height = 1200, 250 + 190 * ((len(facts) + 1) // 2)
    parts = _svg_start(width, height, title, style)
    for index, (label, value) in enumerate(facts):
        label = _required(label, "label", 100)
        value = _required(value, "value", 240)
        col, row = index % 2, index // 2
        x, y = 70 + col * 550, 150 + row * 190
        parts.append(
            f'<rect x="{x}" y="{y}" width="500" height="145" rx="18" '
            f'fill="{style.palette[2]}" stroke="{style.palette[0]}" stroke-width="2"/>'
            f'<text x="{x + 25}" y="{y + 48}" font-family="sans-serif" font-size="25" '
            f'font-weight="bold" fill="{style.palette[0]}">{html.escape(label)}</text>'
            f'<text x="{x + 25}" y="{y + 100}" font-family="sans-serif" font-size="22" '
            f'fill="{style.palette[0]}">{html.escape(value)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _svg_start(width: int, height: int, title: str, style: VisualStyle) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',  # noqa: E501
        '<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="7" refY="3" orient="auto">'  # noqa: E501
        f'<path d="M0,0 L0,6 L9,3 z" fill="{style.palette[1]}"/></marker></defs>',
        f'<rect width="{width}" height="{height}" fill="{style.palette[2]}"/>',
        f'<text x="60" y="55" font-family="sans-serif" font-size="30" font-weight="bold" '  # noqa: E501
        f'fill="{style.palette[0]}">{html.escape(title)}</text>',
    ]


def _style(style_id: str) -> VisualStyle:
    try:
        return VISUAL_STYLES[style_id]
    except KeyError as exc:
        raise ValueError(f"unknown visual style: {style_id}") from exc


def _required(value: str, name: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name} must contain 1 to {limit} characters")
    return value.strip()


def _validate_loopback_url(value: str) -> None:
    parsed = urllib.parse.urlparse(value)
    if (
        parsed.scheme != "http"
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):  # noqa: E501
        raise ValueError("ComfyUI must use an http loopback URL without credentials")
    try:
        allowed = ipaddress.ip_address(parsed.hostname).is_loopback
    except ValueError:
        allowed = parsed.hostname == "localhost"
    if not allowed:
        raise ValueError("ComfyUI URL must resolve to localhost or a loopback IP")


def persist_generated_asset(
    *,
    files,
    visual_service,
    project_id: UUID,
    title: str,
    content: bytes,
    asset_type: VisualAssetType,
    creator: str,
    source_uri: str | None = None,
    rights_holder: str | None = None,
    license_name: str | None = None,
    license_url: str | None = None,
    attribution_text: str | None = None,
    notes: str | None = None,
):
    """Persist generated bytes and register immutable provenance with rights pending."""
    title = _required(title, "title", 300)
    creator = _required(creator, "creator", 300)
    if not isinstance(content, bytes) or not content:
        raise ValueError("generated content must be non-empty bytes")
    if asset_type is VisualAssetType.IMAGE:
        if content.startswith(b"\x89PNG\r\n\x1a\n"):
            extension = "png"
        elif content.startswith(b"\xff\xd8\xff"):
            extension = "jpg"
        else:
            raise ValueError("image assets must contain PNG or JPEG bytes")
    elif asset_type is VisualAssetType.DIAGRAM:
        if not content.lstrip().startswith(b"<svg"):
            raise ValueError("diagram assets must contain SVG bytes")
        extension = "svg"
    else:
        raise ValueError("generated assets must be images or diagrams")
    relative_path = f"projects/{project_id}/visuals/{uuid.uuid4()}.{extension}"
    stored = files.put(relative_path, content)
    try:
        return visual_service.register_asset(
            project_id,
            title=title,
            asset_type=asset_type,
            local_path=stored["path"],
            sha256=stored["sha256"],
            creator=creator,
            source_uri=source_uri,
            rights_holder=rights_holder,
            license_name=license_name,
            license_url=license_url,
            attribution_text=attribution_text,
            rights_status=RightsStatus.PENDING,
            notes=notes,
        )
    except Exception:
        files.delete(stored["path"])
        raise


def generate_and_register_image(
    *,
    provider: ImageGenerationProvider,
    files,
    visual_service,
    project_id: UUID,
    title: str,
    prompt: VisualPrompt,
    creator: str = "ComfyUI local workflow",
    source_uri: str | None = None,
    rights_holder: str | None = None,
    license_name: str | None = None,
    license_url: str | None = None,
    attribution_text: str | None = None,
    notes: str | None = None,
):
    """Generate a raster image, persist it, and register it with pending rights."""
    content = provider.generate(prompt)
    return persist_generated_asset(
        files=files,
        visual_service=visual_service,
        project_id=project_id,
        title=title,
        content=content,
        asset_type=VisualAssetType.IMAGE,
        creator=creator,
        source_uri=source_uri,
        rights_holder=rights_holder,
        license_name=license_name,
        license_url=license_url,
        attribution_text=attribution_text,
        notes=notes,
    )


def register_generated_svg(
    *,
    files,
    visual_service,
    project_id: UUID,
    title: str,
    svg: str,
    asset_type: VisualAssetType = VisualAssetType.DIAGRAM,
    creator: str = "Wanger Academy SVG generator",
    source_uri: str | None = None,
    rights_holder: str | None = None,
    license_name: str | None = "Original generated graphic",
    license_url: str | None = None,
    attribution_text: str | None = "Generated by Wanger Academy Engine",
    notes: str | None = None,
):
    """Persist a generated SVG diagram/infographic and register its provenance."""
    if not isinstance(svg, str):
        raise TypeError("svg must be text")
    return persist_generated_asset(
        files=files,
        visual_service=visual_service,
        project_id=project_id,
        title=title,
        content=svg.encode("utf-8"),
        asset_type=asset_type,
        creator=creator,
        source_uri=source_uri,
        rights_holder=rights_holder,
        license_name=license_name,
        license_url=license_url,
        attribution_text=attribution_text,
        notes=notes,
    )
