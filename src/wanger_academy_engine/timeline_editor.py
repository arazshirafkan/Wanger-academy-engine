"""Multi-track timeline documents, autosave history, and FFmpeg rendering.

Documents are declarative JSON. User input never reaches FFmpeg as a filter
fragment, path, or expression: text is written to an ASS subtitle file and every
number is range-checked before it is formatted.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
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
from wanger_academy_engine.media_tools import ass_filter
from wanger_academy_engine.storage import ScopedConnection

SCHEMA_VERSION = 1
MAX_DURATION_MS = 2 * 60 * 60 * 1000
MAX_TRACKS = 24
MAX_CLIPS = 1500
MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
KEEP_VERSIONS = 50
TRACK_KINDS = ("visual", "audio", "text", "subtitle")
FITS = ("contain", "cover", "blur")
VISUAL_TRANSITIONS = (
    "none",
    "fade",
    "slide_left",
    "slide_right",
    "slide_up",
    "slide_down",
)
VISUAL_MOTIONS = ("none", "zoom_in", "zoom_out", "pan_left", "pan_right")
VISUAL_EFFECTS = ("none", "grayscale", "sepia", "contrast", "vignette")
TEXT_STYLES = ("title", "lower_third", "caption", "callout")
TEXT_ANIMATIONS = ("none", "fade", "slide_up", "slide_in")
QUALITIES = {
    "draft": ("veryfast", 28),
    "standard": ("medium", 21),
    "high": ("slow", 17),
}
FORMATS = {
    "landscape_fhd": (1920, 1080),
    "landscape_4k": (3840, 2160),
    "portrait_fhd": (1080, 1920),
    "portrait_4k": (2160, 3840),
    "square": (1080, 1080),
}
_ID = re.compile(r"[a-zA-Z0-9_-]{1,64}")
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


class TimelineError(ValueError):
    """The timeline document is invalid."""


class TimelineConflictError(TimelineError):
    """Another editor saved a newer version first."""


def _int(value: Any, field: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise TimelineError(f"{field} must be an integer between {low} and {high}")
    return value


def _number(value: Any, field: str, low: float, high: float) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise TimelineError(f"{field} must be between {low} and {high}")
    return round(float(value), 4)


def _choice(value: Any, field: str, options) -> str:
    if value not in options:
        raise TimelineError(f"{field} must be one of: {', '.join(options)}")
    return value


def _identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise TimelineError(f"{field} is not a valid identifier")
    return value


def _color(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _COLOR.fullmatch(value):
        raise TimelineError(f"{field} must be a #RRGGBB color")
    return value.lower()


def _text(value: Any, field: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise TimelineError(f"{field} must contain 1 to {limit} characters")
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _transition(value: Any, field: str, duration: int) -> dict[str, Any]:
    value = value or {"type": "none", "duration_ms": 0}
    if not isinstance(value, dict):
        raise TimelineError(f"{field} is invalid")
    kind = _choice(value.get("type", "none"), field, VISUAL_TRANSITIONS)
    length = _int(value.get("duration_ms", 0), field + " duration", 0, 5000)
    if kind == "none" or length == 0:
        return {"type": "none", "duration_ms": 0}
    return {"type": kind, "duration_ms": min(length, duration)}


def _clip(kind: str, raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise TimelineError("timeline contains an invalid clip")
    clip: dict[str, Any] = {
        "id": _identifier(raw.get("id"), "clip id"),
        "start_ms": _int(raw.get("start_ms"), "clip start", 0, MAX_DURATION_MS),
        "duration_ms": _int(
            raw.get("duration_ms"), "clip duration", 40, MAX_DURATION_MS
        ),
    }
    duration = clip["duration_ms"]
    if clip["start_ms"] + duration > MAX_DURATION_MS:
        raise TimelineError("the timeline exceeds two hours")
    if raw.get("label"):
        clip["label"] = _text(raw["label"], "clip label", 200)
    if kind in {"visual", "audio"}:
        try:
            clip["asset_id"] = str(UUID(str(raw.get("asset_id"))))
        except ValueError as exc:
            raise TimelineError("clip asset is invalid") from exc
        clip["source_in_ms"] = _int(
            raw.get("source_in_ms", 0), "clip trim", 0, MAX_DURATION_MS
        )
        clip["volume"] = _number(raw.get("volume", 1.0), "clip volume", 0, 2)
        clip["loop"] = bool(raw.get("loop", False))
    if kind == "visual":
        clip.update(
            {
                "fit": _choice(raw.get("fit", "contain"), "clip fit", FITS),
                "x": _number(raw.get("x", 0), "clip x", -1, 1),
                "y": _number(raw.get("y", 0), "clip y", -1, 1),
                "scale": _number(raw.get("scale", 1), "clip scale", 0.05, 1),
                "opacity": _number(raw.get("opacity", 1), "clip opacity", 0, 1),
                "motion": _choice(
                    raw.get("motion", "none"), "clip motion", VISUAL_MOTIONS
                ),
                "effect": _choice(
                    raw.get("effect", "none"), "clip effect", VISUAL_EFFECTS
                ),
                "keep_audio": bool(raw.get("keep_audio", False)),
                "transition_in": _transition(
                    raw.get("transition_in"), "transition in", duration
                ),
                "transition_out": _transition(
                    raw.get("transition_out"), "transition out", duration
                ),
            }
        )
    elif kind == "audio":
        for name in ("fade_in_ms", "fade_out_ms"):
            clip[name] = min(
                _int(raw.get(name, 0), name.replace("_", " "), 0, 30_000), duration
            )
        points = raw.get("keyframes") or []
        if not isinstance(points, list) or len(points) > 60:
            raise TimelineError("volume automation accepts at most 60 points")
        normalized = {
            _int(point.get("at_ms"), "volume point", 0, duration): _number(
                point.get("volume"), "volume point", 0, 2
            )
            for point in points
            if isinstance(point, dict)
        }
        clip["keyframes"] = [
            {"at_ms": at, "volume": normalized[at]} for at in sorted(normalized)
        ]
    else:
        clip["text"] = _text(raw.get("text"), "clip text", 2000)
        if kind == "text":
            clip.update(
                {
                    "style": _choice(
                        raw.get("style", "title"), "text style", TEXT_STYLES
                    ),
                    "animation": _choice(
                        raw.get("animation", "fade"), "text animation", TEXT_ANIMATIONS
                    ),
                    "x": _number(raw.get("x", 0.5), "text x", 0, 1),
                    "y": _number(raw.get("y", 0.5), "text y", 0, 1),
                    "size": _number(raw.get("size", 0.07), "text size", 0.02, 0.25),
                    "color": _color(raw.get("color", "#ffffff"), "text color"),
                    "background": (
                        _color(raw["background"], "text background")
                        if raw.get("background")
                        else None
                    ),
                }
            )
    return clip


def validate_timeline(raw: Any) -> dict[str, Any]:
    """Return a normalized document or raise a readable validation error."""
    if not isinstance(raw, dict) or raw.get("schema_version") != SCHEMA_VERSION:
        raise TimelineError("unsupported timeline document")
    width = _int(raw.get("width"), "width", 360, 3840)
    height = _int(raw.get("height"), "height", 360, 3840)
    if width % 2 or height % 2:
        raise TimelineError("width and height must be even")
    tracks_raw = raw.get("tracks")
    if not isinstance(tracks_raw, list) or not 1 <= len(tracks_raw) <= MAX_TRACKS:
        raise TimelineError(f"a timeline needs 1 to {MAX_TRACKS} tracks")
    tracks, seen, clip_count = [], set(), 0
    for item in tracks_raw:
        if not isinstance(item, dict):
            raise TimelineError("timeline contains an invalid track")
        kind = _choice(item.get("kind"), "track kind", TRACK_KINDS)
        clips = item.get("clips", [])
        if not isinstance(clips, list):
            raise TimelineError("track clips are invalid")
        clip_count += len(clips)
        if clip_count > MAX_CLIPS:
            raise TimelineError(f"a timeline accepts at most {MAX_CLIPS} clips")
        track = {
            "id": _identifier(item.get("id"), "track id"),
            "kind": kind,
            "name": _text(item.get("name") or kind, "track name", 80),
            "muted": bool(item.get("muted", False)),
            "duck": bool(item.get("duck", False)) if kind == "audio" else False,
            "clips": sorted(
                (_clip(kind, clip) for clip in clips),
                key=lambda clip: (clip["start_ms"], clip["id"]),
            ),
        }
        for identifier in (track["id"], *(clip["id"] for clip in track["clips"])):
            if identifier in seen:
                raise TimelineError("track and clip ids must be unique")
            seen.add(identifier)
        tracks.append(track)
    result = {
        "schema_version": SCHEMA_VERSION,
        "width": width,
        "height": height,
        "fps": _int(raw.get("fps", 30), "frame rate", 1, 60),
        "background": _color(raw.get("background", "#101820"), "background"),
        "language": _choice(raw.get("language", "en"), "language", ("fa", "en")),
        "burn_subtitles": bool(raw.get("burn_subtitles", False)),
        "tracks": tracks,
    }
    if len(json.dumps(result).encode()) > MAX_DOCUMENT_BYTES:
        raise TimelineError("the timeline document is too large")
    return result


def timeline_duration_ms(document: dict[str, Any]) -> int:
    """The end of the last clip on an audible or visible track."""
    return max(
        (
            clip["start_ms"] + clip["duration_ms"]
            for track in document["tracks"]
            if not track["muted"]
            for clip in track["clips"]
        ),
        default=0,
    )


def empty_timeline(width: int, height: int, language: str) -> dict[str, Any]:
    return validate_timeline(
        {
            "schema_version": SCHEMA_VERSION,
            "width": width,
            "height": height,
            "fps": 30,
            "language": language,
            "tracks": [
                {"id": "video", "kind": "visual", "name": "Video", "clips": []},
                {"id": "overlay", "kind": "visual", "name": "Overlay", "clips": []},
                {"id": "titles", "kind": "text", "name": "Titles", "clips": []},
                {"id": "captions", "kind": "subtitle", "name": "Subtitles"},
                {"id": "narration", "kind": "audio", "name": "Narration"},
                {"id": "music", "kind": "audio", "name": "Music", "duck": True},
                {"id": "effects", "kind": "audio", "name": "Sound effects"},
            ],
        }
    )


def timeline_from_manifest(manifest: dict[str, Any], cues: list[dict]) -> dict:
    """Turn a validated storyboard render plan into an editable timeline."""
    document = empty_timeline(
        manifest["profile"]["width"],
        manifest["profile"]["height"],
        manifest["language"],
    )
    document["fps"] = manifest["profile"]["fps"]
    by_id = {track["id"]: track for track in document["tracks"]}
    scenes = manifest["scenes"]
    for index, scene in enumerate(scenes):
        following = scenes[index + 1] if index + 1 < len(scenes) else None
        overlap = min(400, following["duration_ms"] // 2) if following else 0
        by_id["video"]["clips"].append(
            {
                "id": f"scene-{index + 1}",
                "label": scene["title"][:200],
                "asset_id": scene["asset"]["asset_id"],
                "start_ms": scene["start_ms"],
                # The outgoing picture continues beneath the next dissolve.
                "duration_ms": scene["duration_ms"] + overlap,
                "loop": True,
                "motion": "zoom_in" if index % 2 == 0 else "none",
                "transition_in": {
                    "type": "fade" if index else "none",
                    "duration_ms": (
                        min(400, scene["duration_ms"] // 2) if index else 0
                    ),
                },
            }
        )
    by_id["narration"]["clips"].append(
        {
            "id": "narration-1",
            "label": manifest["narration_audio"]["title"][:200],
            "asset_id": manifest["narration_audio"]["asset_id"],
            "start_ms": 0,
            "duration_ms": manifest["duration_ms"],
        }
    )
    music = manifest.get("background_music")
    if music:
        by_id["music"]["clips"].append(
            {
                "id": "music-1",
                "label": music["title"][:200],
                "asset_id": music["asset_id"],
                "start_ms": 0,
                "duration_ms": manifest["duration_ms"],
                "volume": 0.2,
                "loop": True,
                "fade_out_ms": min(2000, manifest["duration_ms"]),
            }
        )
    by_id["captions"]["clips"] = [
        {
            "id": f"cue-{index + 1}",
            "text": cue["text"][:2000],
            "start_ms": cue["start_ms"],
            "duration_ms": max(40, cue["end_ms"] - cue["start_ms"]),
        }
        for index, cue in enumerate(cues)
    ]
    return validate_timeline(document)


def split_cues(text: str, start_ms: int, end_ms: int, *, words: int = 9) -> list[dict]:
    """Divide one narrated passage into readable cues by word share."""
    tokens = text.split()
    if not tokens or end_ms <= start_ms:
        return []
    groups = [tokens[i : i + words] for i in range(0, len(tokens), words)]
    if len(groups) > 1 and len(groups[-1]) < 3:
        groups[-2] += groups.pop()
    cues, consumed, span = [], 0, end_ms - start_ms
    for group in groups:
        begin = start_ms + span * consumed // len(tokens)
        consumed += len(group)
        finish = start_ms + span * consumed // len(tokens)
        cues.append({"text": " ".join(group), "start_ms": begin, "end_ms": finish})
    return cues


def _clock(milliseconds: int, separator: str = ",") -> str:
    seconds, ms = divmod(milliseconds, 1000)
    return (
        f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"
        f"{separator}{ms:03d}"
    )


def export_srt(document: dict[str, Any]) -> str:
    cues = sorted(
        (
            clip
            for track in document["tracks"]
            if track["kind"] == "subtitle" and not track["muted"]
            for clip in track["clips"]
        ),
        key=lambda clip: clip["start_ms"],
    )
    return "\n".join(
        f"{index}\n{_clock(cue['start_ms'])} --> "
        f"{_clock(cue['start_ms'] + cue['duration_ms'])}\n"
        + re.sub(r"\n\s*\n+", "\n", cue["text"].strip())
        + "\n"
        for index, cue in enumerate(cues, 1)
    )


# Storage ---------------------------------------------------------------------


def _now() -> str:
    return datetime.now(UTC).isoformat()


class TimelineStore:
    """Editor documents with optimistic locking and restorable history."""

    def __init__(self, database_path: str | Path):
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS timelines (
                    timeline_id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
                    title TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'edit',
                    version INTEGER NOT NULL, document_json TEXT NOT NULL,
                    created_by TEXT NOT NULL, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS idx_timelines_project
                    ON timelines(project_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS timeline_versions (
                    timeline_id TEXT NOT NULL REFERENCES timelines(timeline_id)
                        ON DELETE CASCADE,
                    version INTEGER NOT NULL, document_json TEXT NOT NULL,
                    saved_by TEXT NOT NULL, saved_at TEXT NOT NULL,
                    PRIMARY KEY (timeline_id, version));
                CREATE TABLE IF NOT EXISTS timeline_renders (
                    job_id TEXT PRIMARY KEY, timeline_id TEXT NOT NULL,
                    project_id TEXT NOT NULL, output_path TEXT NOT NULL,
                    created_at TEXT NOT NULL);
                """
            )
        if os.name == "posix":
            os.chmod(self.path, 0o600)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=15, factory=ScopedConnection)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(
        self,
        project_id: str,
        title: str,
        document: dict[str, Any],
        user_id: str,
        *,
        kind: str = "edit",
    ) -> dict[str, Any]:
        title = _text(title, "title", 200).strip()
        document = validate_timeline(document)
        timeline_id, now = str(uuid4()), _now()
        with self._db() as db:
            db.execute(
                "INSERT INTO timelines VALUES (?,?,?,?,1,?,?,?,?)",
                (
                    timeline_id,
                    project_id,
                    title,
                    kind,
                    json.dumps(document, ensure_ascii=False),
                    user_id,
                    now,
                    now,
                ),
            )
        return self.get(project_id, timeline_id)

    def get(self, project_id: str, timeline_id: str) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM timelines WHERE timeline_id=? AND project_id=?",
                (timeline_id, project_id),
            ).fetchone()
        if row is None:
            raise LookupError("Timeline not found")
        result = dict(row)
        result["id"] = result.pop("timeline_id")
        result["document"] = json.loads(result.pop("document_json"))
        result["duration_ms"] = timeline_duration_ms(result["document"])
        return result

    def list(self, project_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                """SELECT timeline_id AS id, title, kind, version, updated_at
                FROM timelines WHERE project_id=? ORDER BY updated_at DESC""",
                (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save(
        self,
        project_id: str,
        timeline_id: str,
        document: dict[str, Any],
        *,
        expected_version: int,
        user_id: str,
        title: str | None = None,
    ) -> dict[str, Any]:
        document = validate_timeline(document)
        encoded = json.dumps(document, ensure_ascii=False)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM timelines WHERE timeline_id=? AND project_id=?",
                (timeline_id, project_id),
            ).fetchone()
            if row is None:
                raise LookupError("Timeline not found")
            if row["version"] != expected_version:
                raise TimelineConflictError(
                    "This timeline was changed somewhere else. Reload it first."
                )
            title = _text(title, "title", 200).strip() if title else row["title"]
            if encoded == row["document_json"] and title == row["title"]:
                version = expected_version
            else:
                version = expected_version + 1
                db.execute(
                    "INSERT INTO timeline_versions VALUES (?,?,?,?,?)",
                    (
                        timeline_id,
                        expected_version,
                        row["document_json"],
                        user_id,
                        _now(),
                    ),
                )
                db.execute(
                    """UPDATE timelines SET document_json=?, title=?, version=?,
                    updated_at=? WHERE timeline_id=?""",
                    (encoded, title, version, _now(), timeline_id),
                )
                db.execute(
                    "DELETE FROM timeline_versions WHERE timeline_id=? AND version<=?",
                    (timeline_id, expected_version - KEEP_VERSIONS),
                )
        return self.get(project_id, timeline_id)

    def versions(self, project_id: str, timeline_id: str) -> list[dict[str, Any]]:
        self.get(project_id, timeline_id)
        with self._db() as db:
            rows = db.execute(
                """SELECT version, saved_by, saved_at FROM timeline_versions
                WHERE timeline_id=? ORDER BY version DESC""",
                (timeline_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def restore(
        self, project_id: str, timeline_id: str, version: int, user_id: str
    ) -> dict[str, Any]:
        """Restore old content as a new version; history is never rewritten."""
        current = self.get(project_id, timeline_id)
        with self._db() as db:
            row = db.execute(
                "SELECT document_json FROM timeline_versions "
                "WHERE timeline_id=? AND version=?",
                (timeline_id, version),
            ).fetchone()
        if row is None:
            raise LookupError("Timeline version not found")
        return self.save(
            project_id,
            timeline_id,
            json.loads(row[0]),
            expected_version=current["version"],
            user_id=user_id,
        )

    def delete(self, project_id: str, timeline_id: str) -> None:
        with self._db() as db:
            if not db.execute(
                "DELETE FROM timelines WHERE timeline_id=? AND project_id=?",
                (timeline_id, project_id),
            ).rowcount:
                raise LookupError("Timeline not found")

    def record_render(
        self, job_id: str, timeline_id: str, project_id: str, output_path: str
    ) -> None:
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO timeline_renders VALUES (?,?,?,?,?)",
                (job_id, timeline_id, project_id, output_path, _now()),
            )

    def renders(self, project_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                """SELECT * FROM timeline_renders WHERE project_id=?
                ORDER BY created_at DESC LIMIT 100""",
                (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]


# Rendering -------------------------------------------------------------------


def build_timeline_job(
    document: dict[str, Any],
    assets: dict[str, dict[str, Any]],
    output_path: str | Path,
    *,
    project_id: str,
    quality: str = "standard",
) -> dict[str, Any]:
    """Freeze a timeline and its rights-cleared inputs into one render job."""
    document = validate_timeline(document)
    if quality not in QUALITIES:
        raise TimelineError("quality must be draft, standard, or high")
    duration = timeline_duration_ms(document)
    if duration < 100:
        raise TimelineError("Add at least one clip before exporting.")
    used = {
        clip["asset_id"]: track["kind"]
        for track in document["tracks"]
        if not track["muted"] and track["kind"] in {"visual", "audio"}
        for clip in track["clips"]
    }
    for asset_id, kind in used.items():
        asset = assets.get(asset_id)
        if asset is None:
            raise TimelineError("A clip uses media that is no longer available.")
        if kind == "visual" and asset["asset_type"] == "audio":
            raise TimelineError(f"{asset['title']!r} is audio, not a picture or video.")
    job = {
        "timeline_job_version": 1,
        "project_id": project_id,
        "duration_ms": duration,
        "quality": quality,
        "document": document,
        "assets": {asset_id: assets[asset_id] for asset_id in used},
        "output_path": str(output_path),
    }
    job["sha256"] = _job_digest(job)
    return job


def _job_digest(job: dict[str, Any]) -> str:
    unsigned = {key: value for key, value in job.items() if key != "sha256"}
    return hashlib.sha256(
        json.dumps(unsigned, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def subtitle_font() -> str:
    configured = os.environ.get("WANGER_SUBTITLE_FONT", "").strip()
    if configured and re.fullmatch(r"[\w .-]{1,80}", configured):
        return configured
    # Bundled with the application and used by the editor preview as well.
    return "Vazirmatn"


def _ass_color(value: str, alpha: str = "00") -> str:
    return f"&H{alpha}{value[5:7]}{value[3:5]}{value[1:3]}".upper()


def _ass_text(value: str) -> str:
    # Braces and backslashes are ASS control syntax, so neutralize them.
    cleaned = value.replace("\\", "⧵").replace("{", "(").replace("}", ")")
    return "\\N".join(line.strip() for line in cleaned.split("\n"))


def build_ass(document: dict[str, Any], *, include_subtitles: bool) -> str | None:
    """Describe text overlays in ASS so libass can shape Persian correctly."""
    width, height, font = document["width"], document["height"], subtitle_font()
    unit = min(width, height)
    styles, events = [], []

    def clock(ms: int) -> str:
        return _clock(ms, ".")[1:-1]

    def style(name, size, color, box, alignment, margin_v, bold):
        border = 3 if box else 1
        outline = max(2, round(size * (0.28 if box else 0.06)))
        styles.append(
            f"Style: {name},{font},{size},{_ass_color(color)},&H000000FF,"
            f"{_ass_color(box, '30') if box else '&H00101010'},&H80000000,"
            f"{-1 if bold else 0},0,0,0,100,100,0,0,{border},{outline},0,"
            f"{alignment},{round(width * 0.06)},{round(width * 0.06)},{margin_v},1"
        )

    for track in document["tracks"]:
        if track["muted"] or track["kind"] not in {"text", "subtitle"}:
            continue
        if track["kind"] == "subtitle" and not include_subtitles:
            continue
        for clip in track["clips"]:
            name = f"S{len(styles)}"
            end = clip["start_ms"] + clip["duration_ms"]
            tags = ""
            if track["kind"] == "subtitle":
                style(
                    name,
                    round(unit * 0.05),
                    "#ffffff",
                    "#101010",
                    2,
                    round(height * (0.16 if height > width else 0.06)),
                    False,
                )
            else:
                lower = clip["style"] == "lower_third"
                box = clip["background"] or ("#0b3d5c" if lower else None)
                rtl = document["language"] == "fa"
                alignment = (6 if rtl else 4) if lower else 5
                style(
                    name,
                    round(unit * clip["size"]),
                    clip["color"],
                    box,
                    alignment,
                    0,
                    clip["style"] != "caption",
                )
                x, y = round(clip["x"] * width), round(clip["y"] * height)
                shift = round(unit * 0.08)
                moving = {"slide_up": (x, y + shift), "slide_in": (x - shift, y)}
                if clip["animation"] in moving:
                    from_x, from_y = moving[clip["animation"]]
                    tags = f"\\move({from_x},{from_y},{x},{y},0,350)"
                else:
                    tags = f"\\pos({x},{y})"
                if clip["animation"] != "none":
                    fade = min(300, clip["duration_ms"] // 3)
                    tags += f"\\fad({fade},{fade})"
                tags = "{" + tags + "}"
            events.append(
                f"Dialogue: {len(events)},{clock(clip['start_ms'])},{clock(end)},"
                f"{name},,0,0,0,,{tags}{_ass_text(clip['text'])}"
            )
    if not events:
        return None
    return (
        "[Script Info]\nScriptType: v4.00+\nWrapStyle: 0\n"
        f"PlayResX: {width}\nPlayResY: {height}\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, "
        "SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
        "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        + "\n".join(styles)
        + "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, "
        "MarginV, Effect, Text\n" + "\n".join(events) + "\n"
    )


def _seconds(milliseconds: int) -> str:
    return f"{milliseconds / 1000:.3f}"


def _volume_expression(points: list[dict[str, Any]], base: float) -> str:
    """Piecewise-linear volume automation as an FFmpeg expression."""
    if not points:
        return f"{base:.4f}"
    expression = f"{points[-1]['volume'] * base:.4f}"
    for left, right in zip(reversed(points[:-1]), reversed(points[1:]), strict=True):
        t0, t1 = left["at_ms"] / 1000, right["at_ms"] / 1000
        v0, v1 = left["volume"] * base, right["volume"] * base
        ramp = f"{v0:.4f}+({v1 - v0:.4f})*(t-{t0:.3f})/{t1 - t0:.3f}"
        expression = f"if(lt(t,{t1:.3f}),{ramp},{expression})"
    start, level = points[0]["at_ms"] / 1000, points[0]["volume"] * base
    return f"if(lt(t,{start:.3f}),{level:.4f},{expression})"


def _graph_arguments(executable: str, graph: str, workspace: Path) -> list[str]:
    """Pass short graphs inline; use a file when the command line would overflow."""
    if len(graph) < 20_000:
        return ["-filter_complex", graph]
    (workspace / "graph.txt").write_text(graph, encoding="utf-8")
    try:
        banner = subprocess.run(
            [executable, "-version"], capture_output=True, text=True, timeout=15
        ).stdout
    except (OSError, subprocess.SubprocessError):
        banner = ""
    version = re.search(r"ffmpeg version n?(\d+)", banner)
    if version and int(version.group(1)) < 7:
        return ["-filter_complex_script", "graph.txt"]
    return ["-/filter_complex", "graph.txt"]


def _visual_filters(
    clip: dict, asset: dict, index: int, document: dict, base: str, number: int
) -> tuple[list[str], str]:
    width, height, fps = document["width"], document["height"], document["fps"]
    box_w = max(2, round(width * clip["scale"] / 2) * 2)
    box_h = max(2, round(height * clip["scale"] / 2) * 2)
    length = _seconds(clip["duration_ms"])
    label = f"c{number}"
    filters = []
    source = f"[{index}:v:0]"
    if asset["asset_type"] in {"image", "diagram", "other"}:
        source += STILL_TO_VIDEO + ","
    size = f"{box_w}:{box_h}"
    if clip["fit"] == "cover":
        filters.append(
            f"{source}scale={size}:force_original_aspect_ratio=increase,"
            f"crop={size},setsar=1,fps={fps},format=yuva420p[{label}a]"
        )
    elif clip["fit"] == "blur":
        small = f"{max(2, box_w // 8 * 2)}:{max(2, box_h // 8 * 2)}"
        filters.append(f"{source}fps={fps},split[{label}x][{label}y]")
        filters.append(
            f"[{label}x]scale={small}:force_original_aspect_ratio=increase,"
            f"crop={small},boxblur=8:2,scale={size},setsar=1,"
            f"eq=brightness=-0.08[{label}bg]"
        )
        filters.append(
            f"[{label}y]scale={size}:force_original_aspect_ratio=decrease,"
            f"setsar=1[{label}fg]"
        )
        filters.append(
            f"[{label}bg][{label}fg]overlay=(W-w)/2:(H-h)/2,format=yuva420p[{label}a]"
        )
    else:
        filters.append(
            f"{source}scale={size}:force_original_aspect_ratio=decrease,"
            f"format=yuva420p,pad={size}:(ow-iw)/2:(oh-ih)/2:color=black@0,"
            f"setsar=1,fps={fps}[{label}a]"
        )
    chain = []
    if clip["motion"] != "none":
        last = max(1, round(clip["duration_ms"] * fps / 1000) - 1)
        zoom, x_expr = {
            "zoom_in": (f"1+0.12*on/{last}", "iw/2-(iw/zoom/2)"),
            "zoom_out": (f"1.12-0.12*on/{last}", "iw/2-(iw/zoom/2)"),
            "pan_left": ("1.1", f"(iw-iw/zoom)*(1-on/{last})"),
            "pan_right": ("1.1", f"(iw-iw/zoom)*on/{last}"),
        }[clip["motion"]]
        chain.append(
            f"zoompan=z='{zoom}':x='{x_expr}':y='ih/2-(ih/zoom/2)':d=1:"
            f"s={box_w}x{box_h}:fps={fps}"
        )
        chain.append("format=yuva420p")
    effect = {
        "grayscale": "hue=s=0",
        "sepia": (
            "colorchannelmixer=rr=.393:rg=.769:rb=.189:"
            "gr=.349:gg=.686:gb=.168:br=.272:bg=.534:bb=.131"
        ),
        "contrast": "eq=contrast=1.12:saturation=1.06",
        "vignette": "vignette=PI/5",
    }.get(clip["effect"])
    if effect:
        chain += [effect, "format=yuva420p"]
    if clip["opacity"] < 1:
        chain.append(f"colorchannelmixer=aa={clip['opacity']:.3f}")
    chain.append(f"trim=duration={length}")
    chain.append("setpts=PTS-STARTPTS")
    entering, leaving = clip["transition_in"], clip["transition_out"]
    if entering["type"] == "fade":
        chain.append(f"fade=t=in:st=0:d={_seconds(entering['duration_ms'])}:alpha=1")
    if leaving["type"] == "fade":
        begin = _seconds(clip["duration_ms"] - leaving["duration_ms"])
        chain.append(
            f"fade=t=out:st={begin}:d={_seconds(leaving['duration_ms'])}:alpha=1"
        )
    start, end = clip["start_ms"], clip["start_ms"] + clip["duration_ms"]
    chain.append(f"setpts=PTS+{_seconds(start)}/TB")
    filters.append(f"[{label}a]" + ",".join(chain) + f"[{label}]")
    x_expr = f"(W-w)/2+{round(clip['x'] * width)}"
    y_expr = f"(H-h)/2+{round(clip['y'] * height)}"
    directions = {
        "slide_left": ("x", "W"),
        "slide_right": ("x", "-W"),
        "slide_up": ("y", "H"),
        "slide_down": ("y", "-H"),
    }
    if entering["type"] in directions:
        axis, distance = directions[entering["type"]]
        progress = f"max(0,1-(t-{_seconds(start)})/{_seconds(entering['duration_ms'])})"
        if axis == "x":
            x_expr += f"+{distance}*{progress}"
        else:
            y_expr += f"+{distance}*{progress}"
    if leaving["type"] in directions:
        axis, distance = directions[leaving["type"]]
        begin = _seconds(end - leaving["duration_ms"])
        progress = f"max(0,(t-{begin})/{_seconds(leaving['duration_ms'])})"
        if axis == "x":
            x_expr += f"-({distance})*{progress}"
        else:
            y_expr += f"-({distance})*{progress}"
    output = f"b{number}"
    # The enable window excludes the end frame, so adjacent cuts never blend.
    filters.append(
        f"[{base}][{label}]overlay=x='{x_expr}':y='{y_expr}':eof_action=pass:"
        f"enable='gte(t,{_seconds(start)})*lt(t,{_seconds(end)})'[{output}]"
    )
    return filters, output


def _audio_filter(clip: dict, index: int, label: str) -> str:
    length = clip["duration_ms"]
    chain = [
        f"[{index}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
        f"atrim=duration={_seconds(length)}",
        "asetpts=PTS-STARTPTS",
        "volume='"
        + _volume_expression(clip.get("keyframes", []), clip["volume"])
        + "':eval=frame",
    ]
    if clip.get("fade_in_ms"):
        chain.append(f"afade=t=in:st=0:d={_seconds(clip['fade_in_ms'])}")
    if clip.get("fade_out_ms"):
        begin = _seconds(length - clip["fade_out_ms"])
        chain.append(f"afade=t=out:st={begin}:d={_seconds(clip['fade_out_ms'])}")
    chain.append(f"adelay={clip['start_ms']}:all=1")
    return ",".join(chain) + f"[{label}]"


def render_timeline(
    job_path: str | Path,
    *,
    timeout_seconds: int = 3600,
    threads: int = 2,
    media_store=None,
    on_progress: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> Path:
    """Render one frozen timeline job to a playable MP4."""
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    if job.get("timeline_job_version") != 1 or job.get("sha256") != _job_digest(job):
        raise TimelineError("timeline job verification failed")
    document = validate_timeline(job["document"])
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise MediaProcessError("FFmpeg is not installed or not on PATH")
    output = Path(job["output_path"])
    if output.exists():
        return output
    output.parent.mkdir(parents=True, exist_ok=True)
    duration, fps = job["duration_ms"], document["fps"]
    partial = output.with_name(f".{output.stem}.{uuid4().hex}.partial.mp4")
    with tempfile.TemporaryDirectory(prefix="wanger-edit-") as directory:
        workspace = Path(directory)
        prepared: dict[str, Path] = {}

        def source_of(asset_id: str) -> Path:
            if asset_id not in prepared:
                asset = job["assets"][asset_id]
                path = Path(asset["path"])
                content = media_store.read_protected(path) if media_store else None
                digest = hashlib.sha256()
                if content is None:
                    with path.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            digest.update(chunk)
                else:
                    digest.update(content)
                if digest.hexdigest() != asset["sha256"]:
                    raise TimelineError(f"{asset['title']!r} changed since export")
                if content is not None:
                    path = workspace / (uuid4().hex + path.suffix)
                    path.write_bytes(content)
                prepared[asset_id] = path
            return prepared[asset_id]

        inputs: list[str] = []
        filters = [
            f"color=c=0x{document['background'][1:]}:"
            f"s={document['width']}x{document['height']}:r={fps}:"
            f"d={_seconds(duration)},format=gbrp,{STILL_TO_VIDEO},"
            "format=yuv420p[base]"
        ]
        current, count, number = "base", 0, 0
        voices: list[str] = []
        ducked: list[str] = []
        for track in document["tracks"]:
            if track["muted"] or track["kind"] not in {"visual", "audio"}:
                continue
            for clip in track["clips"]:
                asset = job["assets"][clip["asset_id"]]
                path = source_of(clip["asset_id"])
                still = asset["asset_type"] in {"image", "diagram", "other"}
                if still:
                    inputs += ["-loop", "1", "-framerate", str(fps)]
                else:
                    if clip["loop"]:
                        inputs += ["-stream_loop", "-1"]
                    if clip["source_in_ms"]:
                        inputs += ["-ss", _seconds(clip["source_in_ms"])]
                inputs += ["-t", _seconds(clip["duration_ms"]), "-i", str(path)]
                if track["kind"] == "visual":
                    added, current = _visual_filters(
                        clip, asset, count, document, current, number
                    )
                    filters += added
                if track["kind"] == "audio" or (
                    clip.get("keep_audio") and asset.get("has_audio")
                ):
                    label = f"a{number}"
                    filters.append(_audio_filter(clip, count, label))
                    (ducked if track["duck"] else voices).append(label)
                count += 1
                number += 1

        ass = build_ass(document, include_subtitles=document["burn_subtitles"])
        if ass:
            (workspace / "overlay.ass").write_text(ass, encoding="utf-8")
            filters.append(f"[{current}]{ass_filter(workspace)}[titled]")
            current = "titled"
        filters.append(f"[{current}]format=yuv420p[vout]")

        def mix(labels: list[str], name: str) -> None:
            joined = "".join(f"[{label}]" for label in labels)
            filters.append(
                f"{joined}amix=inputs={len(labels)}:duration=longest:"
                f"normalize=0:dropout_transition=0[{name}]"
            )

        limiter = "alimiter=limit=0.95:level=0"
        tail = f"{limiter},apad,atrim=duration={_seconds(duration)}[aout]"
        if voices and ducked:
            mix(voices, "voices")
            mix(ducked, "bed")
            # The side chain must span the whole bed, or music would stop early.
            filters.append("[voices]apad,asplit[voice][key]")
            filters.append(
                "[bed][key]sidechaincompress=threshold=0.03:ratio=8:attack=20:"
                "release=300[low]"
            )
            filters.append(
                "[low][voice]amix=inputs=2:duration=first:normalize=0:"
                f"dropout_transition=0,{tail}"
            )
            # A voice may outlast the music; pad the bed to the full duration.
            position = next(i for i, f in enumerate(filters) if f.endswith("[bed]"))
            filters[position] = filters[position].replace(
                "[bed]", f",apad,atrim=duration={_seconds(duration)}[bed]"
            )
        elif voices or ducked:
            mix(voices or ducked, "mixed")
            filters.append(f"[mixed]{tail}")
        else:
            filters.append(
                f"anullsrc=r=48000:cl=stereo,atrim=duration={_seconds(duration)}[aout]"
            )

        subtitles = export_srt(document)
        maps = ["-map", "[vout]", "-map", "[aout]"]
        if subtitles and not document["burn_subtitles"]:
            (workspace / "captions.srt").write_text(subtitles, encoding="utf-8")
            inputs += ["-i", "captions.srt"]
            maps += ["-map", f"{count}:s:0", "-c:s", "mov_text"]
        preset, crf = QUALITIES[job["quality"]]
        command = [
            executable,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            *inputs,
            *_graph_arguments(executable, ";".join(filters), workspace),
            *maps,
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            *COLOR_TAGS,
            "-r",
            str(fps),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-t",
            _seconds(duration),
            "-threads",
            str(threads),
            "-movflags",
            "+faststart",
            str(partial.resolve()),
        ]
        try:
            run_ffmpeg(
                command,
                duration_ms=duration,
                timeout_seconds=timeout_seconds,
                on_progress=on_progress,
                should_cancel=should_cancel,
                cwd=workspace,
            )
            verify_video(partial, duration)
            level_loudness(executable, partial, should_cancel=should_cancel)
            os.replace(partial, output)
        except (MediaProcessCancelled, MediaProcessError):
            partial.unlink(missing_ok=True)
            raise
    return output
