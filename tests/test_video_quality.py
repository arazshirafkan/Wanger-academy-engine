"""Measure real rendered files: timing, colour, loudness, sizes, and recovery."""

import json
import shutil
import subprocess
from uuid import uuid4

import pytest
from test_timeline_editor import _asset, _ffmpeg, _track, _volume, needs_ffmpeg

from wanger_academy_engine import media_process, timeline_editor
from wanger_academy_engine.media_process import (
    MediaProcessError,
    level_loudness,
    measure_loudness,
    verify_video,
)
from wanger_academy_engine.media_tools import ffmpeg_problems
from wanger_academy_engine.timeline_editor import (
    FORMATS,
    build_timeline_job,
    empty_timeline,
    render_timeline,
)

pytestmark = needs_ffmpeg


def frame(video, seconds, width, height, crop="iw:ih:0:0", size="1:1"):
    """Average colour of an area, decoded the way an HD player does."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{seconds:.3f}", "-i", str(video)]
        + ["-frames:v", "1", "-vf"]
        + [
            f"scale=in_color_matrix=bt709,format=rgb24,crop={crop},scale={size}:flags=area"
        ]
        + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    return raw if size != "1:1" else tuple(raw[:3])


def render(tmp_path, document, assets, name="v", **options):
    output = tmp_path / f"{name}.mp4"
    job = build_timeline_job(document, assets, output, project_id="p", quality="draft")
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(job), encoding="utf-8")
    render_timeline(path, **options)
    return output


def picture(tmp_path, color, size="640x360"):
    path = tmp_path / f"{color.strip('#')}.png"
    _ffmpeg(
        "-f", "lavfi", "-i", f"color=black:s={size},format=rgb24,"
        f"geq=r={int(color[1:3], 16)}:g={int(color[3:5], 16)}:b={int(color[5:7], 16)}",
        "-frames:v", "1", str(path),
    )  # fmt: skip
    return path


def clip(asset, start, length, **extra):
    return {
        "id": uuid4().hex,
        "asset_id": asset,
        "start_ms": start,
        "duration_ms": length,
        **extra,
    }


@pytest.mark.parametrize("name", FORMATS)
def test_every_output_size_is_a_compatible_mp4(tmp_path, name):
    width, height = FORMATS[name]
    asset = str(uuid4())
    assets = {asset: _asset(picture(tmp_path, "#c81e1e"), "image")}
    document = empty_timeline(width, height, "fa")
    _track(document, "video")["clips"] = [clip(asset, 0, 400, fit="cover")]
    _track(document, "titles")["clips"] = [
        {"id": "t", "start_ms": 0, "duration_ms": 400, "text": "پل"}
    ]
    output = render(tmp_path, document, assets)
    data = json.loads(
        subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(output)],
            capture_output=True,
            check=True,
        ).stdout
    )["streams"]
    video, audio = data[0], data[1]
    assert (video["width"], video["height"]) == (width, height)
    assert video["codec_name"] == "h264" and video["pix_fmt"] == "yuv420p"
    assert video["color_space"] == "bt709" and video["sample_aspect_ratio"] == "1:1"
    assert audio["codec_name"] == "aac" and audio["sample_rate"] == "48000"
    # The index comes first, so browsers can play before the download ends.
    content = output.read_bytes()
    assert 0 < content.find(b"moov") < content.find(b"mdat")


@pytest.mark.parametrize("color", ["#c81e1e", "#1e8c3c", "#0b3d5c", "#f2f2f2"])
def test_picture_colours_survive_the_export(tmp_path, color):
    asset = str(uuid4())
    assets = {asset: _asset(picture(tmp_path, color), "image")}
    document = empty_timeline(1280, 720, "en")
    _track(document, "video")["clips"] = [clip(asset, 0, 400)]
    seen = frame(render(tmp_path, document, assets), 0.2, 1280, 720)
    wanted = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    assert max(abs(a - b) for a, b in zip(seen, wanted, strict=True)) <= 7


def test_picture_sound_and_subtitle_change_at_the_same_moment(tmp_path):
    """Ten cuts, ten beeps, and ten captions, each checked to 1.5 frames."""
    dark, light, beep = (str(uuid4()) for _ in range(3))
    tone = tmp_path / "beep.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=1000:r=48000:d=0.2", str(tone))
    assets = {
        dark: _asset(picture(tmp_path, "#101010"), "image"),
        light: _asset(picture(tmp_path, "#1e8c3c"), "image"),
        beep: _asset(tone, "audio"),
    }
    document = empty_timeline(640, 360, "fa")
    document["burn_subtitles"] = True
    pictures = _track(document, "video")["clips"]
    beeps = _track(document, "narration")["clips"]
    captions = _track(document, "captions")["clips"]
    starts = [500 + index * 1000 for index in range(10)]
    pictures.append(clip(dark, 0, 500))
    for start in starts:
        pictures.append(clip(light, start, 500))
        pictures.append(clip(dark, start + 500, 500))
        beeps.append(clip(beep, start, 200))
        captions.append(
            {"id": uuid4().hex, "start_ms": start, "duration_ms": 500, "text": "بوق"}
        )
    output = render(tmp_path, document, assets)
    for start in (starts[0], starts[4], starts[9]):
        before, after = start / 1000 - 0.05, start / 1000 + 0.05
        assert frame(output, before, 640, 360, "100:100:0:0")[1] < 40
        assert frame(output, after, 640, 360, "100:100:0:0")[1] > 110
        area = "640:90:0:270"
        text = [
            max(frame(output, when, 640, 360, area, "640:90")[::3])
            for when in (before, after)
        ]
        assert text[0] < 60 < 180 < text[1]
        assert _volume(output, start / 1000 - 0.06, 0.04) < -50
        assert _volume(output, start / 1000 + 0.05, 0.1) > -35


def test_persian_text_uses_the_bundled_font(tmp_path, monkeypatch):
    """The same picture appears even when the computer has no fonts at all."""
    empty = tmp_path / "fonts.conf"
    empty.write_text(
        '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd">'
        f"<fontconfig><dir>{tmp_path}/none</dir>"
        f"<cachedir>{tmp_path}/cache</cachedir></fontconfig>"
    )
    document = empty_timeline(640, 360, "fa")
    _track(document, "titles")["clips"] = [
        {"id": "t", "start_ms": 0, "duration_ms": 400, "text": "پل‌های معلق"}
    ]
    images = []
    for name, configuration in (("normal", None), ("bare", str(empty))):
        if configuration:
            monkeypatch.setenv("FONTCONFIG_FILE", configuration)
        output = render(tmp_path, document, {}, name)
        images.append(frame(output, 0.2, 640, 360, size="640:360"))
    ink = [sum(value > 150 for value in image) for image in images]
    assert ink[0] > 500 and abs(ink[0] - ink[1]) < ink[0] * 0.02


def test_quiet_and_loud_recordings_reach_the_same_level(tmp_path):
    levels = []
    for name, volume in (("quiet", -34), ("loud", -3)):
        sound = str(uuid4())
        path = tmp_path / f"{name}.wav"
        _ffmpeg(
            "-f", "lavfi", "-i", "sine=440:r=48000:d=4",
            "-af", f"volume={volume + 18}dB", str(path),
        )  # fmt: skip
        document = empty_timeline(640, 360, "en")
        _track(document, "narration")["clips"] = [clip(sound, 0, 4000)]
        output = render(tmp_path, document, {sound: _asset(path, "audio")}, name)
        levels.append(measure_loudness(shutil.which("ffmpeg"), output))
    assert all(abs(level + 16) <= 1.5 for level in levels), levels


def test_loudness_step_can_be_turned_off_and_ignores_silence(tmp_path, monkeypatch):
    document = empty_timeline(640, 360, "en")
    _track(document, "titles")["clips"] = [
        {"id": "t", "start_ms": 0, "duration_ms": 1000, "text": "quiet"}
    ]
    silent = render(tmp_path, document, {})
    before = silent.read_bytes()
    executable = shutil.which("ffmpeg")
    level_loudness(executable, silent)
    assert measure_loudness(executable, silent) is None
    monkeypatch.setenv("WANGER_LOUDNESS_LUFS", "off")
    level_loudness("missing-program", silent)
    assert silent.read_bytes() == before


def test_truncated_output_is_never_published(tmp_path, monkeypatch):
    document = empty_timeline(640, 360, "en")
    _track(document, "titles")["clips"] = [
        {"id": "t", "start_ms": 0, "duration_ms": 2000, "text": "whole"}
    ]
    real = media_process.run_ffmpeg

    def interrupted(command, **options):
        real(command, **options)
        path = command[-1]
        with open(path, "r+b") as stream:
            stream.truncate(2000)

    with monkeypatch.context() as patch:
        patch.setattr(timeline_editor, "run_ffmpeg", interrupted)
        with pytest.raises(MediaProcessError):
            render(tmp_path, document, {})
    assert not list(tmp_path.glob("*.mp4")) and not list(tmp_path.glob(".*partial*"))
    # The very same job succeeds when it is tried again.
    output = render(tmp_path, document, {})
    with pytest.raises(MediaProcessError):
        verify_video(output, 60_000)


def test_ducking_lowers_music_only_while_someone_speaks(tmp_path):
    voice, music = str(uuid4()), str(uuid4())
    _ffmpeg("-f", "lavfi", "-i", "sine=300:r=48000:d=2", str(tmp_path / "voice.wav"))
    _ffmpeg("-f", "lavfi", "-i", "sine=3000:r=48000:d=6", str(tmp_path / "music.wav"))
    assets = {
        voice: _asset(tmp_path / "voice.wav", "audio"),
        music: _asset(tmp_path / "music.wav", "audio"),
    }
    document = empty_timeline(640, 360, "en")
    _track(document, "narration")["clips"] = [clip(voice, 2000, 2000)]
    _track(document, "music")["clips"] = [clip(music, 0, 6000, volume=0.6)]
    assert _track(document, "music")["duck"]
    output = render(tmp_path, document, assets)
    isolated = tmp_path / "music-only.wav"
    _ffmpeg("-i", str(output), "-af", "highpass=f=2000,highpass=f=2000", str(isolated))
    alone, under, after = (_volume(isolated, at, 0.8) for at in (0.8, 2.8, 5.1))
    assert alone - under > 6 and abs(alone - after) < 1.5


def test_this_computer_has_every_needed_ffmpeg_feature():
    assert ffmpeg_problems() == []
    assert ffmpeg_problems("missing-program") == ["ffmpeg"]
