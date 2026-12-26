"""HTTP routes for the editor, repurposing, publishing, AI, and operations."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import platform
import re
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlencode
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
)
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from wanger_academy_engine import __version__
from wanger_academy_engine.ai_assistant import AIAssistantError
from wanger_academy_engine.ai_providers import (
    PRESETS,
    TASKS,
    build_task_request,
    check_provider,
    detect_capabilities,
    environment_defaults,
)
from wanger_academy_engine.backup import (
    BackupError,
    is_encrypted,
    managed_tail,
    prepare_restore,
    verify_backup,
)
from wanger_academy_engine.economy import PLANS, EconomyError
from wanger_academy_engine.email_delivery import (
    EmailError,
    existing_account_message,
    recovery_message,
    verification_message,
)
from wanger_academy_engine.infrastructure import (
    AuthenticationError,
    BudgetedProvider,
    BudgetExceededError,
    InfrastructureError,
    PermissionDeniedError,
)
from wanger_academy_engine.narration_models import PronunciationNotation
from wanger_academy_engine.production_studio import MEDIA_TYPES, probe_media
from wanger_academy_engine.publishing_center import PublishingError
from wanger_academy_engine.publishing_platforms import PublishError
from wanger_academy_engine.rendering import (
    RenderPlanningError,
    _verified_asset,
    build_render_manifest,
)
from wanger_academy_engine.repurposing import (
    TEXT_KINDS,
    RepurposeError,
    build_clip_timeline,
    draft_text,
    make_thumbnail,
    suggest_highlights,
    website_package,
)
from wanger_academy_engine.script_generation import (
    ScriptGenerationError,
    ScriptGenerationService,
)
from wanger_academy_engine.script_providers import ProviderRequestError
from wanger_academy_engine.storage import SCHEMA_VERSION
from wanger_academy_engine.timeline_editor import (
    FORMATS,
    TimelineConflictError,
    TimelineError,
    build_timeline_job,
    empty_timeline,
    export_srt,
    split_cues,
    timeline_from_manifest,
)
from wanger_academy_engine.visual_cards import (
    VisualCardError,
    generate_image,
    make_card,
)
from wanger_academy_engine.visual_models import RightsStatus, VisualAssetType


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TimelineCreate(_Input):
    title: str = Field(min_length=1, max_length=200)
    format: str = "landscape_fhd"
    language: str = Field(default="fa", pattern="^(fa|en)$")
    storyboard_id: UUID | None = None
    narration_track_id: UUID | None = None
    audio_asset_id: UUID | None = None


class TimelineSave(_Input):
    title: str | None = Field(default=None, max_length=200)
    expected_version: int = Field(ge=1)
    document: dict[str, Any]


class TimelineRestore(_Input):
    version: int = Field(ge=1)


class TimelineExport(_Input):
    quality: str = Field(default="standard", pattern="^(draft|standard|high)$")


class ClipCreate(_Input):
    render_path: str = Field(min_length=1, max_length=500)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=1)
    format: str = "portrait_fhd"
    title: str = Field(default="", max_length=200)
    fit: str = Field(default="blur", pattern="^(blur|cover|contain)$")


class ThumbnailCreate(_Input):
    render_path: str = Field(min_length=1, max_length=500)
    at_ms: int = Field(ge=0)
    text: str = Field(default="", max_length=120)
    format: str = Field(default="landscape_fhd", max_length=30)


class DraftCreate(_Input):
    kind: str = Field(pattern=f"^({'|'.join(TEXT_KINDS)})$")
    script_id: UUID
    use_ai: bool = False


class DraftEdit(_Input):
    body: str = Field(min_length=1, max_length=200_000)


class WebsiteCreate(_Input):
    render_path: str = Field(min_length=1, max_length=500)
    draft_id: UUID
    title: str = Field(min_length=1, max_length=300)
    thumbnail_asset_id: UUID | None = None


class CardCreate(_Input):
    kind: str = Field(pattern="^(title|bullets|steps)$")
    title: str = Field(min_length=1, max_length=160)
    lines: list[str] = Field(default_factory=list, max_length=8)
    theme: str = Field(default="blue", max_length=20)
    shape: str = Field(default="landscape", max_length=20)
    language: str = Field(default="fa", pattern="^(fa|en)$")


class ImageCreate(_Input):
    prompt: str = Field(min_length=1, max_length=4000)
    model: str = Field(min_length=1, max_length=128)
    size: str = Field(default="1024x1024", pattern=r"^\d{3,4}x\d{3,4}$")


class AITaskInput(_Input):
    task: str = Field(max_length=40)
    text: str = Field(min_length=1, max_length=60_000)
    context: str = Field(default="", max_length=20_000)
    language: str = Field(pattern="^(fa|en)$")
    max_output_tokens: int = Field(default=1500, ge=100, le=8000)


class AICheckInput(_Input):
    provider_id: str = Field(max_length=40)
    base_url: str | None = Field(default=None, max_length=500)


class ScriptGenerateInput(_Input):
    overwrite: bool = False
    max_output_tokens: int = Field(default=1200, ge=200, le=8000)


class SectionReview(_Input):
    decision: str = Field(pattern="^(accepted|rejected)$")
    note: str | None = Field(default=None, max_length=1000)


class PlatformApp(_Input):
    client_id: str = Field(min_length=1, max_length=500)
    client_secret: str = Field(min_length=1, max_length=1000)


class CredentialAccount(_Input):
    url: str = Field(min_length=8, max_length=500)
    username: str = Field(default="", max_length=200)
    password: str = Field(min_length=1, max_length=500)


class PostCreate(_Input):
    project_id: UUID
    account_id: str = Field(max_length=64)
    media_path: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=100_000)
    tags: list[str] = Field(default_factory=list, max_length=60)
    options: dict[str, Any] = Field(default_factory=dict)
    thumbnail_asset_id: UUID | None = None
    include_captions: bool = False
    ai_generated: bool = False
    allow_duplicate: bool = False


class PostEdit(_Input):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=100_000)
    tags: list[str] | None = Field(default=None, max_length=60)
    options: dict[str, Any] | None = None


class PostSend(_Input):
    when: str | None = Field(default=None, max_length=40)
    timezone: str = Field(default="UTC", max_length=64)
    next_slot: bool = False


class PostRetry(_Input):
    confirmed: bool = False


class PolicyInput(_Input):
    require_approval: bool
    max_attempts: int = Field(ge=1, le=10)


class SlotInput(_Input):
    weekday: int = Field(ge=0, le=6)
    time: str = Field(max_length=5)
    timezone: str = Field(max_length=64)


class PlanAssignment(_Input):
    plan_id: str = Field(max_length=40)
    status: str = Field(default="active", pattern="^(active|past_due|cancelled)$")


class PronunciationInput(_Input):
    language: str = Field(pattern="^(fa|en)$")
    term: str = Field(min_length=1, max_length=100)
    pronunciation: str = Field(min_length=1, max_length=200)
    notation: PronunciationNotation = PronunciationNotation.RESPELLING


class NoteInput(_Input):
    note: str = Field(min_length=1, max_length=1000)


class BackupSettings(_Input):
    every_hours: int = Field(ge=0, le=168)
    keep: int = Field(ge=1, le=60)
    passphrase: str | None = Field(default=None, max_length=1000)


class BackupRestore(_Input):
    passphrase: str = Field(default="", max_length=1000)


class PasswordChange(_Input):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


class PasswordReset(_Input):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=12, max_length=1024)


class Signup(_Input):
    email: str = Field(max_length=254)
    password: str = Field(min_length=12, max_length=1024)


class EmailOnly(_Input):
    email: str = Field(min_length=3, max_length=254)


class SignupToken(_Input):
    token: str = Field(min_length=20, max_length=200)


class EmailPreference(_Input):
    enabled: bool


_OPTION_KEYS = {
    "privacy": str,
    "category": str,
    "playlist": str,
    "publish_at": str,
    "language": str,
    "link": str,
    "draft": bool,
    "made_for_kids": bool,
    "share_to_feed": bool,
    "disable_comment": bool,
    "disable_duet": bool,
    "disable_stitch": bool,
    "article_draft_id": str,
}


def _options(raw: dict[str, Any]) -> dict[str, Any]:
    for key, value in raw.items():
        if key not in _OPTION_KEYS or type(value) is not _OPTION_KEYS[key]:
            raise HTTPException(422, f"Unsupported option: {key[:40]}")
        if isinstance(value, str) and len(value) > 1000:
            raise HTTPException(422, f"Option is too long: {key[:40]}")
    return raw


def _ranged(content: bytes, header: str | None, mime: str, headers: dict) -> Response:
    """Serve decrypted media with the single byte range that players request."""
    headers["Accept-Ranges"] = "bytes"
    match = re.fullmatch(r"bytes=(\d+)-(\d*)", header or "")
    if match is None or int(match[1]) >= len(content):
        return Response(content, media_type=mime, headers=headers)
    start = int(match[1])
    end = min(int(match[2] or len(content) - 1), len(content) - 1)
    headers["Content-Range"] = f"bytes {start}-{end}/{len(content)}"
    return Response(
        content[start : end + 1], status_code=206, media_type=mime, headers=headers
    )


def register_platform_routes(app: FastAPI, ctx: SimpleNamespace) -> None:
    """Attach the routes; workspace and project scope come from the middleware."""
    files, studio, timelines = ctx.files, ctx.studio, ctx.timelines
    drafts, publishing = ctx.drafts, ctx.publishing

    def _error(status: int):
        async def handler(_request: Request, exc: Exception):
            return Response(
                json.dumps({"detail": str(exc)}, ensure_ascii=False),
                status_code=status,
                media_type="application/json",
            )

        return handler

    for kind, status in (
        (TimelineConflictError, 409),
        (TimelineError, 422),
        (RepurposeError, 422),
        (VisualCardError, 422),
        (PublishingError, 409),
        (PublishError, 502),
        (AIAssistantError, 422),
        (ScriptGenerationError, 409),
        (RenderPlanningError, 409),
        (EconomyError, 429),
        (BudgetExceededError, 429),
        (BackupError, 409),
        (InfrastructureError, 503),
    ):
        app.add_exception_handler(kind, _error(status))

    def _user(request: Request) -> str:
        return request.state.account["user_id"]

    def _limits(request: Request) -> dict[str, Any]:
        return ctx.economy.summary(request.state.workspace_id)["limits"]

    def _entitled(request: Request, name: str) -> None:
        if not ctx.economy.allows(request.state.workspace_id, name):
            raise HTTPException(402, "Your current plan does not include this feature.")

    def _throttle(request: Request, name: str, limit: int, window: int = 60) -> None:
        key = f"{name}:{request.state.workspace_id}"
        if not ctx.limiter.allow(key, limit=limit, window_seconds=window):
            raise HTTPException(429, "Too many requests. Wait a minute and try again.")

    def _asset(project_id: UUID, asset_id: UUID):
        asset = ctx.visual_repository.get_asset(asset_id)
        if asset is None or asset.project_id != project_id:
            raise HTTPException(404, "Asset not found in this project")
        return asset

    def _script(project_id: UUID, script_id: UUID):
        script = ctx.scripts.get(script_id)
        if script is None or script not in ctx.scripts.list_for_project(project_id):
            raise HTTPException(404, "Script not found")
        return script

    def _found(action):
        try:
            return action()
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    # Media --------------------------------------------------------------------

    @app.get("/api/projects/{project_id}/media/{asset_id}/content")
    def media_content(project_id: UUID, asset_id: UUID, request: Request):
        asset = _asset(project_id, asset_id)
        if not asset.local_path:
            raise HTTPException(404, "This asset has no stored file")
        try:
            path = files.resolve_media_path(asset.local_path)
            path.relative_to(files.root.resolve())
            content = files.read_protected(path)
        except (OSError, ValueError) as exc:
            raise HTTPException(404, "The media file is not available") from exc
        mime = MEDIA_TYPES.get(path.suffix.lower(), (None, None))[1]
        headers = {"Cache-Control": "private, max-age=3600"}
        if mime is None:
            # Unknown formats, including SVG, are never rendered as a document.
            mime = "application/octet-stream"
            headers["Content-Disposition"] = "attachment"
        if content is not None:
            return _ranged(content, request.headers.get("range"), mime, headers)
        return FileResponse(path, media_type=mime, headers=headers)

    def _store_image(project_id: UUID, content: bytes, title: str, **values):
        suffix = ".png" if content.startswith(b"\x89PNG") else ".jpg"
        if suffix == ".jpg" and not content.startswith(b"\xff\xd8\xff"):
            raise VisualCardError("The image format is not supported.")
        relative = f"projects/{project_id}/media/{uuid4().hex}{suffix}"
        files.put(relative, content)
        path = files.root / relative
        asset = ctx.visuals.register_asset(
            project_id,
            title=title[:300],
            asset_type=VisualAssetType.IMAGE,
            local_path=str(path),
            sha256=hashlib.sha256(content).hexdigest(),
            **values,
        )
        info = {} if files.read_protected(path) else probe_media(path)
        studio.save_asset_details(
            asset.asset_id,
            mime_type=MEDIA_TYPES[suffix][1],
            size_bytes=len(content),
            width=info.get("width"),
            height=info.get("height"),
        )
        return {"id": str(asset.asset_id), "title": asset.title}

    @app.post("/api/projects/{project_id}/media-cards", status_code=201)
    def create_card(project_id: UUID, payload: CardCreate, request: Request):
        ctx.project_or_404(project_id)
        _throttle(request, "card", 30)
        content = make_card(
            payload.kind,
            payload.title,
            payload.lines,
            theme=payload.theme,
            shape=payload.shape,
            language=payload.language,
        )
        return _store_image(
            project_id,
            content,
            payload.title,
            creator="Wanger Academy card maker",
            rights_holder=request.state.account["email"],
            rights_status=RightsStatus.CLEARED,
            notes="Drawn locally from text entered by the user.",
        )

    @app.post("/api/storyboards/{storyboard_id}/cards", status_code=201)
    def illustrate_scenes(
        storyboard_id: UUID, request: Request, theme: str = "blue", shape: str = ""
    ):
        """Give every scene without media a simple locally drawn title card."""
        _throttle(request, "card", 30)
        board = ctx.visuals.get_storyboard(storyboard_id)
        if board is None:
            raise HTTPException(404, "Storyboard not found")
        language = ctx.citations.get_document(board.document_id).language
        ready = studio.scene_assets(storyboard_id)
        created = 0
        for scene in ctx.visuals.list_scenes(storyboard_id):
            if ready.get(str(scene.scene_id)):
                continue
            if created == 60:
                break
            item = _store_image(
                board.project_id,
                make_card(
                    "title",
                    scene.title,
                    [],
                    theme=theme,
                    shape=shape or "landscape",
                    language=language,
                ),
                scene.title,
                creator="Wanger Academy card maker",
                rights_holder=request.state.account["email"],
                rights_status=RightsStatus.CLEARED,
                notes="Drawn locally from the scene title.",
            )
            studio.set_primary_asset(scene.scene_id, UUID(item["id"]))
            created += 1
        return {"created": created}

    @app.post("/api/projects/{project_id}/media-ai", status_code=201)
    def create_ai_image(project_id: UUID, payload: ImageCreate, request: Request):
        ctx.project_or_404(project_id)
        _throttle(request, "ai", 30)
        workspace = request.state.workspace_id
        details = ctx.ai.credentials(workspace, str(project_id))
        # Images have no token count, so each one reserves a fixed amount.
        reservation = ctx.economy.reserve_ai_credits(workspace, 5000)
        try:
            content = generate_image(
                details["base_url"],
                details["api_key"],
                payload.model,
                payload.prompt,
                size=payload.size,
            )
        except Exception:
            ctx.economy.release_ai_credits(reservation)
            raise
        ctx.economy.settle_ai_credits(reservation, actual_tokens=5000)
        return _store_image(
            project_id,
            content,
            payload.prompt[:120],
            creator=f"{details['provider_id']} / {payload.model}",
            rights_status=RightsStatus.PENDING,
            notes="AI-generated image. Review its accuracy and terms before use.",
        )

    # Pronunciation ------------------------------------------------------------

    def _entry_view(item) -> dict[str, Any]:
        return {
            "id": str(getattr(item, "entry_id", None) or item.source_entry_id),
            "term": item.term,
            "pronunciation": item.pronunciation,
            "notation": item.notation.value,
            "reviewed": item.review_status.value == "reviewed",
        }

    @app.get("/api/projects/{project_id}/pronunciations")
    def list_pronunciations(project_id: UUID):
        """List dictionary words; new narration tracks take a copy of them."""
        ctx.project_or_404(project_id)
        return {
            "entries": [
                {**_entry_view(item), "language": item.language}
                for item in ctx.narration.list_pronunciations(project_id)
            ]
        }

    @app.post("/api/projects/{project_id}/pronunciations", status_code=201)
    def add_pronunciation(project_id: UUID, payload: PronunciationInput):
        try:
            return _entry_view(
                ctx.narration.add_pronunciation(
                    project_id,
                    payload.language,
                    payload.term,
                    payload.pronunciation,
                    notation=payload.notation,
                )
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "This word is already in the dictionary") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/projects/{project_id}/pronunciations/{entry_id}/approvals")
    def review_pronunciation(
        project_id: UUID, entry_id: UUID, payload: NoteInput, request: Request
    ):
        ctx.team_require(request, "approve")
        known = {i.entry_id for i in ctx.narration.list_pronunciations(project_id)}
        if entry_id not in known:
            raise HTTPException(404, "Pronunciation not found")
        return _entry_view(
            ctx.narration.review_pronunciation(entry_id, note=payload.note)
        )

    @app.get("/api/narration/{track_id}/pronunciations")
    def track_pronunciations(track_id: UUID):
        return {
            "entries": [
                _entry_view(item)
                for item in ctx.narration.list_track_pronunciations(track_id)
            ]
        }

    @app.post("/api/narration/{track_id}/pronunciations/{entry_id}/approvals")
    def review_track_pronunciation(
        track_id: UUID, entry_id: UUID, payload: NoteInput, request: Request
    ):
        ctx.team_require(request, "approve")
        try:
            ctx.narration.review_track_pronunciation(
                track_id, entry_id, note=payload.note
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return track_pronunciations(track_id)

    # Finished videos ----------------------------------------------------------

    def _render_path(project_id: UUID, relative: str) -> Path:
        prefix = ("projects", str(project_id), "renders")
        parts = Path(relative).parts
        if parts[:3] != prefix or len(parts) != 4:
            raise HTTPException(404, "Finished video not found")
        try:
            path = files._safe_path(relative)
        except ValueError as exc:
            raise HTTPException(400, "Unsafe video path") from exc
        if not path.is_file() or path.suffix.lower() != ".mp4":
            raise HTTPException(404, "Finished video not found")
        return path

    def _render_source(project_id: UUID, relative: str) -> dict[str, Any] | None:
        """Find the frozen plan that produced one video, for its captions."""
        for folder in (".timeline-jobs", ".render-manifests"):
            directory = files.root / folder
            if not directory.is_dir():
                continue
            # Parsing every plan is slow in old projects; the name is in the text.
            name = json.dumps(relative.rsplit("/", 1)[-1])[1:-1]
            for item in sorted(directory.glob("*.json")):
                try:
                    text = item.read_text(encoding="utf-8")
                    if name not in text and relative.rsplit("/", 1)[-1] not in text:
                        continue
                    data = json.loads(text)
                except (OSError, ValueError):
                    continue
                if (
                    data.get("project_id") == str(project_id)
                    and managed_tail(data.get("output_path", "")) == relative
                ):
                    return data
        return None

    def _cues(source: dict[str, Any] | None) -> list[dict[str, Any]]:
        if source is None:
            return []
        if "timeline_job_version" in source:
            return [
                {
                    "text": clip["text"],
                    "start_ms": clip["start_ms"],
                    "end_ms": clip["start_ms"] + clip["duration_ms"],
                }
                for track in source["document"]["tracks"]
                if track["kind"] == "subtitle" and not track["muted"]
                for clip in track["clips"]
            ]
        track = ctx.narration.get_track(UUID(source["narration_track_id"]))
        if track is None:
            return []
        return [
            {
                "text": item.text,
                "title": item.title,
                "section": item.section_key,
                "start_ms": item.start_ms,
                "end_ms": item.end_ms,
            }
            for item in ctx.narration.list_segments(track.track_id)
        ]

    def _captions(source: dict[str, Any] | None) -> str | None:
        if source is None:
            return None
        if "timeline_job_version" in source:
            return export_srt(source["document"]) or None
        return source.get("subtitles", {}).get("content")

    def _language(source: dict[str, Any] | None) -> str:
        if source is None:
            return "en"
        return source.get("language") or source["document"]["language"]

    @app.get("/api/projects/{project_id}/renders")
    def list_renders(project_id: UUID):
        ctx.project_or_404(project_id)
        directory = files.root / "projects" / str(project_id) / "renders"
        result = []
        if directory.is_dir():
            for path in sorted(
                directory.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True
            )[:100]:
                if path.name.startswith(".") or path.is_symlink():
                    continue
                stat = path.stat()
                result.append(
                    {
                        "path": path.relative_to(files.root).as_posix(),
                        "name": path.stem,
                        "size_bytes": stat.st_size,
                        "created_at": datetime.fromtimestamp(
                            stat.st_mtime, UTC
                        ).isoformat(),
                        **probe_media(path),
                    }
                )
        return {"renders": result}

    @app.get("/api/projects/{project_id}/renders/highlights")
    def highlights(project_id: UUID, path: str):
        _render_path(project_id, path)
        cues = _cues(_render_source(project_id, path))
        return {"highlights": suggest_highlights(cues)}

    @app.get("/api/projects/{project_id}/renders/download")
    def download_render(project_id: UUID, path: str):
        target = _render_path(project_id, path)
        return FileResponse(target, media_type="video/mp4", filename=target.name)

    @app.get("/api/projects/{project_id}/renders/captions")
    def render_captions(project_id: UUID, path: str):
        _render_path(project_id, path)
        captions = _captions(_render_source(project_id, path))
        if not captions:
            raise HTTPException(404, "This video has no captions")
        return Response(
            captions,
            media_type="application/x-subrip; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="captions.srt"'},
        )

    @app.post("/api/render/jobs/{job_id}/retry", status_code=202)
    def retry_render(job_id: UUID, request: Request):
        workspace, identifier = request.state.workspace_id, str(job_id)
        if identifier not in ctx.team_store.render_job_ids(workspace):
            raise HTTPException(404, "Render job not found")
        job = ctx.jobs.get(identifier)
        if job is None or job["status"] != "failed":
            raise HTTPException(409, "Only a failed or cancelled render can be retried")
        payload = ctx.jobs.get_payload(identifier)
        manifest = json.loads(Path(payload["manifest_path"]).read_text("utf-8"))
        return _enqueue(
            request,
            Path(payload["manifest_path"]),
            manifest["duration_ms"],
            manifest["project_id"],
            payload.get("kind"),
        )

    def _enqueue(request, path: Path, duration: int, project_id: str, kind=None):
        workspace = request.state.workspace_id
        reservation = ctx.economy.reserve_render_minutes(
            workspace, (duration + 999) // 1000
        )
        try:
            job_id = ctx.jobs.enqueue(
                "render",
                {
                    "manifest_path": str(path),
                    "timeout_seconds": 3600,
                    "threads": 2,
                    "economy_reservation_id": reservation,
                    "workspace_id": workspace,
                    "project_id": project_id,
                    **({"kind": kind} if kind else {}),
                },
                max_attempts=1 if kind else 2,
            )
        except Exception:
            ctx.economy.release_render_minutes(reservation)
            raise
        ctx.team_store.record_activity(
            workspace,
            _user(request),
            "render_job_queued",
            "render_job",
            job_id,
            {"project_id": project_id},
        )
        return {"job_id": job_id, "status": "queued"}

    # Editor -------------------------------------------------------------------

    @app.get("/api/projects/{project_id}/timelines")
    def list_timelines(project_id: UUID):
        ctx.project_or_404(project_id)
        return {
            "timelines": timelines.list(str(project_id)),
            "formats": {name: list(size) for name, size in FORMATS.items()},
        }

    @app.post("/api/projects/{project_id}/timelines", status_code=201)
    def create_timeline(project_id: UUID, payload: TimelineCreate, request: Request):
        ctx.project_or_404(project_id)
        if payload.format not in FORMATS:
            raise HTTPException(422, "Choose a supported video format")
        width, height = FORMATS[payload.format]
        if payload.storyboard_id is None:
            document = empty_timeline(width, height, payload.language)
        else:
            if payload.narration_track_id is None or payload.audio_asset_id is None:
                raise HTTPException(422, "Choose approved narration and its audio")
            board = ctx.visuals.get_storyboard(payload.storyboard_id)
            if board is None or board.project_id != project_id:
                raise HTTPException(404, "Storyboard not found in this project")
            _asset(project_id, payload.audio_asset_id)
            folder = files.root / "projects" / str(project_id) / "renders"
            folder.mkdir(parents=True, exist_ok=True)
            manifest = build_render_manifest(
                ctx.database,
                payload.storyboard_id,
                payload.narration_track_id,
                payload.audio_asset_id,
                folder / f"{uuid4().hex}.mp4",
                width=width,
                height=height,
                media_store=files,
            )
            cues = [
                cue
                for item in ctx.narration.list_segments(payload.narration_track_id)
                for cue in split_cues(item.text, item.start_ms, item.end_ms)
            ]
            document = timeline_from_manifest(manifest, cues)
        return timelines.create(
            str(project_id), payload.title, document, _user(request)
        )

    @app.get("/api/projects/{project_id}/timelines/{timeline_id}")
    def get_timeline(project_id: UUID, timeline_id: UUID):
        return _found(lambda: timelines.get(str(project_id), str(timeline_id)))

    @app.put("/api/projects/{project_id}/timelines/{timeline_id}")
    def save_timeline(
        project_id: UUID, timeline_id: UUID, payload: TimelineSave, request: Request
    ):
        return _found(
            lambda: timelines.save(
                str(project_id),
                str(timeline_id),
                payload.document,
                expected_version=payload.expected_version,
                user_id=_user(request),
                title=payload.title,
            )
        )

    @app.get("/api/projects/{project_id}/timelines/{timeline_id}/versions")
    def timeline_versions(project_id: UUID, timeline_id: UUID):
        return {
            "versions": _found(
                lambda: timelines.versions(str(project_id), str(timeline_id))
            )
        }

    @app.post("/api/projects/{project_id}/timelines/{timeline_id}/restore")
    def restore_timeline(
        project_id: UUID,
        timeline_id: UUID,
        payload: TimelineRestore,
        request: Request,
    ):
        return _found(
            lambda: timelines.restore(
                str(project_id), str(timeline_id), payload.version, _user(request)
            )
        )

    @app.delete("/api/projects/{project_id}/timelines/{timeline_id}", status_code=204)
    def delete_timeline(project_id: UUID, timeline_id: UUID):
        _found(lambda: timelines.delete(str(project_id), str(timeline_id)))
        return Response(status_code=204)

    @app.get("/api/projects/{project_id}/timelines/{timeline_id}/subtitles")
    def timeline_subtitles(project_id: UUID, timeline_id: UUID):
        item = _found(lambda: timelines.get(str(project_id), str(timeline_id)))
        return Response(
            export_srt(item["document"]),
            media_type="application/x-subrip; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="captions.srt"'},
        )

    @app.post(
        "/api/projects/{project_id}/timelines/{timeline_id}/export", status_code=202
    )
    def export_timeline(
        project_id: UUID, timeline_id: UUID, payload: TimelineExport, request: Request
    ):
        item = _found(lambda: timelines.get(str(project_id), str(timeline_id)))
        document = item["document"]
        if (
            min(document["width"], document["height"])
            > _limits(request)["max_render_height"]
        ):
            raise HTTPException(402, "Your current plan does not include 4K exports.")
        wanted = {
            clip["asset_id"]
            for track in document["tracks"]
            if not track["muted"]
            for clip in track["clips"]
            if "asset_id" in clip
        }
        expired = studio.expired_assets(sorted(wanted))
        if expired:
            raise HTTPException(
                409, "Usage rights expired for: " + ", ".join(expired[:5])
            )
        assets = {}
        for asset_id in wanted:
            asset = _asset(project_id, UUID(asset_id))
            row = {
                "asset_id": asset_id,
                "title": asset.title,
                "asset_type": asset.asset_type.value,
                "local_path": asset.local_path,
                "sha256": asset.sha256,
                "rights_status": asset.rights_status.value,
                "license_name": asset.license_name,
                "attribution_text": asset.attribution_text,
            }
            checked = _verified_asset(row, media_store=files)
            path = Path(checked["path"])
            probed = {} if files.read_protected(path) else probe_media(path)
            checked["has_audio"] = bool(probed.get("has_audio"))
            assets[asset_id] = checked
        name = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid4().hex[:6]}.mp4"
        output = files.root / "projects" / str(project_id) / "renders" / name
        job = build_timeline_job(
            document,
            assets,
            output,
            project_id=str(project_id),
            quality=payload.quality,
        )
        directory = files.root / ".timeline-jobs"
        directory.mkdir(exist_ok=True)
        path = directory / f"{uuid4()}.json"
        path.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        if os.name == "posix":
            os.chmod(path, 0o600)
        result = _enqueue(
            request, path, job["duration_ms"], str(project_id), "timeline"
        )
        relative = output.relative_to(files.root).as_posix()
        timelines.record_render(
            result["job_id"], str(timeline_id), str(project_id), relative
        )
        return {**result, "output_path": relative}

    # Repurposing --------------------------------------------------------------

    def _render_asset(project_id: UUID, relative: str) -> dict[str, Any]:
        """Register one finished render as reusable media exactly once."""
        path = _render_path(project_id, relative)
        for asset in ctx.visuals.list_assets(project_id):
            if asset.local_path and Path(asset.local_path) == path:
                return {
                    "id": str(asset.asset_id),
                    "title": asset.title,
                    "duration_ms": probe_media(path).get("duration_ms"),
                }
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        info = probe_media(path)
        asset = ctx.visuals.register_asset(
            project_id,
            title=f"Finished video {path.stem}"[:300],
            asset_type=VisualAssetType.VIDEO,
            local_path=str(path),
            sha256=digest.hexdigest(),
            creator="Wanger Academy render",
            rights_status=RightsStatus.CLEARED,
            notes="Rendered only from inputs whose rights were already cleared.",
        )
        studio.save_asset_details(
            asset.asset_id,
            folder="Renders",
            mime_type="video/mp4",
            size_bytes=path.stat().st_size,
            duration_ms=info.get("duration_ms"),
            width=info.get("width"),
            height=info.get("height"),
        )
        return {
            "id": str(asset.asset_id),
            "title": asset.title,
            "duration_ms": info.get("duration_ms"),
        }

    @app.post("/api/projects/{project_id}/clips", status_code=201)
    def create_clip(project_id: UUID, payload: ClipCreate, request: Request):
        _entitled(request, "repurposing")
        source = _render_source(project_id, payload.render_path)
        asset = _render_asset(project_id, payload.render_path)
        document = build_clip_timeline(
            asset,
            _cues(source),
            start_ms=payload.start_ms,
            end_ms=payload.end_ms,
            format_name=payload.format,
            language=_language(source),
            title=payload.title,
            fit=payload.fit,
        )
        name = payload.title.strip() or "Clip"
        return timelines.create(
            str(project_id), name[:200], document, _user(request), kind="clip"
        )

    @app.post("/api/projects/{project_id}/thumbnails", status_code=201)
    def create_thumbnail(project_id: UUID, payload: ThumbnailCreate, request: Request):
        _throttle(request, "card", 30)
        path = _render_path(project_id, payload.render_path)
        content = make_thumbnail(
            path,
            at_ms=payload.at_ms,
            text=payload.text,
            format_name=payload.format,
            language=_language(_render_source(project_id, payload.render_path)),
        )
        return _store_image(
            project_id,
            content,
            payload.text.strip() or "Thumbnail",
            creator="Wanger Academy render",
            rights_status=RightsStatus.CLEARED,
            notes="Frame from a finished render of this project.",
        )

    def _script_source(project_id: UUID, script_id: UUID) -> dict[str, Any]:
        script = _script(project_id, script_id)
        if script.status.value != "approved":
            raise HTTPException(409, "Approve the script before repurposing it")
        document = ctx.citations.get_document(script.document_id)
        project = ctx.project_or_404(project_id)
        return {
            "title": document.title,
            "language": document.language,
            "topics": [project.topic or ""],
            "sections": [
                {"title": item.title, "body": item.body}
                for item in ctx.citations.list_sections(script.document_id)
            ],
            "sources": [
                item["title"] for item in studio.research(project_id)["sources"]
            ],
        }

    @app.get("/api/projects/{project_id}/drafts")
    def list_drafts(project_id: UUID):
        ctx.project_or_404(project_id)
        return {"drafts": drafts.list(str(project_id)), "kinds": list(TEXT_KINDS)}

    @app.post("/api/projects/{project_id}/drafts", status_code=201)
    def create_draft(project_id: UUID, payload: DraftCreate, request: Request):
        _entitled(request, "repurposing")
        source = _script_source(project_id, payload.script_id)
        body, provider = draft_text(payload.kind, source), None
        if payload.use_ai:
            text = "\n\n".join(
                f"{item['title']}\n{item['body']}" for item in source["sections"]
            )
            task = {"summary": "summarize"}.get(payload.kind, payload.kind)
            result = _run_ai(
                request,
                project_id,
                task,
                text[:60_000],
                language=source["language"],
                context="Title: " + source["title"],
                max_output_tokens=4000 if payload.kind == "blog" else 1200,
            )
            body, provider = result["text"], result["provider"]
        draft_id = drafts.add(
            str(project_id),
            payload.kind,
            source["language"],
            body,
            _user(request),
            origin="ai" if payload.use_ai else "script",
            provider=provider,
        )
        return drafts.get(str(project_id), draft_id)

    @app.patch("/api/projects/{project_id}/drafts/{draft_id}")
    def edit_draft(project_id: UUID, draft_id: UUID, payload: DraftEdit):
        _found(lambda: drafts.edit(str(project_id), str(draft_id), payload.body))
        return drafts.get(str(project_id), str(draft_id))

    @app.post("/api/projects/{project_id}/drafts/{draft_id}/approvals")
    def approve_draft(project_id: UUID, draft_id: UUID, request: Request):
        ctx.team_require(request, "approve")
        _found(lambda: drafts.approve(str(project_id), str(draft_id), _user(request)))
        return drafts.get(str(project_id), str(draft_id))

    @app.delete("/api/projects/{project_id}/drafts/{draft_id}", status_code=204)
    def delete_draft(project_id: UUID, draft_id: UUID):
        drafts.delete(str(project_id), str(draft_id))
        return Response(status_code=204)

    @app.post("/api/projects/{project_id}/website-package")
    def create_website(project_id: UUID, payload: WebsiteCreate, request: Request):
        _entitled(request, "repurposing")
        path = _render_path(project_id, payload.render_path)
        draft = _found(lambda: drafts.get(str(project_id), str(payload.draft_id)))
        if draft["status"] != "approved":
            raise HTTPException(409, "Review and approve the article first")
        thumbnail = None
        if payload.thumbnail_asset_id is not None:
            thumbnail = _thumbnail_bytes(project_id, payload.thumbnail_asset_id)
        archive = website_package(
            title=payload.title,
            language=draft["language"],
            article=draft["body"],
            video=path,
            subtitles=_captions(_render_source(project_id, payload.render_path)),
            thumbnail=thumbnail,
            description=payload.title,
        )
        return FileResponse(
            archive,
            media_type="application/zip",
            filename="website-package.zip",
            background=BackgroundTask(lambda: archive.unlink(missing_ok=True)),
        )

    def _thumbnail_file(project_id: UUID, asset_id: UUID) -> str:
        asset = _asset(project_id, asset_id)
        if asset.rights_status is not RightsStatus.CLEARED or not asset.local_path:
            raise HTTPException(409, "The thumbnail needs cleared usage rights")
        path = files.resolve_media_path(asset.local_path)
        if path.suffix.lower() not in {".jpg", ".jpeg"}:
            raise HTTPException(422, "Choose a JPG thumbnail")
        return path.relative_to(files.root.resolve()).as_posix()

    def _thumbnail_bytes(project_id: UUID, asset_id: UUID) -> bytes:
        return files.read(_thumbnail_file(project_id, asset_id))

    # AI -----------------------------------------------------------------------

    def _run_ai(request, project_id, task, text, *, language, context, **limits):
        _throttle(request, "ai", 30)
        workspace = request.state.workspace_id
        provider = ctx.ai.text_provider(workspace, str(project_id))
        call = build_task_request(
            task,
            text,
            model_id=provider.model_id,
            language=language,
            context=context,
            **limits,
        )
        estimate = (
            len(call.system_prompt) + len(call.user_prompt)
        ) // 4 + call.max_output_tokens
        reservation = ctx.economy.reserve_ai_credits(workspace, estimate)
        budgeted = BudgetedProvider(provider, ctx.usage)
        budgeted.provider_id = ctx.ai.usage_provider_id(workspace)
        try:
            result = budgeted.generate(call)
        except ProviderRequestError as exc:
            ctx.economy.release_ai_credits(reservation)
            raise HTTPException(502, str(exc)) from exc
        except Exception:
            ctx.economy.release_ai_credits(reservation)
            raise
        actual = (result.input_tokens or 0) + (result.output_tokens or 0)
        ctx.economy.settle_ai_credits(
            reservation, actual_tokens=actual or max(1, len(result.text) // 4)
        )
        return {
            "text": result.text,
            "provider": provider.answered_by,
            "used_fallback": provider.used_fallback,
            "usage": {"input": result.input_tokens, "output": result.output_tokens},
            "notice": "AI draft. Check every fact against your own sources.",
        }

    @app.get("/api/ai/providers")
    def ai_providers():
        default = environment_defaults()
        return {
            "providers": [
                {
                    "id": item.provider_id,
                    "label": item.label,
                    "base_url": item.base_url,
                    "requires_key": item.requires_key,
                    "editable_url": item.editable_url,
                    "offline": item.offline,
                    "help_url": item.help_url,
                }
                for item in PRESETS.values()
            ],
            "tasks": list(TASKS),
            "administrator_default": (
                {key: default[key] for key in ("provider_id", "model_id")}
                if default
                else None
            ),
        }

    @app.post("/api/projects/{project_id}/ai/check")
    def ai_check(project_id: UUID, request: Request):
        ctx.project_or_404(project_id)
        _throttle(request, "ai", 30)
        details = ctx.ai.credentials(request.state.workspace_id, str(project_id))
        result = check_provider(details["base_url"], details["api_key"])
        result["capabilities"] = detect_capabilities(
            details["provider_id"], details["model_id"]
        )
        if result["ok"] and result["models"]:
            result["model_available"] = details["model_id"] in result["models"]
        return result

    @app.post("/api/projects/{project_id}/ai/tasks")
    def ai_task(project_id: UUID, payload: AITaskInput, request: Request):
        ctx.project_or_404(project_id)
        if payload.task not in TASKS:
            raise HTTPException(422, "Unsupported AI task")
        context = payload.context
        if payload.task == "fact_check":
            evidence = []
            for claim in studio.research(project_id)["claims"]:
                evidence += [
                    f"- {item['relationship']}: {claim['statement']} | "
                    f"{item['source_title']} {item['location']}: "
                    f"{item['excerpt'] or 'no quote'}"
                    for item in claim["evidence"]
                ]
            context = "Supplied evidence:\n" + ("\n".join(evidence)[:18_000] or "none")
        return _run_ai(
            request,
            project_id,
            payload.task,
            payload.text,
            language=payload.language,
            context=context,
            max_output_tokens=payload.max_output_tokens,
        )

    @app.post("/api/projects/{project_id}/scripts/{script_id}/generate")
    def generate_script(
        project_id: UUID,
        script_id: UUID,
        payload: ScriptGenerateInput,
        request: Request,
    ):
        _throttle(request, "ai", 30)
        script = _script(project_id, script_id)
        workspace = request.state.workspace_id
        provider = ctx.ai.text_provider(workspace, str(project_id))
        sections = len(ctx.citations.list_sections(script.document_id))
        reservation = ctx.economy.reserve_ai_credits(
            workspace, max(1, sections) * (payload.max_output_tokens + 1500)
        )
        budgeted = BudgetedProvider(provider, ctx.usage)
        budgeted.provider_id = ctx.ai.usage_provider_id(workspace)
        spent = [0]

        class _Counting:
            provider_id, model_id = provider.provider_id, provider.model_id
            endpoint_url = provider.endpoint_url

            def generate(self, call):
                result = budgeted.generate(call)
                spent[0] += (result.input_tokens or 0) + (result.output_tokens or 0)
                return result

        try:
            ScriptGenerationService(
                ctx.scripts,
                ctx.planning_repository,
                ctx.citation_repository,
                ctx.claim_repository,
                ctx.generations,
                _Counting(),
            ).generate_script(
                script_id,
                max_output_tokens=payload.max_output_tokens,
                overwrite=payload.overwrite,
            )
        except ProviderRequestError as exc:
            _settle(reservation, spent[0])
            raise HTTPException(502, str(exc)) from exc
        except Exception:
            _settle(reservation, spent[0])
            raise
        _settle(reservation, max(1, spent[0]))
        return {"sections": sections, "generations": _generations(script_id)}

    def _settle(reservation: str, tokens: int) -> None:
        if tokens:
            ctx.economy.settle_ai_credits(reservation, actual_tokens=tokens)
        else:
            ctx.economy.release_ai_credits(reservation)

    def _generations(script_id: UUID) -> list[dict[str, Any]]:
        return [
            {
                "id": str(item["generation_id"]),
                "provider": item["provider_id"],
                "model": item["model_id"],
                "created_at": item["created_at"].isoformat(),
                "pending": item["pending_sections"],
                "accepted": item["accepted_sections"],
                "rejected": item["rejected_sections"],
            }
            for item in ctx.generations.list_for_script(script_id)
        ]

    @app.get("/api/projects/{project_id}/scripts/{script_id}/ai-review")
    def ai_review_state(project_id: UUID, script_id: UUID):
        _script(project_id, script_id)
        states = ctx.generations.latest_review_states(script_id)
        return {
            "sections": {str(key): value[0] for key, value in states.items()},
            "generations": _generations(script_id),
        }

    @app.post(
        "/api/projects/{project_id}/scripts/{script_id}/ai-review/{section_id}/approvals"
    )
    def review_ai_section(
        project_id: UUID,
        script_id: UUID,
        section_id: UUID,
        payload: SectionReview,
        request: Request,
    ):
        ctx.team_require(request, "approve")
        _script(project_id, script_id)
        if section_id not in ctx.generations.latest_review_states(script_id):
            raise HTTPException(404, "No AI draft exists for this section")
        try:
            ctx.generations.review_section(
                section_id, decision=payload.decision, note=payload.note
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"section_id": str(section_id), "decision": payload.decision}

    # Publishing ---------------------------------------------------------------

    def _callback(request: Request) -> str:
        origin = ctx.public_origin or (
            f"{request.url.scheme}://{request.headers.get('host', '')}"
        )
        return origin + "/api/publishing/oauth/callback"

    @app.get("/api/publishing")
    def publishing_overview(request: Request):
        workspace = request.state.workspace_id
        usable, reason = ctx.vault.available()
        return {
            "platforms": publishing.platforms(workspace),
            "accounts": publishing.accounts(workspace),
            "summary": publishing.summary(workspace),
            "policy": publishing.policy(workspace),
            "slots": publishing.slots(workspace),
            "callback_url": _callback(request),
            "secure_storage": {"available": usable, "reason": reason},
            "account_limit": _limits(request)["max_publishing_accounts"],
            "worker_running": ctx.worker_running(),
        }

    @app.put("/api/publishing/platforms/{platform}/app", status_code=204)
    def publishing_app(platform: str, payload: PlatformApp, request: Request):
        ctx.team_require(request, "manage_workspace")
        publishing.set_app(
            request.state.workspace_id,
            platform,
            payload.client_id,
            payload.client_secret,
            _user(request),
        )
        return Response(status_code=204)

    @app.post("/api/publishing/platforms/{platform}/connect")
    def publishing_connect(platform: str, request: Request, response: Response):
        ctx.team_require(request, "manage_workspace")
        _throttle(request, "oauth", 20)
        started = publishing.begin_oauth(
            request.state.workspace_id, _user(request), platform, _callback(request)
        )
        # The session cookie is Strict and is not sent on the platform's redirect,
        # so this short-lived Lax cookie binds the callback to this browser.
        response.set_cookie(
            "wanger_oauth",
            started["browser"],
            max_age=900,
            httponly=True,
            secure=_callback(request).startswith("https://"),
            samesite="lax",
            path="/api/publishing/oauth",
        )
        return {"url": started["url"]}

    @app.get("/api/publishing/oauth/callback")
    def publishing_callback(
        request: Request, state: str = "", code: str = "", error: str = ""
    ):
        result = {"view": "publishing"}
        try:
            workspace = publishing.oauth_workspace(state)
            limit = (
                ctx.economy.summary(workspace)["limits"]["max_publishing_accounts"]
                if workspace
                else 0
            )
            done = publishing.finish_oauth(
                state,
                request.cookies.get("wanger_oauth", ""),
                "" if error else code,
                limit,
            )
            result["connected"] = str(done["connected"])
        except (PublishingError, PublishError, InfrastructureError) as exc:
            result["connect_error"] = str(exc)[:300]
        response = RedirectResponse("/?" + urlencode(result), status_code=303)
        response.delete_cookie("wanger_oauth", path="/api/publishing/oauth")
        return response

    @app.post("/api/publishing/platforms/{platform}/credentials", status_code=201)
    def publishing_credentials(
        platform: str, payload: CredentialAccount, request: Request
    ):
        ctx.team_require(request, "manage_workspace")
        _throttle(request, "oauth", 20)
        return publishing.connect_credentials(
            request.state.workspace_id,
            _user(request),
            platform,
            payload.model_dump(),
            _limits(request)["max_publishing_accounts"],
        )

    @app.delete("/api/publishing/accounts/{account_id}", status_code=204)
    def publishing_disconnect(account_id: str, request: Request):
        ctx.team_require(request, "manage_workspace")
        _found(
            lambda: publishing.disconnect(
                request.state.workspace_id, account_id, _user(request)
            )
        )
        return Response(status_code=204)

    @app.get("/api/publishing/accounts/{account_id}/options")
    def publishing_account_options(account_id: str, request: Request):
        _throttle(request, "oauth", 20)
        return _found(
            lambda: publishing.account_options(request.state.workspace_id, account_id)
        )

    @app.put("/api/publishing/policy")
    def publishing_policy(payload: PolicyInput, request: Request):
        ctx.team_require(request, "manage_workspace")
        return publishing.set_policy(
            request.state.workspace_id, actor=_user(request), **payload.model_dump()
        )

    @app.post("/api/publishing/slots", status_code=201)
    def publishing_add_slot(payload: SlotInput, request: Request):
        publishing.add_slot(
            request.state.workspace_id, payload.weekday, payload.time, payload.timezone
        )
        return {"slots": publishing.slots(request.state.workspace_id)}

    @app.delete("/api/publishing/slots/{slot_id}", status_code=204)
    def publishing_remove_slot(slot_id: str, request: Request):
        publishing.remove_slot(request.state.workspace_id, slot_id)
        return Response(status_code=204)

    @app.get("/api/publishing/posts")
    def publishing_posts(request: Request, project_id: UUID | None = None):
        return {
            "posts": publishing.posts(
                request.state.workspace_id,
                project_id=str(project_id) if project_id else None,
            )
        }

    @app.post("/api/publishing/posts", status_code=201)
    def publishing_create(payload: PostCreate, request: Request):
        _entitled(request, "publishing")
        workspace, project_id = request.state.workspace_id, payload.project_id
        if ctx.team_store.project_workspace(str(project_id)) != workspace:
            raise HTTPException(404, "Project not found")
        _render_path(project_id, payload.media_path)
        source = _render_source(project_id, payload.media_path)
        options = _options(dict(payload.options))
        article = options.pop("article_draft_id", None)
        if article:
            draft = _found(lambda: drafts.get(str(project_id), article))
            if draft["status"] != "approved":
                raise HTTPException(409, "Review and approve the article first")
            from wanger_academy_engine.repurposing import markdown_to_html

            options["article_html"] = markdown_to_html(draft["body"])
        options.setdefault("language", _language(source))
        return _found(
            lambda: publishing.create_post(
                workspace,
                _user(request),
                project_id=str(project_id),
                account_id=payload.account_id,
                media_path=payload.media_path,
                title=payload.title,
                description=payload.description,
                tags=[tag.strip()[:100] for tag in payload.tags if tag.strip()],
                options=options,
                probe=probe_media,
                thumbnail_path=(
                    _thumbnail_file(project_id, payload.thumbnail_asset_id)
                    if payload.thumbnail_asset_id
                    else None
                ),
                captions=_captions(source) if payload.include_captions else None,
                ai_generated=payload.ai_generated,
                allow_duplicate=payload.allow_duplicate,
            )
        )

    @app.patch("/api/publishing/posts/{post_id}")
    def publishing_edit(post_id: str, payload: PostEdit, request: Request):
        changes = payload.model_dump(exclude_none=True)
        if "options" in changes:
            _options(changes["options"])
            changes["options"].pop("article_draft_id", None)
        return _found(
            lambda: publishing.edit(
                request.state.workspace_id, post_id, changes, _user(request)
            )
        )

    @app.post("/api/publishing/posts/{post_id}/approvals")
    def publishing_approve(post_id: str, request: Request):
        ctx.team_require(request, "approve")
        return _found(
            lambda: publishing.approve(
                request.state.workspace_id, post_id, _user(request)
            )
        )

    @app.post("/api/publishing/posts/{post_id}/send")
    def publishing_send(post_id: str, payload: PostSend, request: Request):
        return _found(
            lambda: publishing.send(
                request.state.workspace_id,
                post_id,
                _user(request),
                **payload.model_dump(),
            )
        )

    @app.post("/api/publishing/posts/{post_id}/cancel")
    def publishing_cancel(post_id: str, request: Request):
        return _found(
            lambda: publishing.cancel(
                request.state.workspace_id, post_id, _user(request)
            )
        )

    @app.post("/api/publishing/posts/{post_id}/retry")
    def publishing_retry(post_id: str, payload: PostRetry, request: Request):
        return _found(
            lambda: publishing.retry(
                request.state.workspace_id,
                post_id,
                _user(request),
                confirmed=payload.confirmed,
            )
        )

    @app.post("/api/publishing/posts/{post_id}/metrics")
    def publishing_metrics(post_id: str, request: Request):
        _throttle(request, "metrics", 30)
        return _found(
            lambda: publishing.refresh_metrics(request.state.workspace_id, post_id)
        )

    @app.get("/api/publishing/posts/{post_id}/history")
    def publishing_history(post_id: str, request: Request):
        return {
            "events": _found(
                lambda: publishing.history(request.state.workspace_id, post_id)
            )
        }

    @app.get("/api/notifications")
    def list_notifications(request: Request):
        return publishing.notifications(request.state.workspace_id)

    @app.post("/api/notifications/read", status_code=204)
    def read_notifications(request: Request):
        publishing.mark_read(request.state.workspace_id)
        return Response(status_code=204)

    # Accounts, plans, and system ----------------------------------------------

    @app.post("/api/auth/password", status_code=204)
    def change_password(payload: PasswordChange, request: Request, response: Response):
        try:
            ctx.identity.change_password(
                request.state.account["email"],
                payload.current_password,
                payload.new_password,
            )
        except AuthenticationError as exc:
            raise HTTPException(403, "The current password is not correct") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        result = Response(status_code=204)
        ctx.issue_session(result, request.state.account, request)
        return result

    @app.post("/api/auth/reset", status_code=204)
    def reset_password(payload: PasswordReset):
        try:
            ctx.identity.reset_password(payload.token, payload.new_password)
        except AuthenticationError as exc:
            raise HTTPException(400, "The recovery link is invalid or expired") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return Response(status_code=204)

    @app.get("/api/auth/options")
    def auth_options():
        return {
            "signup": os.environ.get("WANGER_ALLOW_SIGNUP") == "1",
            "email": ctx.mailer.enabled,
        }

    def _origin(request: Request) -> str:
        return ctx.public_origin or str(request.base_url).rstrip("/")

    @app.post("/api/auth/forgot", status_code=202)
    def forgot_password(payload: EmailOnly, request: Request):
        """Answer the same way whether or not the account exists."""
        if not ctx.mailer.enabled:
            raise HTTPException(409, "Email is not configured on this server")
        email = payload.email.strip().lower()
        if ctx.limiter.allow("forgot:" + email, limit=3, window_seconds=3600):
            account = next(
                (
                    item
                    for item in ctx.identity.list_accounts()
                    if item["email"] == email and item["active"] == "true"
                ),
                None,
            )
            if account:
                token = ctx.identity.create_reset_token(account["user_id"])
                link = f"{_origin(request)}/?reset={token}"
                ctx.mailer.send(email, *recovery_message(link))
        return {"status": "sent_if_account_exists"}

    @app.post("/api/auth/verify", status_code=201)
    def verify_signup(payload: SignupToken, request: Request, response: Response):
        try:
            account = ctx.identity.finish_signup(payload.token)
        except AuthenticationError as exc:
            raise HTTPException(400, "The link is invalid or expired") from exc
        ctx.team_store.ensure_personal_workspaces([account], [])
        return ctx.issue_session(response, account, request)

    @app.put("/api/settings/email", status_code=204)
    def email_preference(payload: EmailPreference, request: Request):
        ctx.identity.set_wants_email(request.state.account["user_id"], payload.enabled)
        return Response(status_code=204)

    @app.post("/api/admin/email/test")
    def test_email(request: Request):
        """Send one message to the administrator who asked, and report the truth."""
        _operator(request)
        try:
            ctx.mailer.send_now(
                request.state.account["email"],
                "آزمایش ایمیل / Email test",
                "وانگر آکادمی می‌تواند ایمیل بفرستد.\nWanger Academy can send email.\n",
            )
        except EmailError as exc:
            raise HTTPException(502, f"The message was not accepted: {exc}") from exc
        return ctx.mailer.status()

    @app.post("/api/auth/signup", status_code=201)
    def signup(payload: Signup, request: Request, response: Response):
        if (
            os.environ.get("WANGER_ALLOW_SIGNUP") != "1"
            or ctx.identity.account_count() == 0
        ):
            raise HTTPException(403, "New accounts are created by the administrator")
        if ctx.mailer.enabled:
            # With email available, an address must be proven before it counts.
            try:
                token = ctx.identity.begin_signup(payload.email, payload.password)
            except ValueError as exc:
                raise HTTPException(422, "This account could not be created") from exc
            email = payload.email.strip().lower()
            if ctx.limiter.allow("signup:" + email, limit=3, window_seconds=3600):
                origin = _origin(request)
                ctx.mailer.send(
                    email,
                    *(
                        verification_message(f"{origin}/?verify={token}")
                        if token
                        else existing_account_message(origin)
                    ),
                )
            response.status_code = 202
            return {"status": "check_email"}
        try:
            account = ctx.identity.create_account(
                payload.email, payload.password, role="editor"
            )
        except ValueError as exc:
            raise HTTPException(422, "This account could not be created") from exc
        ctx.team_store.ensure_personal_workspaces([account], [])
        return ctx.issue_session(response, account, request)

    def _operator(request: Request) -> None:
        try:
            ctx.identity.authorize(request.state.account, "manage_users")
        except PermissionDeniedError as exc:
            raise HTTPException(403, "Administrator access is required") from exc

    @app.post("/api/admin/users/{user_id}/recovery-link", status_code=201)
    def recovery_link(user_id: str, request: Request):
        _operator(request)
        target = next(
            (a for a in ctx.identity.list_accounts() if a["user_id"] == user_id), None
        )
        if target is None:
            raise HTTPException(404, "Account not found")
        if (
            target["role"] in {"owner", "admin"}
            and request.state.account["role"] != "owner"
        ):
            raise HTTPException(403, "Only the owner can recover administrators")
        token = _found(lambda: ctx.identity.create_reset_token(user_id))
        return {"path": "/?reset=" + token, "expires_in_minutes": 60}

    @app.get("/api/admin/workspaces")
    def admin_workspaces(request: Request):
        _operator(request)
        result = []
        for item in ctx.team_store.list_all_workspaces():
            summary = ctx.economy.summary(item["workspace_id"])
            projects = ctx.team_store.list_project_ids(item["workspace_id"])
            result.append(
                {
                    **item,
                    "plan": summary,
                    "projects": len(projects),
                    "storage_bytes": studio.storage_bytes(projects),
                }
            )
        return {"workspaces": result, "plans": list(PLANS)}

    @app.put("/api/admin/workspaces/{workspace_id}/plan")
    def admin_plan(workspace_id: str, payload: PlanAssignment, request: Request):
        """Manual assignment by the operator; no payment is collected or implied."""
        _operator(request)
        known = {i["workspace_id"] for i in ctx.team_store.list_all_workspaces()}
        if workspace_id not in known:
            raise HTTPException(404, "Workspace not found")
        if payload.plan_id not in PLANS:
            raise HTTPException(422, "Unknown plan")
        ctx.economy.set_plan(workspace_id, payload.plan_id)
        ctx.economy.set_status(workspace_id, payload.status)
        return ctx.economy.summary(workspace_id)

    def _owner(request: Request) -> None:
        if request.state.account["role"] != "owner":
            raise HTTPException(403, "Only the owner can manage backups")

    @app.get("/api/admin/backups")
    def list_backups(request: Request):
        _owner(request)
        return {
            **ctx.backups.state(),
            "backups": ctx.backups.list(),
            "folder": str(ctx.backups.folder),
            "running": ctx.backups.busy,
            "encrypted": ctx.backups.encrypts(),
            "restore_waiting": _restore_waiting(),
        }

    def _restore_waiting() -> bool:
        staging = ctx.database.with_name(ctx.database.name + ".restoring")
        return (staging / "journal.json").is_file()

    @app.post("/api/admin/backups", status_code=201)
    def create_backup_now(request: Request):
        """Databases and media in one verified archive."""
        _owner(request)
        return ctx.backups.create()

    @app.put("/api/admin/backups/settings")
    def backup_settings(payload: BackupSettings, request: Request):
        _owner(request)
        try:
            return ctx.backups.configure(**payload.model_dump())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/admin/backups/{name}")
    def download_backup(name: str, request: Request):
        _owner(request)
        path = _found(lambda: ctx.backups.path(name))
        return FileResponse(
            path, media_type="application/octet-stream", filename=path.name
        )

    @app.delete("/api/admin/backups/{name}", status_code=204)
    def delete_backup(name: str, request: Request):
        _owner(request)
        _found(lambda: ctx.backups.path(name)).unlink()
        return Response(status_code=204)

    @app.post("/api/admin/backups/{name}/restore")
    def restore_backup(name: str, payload: BackupRestore, request: Request):
        """Verify and unpack now; the swap happens at the next start."""
        _owner(request)
        return prepare_restore(
            _found(lambda: ctx.backups.path(name)),
            ctx.database,
            passphrase=payload.passphrase or None,
        )

    @app.post("/api/admin/backup-upload", status_code=201)
    async def upload_backup(request: Request, encrypted: bool = False):
        """Receive a backup made on another computer."""
        _owner(request)
        ctx.backups.folder.mkdir(parents=True, exist_ok=True)
        extension = ".wbk" if encrypted else ".zip"
        name = f"wanger-{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid4().int % 10**6}"
        temporary = ctx.backups.folder / f".{name}.part"
        free = shutil.disk_usage(ctx.backups.folder).free - 256 * 1024 * 1024
        size = 0
        try:
            with temporary.open("wb") as stream:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > free:
                        raise HTTPException(413, "There is not enough free disk space")
                    await run_in_threadpool(stream.write, chunk)
            if is_encrypted(temporary) != encrypted:
                raise BackupError("This file is not a readable backup.")
            if not encrypted:
                await run_in_threadpool(verify_backup, temporary)
            os.replace(temporary, ctx.backups.folder / (name + extension))
        finally:
            temporary.unlink(missing_ok=True)
        return {"name": name + extension}

    def _ready() -> dict[str, bool]:
        try:
            ctx.jobs.counts()
            ctx.identity.account_count()
            databases = True
        except (OSError, sqlite3.Error):
            databases = False
        return {
            "databases": databases,
            "worker": ctx.workers_healthy(),
            "disk": shutil.disk_usage(files.root).free > 512 * 1024 * 1024,
        }

    @app.get("/api/health/ready")
    def readiness():
        """For load balancers and monitors: 503 when work cannot be done."""
        ready = all(_ready().values())
        return JSONResponse(
            {"status": "ready" if ready else "not_ready"}, 200 if ready else 503
        )

    @app.get("/api/metrics")
    def metrics(request: Request):
        """Prometheus text, only with the operator's WANGER_METRICS_TOKEN."""
        token = os.environ.get("WANGER_METRICS_TOKEN", "")
        given = request.headers.get("authorization", "").removeprefix("Bearer ")
        if len(token) < 16 or not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(404, "Not Found")
        backup = ctx.backups.state()
        success = backup["last_success"]
        lines = [
            f'wanger_ready{{part="{name}"}} {int(good)}'
            for name, good in _ready().items()
        ]
        lines += [
            f'wanger_jobs{{status="{name}"}} {count}'
            for name, count in sorted(ctx.jobs.counts().items())
        ]
        lines += [
            f"wanger_free_disk_bytes {shutil.disk_usage(files.root).free}",
            f"wanger_accounts {ctx.identity.account_count()}",
            f"wanger_backup_failed {int(bool(backup['last_error']))}",
            "wanger_backup_last_success_seconds "
            + str(int(datetime.fromisoformat(success).timestamp()) if success else 0),
            f"wanger_email_failed_total {ctx.mailer.status()['failed']}",
        ]
        return PlainTextResponse("\n".join(lines) + "\n")

    @app.get("/api/admin/diagnostics")
    def diagnostics(request: Request):
        """A report for troubleshooting without secrets, addresses, or content."""
        _operator(request)
        from wanger_academy_engine.diagnostics import run_checks

        databases = {
            path.name.removeprefix(ctx.database.name) or "main": path.stat().st_size
            for path in ctx.database.parent.glob(ctx.database.name + "*")
            if path.is_file()
        }
        log = ctx.log_folder / "application.log"
        recent = []
        if log.is_file():
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 200_000))
                lines = stream.read().decode("utf-8", "replace").splitlines()
            home = str(Path.home())
            recent = [
                line.replace(home, "~")[:500]
                for line in lines
                if "ERROR" in line or "WARNING" in line
            ][-50:]
        backup = ctx.backups.state()
        return {
            "version": __version__,
            "schema_version": SCHEMA_VERSION,
            "python": platform.python_version(),
            "system": f"{platform.system()} {platform.release()}",
            "ready": _ready(),
            "checks": [
                {"key": c.key, "ok": c.ok, "required": c.required, "fix": c.fix}
                for c in run_checks(ctx.database)
            ],
            "database_bytes": databases,
            "jobs": ctx.jobs.counts(),
            "scanner": ctx.scanner.status(),
            "email": ctx.mailer.status(),
            "backup": backup,
            "encrypted_media": bool(os.environ.get("WANGER_FILE_ENCRYPTION_KEY")),
            "recent_problems": recent,
        }

    @app.get("/api/system/status")
    def system_status(request: Request):
        from wanger_academy_engine.narration_providers import TTSUnavailableError

        voices = {}
        for language in ("fa", "en"):
            try:
                found = ctx.speech(request, None).list_voices(language)
                voices[language] = len(found)
            except TTSUnavailableError:
                voices[language] = 0
        usable, reason = ctx.vault.available()
        jobs = ctx.jobs.counts()
        return {
            "ffmpeg": shutil.which("ffmpeg") is not None,
            "ffprobe": shutil.which("ffprobe") is not None,
            "voices": voices,
            "secure_storage": usable,
            "secure_storage_reason": reason,
            "worker_running": ctx.worker_running(),
            "waiting_jobs": jobs.get("queued", 0),
            "scanner": ctx.scanner.status(),
            "email": ctx.mailer.enabled,
            "free_disk_bytes": shutil.disk_usage(files.root).free,
        }
