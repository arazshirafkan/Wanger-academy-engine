"""Unit tests for safe, deterministic motion timeline contracts."""

import json
from uuid import uuid4

import pytest

from wanger_academy_engine.motion_graphics import (
    MotionTimelineError,
    load_motion_timeline,
    save_motion_timeline,
    validate_motion_timeline,
)


def _timeline():
    return {
        "schema_version": 1,
        "timeline_id": str(uuid4()),
        "storyboard_id": str(uuid4()),
        "background_music_asset_id": None,
        "scenes": [
            {
                "scene_id": str(uuid4()),
                "camera_motion": "zoom_in",
                "transition": "cut",
                "transition_ms": 0,
                "effect": "none",
                "construction_elements": [],
            },
            {
                "scene_id": str(uuid4()),
                "camera_motion": "pan_left",
                "transition": "fade",
                "transition_ms": 500,
                "effect": "sepia",
                "construction_elements": [
                    {
                        "x": 0.1,
                        "y": 0.7,
                        "width": 0.8,
                        "height": 0.05,
                        "start_ms": 0,
                        "end_ms": 1800,
                        "color": "concrete",
                    }
                ],
            },
        ],
    }


def test_valid_timeline_is_normalized_and_preserves_scene_order():
    timeline = _timeline()
    normalized = validate_motion_timeline(
        timeline,
        expected_scene_ids=[scene["scene_id"] for scene in timeline["scenes"]],
    )
    assert normalized["scenes"][1]["camera_motion"] == "pan_left"
    assert normalized["scenes"][1]["construction_elements"][0]["color"] == "concrete"


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("camera_motion", "execute_shell", "camera motion"),
        ("transition", "arbitrary_filter", "transition"),
        ("effect", "drawtext=evil", "effect"),
        ("transition_ms", 3000, "transition_ms"),
    ],
)
def test_untrusted_filter_expressions_and_out_of_range_values_are_rejected(
    field, value, message
):
    timeline = _timeline()
    timeline["scenes"][1][field] = value
    with pytest.raises(MotionTimelineError, match=message):
        validate_motion_timeline(timeline)


def test_timeline_rejects_duplicate_or_mismatched_scene_ids():
    timeline = _timeline()
    timeline["scenes"][1]["scene_id"] = timeline["scenes"][0]["scene_id"]
    with pytest.raises(MotionTimelineError, match="only once"):
        validate_motion_timeline(timeline)


def test_construction_geometry_is_bounded():
    timeline = _timeline()
    timeline["scenes"][1]["construction_elements"][0]["width"] = 1.2
    with pytest.raises(MotionTimelineError, match="fit within"):
        validate_motion_timeline(timeline)


def test_first_scene_must_start_without_a_transition():
    timeline = _timeline()
    timeline["scenes"][0]["transition"] = "fade"
    timeline["scenes"][0]["transition_ms"] = 300
    with pytest.raises(MotionTimelineError, match="first scene"):
        validate_motion_timeline(timeline)


def test_timeline_round_trips_without_overwriting(tmp_path):
    timeline = _timeline()
    path = save_motion_timeline(timeline, tmp_path / "timeline.json")
    assert load_motion_timeline(path) == validate_motion_timeline(timeline)
    with pytest.raises(MotionTimelineError, match="already exists"):
        save_motion_timeline(timeline, path)
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 1
