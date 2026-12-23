"""Security and determinism tests for YouTube release packaging."""

import hashlib
import json

import pytest

from wanger_academy_engine.youtube_packaging import (
    ReleasePackageError,
    _rename_no_replace,
    _validate_subtitle,
    build_release_package,
)


def _render(path, video):
    manifest = {
        "manifest_version": 1,
        "project_id": "project-1",
        "script_document_id": "doc-1",
        "script_revision_id": "revision-1",
        "narration_track_id": "track-1",
        "language": "en",
        "output_path": str(video),
    }
    manifest["manifest_sha256"] = hashlib.sha256(
        json.dumps(
            manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def _video(path):
    path.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"fake-mp4-payload")
    return path


def _metadata():
    return {
        "title": "Architecture documentary",
        "description": "A reviewed engineering documentary.",
        "language": "en",
        "category_id": "27",
        "tags": ["architecture", "civil engineering"],
        "chapters": [{"start_seconds": 0, "title": "Introduction"}],
    }


def test_builds_private_reviewable_package_with_hashes(tmp_path):
    video = _video(tmp_path / "final.mp4")
    render = _render(tmp_path / "render.json", video)
    output = build_release_package(render, video, _metadata(), tmp_path / "release")
    release = json.loads((output / "release.json").read_text(encoding="utf-8"))
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert release["visibility"] == "private"
    assert release["publication_status"] == "not_published"
    assert release["approval_required"] is True
    video_hash = hashlib.sha256(video.read_bytes()).hexdigest()
    assert manifest["files"]["video.mp4"]["sha256"] == video_hash
    assert (output / "REVIEW.md").is_file()
    description = (output / "description.txt").read_text(encoding="utf-8")
    assert description == _metadata()["description"]


def test_rejects_tampered_render_manifest(tmp_path):
    video = _video(tmp_path / "final.mp4")
    render = _render(tmp_path / "render.json", video)
    data = json.loads(render.read_text())
    data["project_id"] = "tampered"
    render.write_text(json.dumps(data))
    with pytest.raises(ReleasePackageError, match="SHA-256"):
        build_release_package(render, video, _metadata(), tmp_path / "release")


@pytest.mark.parametrize(
    "change",
    [
        {"title": "x" * 101},
        {"language": "xx"},
        {"category_id": "999"},
        {"tags": ["x" * 501]},
        {"chapters": [{"start_seconds": -1, "title": "Bad"}]},
    ],
)
def test_rejects_invalid_youtube_metadata(tmp_path, change):
    video = _video(tmp_path / "final.mp4")
    render = _render(tmp_path / "render.json", video)
    metadata = {**_metadata(), **change}
    with pytest.raises(ReleasePackageError):
        build_release_package(render, video, metadata, tmp_path / "release")


def test_never_overwrites_existing_destination(tmp_path):
    video = _video(tmp_path / "final.mp4")
    render = _render(tmp_path / "render.json", video)
    destination = tmp_path / "release"
    destination.mkdir()
    with pytest.raises(ReleasePackageError, match="already exists"):
        build_release_package(render, video, _metadata(), destination)


def test_rejects_symlink_video(tmp_path):
    video = _video(tmp_path / "real.mp4")
    link = tmp_path / "linked.mp4"
    link.symlink_to(video)
    render = _render(tmp_path / "render.json", video)
    with pytest.raises(ReleasePackageError, match="symlink"):
        build_release_package(render, link, _metadata(), tmp_path / "release")


def test_rejects_symlinked_parent_directory(tmp_path):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    video = _video(real_dir / "final.mp4")
    _render(real_dir / "render.json", video)
    linked_dir = tmp_path / "linked"
    linked_dir.symlink_to(real_dir, target_is_directory=True)

    with pytest.raises(ReleasePackageError, match="symlink"):
        build_release_package(
            linked_dir / "render.json",
            linked_dir / "final.mp4",
            _metadata(),
            real_dir / "release",
        )


def test_validates_webvtt_cue_identifiers_and_timestamps(tmp_path):
    subtitle = tmp_path / "captions.vtt"
    subtitle.write_text(
        "\n".join(
            [
                "WEBVTT",
                "Kind: captions",
                "Language: en",
                "",
                "cue-1",
                "00:00.000 --> 00:01.000",
                "Hello",
                "",
            ]
        ),
        encoding="utf-8",
    )
    _validate_subtitle(subtitle)


def test_rejects_subtitle_with_invalid_timing(tmp_path):
    subtitle = tmp_path / "captions.srt"
    subtitle.write_text(
        "1\n00:00:02,000 --> 00:00:01,000\nHello\n",
        encoding="utf-8",
    )
    with pytest.raises(ReleasePackageError, match="timings"):
        _validate_subtitle(subtitle)


def test_directory_publish_never_replaces_existing_empty_destination(tmp_path):
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()

    with pytest.raises(FileExistsError):
        _rename_no_replace(source, destination)

    assert source.is_dir()
    assert destination.is_dir()
    assert list(destination.iterdir()) == []



def test_package_cleans_temporary_directory_if_destination_races(
    tmp_path, monkeypatch
):
    from wanger_academy_engine import youtube_packaging

    video = _video(tmp_path / "final.mp4")
    render = _render(tmp_path / "render.json", video)
    destination = tmp_path / "release"

    def simulate_destination_race(source, target):
        target.mkdir()
        raise FileExistsError(target)

    monkeypatch.setattr(
        youtube_packaging, "_rename_no_replace", simulate_destination_race
    )
    with pytest.raises(ReleasePackageError, match="already exists"):
        build_release_package(render, video, _metadata(), destination)

    assert destination.is_dir()
    assert list(tmp_path.glob(".wanger-release-*")) == []
