import copy
import hashlib
import json
import shutil
import subprocess
from uuid import uuid4

import pytest

from wanger_academy_engine.media_process import MediaProcessCancelled
from wanger_academy_engine.production_studio import probe_media
from wanger_academy_engine.timeline_editor import (
    TimelineConflictError,
    TimelineError,
    TimelineStore,
    _graph_arguments,
    build_ass,
    build_timeline_job,
    empty_timeline,
    export_srt,
    render_timeline,
    split_cues,
    timeline_duration_ms,
    validate_timeline,
)

needs_ffmpeg = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="FFmpeg is not installed",
)


def _track(document, identifier):
    return next(item for item in document["tracks"] if item["id"] == identifier)


def _document(_media, **clip):
    document = empty_timeline(640, 360, "fa")
    _track(document, "video")["clips"] = [
        {
            "id": "a",
            "asset_id": _media,
            "start_ms": 0,
            "duration_ms": 1000,
            **clip,
        }
    ]
    return document


@pytest.mark.parametrize(
    "change",
    [
        {"start_ms": -1},
        {"duration_ms": 1.5},
        {"asset_id": "../../etc/passwd"},
        {"fit": "cover,movie=/etc/passwd"},
        {"volume": float("nan")},
        {"transition_in": {"type": "exec", "duration_ms": 3}},
    ],
)
def test_validation_rejects_unsafe_clip_values(change):
    with pytest.raises(TimelineError):
        validate_timeline(_document(str(uuid4()), **change))


def test_ass_neutralizes_override_tags():
    document = empty_timeline(640, 360, "en")
    _track(document, "titles")["clips"] = [
        {"id": "t", "start_ms": 0, "duration_ms": 900, "text": "{\\p1}x\nسلام"}
    ]
    ass = build_ass(validate_timeline(document), include_subtitles=True)
    line = ass.strip().splitlines()[-1]
    assert "{\\p1}" not in line and line.endswith("x\\Nسلام")


def test_split_cues_is_contiguous_and_keeps_every_word():
    text = " ".join(f"w{i}" for i in range(21))
    cues = split_cues(text, 500, 5500)
    assert " ".join(cue["text"] for cue in cues) == text
    assert cues[0]["start_ms"] == 500 and cues[-1]["end_ms"] == 5500
    assert all(
        a["end_ms"] == b["start_ms"] for a, b in zip(cues, cues[1:], strict=False)
    )


def test_store_autosave_conflict_history_and_restore(tmp_path):
    store = TimelineStore(tmp_path / "editor.sqlite3")
    asset = str(uuid4())
    created = store.create("p1", "Edit", _document(asset), "u1")
    changed = copy.deepcopy(created["document"])
    _track(changed, "video")["clips"][0]["duration_ms"] = 2000
    saved = store.save("p1", created["id"], changed, expected_version=1, user_id="u1")
    assert saved["version"] == 2 and saved["duration_ms"] == 2000
    with pytest.raises(TimelineConflictError):
        store.save("p1", created["id"], changed, expected_version=1, user_id="u2")
    again = store.save("p1", created["id"], changed, expected_version=2, user_id="u1")
    assert again["version"] == 2
    restored = store.restore("p1", created["id"], 1, "u1")
    assert restored["version"] == 3 and restored["duration_ms"] == 1000
    with pytest.raises(LookupError):
        store.get("other-project", created["id"])


def _asset(path, kind, **extra):
    return {
        "title": path.name,
        "asset_type": kind,
        "path": str(path),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        **extra,
    }


def _ffmpeg(*arguments):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *arguments], check=True)


def _pixel(video, seconds):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(video)]
        + ["-frames:v", "1", "-vf", "crop=2:2:20:20,scale=1:1"]
        + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    return tuple(raw[:3])


def _volume(video, start, length):
    text = subprocess.run(
        ["ffmpeg", "-ss", str(start), "-t", str(length), "-i", str(video)]
        + ["-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
    ).stderr
    return float(text.split("mean_volume:")[1].split("dB")[0])


@pytest.fixture
def media(tmp_path):
    for name in ("red", "blue"):
        _ffmpeg(
            "-f", "lavfi", "-i", f"color={name}:s=320x180", "-frames:v", "1",
            str(tmp_path / f"{name}.png"),
        )  # fmt: skip
    _ffmpeg("-f", "lavfi", "-i", "sine=440:d=1", str(tmp_path / "tone.wav"))
    ids = {name: str(uuid4()) for name in ("red", "blue", "tone")}
    assets = {
        ids["red"]: _asset(tmp_path / "red.png", "image"),
        ids["blue"]: _asset(tmp_path / "blue.png", "image"),
        ids["tone"]: _asset(tmp_path / "tone.wav", "audio"),
    }
    return ids, assets


@needs_ffmpeg
def test_real_render_has_synchronized_cuts_automation_and_subtitles(tmp_path, media):
    ids, assets = media
    document = _document(ids["red"], fit="cover")
    video = _track(document, "video")["clips"]
    video.append(
        {
            "id": "b",
            "asset_id": ids["blue"],
            "start_ms": 1000,
            "duration_ms": 1000,
            "fit": "blur",
            "motion": "zoom_in",
        }
    )
    _track(document, "titles")["clips"] = [
        {"id": "t", "start_ms": 200, "duration_ms": 900, "text": "سلام دنیا"}
    ]
    _track(document, "captions")["clips"] = [
        {"id": "s", "start_ms": 0, "duration_ms": 900, "text": "زیرنویس"}
    ]
    _track(document, "narration")["clips"] = [
        {
            "id": "n",
            "asset_id": ids["tone"],
            "start_ms": 1000,
            "duration_ms": 1000,
            "keyframes": [{"at_ms": 0, "volume": 1}, {"at_ms": 1000, "volume": 0}],
        }
    ]
    _track(document, "music")["clips"] = [
        {
            "id": "m",
            "asset_id": ids["tone"],
            "start_ms": 1200,
            "duration_ms": 300,
            "volume": 0.1,
        }
    ]
    output = tmp_path / "out" / "video.mp4"
    job = build_timeline_job(document, assets, output, project_id="p", quality="draft")
    path = tmp_path / "job.json"
    path.write_text(json.dumps(job), encoding="utf-8")
    progress = []
    assert render_timeline(path, on_progress=progress.append) == output
    assert progress[-1] == 100
    info = probe_media(output)
    assert (info["width"], info["height"], info["has_audio"]) == (640, 360, True)
    assert abs(info["duration_ms"] - 2000) <= 70
    assert _pixel(output, 0.9)[0] > 180 and _pixel(output, 1.1)[2] > 120
    assert _volume(output, 0.1, 0.7) < -60
    assert _volume(output, 1.0, 0.3) - _volume(output, 1.7, 0.25) > 8
    streams = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name"]
        + ["-of", "csv=p=0", str(output)],
        capture_output=True,
        text=True,
    ).stdout.split()
    assert streams == ["h264", "aac", "mov_text"]
    assert "زیرنویس" in export_srt(job["document"])


@needs_ffmpeg
def test_render_cancel_and_tamper_leave_no_output(tmp_path, media):
    ids, assets = media
    document = _document(ids["red"], duration_ms=600_000, motion="zoom_in")
    output = tmp_path / "video.mp4"
    job = build_timeline_job(document, assets, output, project_id="p")
    path = tmp_path / "job.json"
    path.write_text(json.dumps(job), encoding="utf-8")
    with pytest.raises(MediaProcessCancelled):
        render_timeline(path, should_cancel=lambda: True)
    assert not list(tmp_path.glob("*.mp4")) and not list(tmp_path.glob(".*partial*"))
    job["output_path"] = str(tmp_path / "elsewhere.mp4")
    path.write_text(json.dumps(job), encoding="utf-8")
    with pytest.raises(TimelineError):
        render_timeline(path)


@needs_ffmpeg
def test_long_filter_graph_uses_a_supported_file_option(tmp_path):
    graph = "color=red:s=64x64:d=0.2,null" + ",null" * 5000 + "[v]"
    arguments = _graph_arguments("ffmpeg", graph, tmp_path)
    assert arguments[0] != "-filter_complex"
    subprocess.run(
        ["ffmpeg", "-v", "error", *arguments, "-map", "[v]", "-f", "null", "-"],
        cwd=tmp_path,
        check=True,
    )


def test_duration_ignores_muted_tracks():
    document = _document(str(uuid4()))
    document["tracks"][0]["muted"] = True
    assert timeline_duration_ms(validate_timeline(document)) == 0
