"""Validated motion-graphics timelines for local documentary video production.

The timeline is deliberately declarative: no user-supplied FFmpeg expressions,
filter fragments, executable scripts, or remote media references are accepted.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from wanger_academy_engine.storage import database_connection, initialize_database

CAMERA_MOTIONS = frozenset(
    {"static", "zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down"}
)
TRANSITIONS = frozenset(
    {"cut", "fade", "wipeleft", "slideright", "smoothleft", "circleopen", "pixelize"}
)
VISUAL_EFFECTS = frozenset({"none", "grayscale", "sepia", "contrast", "vignette"})
CONSTRUCTION_COLORS = frozenset({"steel", "concrete", "safety", "timber", "blueprint"})
MAX_SCENES = 500
MAX_CONSTRUCTION_ELEMENTS_PER_SCENE = 20
MAX_TRANSITION_MS = 2000
MAX_TIMELINE_BYTES = 2 * 1024 * 1024


class MotionTimelineError(ValueError):
    """A motion timeline is invalid or does not match its storyboard."""


def _integer(value: Any, *, minimum: int, maximum: int, field: str) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise MotionTimelineError(
            f"{field} must be an integer between {minimum} and {maximum}"
        )
    return value


def validate_motion_timeline(
    timeline: dict[str, Any], *, expected_scene_ids: list[str] | None = None
) -> dict[str, Any]:
    """Validate a JSON-compatible timeline and return a normalized copy."""
    if not isinstance(timeline, dict) or timeline.get("schema_version") != 1:
        raise MotionTimelineError("unsupported motion timeline schema")
    try:
        timeline_id = str(UUID(str(timeline["timeline_id"])))
        storyboard_id = str(UUID(str(timeline["storyboard_id"])))
    except (KeyError, TypeError, ValueError) as exc:
        raise MotionTimelineError("timeline and storyboard IDs must be UUIDs") from exc
    scenes = timeline.get("scenes")
    if not isinstance(scenes, list) or not 1 <= len(scenes) <= MAX_SCENES:
        raise MotionTimelineError("timeline must contain between 1 and 500 scenes")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            raise MotionTimelineError(f"scene {index} must be an object")
        try:
            scene_id = str(UUID(str(scene["scene_id"])))
        except (KeyError, TypeError, ValueError) as exc:
            raise MotionTimelineError(f"scene {index} has an invalid scene ID") from exc
        if scene_id in seen:
            raise MotionTimelineError("a scene may appear only once in a timeline")
        seen.add(scene_id)
        camera = scene.get("camera_motion", "static")
        transition = scene.get("transition", "cut" if index == 0 else "fade")
        effect = scene.get("effect", "none")
        if not isinstance(camera, str) or camera not in CAMERA_MOTIONS:
            raise MotionTimelineError(f"unsupported camera motion: {camera!r}")
        if not isinstance(transition, str) or transition not in TRANSITIONS:
            raise MotionTimelineError(f"unsupported transition: {transition!r}")
        if not isinstance(effect, str) or effect not in VISUAL_EFFECTS:
            raise MotionTimelineError(f"unsupported visual effect: {effect!r}")
        transition_ms = _integer(
            scene.get("transition_ms", 0 if index == 0 else 500),
            minimum=0,
            maximum=MAX_TRANSITION_MS,
            field="transition_ms",
        )
        if index == 0 and (transition != "cut" or transition_ms != 0):
            raise MotionTimelineError(
                "the first scene must start with a zero-duration cut"
            )
        if transition == "cut" and transition_ms != 0:
            raise MotionTimelineError("cut transitions must have zero duration")
        if transition != "cut" and transition_ms < 100:
            raise MotionTimelineError("animated transitions must last at least 100 ms")
        elements = scene.get("construction_elements", [])
        if (
            not isinstance(elements, list)
            or len(elements) > MAX_CONSTRUCTION_ELEMENTS_PER_SCENE
        ):
            raise MotionTimelineError(
                "each scene supports at most 20 construction elements"
            )
        normalized_elements = []
        for element in elements:
            if not isinstance(element, dict):
                raise MotionTimelineError("construction elements must be objects")
            try:
                x, y, width, height = (
                    float(element[key]) for key in ("x", "y", "width", "height")
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise MotionTimelineError(
                    "construction elements need numeric x, y, width, and height"
                ) from exc
            if (
                not all(
                    value == value and abs(value) != float("inf")
                    for value in (x, y, width, height)
                )
                or x < 0
                or y < 0
                or width <= 0
                or height <= 0
                or x + width > 1
                or y + height > 1
            ):
                raise MotionTimelineError("construction geometry must fit within 0..1")
            start_ms = _integer(
                element.get("start_ms", 0),
                minimum=0,
                maximum=7_200_000,
                field="construction start_ms",
            )
            end_ms = _integer(
                element.get("end_ms", 7_200_000),
                minimum=1,
                maximum=7_200_000,
                field="construction end_ms",
            )
            if end_ms <= start_ms:
                raise MotionTimelineError("construction end_ms must follow start_ms")
            color = element.get("color", "steel")
            if not isinstance(color, str) or color not in CONSTRUCTION_COLORS:
                raise MotionTimelineError(f"unsupported construction color: {color!r}")
            normalized_elements.append(
                {
                    "x": x,
                    "y": y,
                    "width": width,
                    "height": height,
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "color": color,
                }
            )
        normalized.append(
            {
                "scene_id": scene_id,
                "camera_motion": camera,
                "transition": transition,
                "transition_ms": transition_ms,
                "effect": effect,
                "construction_elements": normalized_elements,
            }
        )
    if (
        expected_scene_ids is not None
        and [x["scene_id"] for x in normalized] != expected_scene_ids
    ):
        raise MotionTimelineError(
            "motion timeline scene order must exactly match the storyboard render order"
        )
    music_asset_id = timeline.get("background_music_asset_id")
    if music_asset_id is not None:
        try:
            music_asset_id = str(UUID(str(music_asset_id)))
        except (TypeError, ValueError) as exc:
            raise MotionTimelineError(
                "background music asset ID must be a UUID"
            ) from exc
    return {
        "schema_version": 1,
        "timeline_id": timeline_id,
        "storyboard_id": storyboard_id,
        "background_music_asset_id": music_asset_id,
        "scenes": normalized,
    }


def build_motion_timeline(
    database_path: str | Path | None,
    storyboard_id: UUID,
    *,
    camera_motion: str = "slow",
    transition: str = "fade",
    transition_ms: int = 500,
    effect: str = "none",
    scene_settings: dict[str, dict[str, Any]] | None = None,
    background_music_asset_id: UUID | None = None,
) -> dict[str, Any]:
    """Build an ordered timeline from a storyboard and editor motion choices."""
    camera_aliases = {
        "slow": "zoom_in",
        "static": "static",
        "zoom_in": "zoom_in",
        "zoom_out": "zoom_out",
        "pan_left": "pan_left",
        "pan_right": "pan_right",
        "pan_up": "pan_up",
        "pan_down": "pan_down",
    }
    if not isinstance(camera_motion, str) or camera_motion not in camera_aliases:
        raise MotionTimelineError("unsupported default camera motion")
    if (
        not isinstance(transition, str)
        or transition not in TRANSITIONS
        or not isinstance(effect, str)
        or effect not in VISUAL_EFFECTS
    ):
        raise MotionTimelineError("unsupported default transition or effect")
    _integer(
        transition_ms,
        minimum=100,
        maximum=MAX_TRANSITION_MS,
        field="transition_ms",
    )
    initialize_database(database_path)
    with database_connection(database_path) as db:
        db.row_factory = sqlite3.Row
        board = db.execute(
            """
            SELECT storyboard_id, project_id
            FROM visual_storyboards WHERE storyboard_id=?
            """,
            (str(storyboard_id),),
        ).fetchone()
        if board is None:
            raise MotionTimelineError(f"storyboard {storyboard_id} was not found")
        rows = db.execute(
            """
            SELECT scene_id, scene_key FROM visual_scenes
            WHERE storyboard_id=? ORDER BY position, scene_id
            """,
            (str(storyboard_id),),
        ).fetchall()
        if not rows:
            raise MotionTimelineError("storyboard has no scenes")
        if len(rows) > MAX_SCENES:
            raise MotionTimelineError("storyboard exceeds the 500-scene limit")
        if background_music_asset_id is not None:
            music = db.execute(
                "SELECT project_id, asset_type FROM visual_assets WHERE asset_id=?",
                (str(background_music_asset_id),),
            ).fetchone()
            if (
                music is None
                or music["project_id"] != board["project_id"]
                or music["asset_type"] != "audio"
            ):
                raise MotionTimelineError(
                    "background music must be an audio asset from this project"
                )
    overrides = scene_settings or {}
    scene_ids = {str(row["scene_id"]) for row in rows}
    if set(overrides) - scene_ids:
        raise MotionTimelineError(
            "scene settings contain an ID outside this storyboard"
        )
    scenes = []
    for index, row in enumerate(rows):
        override = overrides.get(str(row["scene_id"]), {})
        if not isinstance(override, dict):
            raise MotionTimelineError("scene settings must be objects")
        allowed_settings = {
            "camera_motion",
            "transition",
            "transition_ms",
            "effect",
            "construction_elements",
        }
        if set(override) - allowed_settings:
            raise MotionTimelineError("scene settings contain an unknown field")
        scenes.append(
            {
                "scene_id": str(row["scene_id"]),
                "camera_motion": override.get(
                    "camera_motion", camera_aliases[camera_motion]
                ),
                "transition": (
                    "cut" if index == 0 else override.get("transition", transition)
                ),
                "transition_ms": (
                    0
                    if index == 0 or override.get("transition", transition) == "cut"
                    else override.get("transition_ms", transition_ms)
                ),
                "effect": override.get("effect", effect),
                "construction_elements": override.get("construction_elements", []),
            }
        )
    timeline = {
        "schema_version": 1,
        "timeline_id": str(uuid4()),
        "storyboard_id": str(storyboard_id),
        "background_music_asset_id": (
            str(background_music_asset_id) if background_music_asset_id else None
        ),
        "scenes": scenes,
    }
    return validate_motion_timeline(timeline)


def save_motion_timeline(timeline: dict[str, Any], path: str | Path) -> Path:
    """Save a validated timeline without replacing an existing file."""
    normalized = validate_motion_timeline(timeline)
    destination = Path(path).expanduser()
    parent = destination.parent.resolve(strict=True)
    destination = parent / destination.name
    payload = (
        json.dumps(
            normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        + "\n"
    )
    if len(payload.encode("utf-8")) > MAX_TIMELINE_BYTES:
        raise MotionTimelineError("motion timeline exceeds the two-MiB limit")
    try:
        with destination.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(payload)
    except FileExistsError as exc:
        raise MotionTimelineError("motion timeline already exists") from exc
    return destination


def load_motion_timeline(path: str | Path) -> dict[str, Any]:
    """Read and validate a bounded timeline JSON file."""
    source = Path(path).expanduser().resolve(strict=True)
    if source.stat().st_size > MAX_TIMELINE_BYTES:
        raise MotionTimelineError("motion timeline exceeds the two-MiB limit")
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MotionTimelineError(f"cannot read motion timeline: {exc}") from exc
    return validate_motion_timeline(payload)
