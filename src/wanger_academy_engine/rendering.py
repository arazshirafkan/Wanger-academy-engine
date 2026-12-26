"""Reproducible, local-first video render planning and FFmpeg execution."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID, uuid4

from wanger_academy_engine.media_process import (
    COLOR_TAGS,
    STILL_TO_VIDEO,
    MediaProcessCancelled,
    MediaProcessError,
    level_loudness,
    run_ffmpeg,
    verify_video,
)
from wanger_academy_engine.motion_graphics import (
    MotionTimelineError,
    validate_motion_timeline,
)
from wanger_academy_engine.narration_models import NarrationStatus
from wanger_academy_engine.narration_repositories import NarrationRepository
from wanger_academy_engine.storage import database_connection, initialize_database

MAX_MEDIA_FILE_BYTES = 2 * 1024 * 1024 * 1024
MAX_SUBTITLE_BYTES = 50 * 1024 * 1024
MAX_TOTAL_MEDIA_BYTES = 8 * 1024 * 1024 * 1024
MAX_RENDER_DURATION_MS = 2 * 60 * 60 * 1000
MAX_DIMENSION = 3840
MAX_FPS = 60


class RenderPlanningError(ValueError):
    """The selected storyboard or media inputs cannot be rendered safely."""


class RenderExecutionError(RuntimeError):
    """The local rendering process failed or produced an invalid output."""


class ManagedMediaStore(Protocol):
    """Access to registered media that may be root-relative or encrypted at rest."""

    def resolve_media_path(self, path: str | Path) -> Path: ...

    def read_protected(self, path: Path) -> bytes | None: ...


def _canonical_json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_file(path: Path, *, limit: int) -> tuple[str, int]:
    if not path.is_file():
        raise RenderPlanningError(f"media input is not a regular file: {path}")
    size = path.stat().st_size
    if size <= 0:
        raise RenderPlanningError(f"media input is empty: {path}")
    if size > limit:
        raise RenderPlanningError(f"media input exceeds the {limit}-byte limit: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest(), size


def _media_fingerprint(
    path: Path, media_store: ManagedMediaStore | None
) -> tuple[str, int, bytes | None]:
    """Hash the usable media bytes, decrypting protected managed files in memory."""
    if media_store is not None:
        content = media_store.read_protected(path)
        if content is not None:
            if not content:
                raise RenderPlanningError(f"media input is empty: {path}")
            return hashlib.sha256(content).hexdigest(), len(content), content
    digest, size = _sha256_file(path, limit=MAX_MEDIA_FILE_BYTES)
    return digest, size, None


def _prepare_input(
    asset: dict[str, Any],
    label: str,
    media_store: ManagedMediaStore | None,
    directory: Path,
) -> Path:
    """Verify one manifest input and return a path FFmpeg can read directly."""
    source = Path(asset["path"])
    try:
        digest, size, content = _media_fingerprint(source, media_store)
    except RenderPlanningError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise RenderExecutionError(f"could not read {label}: {source}: {exc}") from exc
    if digest != asset["sha256"] or size != asset["size_bytes"]:
        raise RenderExecutionError(f"{label} changed since planning: {source}")
    if content is None:
        return source
    plaintext = directory / (uuid4().hex + source.suffix)
    plaintext.write_bytes(content)
    return plaintext


def _verified_asset(
    row: Any,
    *,
    expected_type: str | None = None,
    media_store: ManagedMediaStore | None = None,
) -> dict[str, Any]:
    if row["rights_status"] != "cleared":
        raise RenderPlanningError(
            f"asset {row['title']!r} does not have human-cleared usage rights"
        )
    if row["license_name"] and not row["attribution_text"]:
        raise RenderPlanningError(
            f"asset {row['title']!r} has a license but no attribution text"
        )
    if expected_type and row["asset_type"] != expected_type:
        raise RenderPlanningError(
            f"asset {row['title']!r} must have type {expected_type!r}"
        )
    if not row["local_path"]:
        raise RenderPlanningError(
            f"asset {row['title']!r} has no local file; remote URIs are never fetched"
        )
    try:
        path = (
            media_store.resolve_media_path(row["local_path"])
            if media_store is not None
            else Path(row["local_path"]).expanduser().resolve(strict=True)
        )
        digest, size, _content = _media_fingerprint(path, media_store)
    except RuntimeError as exc:
        raise RenderPlanningError(
            f"asset {row['title']!r} could not be read from managed storage: {exc}"
        ) from exc
    if row["sha256"] and row["sha256"] != digest:
        raise RenderPlanningError(
            f"asset {row['title']!r} does not match its registered SHA-256"
        )
    return {
        "asset_id": row["asset_id"],
        "title": row["title"],
        "asset_type": row["asset_type"],
        "path": str(path),
        "sha256": digest,
        "size_bytes": size,
        "license": row["license_name"],
        "attribution": row["attribution_text"],
    }


def build_render_manifest(
    database_path: str | Path | None,
    storyboard_id: UUID,
    narration_track_id: UUID,
    audio_asset_id: UUID,
    output_path: str | Path,
    *,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    motion_timeline: dict[str, Any] | None = None,
    media_store: ManagedMediaStore | None = None,
) -> dict[str, Any]:
    """Build a canonical render manifest from approved, traceable project inputs."""
    initialize_database(database_path)
    if (
        type(width) is not int
        or type(height) is not int
        or width < 640
        or height < 360
        or width > MAX_DIMENSION
        or height > MAX_DIMENSION
        or width % 2
        or height % 2
    ):
        raise RenderPlanningError(
            "width and height must be even integers between 640x360 and 3840x3840"
        )
    if type(fps) is not int or not 1 <= fps <= MAX_FPS:
        raise RenderPlanningError(f"fps must be an integer between 1 and {MAX_FPS}")

    destination = Path(output_path).expanduser()
    if destination.suffix.lower() != ".mp4":
        raise RenderPlanningError("render output must use the .mp4 extension")
    parent = destination.parent.resolve(strict=True)
    destination = parent / destination.name
    if destination.exists():
        raise RenderPlanningError(f"render output already exists: {destination}")

    with database_connection(database_path) as db:
        db.row_factory = sqlite3.Row
        board = db.execute(
            """
            SELECT board.storyboard_id, board.project_id, board.script_id,
                   board.document_id, board.language, script.status AS script_status
            FROM visual_storyboards AS board
            JOIN script_drafts AS script ON script.script_id = board.script_id
            WHERE board.storyboard_id = ?
            """,
            (str(storyboard_id),),
        ).fetchone()
        if board is None:
            raise RenderPlanningError(f"storyboard {storyboard_id} was not found")
        if board["script_status"] != "approved":
            raise RenderPlanningError(
                "the storyboard's source script is no longer approved"
            )

        track = db.execute(
            """
            SELECT track_id, project_id, revision_id, language, status
            FROM narration_tracks WHERE track_id = ?
            """,
            (str(narration_track_id),),
        ).fetchone()
        if track is None:
            raise RenderPlanningError(
                f"narration track {narration_track_id} was not found"
            )
        if track["status"] != NarrationStatus.APPROVED.value:
            raise RenderPlanningError("rendering requires an approved narration track")
        if (
            track["project_id"] != board["project_id"]
            or track["language"] != board["language"]
        ):
            raise RenderPlanningError(
                "storyboard and narration must belong to the same project and language"
            )
        revision = db.execute(
            """
            SELECT document_id FROM document_revisions WHERE revision_id = ?
            """,
            (track["revision_id"],),
        ).fetchone()
        if revision is None or revision["document_id"] != board["document_id"]:
            raise RenderPlanningError(
                "narration must be based on the storyboard's exact script document"
            )

        segments = db.execute(
            """
            SELECT section_key, position, start_ms, end_ms, timing_source
            FROM narration_segments
            WHERE track_id = ?
            ORDER BY position, segment_id
            """,
            (str(narration_track_id),),
        ).fetchall()
        if not segments:
            raise RenderPlanningError("narration track has no timed segments")
        previous_end = 0
        section_ranges: dict[str, dict[str, int]] = {}
        for segment in segments:
            if segment["timing_source"] != "manual":
                raise RenderPlanningError(
                    "all narration cues need manually reviewed audio timing "
                    "before rendering"
                )
            if segment["start_ms"] != previous_end:
                raise RenderPlanningError(
                    "narration cues must be contiguous and start at 0 ms "
                    "for video rendering"
                )
            if segment["end_ms"] <= segment["start_ms"]:
                raise RenderPlanningError("narration contains an invalid cue range")
            key = segment["section_key"]
            if key not in section_ranges:
                section_ranges[key] = {
                    "start_ms": segment["start_ms"],
                    "end_ms": segment["end_ms"],
                    "first_position": segment["position"],
                }
            else:
                section_ranges[key]["end_ms"] = segment["end_ms"]
            previous_end = segment["end_ms"]

        total_duration = previous_end
        if total_duration > MAX_RENDER_DURATION_MS:
            raise RenderPlanningError("render duration exceeds the two-hour limit")

        scenes = db.execute(
            """
            SELECT scene.scene_id, scene.section_id, section.section_key,
                   scene.scene_key, scene.title, scene.position
            FROM visual_scenes AS scene
            JOIN visual_storyboards AS board
                ON board.storyboard_id = scene.storyboard_id
            JOIN document_sections AS section
                ON section.section_id = scene.section_id
            WHERE scene.storyboard_id = ?
            ORDER BY scene.position, scene.scene_id
            """,
            (str(storyboard_id),),
        ).fetchall()
        if not scenes:
            raise RenderPlanningError("storyboard has no scenes")
        scene_keys = {scene["section_key"] for scene in scenes}
        if scene_keys != set(section_ranges):
            missing = sorted(set(section_ranges) - scene_keys)
            extra = sorted(scene_keys - set(section_ranges))
            raise RenderPlanningError(
                f"storyboard scenes must cover exactly the narration sections; "
                f"missing={missing}, without narration={extra}"
            )

        audio_row = db.execute(
            """
            SELECT asset_id, title, asset_type, local_path, sha256,
                   rights_status, license_name, attribution_text
            FROM visual_assets WHERE asset_id = ? AND project_id = ?
            """,
            (str(audio_asset_id), board["project_id"]),
        ).fetchone()
        if audio_row is None:
            raise RenderPlanningError(
                "narration audio asset was not found in the storyboard project"
            )
        audio_asset = _verified_asset(
            audio_row, expected_type="audio", media_store=media_store
        )

        scene_groups: dict[str, list[Any]] = {}
        for scene in scenes:
            scene_groups.setdefault(scene["section_key"], []).append(scene)

        render_scenes = []
        total_media_bytes = audio_asset["size_bytes"]
        timeline_start = 0
        ordered_sections = sorted(
            section_ranges.items(), key=lambda item: item[1]["first_position"]
        )
        for section_key, bounds in ordered_sections:
            group = scene_groups[section_key]
            duration = bounds["end_ms"] - timeline_start
            if duration <= 0:
                raise RenderPlanningError("narration section has no positive duration")
            base, remainder = divmod(duration, len(group))
            scene_start = timeline_start
            for index, scene in enumerate(group):
                scene_duration = base + (1 if index < remainder else 0)
                if scene_duration <= 0:
                    raise RenderPlanningError(
                        f"section {section_key!r} has too little time for its scenes"
                    )
                asset_rows = db.execute(
                    """
                    SELECT asset.asset_id, asset.title, asset.asset_type,
                           asset.local_path, asset.sha256, asset.rights_status,
                           asset.license_name, asset.attribution_text
                    FROM visual_scene_assets AS link
                    JOIN visual_assets AS asset ON asset.asset_id = link.asset_id
                    WHERE link.scene_id = ? AND link.role = 'primary'
                    ORDER BY asset.asset_id
                    """,
                    (scene["scene_id"],),
                ).fetchall()
                if len(asset_rows) != 1:
                    raise RenderPlanningError(
                        f"scene {scene['scene_key']!r} needs exactly one primary asset"
                    )
                asset = _verified_asset(asset_rows[0], media_store=media_store)
                if asset["asset_type"] not in (
                    "image",
                    "diagram",
                    "video",
                    "animation",
                ):
                    raise RenderPlanningError(
                        f"scene {scene['scene_key']!r} uses unsupported render asset "
                        f"type {asset['asset_type']!r}; use image, diagram, or video"
                    )
                total_media_bytes += asset["size_bytes"]
                if total_media_bytes > MAX_TOTAL_MEDIA_BYTES:
                    raise RenderPlanningError(
                        "combined render inputs exceed the eight-GiB limit"
                    )
                render_scenes.append(
                    {
                        "scene_id": scene["scene_id"],
                        "scene_key": scene["scene_key"],
                        "title": scene["title"],
                        "section_key": section_key,
                        "start_ms": scene_start,
                        "end_ms": scene_start + scene_duration,
                        "duration_ms": scene_duration,
                        "asset": asset,
                    }
                )
                scene_start += scene_duration
            timeline_start = bounds["end_ms"]

    narration_repository = NarrationRepository(database_path)
    blockers = [
        finding
        for finding in narration_repository.readiness(narration_track_id)
        if finding.severity == "blocker"
    ]
    if blockers:
        raise RenderPlanningError(
            "narration readiness has unresolved blockers: "
            + "; ".join(finding.code for finding in blockers)
        )
    subtitles = narration_repository.export_subtitles(
        narration_track_id, subtitle_format="srt"
    )
    manifest: dict[str, Any] = {
        "manifest_version": 1,
        "project_id": board["project_id"],
        "storyboard_id": str(storyboard_id),
        "narration_track_id": str(narration_track_id),
        "script_id": board["script_id"],
        "script_document_id": board["document_id"],
        "script_revision_id": track["revision_id"],
        "language": board["language"],
        "profile": {
            "width": width,
            "height": height,
            "fps": fps,
            "video_codec": "libx264",
            "audio_codec": "aac",
            "pixel_format": "yuv420p",
        },
        "duration_ms": total_duration,
        "scenes": render_scenes,
        "narration_audio": audio_asset,
        "subtitles": {"format": "srt", "content": subtitles},
        "output_path": str(destination),
        "limits": {
            "max_media_file_bytes": MAX_MEDIA_FILE_BYTES,
            "max_total_media_bytes": MAX_TOTAL_MEDIA_BYTES,
            "max_duration_ms": MAX_RENDER_DURATION_MS,
        },
    }
    if motion_timeline is not None:
        try:
            timeline = validate_motion_timeline(
                motion_timeline,
                expected_scene_ids=[scene["scene_id"] for scene in render_scenes],
            )
        except MotionTimelineError as exc:
            raise RenderPlanningError(str(exc)) from exc
        composed_duration_ms = render_scenes[0]["duration_ms"]
        for index, (scene, motion) in enumerate(
            zip(render_scenes, timeline["scenes"], strict=True)
        ):
            if any(
                element["end_ms"] > scene["duration_ms"]
                for element in motion["construction_elements"]
            ):
                raise RenderPlanningError(
                    f"construction animation exceeds scene {scene['scene_key']!r}"
                )
            if index:
                transition_ms = motion["transition_ms"]
                if transition_ms and transition_ms >= min(
                    composed_duration_ms, scene["duration_ms"]
                ):
                    raise RenderPlanningError(
                        "transition duration must be shorter than adjacent scenes"
                    )
                composed_duration_ms += scene["duration_ms"] - transition_ms
            scene["motion"] = motion
        if timeline["background_music_asset_id"]:
            with database_connection(database_path) as db:
                db.row_factory = sqlite3.Row
                music_row = db.execute(
                    """
                    SELECT asset_id, title, asset_type, local_path, sha256,
                           rights_status, license_name, attribution_text
                    FROM visual_assets WHERE asset_id=? AND project_id=?
                    """,
                    (timeline["background_music_asset_id"], board["project_id"]),
                ).fetchone()
            if music_row is None:
                raise RenderPlanningError("background music asset was not found")
            music_asset = _verified_asset(
                music_row, expected_type="audio", media_store=media_store
            )
            if total_media_bytes + music_asset["size_bytes"] > MAX_TOTAL_MEDIA_BYTES:
                raise RenderPlanningError(
                    "combined render inputs exceed the eight-GiB limit"
                )
            manifest["background_music"] = music_asset
        manifest["motion_timeline"] = timeline
    manifest["manifest_sha256"] = hashlib.sha256(
        _canonical_json(manifest).encode("utf-8")
    ).hexdigest()
    return manifest


def save_render_manifest(manifest: dict[str, Any], path: str | Path) -> Path:
    """Write a manifest without replacing an existing file."""
    destination = Path(path).expanduser()
    parent = destination.parent.resolve(strict=True)
    destination = parent / destination.name
    payload = _canonical_json(manifest) + "\n"
    try:
        with destination.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(payload)
    except FileExistsError as exc:
        raise RenderPlanningError(
            f"manifest destination already exists: {destination}"
        ) from exc
    return destination


def _load_verified_manifest(path: str | Path) -> dict[str, Any]:
    manifest_path = Path(path).expanduser().resolve(strict=True)
    try:
        if manifest_path.stat().st_size > MAX_SUBTITLE_BYTES + 5_000_000:
            raise RenderExecutionError("render manifest exceeds the size limit")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RenderExecutionError(f"cannot read render manifest: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("manifest_version") != 1:
        raise RenderExecutionError("unsupported render manifest version")
    supplied_digest = manifest.get("manifest_sha256")
    unsigned = {
        key: value for key, value in manifest.items() if key != "manifest_sha256"
    }
    expected_digest = hashlib.sha256(
        _canonical_json(unsigned).encode("utf-8")
    ).hexdigest()
    if supplied_digest != expected_digest:
        raise RenderExecutionError("render manifest SHA-256 verification failed")
    _validate_manifest(manifest)
    return manifest


def _validate_manifest(manifest: dict[str, Any]) -> None:
    profile = manifest.get("profile")
    if not isinstance(profile, dict):
        raise RenderExecutionError("manifest profile is invalid")
    width, height, fps = profile.get("width"), profile.get("height"), profile.get("fps")
    if (
        type(width) is not int
        or type(height) is not int
        or width < 640
        or height < 360
        or width > MAX_DIMENSION
        or height > MAX_DIMENSION
        or width % 2
        or height % 2
        or type(fps) is not int
        or not 1 <= fps <= MAX_FPS
        or profile.get("pixel_format") != "yuv420p"
        or profile.get("video_codec") != "libx264"
        or profile.get("audio_codec") != "aac"
    ):
        raise RenderExecutionError("manifest render profile is outside safe limits")
    duration = manifest.get("duration_ms")
    scenes = manifest.get("scenes")
    if (
        type(duration) is not int
        or not 1 <= duration <= MAX_RENDER_DURATION_MS
        or not isinstance(scenes, list)
        or not 1 <= len(scenes) <= 500
    ):
        raise RenderExecutionError("manifest duration or scene count is invalid")
    cursor = 0
    total_bytes = 0
    input_paths: set[Path] = set()
    for scene in scenes:
        if not isinstance(scene, dict):
            raise RenderExecutionError("manifest contains an invalid scene")
        start, end = scene.get("start_ms"), scene.get("end_ms")
        scene_duration = scene.get("duration_ms")
        if (
            type(start) is not int
            or type(end) is not int
            or type(scene_duration) is not int
            or start != cursor
            or end - start != scene_duration
            or scene_duration <= 0
        ):
            raise RenderExecutionError("manifest scene timing is invalid")
        asset = scene.get("asset")
        if not isinstance(asset, dict) or asset.get("asset_type") not in (
            "image",
            "diagram",
            "video",
            "animation",
        ):
            raise RenderExecutionError("manifest scene asset type is invalid")
        _validate_manifest_asset(asset, input_paths)
        total_bytes += asset["size_bytes"]
        cursor = end
    if cursor != duration:
        raise RenderExecutionError(
            "manifest scene durations do not match total duration"
        )
    if "motion_timeline" in manifest:
        try:
            timeline = validate_motion_timeline(
                manifest["motion_timeline"],
                expected_scene_ids=[scene["scene_id"] for scene in scenes],
            )
        except MotionTimelineError as exc:
            raise RenderExecutionError(str(exc)) from exc
        if timeline["storyboard_id"] != manifest.get("storyboard_id"):
            raise RenderExecutionError(
                "motion timeline belongs to a different storyboard"
            )
        music_id = timeline["background_music_asset_id"]
        manifest_music = manifest.get("background_music")
        if manifest_music is not None and not isinstance(manifest_music, dict):
            raise RenderExecutionError("manifest background music is invalid")
        if music_id != (
            manifest_music.get("asset_id") if manifest_music is not None else None
        ):
            raise RenderExecutionError(
                "motion timeline background music does not match manifest audio"
            )
        composed_duration_ms = scenes[0]["duration_ms"]
        for index, (scene, motion) in enumerate(
            zip(scenes, timeline["scenes"], strict=True)
        ):
            if any(
                element["end_ms"] > scene["duration_ms"]
                for element in motion["construction_elements"]
            ):
                raise RenderExecutionError(
                    "construction animation exceeds its scene duration"
                )
            if index:
                transition_ms = motion["transition_ms"]
                if transition_ms and transition_ms >= min(
                    composed_duration_ms, scene["duration_ms"]
                ):
                    raise RenderExecutionError(
                        "transition duration exceeds adjacent scene timing"
                    )
                composed_duration_ms += scene["duration_ms"] - transition_ms
    audio = manifest.get("narration_audio")
    if not isinstance(audio, dict) or audio.get("asset_type") != "audio":
        raise RenderExecutionError("manifest narration audio is invalid")
    _validate_manifest_asset(audio, input_paths)
    total_bytes += audio["size_bytes"]
    background_music = manifest.get("background_music")
    if background_music is not None:
        if (
            not isinstance(background_music, dict)
            or background_music.get("asset_type") != "audio"
        ):
            raise RenderExecutionError("manifest background music is invalid")
        _validate_manifest_asset(background_music, input_paths)
        total_bytes += background_music["size_bytes"]
    if total_bytes > MAX_TOTAL_MEDIA_BYTES:
        raise RenderExecutionError("manifest media inputs exceed the eight-GiB limit")
    output = manifest.get("output_path")
    if not isinstance(output, str):
        raise RenderExecutionError("manifest output path is invalid")
    output_path = Path(output)
    if not output_path.is_absolute() or output_path.suffix.lower() != ".mp4":
        raise RenderExecutionError("manifest output must be an absolute .mp4 path")
    if output_path.resolve(strict=False) in input_paths:
        raise RenderExecutionError("render output cannot replace a source media file")
    subtitles = manifest.get("subtitles")
    if (
        not isinstance(subtitles, dict)
        or subtitles.get("format") != "srt"
        or not isinstance(subtitles.get("content"), str)
        or len(subtitles["content"].encode("utf-8")) > MAX_SUBTITLE_BYTES
    ):
        raise RenderExecutionError("manifest subtitle payload is invalid")


def _validate_manifest_asset(asset: dict[str, Any], paths: set[Path]) -> None:
    path_value = asset.get("path")
    digest = asset.get("sha256")
    size = asset.get("size_bytes")
    if (
        not isinstance(path_value, str)
        or not Path(path_value).is_absolute()
        or not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
        or type(size) is not int
        or not 1 <= size <= MAX_MEDIA_FILE_BYTES
    ):
        raise RenderExecutionError("manifest media asset metadata is invalid")
    paths.add(Path(path_value).resolve(strict=False))


def execute_render_manifest(
    manifest_path: str | Path,
    *,
    ffmpeg_executable: str = "ffmpeg",
    timeout_seconds: int = 3600,
    threads: int = 2,
    media_store: ManagedMediaStore | None = None,
    on_progress: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> Path:
    """Execute a verified manifest with a local FFmpeg binary and bounded resources.

    Encrypted managed inputs are decrypted into a private temporary directory that
    is removed when rendering ends, whether or not it succeeds.
    """
    with tempfile.TemporaryDirectory(prefix="wanger-render-") as directory:
        return _execute_render_manifest(
            manifest_path,
            ffmpeg_executable=ffmpeg_executable,
            timeout_seconds=timeout_seconds,
            threads=threads,
            media_store=media_store,
            plaintext_directory=Path(directory),
            on_progress=on_progress,
            should_cancel=should_cancel,
        )


def _publish_without_overwrite(source: Path, output: Path) -> None:
    """Give the finished file its name in one step, never replacing another."""
    try:
        os.link(source, output)
    except FileExistsError:
        raise
    except OSError:
        # exFAT and some network folders have no hard links. Reserve the name first.
        with output.open("xb"):
            pass
        os.replace(source, output)


def _execute_render_manifest(
    manifest_path: str | Path,
    *,
    ffmpeg_executable: str,
    timeout_seconds: int,
    threads: int,
    media_store: ManagedMediaStore | None,
    plaintext_directory: Path,
    on_progress: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> Path:
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 86_400:
        raise RenderExecutionError("timeout must be between 1 and 86400 seconds")
    if type(threads) is not int or not 1 <= threads <= 16:
        raise RenderExecutionError("threads must be between 1 and 16")
    manifest = _load_verified_manifest(manifest_path)
    executable = shutil.which(ffmpeg_executable)
    if executable is None:
        raise RenderExecutionError(
            f"FFmpeg executable {ffmpeg_executable!r} was not found on PATH"
        )
    output = Path(manifest["output_path"]).expanduser()
    if output.exists():
        raise RenderExecutionError(f"render output already exists: {output}")
    if not output.parent.is_dir():
        raise RenderExecutionError("render output directory does not exist")
    profile = manifest["profile"]
    width, height, fps = profile["width"], profile["height"], profile["fps"]
    scenes = manifest["scenes"]
    if not scenes or not isinstance(scenes, list):
        raise RenderExecutionError("manifest must contain at least one scene")
    input_args: list[str] = []
    filters: list[str] = []
    motion_scenes = (
        manifest.get("motion_timeline", {}).get("scenes")
        if manifest.get("motion_timeline")
        else None
    )
    palette = {
        "steel": "0x66849A@0.88",
        "concrete": "0xD6D1C8@0.88",
        "safety": "0xE2A52B@0.92",
        "timber": "0xA66A3F@0.90",
        "blueprint": "0x35A7D6@0.90",
    }
    for index, scene in enumerate(scenes):
        asset = scene["asset"]
        source = _prepare_input(asset, "scene media", media_store, plaintext_directory)
        # The outgoing clip keeps playing underneath the next transition. This keeps
        # every scene start, and therefore the picture, aligned with the narration.
        tail_ms = (
            motion_scenes[index + 1]["transition_ms"]
            if motion_scenes and index + 1 < len(scenes)
            else 0
        )
        duration_ms = scene["duration_ms"] + tail_ms
        duration_seconds = duration_ms / 1000
        frame_count = max(1, round(duration_ms * fps / 1000))
        if asset["asset_type"] in ("video", "animation"):
            input_args.extend(["-stream_loop", "-1", "-i", str(source)])
        else:
            input_args.extend(
                [
                    "-loop",
                    "1",
                    "-framerate",
                    str(fps),
                    "-t",
                    f"{duration_seconds:.3f}",
                    "-i",
                    str(source),
                ]
            )
        motion = (
            motion_scenes[index]
            if motion_scenes
            else {
                "camera_motion": "static",
                "effect": "none",
                "construction_elements": [],
                "transition": "cut",
                "transition_ms": 0,
            }
        )
        picture = (
            ""
            if asset["asset_type"] in ("video", "animation")
            else STILL_TO_VIDEO + ","
        )
        chain = (
            f"[{index}:v:0]{picture}scale={width}:{height}:"
            f"force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}"
        )
        effect_filters = {
            "grayscale": "hue=s=0",
            "sepia": (
                "colorchannelmixer=rr=.393:rg=.769:rb=.189:"
                "gr=.349:gg=.686:gb=.168:br=.272:bg=.534:bb=.131"
            ),
            "contrast": "eq=contrast=1.12:saturation=1.06",
            "vignette": "vignette=PI/5",
        }
        if motion["effect"] in effect_filters:
            chain += "," + effect_filters[motion["effect"]]
        camera = motion["camera_motion"]
        last_frame = max(1, frame_count - 1)
        if camera == "zoom_in":
            zoom = "min(1+on*0.0007,1.12)"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif camera == "zoom_out":
            zoom = "max(1.12-on*0.0007,1.0)"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif camera == "pan_left":
            zoom = "1.08"
            x_expr = f"(iw-iw/zoom)*(1-on/{last_frame})"
            y_expr = "ih/2-(ih/zoom/2)"
        elif camera == "pan_right":
            zoom = "1.08"
            x_expr = f"(iw-iw/zoom)*on/{last_frame}"
            y_expr = "ih/2-(ih/zoom/2)"
        elif camera == "pan_up":
            zoom = "1.08"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = f"(ih-ih/zoom)*(1-on/{last_frame})"
        elif camera == "pan_down":
            zoom = "1.08"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = f"(ih-ih/zoom)*on/{last_frame}"
        else:
            zoom = "1.0"
            x_expr = "0"
            y_expr = "0"
        chain += (
            f",zoompan=z='{zoom}':x='{x_expr}':y='{y_expr}':"
            f"d=1:s={width}x{height}:fps={fps},format=yuv420p,"
            f"trim=duration={duration_seconds:.3f},"
            "setpts=PTS-STARTPTS"
        )
        for element in motion["construction_elements"]:
            x = round(element["x"] * width)
            y = round(element["y"] * height)
            box_width = max(1, round(element["width"] * width))
            box_height = max(1, round(element["height"] * height))
            start_seconds = element["start_ms"] / 1000
            end_seconds = min(element["end_ms"], duration_ms) / 1000
            chain += (
                f",drawbox=x={x}:y={y}:w={box_width}:h={box_height}:"
                f"color={palette[element['color']]}:t=fill:"
                f"enable='between(t\\,{start_seconds:.3f}\\,{end_seconds:.3f})'"
            )
        chain += f"[v{index}]"
        filters.append(chain)

    composed_label = "v0"
    for index in range(1, len(scenes)):
        motion = (
            motion_scenes[index]
            if motion_scenes
            else {"transition": "cut", "transition_ms": 0}
        )
        transition = motion["transition"]
        transition_ms = motion["transition_ms"]
        next_label = f"vjoin{index}"
        if transition == "cut":
            filters.append(
                f"[{composed_label}][v{index}]concat=n=2:v=1:a=0[{next_label}]"
            )
        else:
            transition_seconds = transition_ms / 1000
            offset_seconds = scenes[index]["start_ms"] / 1000
            filters.append(
                f"[{composed_label}][v{index}]"
                f"xfade=transition={transition}:duration={transition_seconds:.3f}:"
                f"offset={offset_seconds:.3f}[{next_label}]"
            )
        composed_label = next_label
    filters.append(f"[{composed_label}]null[vout]")

    audio = manifest["narration_audio"]
    audio_path = _prepare_input(
        audio, "narration audio", media_store, plaintext_directory
    )
    audio_index = len(scenes)
    input_args.extend(["-i", str(audio_path)])
    background_music = manifest.get("background_music")
    music_index: int | None = None
    if background_music is not None:
        music_path = _prepare_input(
            background_music, "background music", media_store, plaintext_directory
        )
        music_index = audio_index + 1
        input_args.extend(["-stream_loop", "-1", "-i", str(music_path)])
        filters.append(
            f"[{music_index}:a]volume=0.18,"
            f"atrim=duration={manifest['duration_ms'] / 1000:.3f}[music];"
            f"[music][{audio_index}:a]sidechaincompress=threshold=0.03:"
            "ratio=8:attack=20:release=250[ducked];"
            f"[{audio_index}:a][ducked]amix=inputs=2:duration=first:"
            "dropout_transition=0:normalize=0,alimiter=limit=0.95,apad[aout]"
        )

    temporary_output = output.with_name(f".{output.stem}.{uuid4().hex}.partial.mp4")
    try:
        temporary_output.touch(exist_ok=False)
    except OSError as exc:
        raise RenderExecutionError(
            f"could not reserve a temporary output file: {exc}"
        ) from exc

    subtitle_file: str | None = None
    subtitle_index: int | None = None
    try:
        subtitle = manifest.get("subtitles")
        if subtitle:
            if subtitle.get("format") != "srt" or not isinstance(
                subtitle.get("content"), str
            ):
                raise RenderExecutionError("manifest subtitle payload is invalid")
            subtitle_bytes = subtitle["content"].encode("utf-8")
            if len(subtitle_bytes) > MAX_SUBTITLE_BYTES:
                raise RenderExecutionError("subtitle payload exceeds the size limit")
            with tempfile.NamedTemporaryFile(
                mode="wb", suffix=".srt", delete=False, dir=output.parent
            ) as stream:
                stream.write(subtitle_bytes)
                subtitle_file = stream.name
            subtitle_index = audio_index + 1 + (1 if music_index is not None else 0)
            input_args.extend(["-i", subtitle_file])

        command = [
            executable,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            *input_args,
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[vout]",
            "-map",
            "[aout]" if music_index is not None else f"{audio_index}:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-pix_fmt",
            profile["pixel_format"],
            *COLOR_TAGS,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-t",
            f"{manifest['duration_ms'] / 1000:.3f}",
            "-threads",
            str(threads),
            "-movflags",
            "+faststart",
        ]
        if music_index is None:
            command.extend(["-af", "apad"])
        if subtitle_index is not None:
            command.extend(["-map", f"{subtitle_index}:s:0", "-c:s", "mov_text"])
        command.append(str(temporary_output))
        try:
            run_ffmpeg(
                command,
                duration_ms=manifest["duration_ms"],
                timeout_seconds=timeout_seconds,
                on_progress=on_progress,
                should_cancel=should_cancel,
            )
            verify_video(temporary_output, manifest["duration_ms"])
            level_loudness(executable, temporary_output, should_cancel=should_cancel)
        except MediaProcessCancelled:
            raise
        except MediaProcessError as exc:
            raise RenderExecutionError(str(exc)) from exc
        if not temporary_output.is_file() or temporary_output.stat().st_size == 0:
            raise RenderExecutionError(
                "FFmpeg reported success but produced no video file"
            )
        try:
            _publish_without_overwrite(temporary_output, output)
        except FileExistsError as exc:
            raise RenderExecutionError(
                "render output appeared before publication; refusing overwrite: "
                f"{output}"
            ) from exc
        except OSError as exc:
            raise RenderExecutionError(
                f"could not publish output atomically without replacement: {exc}"
            ) from exc
        return output
    finally:
        if subtitle_file:
            Path(subtitle_file).unlink(missing_ok=True)
        temporary_output.unlink(missing_ok=True)
