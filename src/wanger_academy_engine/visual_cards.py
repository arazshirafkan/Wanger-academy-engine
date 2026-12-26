"""Create simple licensed-by-you visuals offline, or through an image API."""

from __future__ import annotations

import base64
import binascii
import json
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from wanger_academy_engine.http_safety import (
    CONNECTION_ERRORS,
    open_without_redirects,
    read_whole,
)
from wanger_academy_engine.media_tools import ass_filter
from wanger_academy_engine.timeline_editor import (
    build_ass,
    empty_timeline,
    validate_timeline,
)

THEMES = {
    "blue": ("#0b3d5c", "#f2b134"),
    "dark": ("#161b24", "#4fb3bf"),
    "light": ("#eef2f6", "#0b3d5c"),
    "green": ("#12443a", "#f2d16b"),
}
SIZES = {"landscape": (1920, 1080), "portrait": (1080, 1920), "square": (1080, 1080)}


class VisualCardError(ValueError):
    """A card or generated picture cannot be produced."""


def make_card(
    kind: str,
    title: str,
    lines: list[str],
    *,
    theme: str = "blue",
    shape: str = "landscape",
    language: str = "fa",
) -> bytes:
    """Draw a title card, bullet list, or numbered process diagram as PNG."""
    if kind not in {"title", "bullets", "steps"} or theme not in THEMES:
        raise VisualCardError("Choose a supported card type and theme.")
    if shape not in SIZES or language not in {"fa", "en"}:
        raise VisualCardError("Choose a supported shape and language.")
    lines = [line.strip()[:160] for line in lines if line.strip()][:8]
    if not title.strip() or (kind != "title" and not lines):
        raise VisualCardError("Enter a title and at least one line.")
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise VisualCardError("FFmpeg is not installed.")
    width, height = SIZES[shape]
    background, accent = THEMES[theme]
    text_color = "#10202c" if theme == "light" else "#ffffff"
    document = empty_timeline(width, height, language)
    clips = next(t for t in document["tracks"] if t["id"] == "titles")["clips"]

    def add(text: str, y: float, size: float, color: str, box: str | None = None):
        clips.append(
            {
                "id": f"t{len(clips)}",
                "text": text,
                "start_ms": 0,
                "duration_ms": 1000,
                "animation": "none",
                "x": 0.5,
                "y": round(y, 4),
                "size": size,
                "color": color,
                "background": box,
            }
        )

    if kind == "title":
        add(title.strip()[:160], 0.45 if lines else 0.5, 0.1, text_color)
        if lines:
            add("\n".join(lines[:3]), 0.64, 0.045, accent)
        boxes = f",drawbox=x=0:y=ih-ih/60:w=iw:h=ih/60:color=0x{accent[1:]}:t=fill"
    else:
        add(title.strip()[:160], 0.13, 0.075, accent)
        gap = 0.72 / len(lines)
        boxes = f",drawbox=x=iw*0.3:y=ih*0.21:w=iw*0.4:h=4:color=0x{accent[1:]}:t=fill"
        for index, line in enumerate(lines):
            y = 0.24 + gap * (index + 0.5)
            if kind == "steps":
                number = str(index + 1)
                if language == "fa":
                    number = number.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
                line = f"{number}. {line}"
                add(line, y, 0.045, "#ffffff", "#24506b")
                if index:
                    boxes += (
                        f",drawbox=x=iw/2-3:y=ih*{y - gap * 0.62:.4f}:w=6:"
                        f"h=ih*{gap * 0.24:.4f}:color=0x{accent[1:]}:t=fill"
                    )
            else:
                add(f"• {line}", y, 0.05, text_color)
    overlay = build_ass(validate_timeline(document), include_subtitles=False)
    with tempfile.TemporaryDirectory(prefix="wanger-card-") as directory:
        Path(directory, "overlay.ass").write_text(overlay or "", encoding="utf-8")
        source = f"color=c=0x{background[1:]}:s={width}x{height}:d=1{boxes}"
        try:
            result = subprocess.run(
                [
                    executable,
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    source,
                    "-vf",
                    ass_filter(directory),
                    "-frames:v",
                    "1",
                    "card.png",
                ],
                cwd=directory,
                capture_output=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise VisualCardError("The picture could not be created.") from exc
        target = Path(directory, "card.png")
        if result.returncode != 0 or not target.is_file():
            raise VisualCardError("The picture could not be created.")
        return target.read_bytes()


def generate_image(
    base_url: str, api_key: str | None, model: str, prompt: str, *, size: str
) -> bytes:
    """Request one image from an OpenAI-style ``/images/generations`` endpoint."""
    if not prompt.strip() or len(prompt) > 4000:
        raise VisualCardError("Enter an image description of up to 4,000 characters.")
    if not re.fullmatch(r"[\w./:-]{1,128}", model):
        raise VisualCardError("Enter a valid image model name.")
    payload = {"model": model, "prompt": prompt, "n": 1, "size": size}
    if not model.startswith("gpt-image"):
        payload["response_format"] = "b64_json"
    request = urllib.request.Request(
        base_url.rstrip("/") + "/images/generations",
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            **({"Authorization": "Bearer " + api_key} if api_key else {}),
        },
    )
    try:
        with open_without_redirects(request, timeout=240) as response:
            data = json.loads(read_whole(response, 64 * 1024 * 1024))
        return base64.b64decode(data["data"][0]["b64_json"], validate=True)
    except urllib.error.HTTPError as exc:
        raise VisualCardError(f"The image service returned HTTP {exc.code}.") from exc
    except CONNECTION_ERRORS as exc:
        raise VisualCardError("The image service is unreachable.") from exc
    except (ValueError, KeyError, IndexError, TypeError, binascii.Error) as exc:
        raise VisualCardError("The image service returned no image.") from exc
