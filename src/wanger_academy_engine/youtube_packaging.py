"""Deterministic, offline YouTube release packaging.

This module deliberately does not upload or publish. It creates a reviewable,
content-addressed release directory from a verified local render and editor
metadata. Network publishing is a separate, approval-gated adapter.
"""

from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

MAX_VIDEO_BYTES = 8 * 1024 * 1024 * 1024
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_METADATA_BYTES = 2 * 1024 * 1024
MAX_RENDER_MANIFEST_BYTES = 60 * 1024 * 1024
YOUTUBE_TITLE_LIMIT = 100
YOUTUBE_DESCRIPTION_LIMIT = 5000
YOUTUBE_TAG_LIMIT = 500
YOUTUBE_TAG_COUNT_LIMIT = 30
YOUTUBE_CATEGORIES = {
    "1",
    "2",
    "10",
    "15",
    "17",
    "19",
    "20",
    "22",
    "23",
    "24",
    "25",
    "26",
    "27",
    "28",
    "29",
}


class ReleasePackageError(ValueError):
    """Release inputs are invalid or cannot be packaged safely."""


def _canonical(value: Any) -> bytes:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return (payload + "\n").encode("utf-8")


def _safe_regular_file(path: str | Path, *, limit: int) -> tuple[Path, str, int]:
    candidate = Path(path).expanduser()
    absolute = candidate.absolute()
    if any(part.is_symlink() for part in (absolute, *absolute.parents)):
        raise ReleasePackageError(
            f"symlink inputs or parent directories are not accepted: {candidate}"
        )
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise ReleasePackageError(f"input file does not exist: {candidate}") from exc
    if not resolved.is_file():
        raise ReleasePackageError(f"input is not a regular file: {candidate}")
    size = resolved.stat().st_size
    if size <= 0 or size > limit:
        raise ReleasePackageError(
            f"input size is outside the allowed range: {candidate}"
        )
    digest = hashlib.sha256()
    with resolved.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return resolved, digest.hexdigest(), size


def _verify_render_manifest(path: str | Path) -> tuple[dict[str, Any], Path, str]:
    manifest_path, digest, _size = _safe_regular_file(
        path, limit=MAX_RENDER_MANIFEST_BYTES
    )
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleasePackageError("render manifest is not valid UTF-8 JSON") from exc
    if not isinstance(data, dict) or data.get("manifest_version") != 1:
        raise ReleasePackageError("unsupported render manifest")
    supplied = data.get("manifest_sha256")
    unsigned = dict(data)
    unsigned.pop("manifest_sha256", None)
    expected = hashlib.sha256(_canonical(unsigned).rstrip(b"\n")).hexdigest()
    if supplied != expected:
        raise ReleasePackageError("render manifest SHA-256 verification failed")
    return data, manifest_path, digest


def _validate_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(metadata, dict):
        raise ReleasePackageError("metadata must be a JSON object")
    title = metadata.get("title")
    description = metadata.get("description", "")
    language = metadata.get("language")
    category = str(metadata.get("category_id", "27"))
    tags = metadata.get("tags", [])
    if (
        not isinstance(title, str)
        or not title.strip()
        or len(title) > YOUTUBE_TITLE_LIMIT
    ):
        raise ReleasePackageError("title must contain 1–100 characters")
    if not isinstance(description, str) or len(description) > YOUTUBE_DESCRIPTION_LIMIT:
        raise ReleasePackageError("description must not exceed 5,000 characters")
    if language not in {"en", "fa"}:
        raise ReleasePackageError("language must be 'en' or 'fa'")
    if category not in YOUTUBE_CATEGORIES:
        raise ReleasePackageError("category_id is not an accepted YouTube category")
    if not isinstance(tags, list) or len(tags) > YOUTUBE_TAG_COUNT_LIMIT:
        raise ReleasePackageError("tags must be a list of at most 30 strings")
    if any(not isinstance(tag, str) or not tag.strip() for tag in tags):
        raise ReleasePackageError("every tag must be a non-empty string")
    if sum(len(tag) + 1 for tag in tags) > YOUTUBE_TAG_LIMIT:
        raise ReleasePackageError("combined tag length exceeds 500 characters")
    chapters = metadata.get("chapters", [])
    if not isinstance(chapters, list):
        raise ReleasePackageError("chapters must be a list")
    previous = -1
    for chapter in chapters:
        if not isinstance(chapter, dict) or not isinstance(
            chapter.get("start_seconds"), int
        ):
            raise ReleasePackageError(
                "each chapter needs integer start_seconds and title"
            )
        start = chapter["start_seconds"]
        if (
            start < 0
            or start <= previous
            or not isinstance(chapter.get("title"), str)
            or not chapter["title"].strip()
        ):
            raise ReleasePackageError(
                "chapter times must increase and titles must be non-empty"
            )
        previous = start
    normalized = dict(metadata)
    normalized.update(
        {
            "title": title.strip(),
            "description": description,
            "language": language,
            "category_id": category,
            "tags": tags,
            "chapters": chapters,
        }
    )
    return normalized


def _validate_subtitle(path: Path) -> None:
    """Validate UTF-8 SRT/WebVTT cue structure and monotonically ordered timings."""
    try:
        content = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ReleasePackageError("subtitle file must be valid UTF-8") from exc
    lines = content.splitlines()
    is_vtt = path.suffix.lower() == ".vtt"
    if is_vtt:
        if not lines or not lines[0].startswith("WEBVTT"):
            raise ReleasePackageError("WebVTT subtitle must start with WEBVTT")
        header_end = next(
            (
                index
                for index, line in enumerate(lines[1:], start=1)
                if not line.strip()
            ),
            len(lines),
        )
        lines = lines[header_end + 1 :]
    blocks = re.split(r"\n\s*\n", "\n".join(lines).strip())
    timestamp = re.compile(r"^(?:(\d{2}):)?(\d{2}):(\d{2})[,.](\d{3})$")

    def to_milliseconds(value: str) -> int:
        match = timestamp.fullmatch(value)
        if not match:
            raise ReleasePackageError("subtitle cue has an invalid timestamp")
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2))
        seconds = int(match.group(3))
        millis = int(match.group(4))
        if minutes > 59 or seconds > 59:
            raise ReleasePackageError("subtitle timestamp component is out of range")
        return (((hours * 60) + minutes) * 60 + seconds) * 1000 + millis

    cue_count = 0
    previous_start = -1
    for block in blocks:
        cue_lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not cue_lines:
            continue
        if is_vtt and cue_lines[0].startswith(("NOTE", "STYLE", "REGION")):
            continue
        timing_index = (
            1
            if (is_vtt and "-->" not in cue_lines[0])
            or (not is_vtt and cue_lines[0].isdigit())
            else 0
        )
        if timing_index >= len(cue_lines) or "-->" not in cue_lines[timing_index]:
            raise ReleasePackageError("subtitle cue is missing its timing line")
        start_text, end_text = cue_lines[timing_index].split("-->", 1)
        end_token = end_text.strip().split()[0]
        start_ms = to_milliseconds(start_text.strip())
        end_ms = to_milliseconds(end_token)
        if start_ms >= end_ms or start_ms < previous_start:
            raise ReleasePackageError(
                "subtitle cue timings must be ordered and positive"
            )
        if not any(line.strip() for line in cue_lines[timing_index + 1 :]):
            raise ReleasePackageError("subtitle cue text must not be empty")
        previous_start = start_ms
        cue_count += 1
    if cue_count == 0:
        raise ReleasePackageError("subtitle file must contain at least one valid cue")


def _rename_no_replace(source: Path, destination: Path) -> None:
    """Atomically publish a directory without replacing an existing target."""
    if sys.platform == "linux":
        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = getattr(libc, "renameat2", None)
        if renameat2 is not None:
            renameat2.argtypes = [
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_uint,
            ]
            renameat2.restype = ctypes.c_int
            result = renameat2(
                -100,
                os.fsencode(source),
                -100,
                os.fsencode(destination),
                1,
            )
            if result == 0:
                return
            error_number = ctypes.get_errno()
            if error_number not in {
                errno.ENOSYS,
                errno.EINVAL,
                getattr(errno, "EOPNOTSUPP", errno.EINVAL),
            }:
                raise OSError(error_number, os.strerror(error_number), destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), destination)
    # Windows os.rename already fails when the destination exists.
    os.rename(source, destination)


def build_release_package(
    render_manifest_path: str | Path,
    video_path: str | Path,
    metadata: dict[str, Any],
    output_directory: str | Path,
    *,
    thumbnail_path: str | Path | None = None,
    subtitle_path: str | Path | None = None,
) -> Path:
    """Build a deterministic package in a new directory; never overwrite output."""
    render, render_path, render_hash = _verify_render_manifest(render_manifest_path)
    video, video_hash, video_size = _safe_regular_file(
        video_path, limit=MAX_VIDEO_BYTES
    )
    if video.suffix.lower() != ".mp4":
        raise ReleasePackageError("video must have an .mp4 extension")
    with video.open("rb") as stream:
        signature = stream.read(12)
    if len(signature) < 12 or signature[4:8] != b"ftyp":
        raise ReleasePackageError("video does not have an MP4 file signature")
    if render.get("output_path") and Path(render["output_path"]).name != video.name:
        raise ReleasePackageError(
            "video does not match the output recorded in render manifest"
        )
    normalized = _validate_metadata(metadata)
    files: dict[str, dict[str, Any]] = {
        "video.mp4": {
            "source": video,
            "sha256": video_hash,
            "size_bytes": video_size,
            "media_type": "video/mp4",
        }
    }
    files["render-manifest.json"] = {
        "source": render_path,
        "sha256": render_hash,
        "size_bytes": render_path.stat().st_size,
        "media_type": "application/json",
    }
    if thumbnail_path is not None:
        thumb, digest, size = _safe_regular_file(thumbnail_path, limit=MAX_IMAGE_BYTES)
        with thumb.open("rb") as stream:
            head = stream.read(12)
        if head.startswith(b"\x89PNG\r\n\x1a\n"):
            media_type = "image/png"
        elif head.startswith(b"\xff\xd8\xff"):
            media_type = "image/jpeg"
        else:
            media_type = None
        if media_type is None:
            raise ReleasePackageError("thumbnail must be a PNG or JPEG image")
        thumbnail_name = (
            "thumbnail.png" if media_type == "image/png" else "thumbnail.jpg"
        )
        files[thumbnail_name] = {
            "source": thumb,
            "sha256": digest,
            "size_bytes": size,
            "media_type": media_type,
        }
    if subtitle_path is not None:
        subtitle, digest, size = _safe_regular_file(
            subtitle_path, limit=MAX_METADATA_BYTES
        )
        if subtitle.suffix.lower() not in {".srt", ".vtt"}:
            raise ReleasePackageError("subtitle must use .srt or .vtt extension")
        _validate_subtitle(subtitle)
        subtitle_name = "subtitles" + subtitle.suffix.lower()
        subtitle_type = (
            "text/vtt" if subtitle.suffix.lower() == ".vtt" else "application/x-subrip"
        )
        files[subtitle_name] = {
            "source": subtitle,
            "sha256": digest,
            "size_bytes": size,
            "media_type": subtitle_type,
        }
    output = Path(output_directory).expanduser()
    parent = output.parent.resolve(strict=True)
    output = parent / output.name
    if output.exists() or output.is_symlink():
        raise ReleasePackageError(f"release destination already exists: {output}")
    release = {
        "release_schema_version": 1,
        "visibility": "private",
        "publication_status": "not_published",
        "approval_required": True,
        "metadata": normalized,
        "provenance": {
            "render_manifest_sha256": render.get("manifest_sha256"),
            "render_manifest_file_sha256": render_hash,
            "project_id": render.get("project_id"),
            "script_document_id": render.get("script_document_id"),
            "script_revision_id": render.get("script_revision_id"),
            "narration_track_id": render.get("narration_track_id"),
            "language": render.get("language"),
        },
        "files": {
            name: {key: value for key, value in info.items() if key != "source"}
            for name, info in sorted(files.items())
        },
    }
    release_bytes = _canonical(release)
    release_hash = hashlib.sha256(release_bytes.rstrip(b"\n")).hexdigest()
    manifest = {
        "manifest_version": 1,
        "release_sha256": release_hash,
        "files": release["files"],
    }
    checklist = [
        "[ ] Confirm title, description, chapters, tags, language, and category.",
        "[ ] Verify video, thumbnail, subtitles, and all usage rights.",
        "[ ] Review factual claims and source attribution.",
        "[ ] Confirm captions and thumbnail are correct.",
        "[ ] Human operator explicitly approves the target channel and visibility.",
        "[ ] Default visibility remains private until an explicit publishing action.",
    ]
    temp = Path(tempfile.mkdtemp(prefix=".wanger-release-", dir=parent))
    try:
        for name, info in files.items():
            shutil.copyfile(info["source"], temp / name)
        (temp / "release.json").write_bytes(release_bytes)
        (temp / "manifest.json").write_bytes(_canonical(manifest))
        (temp / "description.txt").write_text(
            normalized["description"], encoding="utf-8", newline="\n"
        )
        review_text = "# Release review checklist\n\n" + "\n".join(checklist) + "\n"
        (temp / "REVIEW.md").write_text(review_text, encoding="utf-8", newline="\n")
        # Atomic directory publication without replacing an existing target.
        _rename_no_replace(temp, output)
    except FileExistsError as exc:
        shutil.rmtree(temp, ignore_errors=True)
        raise ReleasePackageError(
            f"release destination already exists: {output}"
        ) from exc
    except Exception:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    return output
