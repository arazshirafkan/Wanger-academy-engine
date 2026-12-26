"""Tests for reproducible local video rendering."""

import hashlib
import json
from pathlib import Path
from uuid import UUID

import pytest

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.claim_models import EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import ClaimService
from wanger_academy_engine.models import SourceType
from wanger_academy_engine.motion_graphics import build_motion_timeline
from wanger_academy_engine.narration_models import NarrationStatus
from wanger_academy_engine.narration_repositories import NarrationRepository
from wanger_academy_engine.planning_models import ContentPlanStatus
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.planning_services import ContentPlanningService
from wanger_academy_engine.rendering import (
    RenderExecutionError,
    RenderPlanningError,
    build_render_manifest,
    execute_render_manifest,
    save_render_manifest,
)
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.script_models import ScriptDraftStatus
from wanger_academy_engine.script_repositories import ScriptDevelopmentRepository
from wanger_academy_engine.services import ProjectService, ResearchService
from wanger_academy_engine.storage import database_connection
from wanger_academy_engine.visual_models import RightsStatus, VisualAssetType
from wanger_academy_engine.visual_repositories import VisualRepository


def _approved_production(tmp_path):
    database = tmp_path / "render.sqlite3"
    projects = ProjectRepository(database)
    project = ProjectService(projects).create_project("Render test")
    source = ResearchService(ResearchSourceRepository(database)).create_source(
        "Bridge reference", SourceType.BOOK
    )
    claims = ClaimService(ClaimRepository(database))
    claim = claims.create_claim("Bridge supports transfer structural loads.")
    claims.attach_evidence(
        claim.claim_id, source.source_id, relationship=EvidenceRelationship.SUPPORTS
    )
    plans = ContentPlanningService(ContentPlanningRepository(database), projects)
    plan = plans.create_plan(
        project.project_id,
        "Bridge",
        audience_profile="Public",
        prior_knowledge="Basic",
        scope_in="Load paths",
        scope_out="Design calculations",
        language="en",
    )
    plans.add_objective(plan.plan_id, "Explain how bridge loads are transferred.")
    chapter = plans.add_chapter(
        plan.plan_id, "opening", "Opening", "Intro", position=0, estimated_minutes=2
    )
    plans.link_claim(chapter.chapter_id, claim.claim_id)
    plans.set_status(plan.plan_id, ContentPlanStatus.APPROVED)
    scripts = ScriptDevelopmentRepository(database)
    draft = scripts.create_from_approved_plan(plan.plan_id)
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE document_sections SET body=? WHERE document_id=?",
            (
                "Bridge supports transfer loads.\n\n"
                "Reinforced concrete is a common structural material.",
                str(draft.document_id),
            ),
        )
        section = connection.execute(
            "SELECT section_id FROM document_sections WHERE document_id=?",
            (str(draft.document_id),),
        ).fetchone()[0]
    scripts.set_status(draft.script_id, ScriptDraftStatus.IN_REVIEW)
    scripts.set_status(draft.script_id, ScriptDraftStatus.APPROVED)
    revision = CitationRepository(database).create_revision(
        draft.document_id, change_note="Approved render source"
    )

    narration = NarrationRepository(database)
    track = narration.create_track(revision.revision_id)
    segments = narration.list_segments(track.track_id)
    for index, segment in enumerate(segments):
        narration.set_timing(
            segment.segment_id,
            index * 2000,
            (index + 1) * 2000,
            note="Timed against the recorded narration.",
        )
    narration.set_status(track.track_id, NarrationStatus.IN_REVIEW)
    narration.set_status(
        track.track_id, NarrationStatus.APPROVED, note="Narration approved."
    )

    image = tmp_path / "bridge.png"
    image.write_bytes(b"fake image input for deterministic tests")
    audio = tmp_path / "narration.wav"
    audio.write_bytes(b"fake audio input for deterministic tests")
    visuals = VisualRepository(database)
    board = visuals.create_storyboard(draft.script_id, "Bridge storyboard")
    scene = visuals.add_scene(
        board.storyboard_id,
        UUID(section),
        scene_key="opening",
        title="Bridge opening",
        visual_brief="A wide bridge view.",
        position=0,
    )
    image_asset = visuals.create_asset(
        project.project_id,
        title="Bridge still",
        asset_type=VisualAssetType.IMAGE,
        local_path=str(image),
        sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
        rights_holder="Test studio",
        rights_status=RightsStatus.CLEARED,
        notes="Permission documented for test.",
    )
    audio_asset = visuals.create_asset(
        project.project_id,
        title="Narration recording",
        asset_type=VisualAssetType.AUDIO,
        local_path=str(audio),
        sha256=hashlib.sha256(audio.read_bytes()).hexdigest(),
        rights_holder="Narrator",
        rights_status=RightsStatus.CLEARED,
        notes="Permission documented for test.",
    )
    visuals.attach_asset(scene.scene_id, image_asset.asset_id)
    return database, board, track, audio_asset, image, audio


def test_manifest_is_deterministic_and_contains_verified_inputs(tmp_path):
    database, board, track, audio_asset, image, audio = _approved_production(tmp_path)
    output = tmp_path / "bridge.mp4"
    first = build_render_manifest(
        database, board.storyboard_id, track.track_id, audio_asset.asset_id, output
    )
    second = build_render_manifest(
        database, board.storyboard_id, track.track_id, audio_asset.asset_id, output
    )

    assert first == second
    assert (
        first["manifest_sha256"]
        == hashlib.sha256(
            json.dumps(
                {
                    key: value
                    for key, value in first.items()
                    if key != "manifest_sha256"
                },
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
    )
    assert (
        first["scenes"][0]["asset"]["sha256"]
        == hashlib.sha256(image.read_bytes()).hexdigest()
    )
    assert (
        first["narration_audio"]["sha256"]
        == hashlib.sha256(audio.read_bytes()).hexdigest()
    )
    assert first["duration_ms"] == 4000
    assert first["subtitles"]["format"] == "srt"
    assert first["profile"]["width"] == 1920


def test_manifest_requires_manual_contiguous_timing(tmp_path):
    database, board, track, audio_asset, _, _ = _approved_production(tmp_path)
    with database_connection(database) as connection:
        connection.execute(
            """
            UPDATE narration_segments SET timing_source='estimated'
            WHERE track_id=?
            """,
            (str(track.track_id),),
        )
    with pytest.raises(RenderPlanningError, match="manually reviewed"):
        build_render_manifest(
            database,
            board.storyboard_id,
            track.track_id,
            audio_asset.asset_id,
            tmp_path / "blocked.mp4",
        )


def test_manifest_rejects_changed_asset_hash(tmp_path):
    database, board, track, audio_asset, image, _ = _approved_production(tmp_path)
    image.write_bytes(b"changed after rights review")
    with pytest.raises(RenderPlanningError, match="SHA-256"):
        build_render_manifest(
            database,
            board.storyboard_id,
            track.track_id,
            audio_asset.asset_id,
            tmp_path / "changed.mp4",
        )


def test_manifest_accepts_pre_rendered_animation_asset(tmp_path):
    database, board, track, audio_asset, _, _ = _approved_production(tmp_path)
    with database_connection(database) as connection:
        connection.execute(
            """
            UPDATE visual_assets SET asset_type='animation'
            WHERE asset_id = (SELECT asset_id FROM visual_scene_assets LIMIT 1)
            """
        )
    manifest = build_render_manifest(
        database,
        board.storyboard_id,
        track.track_id,
        audio_asset.asset_id,
        tmp_path / "animation.mp4",
    )
    assert manifest["scenes"][0]["asset"]["asset_type"] == "animation"


def test_manifest_rejects_missing_scene_primary_asset(tmp_path):
    database, board, track, audio_asset, _, _ = _approved_production(tmp_path)
    with database_connection(database) as connection:
        connection.execute("DELETE FROM visual_scene_assets")
    with pytest.raises(RenderPlanningError, match="exactly one primary asset"):
        build_render_manifest(
            database,
            board.storyboard_id,
            track.track_id,
            audio_asset.asset_id,
            tmp_path / "no-asset.mp4",
        )


def test_manifest_rejects_script_or_narration_that_is_not_approved(tmp_path):
    database, board, track, audio_asset, _, _ = _approved_production(tmp_path)
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE narration_tracks SET status='in_review' WHERE track_id=?",
            (str(track.track_id),),
        )
    with pytest.raises(RenderPlanningError, match="approved narration"):
        build_render_manifest(
            database,
            board.storyboard_id,
            track.track_id,
            audio_asset.asset_id,
            tmp_path / "unapproved.mp4",
        )


def test_manifest_save_is_no_replace_and_execution_uses_safe_subprocess(
    tmp_path, monkeypatch
):
    database, board, track, audio_asset, _, _ = _approved_production(tmp_path)
    manifest = build_render_manifest(
        database,
        board.storyboard_id,
        track.track_id,
        audio_asset.asset_id,
        tmp_path / "rendered.mp4",
    )
    manifest_path = save_render_manifest(manifest, tmp_path / "render.json")
    with pytest.raises(RenderPlanningError, match="already exists"):
        save_render_manifest(manifest, manifest_path)

    monkeypatch.setattr(
        "wanger_academy_engine.rendering.shutil.which",
        lambda executable: "/usr/bin/ffmpeg",
    )
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        Path(command[-1]).write_bytes(b"rendered mp4")

    monkeypatch.setattr("wanger_academy_engine.rendering.run_ffmpeg", fake_run)
    monkeypatch.setattr(
        "wanger_academy_engine.rendering.verify_video", lambda *_args: None
    )
    result = execute_render_manifest(manifest_path, threads=3)
    assert result.read_bytes() == b"rendered mp4"
    assert "shell" not in captured["kwargs"]
    assert captured["kwargs"]["timeout_seconds"] == 3600
    assert "-y" in captured["command"]
    assert captured["command"][-1] != manifest["output_path"]
    assert "-filter_complex" in captured["command"]
    assert "-threads" in captured["command"]
    assert not list(tmp_path.glob("tmp*.srt"))


def test_execution_rejects_manifest_tampering(tmp_path):
    database, board, track, audio_asset, _, _ = _approved_production(tmp_path)
    manifest = build_render_manifest(
        database,
        board.storyboard_id,
        track.track_id,
        audio_asset.asset_id,
        tmp_path / "tampered.mp4",
    )
    manifest_path = save_render_manifest(manifest, tmp_path / "tampered.render.json")
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["profile"]["fps"] = 999
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(RenderExecutionError, match="SHA-256"):
        execute_render_manifest(manifest_path)


def test_cli_render_plan_creates_manifest(tmp_path, capsys):
    from wanger_academy_engine.cli import main

    database, board, track, audio_asset, _, _ = _approved_production(tmp_path)
    output = tmp_path / "cli.mp4"
    manifest = tmp_path / "cli.render.json"
    result = main(
        [
            "--database",
            str(database),
            "render",
            "plan",
            str(board.storyboard_id),
            str(track.track_id),
            str(audio_asset.asset_id),
            "--output",
            str(output),
            "--manifest",
            str(manifest),
        ]
    )
    assert result == 0
    assert manifest.is_file()
    assert "No media was rendered" in capsys.readouterr().out


def test_motion_timeline_renders_camera_transitions_construction_and_ducked_music(
    tmp_path, monkeypatch
):
    database, board, track, audio_asset, _, _ = _approved_production(tmp_path)
    visuals = VisualRepository(database)
    with database_connection(database) as connection:
        first = connection.execute(
            """
            SELECT scene.scene_id, scene.section_id, asset.asset_id
            FROM visual_scenes AS scene
            JOIN visual_scene_assets AS link ON link.scene_id=scene.scene_id
            JOIN visual_assets AS asset ON asset.asset_id=link.asset_id
            WHERE scene.storyboard_id=?
            """,
            (str(board.storyboard_id),),
        ).fetchone()
    second_image = tmp_path / "bridge-detail.png"
    second_image.write_bytes(b"second image for the motion scene")
    second_asset = visuals.create_asset(
        board.project_id,
        title="Bridge detail",
        asset_type=VisualAssetType.IMAGE,
        local_path=str(second_image),
        sha256=hashlib.sha256(second_image.read_bytes()).hexdigest(),
        rights_holder="Test studio",
        rights_status=RightsStatus.CLEARED,
        notes="Permission documented for test.",
    )
    second_scene = visuals.add_scene(
        board.storyboard_id,
        UUID(first[1]),
        scene_key="bridge-detail",
        title="Bridge detail",
        visual_brief="A closer view of the bridge structure.",
        position=1,
    )
    visuals.attach_asset(second_scene.scene_id, second_asset.asset_id)
    music_file = tmp_path / "music.wav"
    music_file.write_bytes(b"licensed background music fixture")
    music_asset = visuals.create_asset(
        board.project_id,
        title="Background score",
        asset_type=VisualAssetType.AUDIO,
        local_path=str(music_file),
        sha256=hashlib.sha256(music_file.read_bytes()).hexdigest(),
        rights_holder="Test composer",
        rights_status=RightsStatus.CLEARED,
        notes="Permission documented for test.",
    )
    timeline = build_motion_timeline(
        database,
        board.storyboard_id,
        camera_motion="static",
        transition="fade",
        transition_ms=500,
        effect="none",
        background_music_asset_id=music_asset.asset_id,
        scene_settings={
            str(first[0]): {"camera_motion": "pan_left"},
            str(second_scene.scene_id): {
                "camera_motion": "zoom_in",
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
        },
    )
    manifest = build_render_manifest(
        database,
        board.storyboard_id,
        track.track_id,
        audio_asset.asset_id,
        tmp_path / "motion.mp4",
        motion_timeline=timeline,
    )
    manifest_path = save_render_manifest(manifest, tmp_path / "motion.render.json")
    assert manifest["scenes"][1]["motion"]["camera_motion"] == "zoom_in"
    assert manifest["background_music"]["asset_id"] == str(music_asset.asset_id)

    monkeypatch.setattr(
        "wanger_academy_engine.rendering.shutil.which",
        lambda executable: "/usr/bin/ffmpeg",
    )
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        Path(command[-1]).write_bytes(b"motion rendered mp4")

    monkeypatch.setattr("wanger_academy_engine.rendering.run_ffmpeg", fake_run)
    monkeypatch.setattr(
        "wanger_academy_engine.rendering.verify_video", lambda *_args: None
    )
    result = execute_render_manifest(manifest_path)
    graph = captured["command"][captured["command"].index("-filter_complex") + 1]
    assert result.read_bytes() == b"motion rendered mp4"
    assert "zoompan" in graph
    assert "xfade=transition=fade" in graph
    assert "drawbox=" in graph
    assert "sidechaincompress" in graph
    assert "amix=inputs=2" in graph
    assert "shell" not in captured["kwargs"]


def test_web_motion_timeline_is_project_scoped_and_embedded_in_render_manifest(
    tmp_path,
):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    database, board, track, audio_asset, _, _ = _approved_production(tmp_path)
    client = TestClient(create_app(database))
    bootstrap = client.post(
        "/api/auth/bootstrap",
        headers={"origin": "http://testserver"},
        json={
            "email": "motion@example.test",
            "password": "correct horse battery staple",
        },
    )
    assert bootstrap.status_code == 201

    project_id = str(board.project_id)
    created = client.post(
        f"/api/projects/{project_id}/motion-timelines",
        headers={"origin": "http://testserver"},
        json={
            "storyboard_id": str(board.storyboard_id),
            "camera_motion": "zoom_in",
            "transition": "fade",
            "transition_ms": 400,
            "effect": "contrast",
        },
    )
    assert created.status_code == 201, created.text
    timeline_id = created.json()["timeline_id"]
    loaded = client.get(f"/api/projects/{project_id}/motion-timelines/{timeline_id}")
    assert loaded.status_code == 200
    assert loaded.json()["timeline_id"] == timeline_id

    manifest = client.post(
        f"/api/projects/{project_id}/render-manifests",
        headers={"origin": "http://testserver"},
        json={
            "storyboard_id": str(board.storyboard_id),
            "narration_track_id": str(track.track_id),
            "audio_asset_id": str(audio_asset.asset_id),
            "motion_timeline_id": timeline_id,
            "output_path": f"projects/{project_id}/renders/motion.mp4",
        },
    )
    assert manifest.status_code == 201, manifest.text
    assert manifest.json()["manifest_sha256"]


def test_real_ffmpeg_motion_smoke_when_binary_is_available(tmp_path):
    import shutil
    import struct
    import wave
    import zlib

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is not installed on this runner")

    def png_chunk(kind, payload):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    def write_png(path, rgb):
        raw = b"\x00" + bytes(rgb)
        payload = (
            b"\x89PNG\r\n\x1a\n"
            + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + png_chunk(b"IDAT", zlib.compress(raw))
            + png_chunk(b"IEND", b"")
        )
        path.write_bytes(payload)

    database, board, track, audio_asset, image, audio = _approved_production(tmp_path)
    write_png(image, (80, 130, 180))
    with wave.open(str(audio), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\x00\x00" * 8000 * 4)
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE visual_assets SET sha256=? WHERE local_path=?",
            (hashlib.sha256(image.read_bytes()).hexdigest(), str(image)),
        )
        connection.execute(
            "UPDATE visual_assets SET sha256=? WHERE asset_id=?",
            (hashlib.sha256(audio.read_bytes()).hexdigest(), str(audio_asset.asset_id)),
        )
        first_scene = connection.execute(
            "SELECT scene_id, section_id FROM visual_scenes WHERE storyboard_id=?",
            (str(board.storyboard_id),),
        ).fetchone()
    second_image = tmp_path / "second.png"
    write_png(second_image, (180, 110, 70))
    visuals = VisualRepository(database)
    second_asset = visuals.create_asset(
        board.project_id,
        title="Second frame",
        asset_type=VisualAssetType.IMAGE,
        local_path=str(second_image),
        sha256=hashlib.sha256(second_image.read_bytes()).hexdigest(),
        rights_holder="Test studio",
        rights_status=RightsStatus.CLEARED,
        notes="Test fixture.",
    )
    second_scene = visuals.add_scene(
        board.storyboard_id,
        UUID(first_scene[1]),
        scene_key="second-frame",
        title="Second frame",
        visual_brief="A second visual frame.",
        position=1,
    )
    visuals.attach_asset(second_scene.scene_id, second_asset.asset_id)
    music_file = tmp_path / "real-background.wav"
    with wave.open(str(music_file), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\\x00\\x00" * 8000 * 4)
    music_asset = visuals.create_asset(
        board.project_id,
        title="Licensed background score",
        asset_type=VisualAssetType.AUDIO,
        local_path=str(music_file),
        sha256=hashlib.sha256(music_file.read_bytes()).hexdigest(),
        rights_holder="Test composer",
        rights_status=RightsStatus.CLEARED,
        notes="Test fixture.",
    )
    timeline = build_motion_timeline(
        database,
        board.storyboard_id,
        camera_motion="zoom_in",
        transition="fade",
        transition_ms=250,
        effect="contrast",
        background_music_asset_id=music_asset.asset_id,
        scene_settings={
            str(second_scene.scene_id): {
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
            }
        },
    )
    manifest = build_render_manifest(
        database,
        board.storyboard_id,
        track.track_id,
        audio_asset.asset_id,
        tmp_path / "real-motion.mp4",
        width=640,
        height=360,
        fps=15,
        motion_timeline=timeline,
    )
    manifest_path = save_render_manifest(manifest, tmp_path / "real-motion.json")
    output = execute_render_manifest(manifest_path, ffmpeg_executable=ffmpeg)
    assert output.is_file()
    assert output.stat().st_size > 1000
