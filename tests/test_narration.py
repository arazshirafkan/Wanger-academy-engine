"""Tests for revision-bound narration, pronunciation review, and subtitles."""

import io
import os
import sqlite3
import wave

import pytest

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.claim_models import EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import ClaimService
from wanger_academy_engine.infrastructure import FileStore
from wanger_academy_engine.models import SourceType
from wanger_academy_engine.narration_audio import (
    _concat_wav,
    latest_segment_audio,
    latest_track_audio,
    synthesize_narration_track,
)
from wanger_academy_engine.narration_models import (
    NarrationStatus,
    PronunciationNotation,
    PronunciationReviewStatus,
)
from wanger_academy_engine.narration_providers import (
    EspeakNGProvider,
    SpeechSynthesisRequest,
    SpeechSynthesisResult,
    TTSSynthesisError,
)
from wanger_academy_engine.narration_repositories import NarrationRepository
from wanger_academy_engine.narration_services import NarrationService
from wanger_academy_engine.planning_models import ContentPlanStatus
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.planning_services import ContentPlanningService
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.script_models import ScriptDraftStatus
from wanger_academy_engine.script_repositories import ScriptDevelopmentRepository
from wanger_academy_engine.script_services import ScriptDevelopmentService
from wanger_academy_engine.services import ProjectService, ResearchService
from wanger_academy_engine.storage import database_connection
from wanger_academy_engine.visual_models import RightsStatus, VisualAssetType
from wanger_academy_engine.visual_repositories import VisualRepository
from wanger_academy_engine.visual_services import VisualPlanningService


def _approved_script(database):
    projects = ProjectRepository(database)
    project = ProjectService(projects).create_project("Bridge documentary")
    source = ResearchService(ResearchSourceRepository(database)).create_source(
        "Bridge engineering reference", SourceType.BOOK
    )
    claims = ClaimService(ClaimRepository(database))
    claim = claims.create_claim("Bridge supports transfer structural loads.")
    claims.attach_evidence(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.SUPPORTS,
    )
    plans = ContentPlanningService(ContentPlanningRepository(database), projects)
    plan = plans.create_plan(
        project.project_id,
        "Bridge engineering",
        audience_profile="General audience",
        prior_knowledge="Basic physics",
        scope_in="Load paths",
        scope_out="Detailed design calculations",
        language="en",
    )
    plans.add_objective(plan.plan_id, "Explain how bridges transfer loads.")
    chapter = plans.add_chapter(
        plan.plan_id,
        "opening",
        "Opening",
        "Introduce the load path.",
        position=0,
        estimated_minutes=2,
    )
    plans.link_claim(chapter.chapter_id, claim.claim_id)
    plans.set_status(plan.plan_id, ContentPlanStatus.APPROVED)
    scripts = ScriptDevelopmentService(
        ScriptDevelopmentRepository(database),
        ContentPlanningRepository(database),
    )
    draft = scripts.create_from_plan(plan.plan_id)
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE document_sections SET body = ? WHERE document_id = ?",
            (
                "Bridge supports transfer loads.\n\n"
                "Reinforced concrete is a common structural material.",
                str(draft.document_id),
            ),
        )
    scripts.set_status(draft.script_id, ScriptDraftStatus.IN_REVIEW)
    scripts.set_status(draft.script_id, ScriptDraftStatus.APPROVED)
    revision = CitationRepository(database).create_revision(
        draft.document_id, change_note="Approved narration source"
    )
    return project, draft, revision


def test_track_snapshots_approved_revision_and_exports_subtitles(tmp_path):
    database = tmp_path / "narration.sqlite3"
    project, _, revision = _approved_script(database)
    service = NarrationService(NarrationRepository(database))
    entry = service.add_pronunciation(
        project.project_id,
        "en",
        "reinforced concrete",
        "/ˌriːɪnˈfɔːrst ˈkɑːnkriːt/",
        notation=PronunciationNotation.IPA,
    )
    track = service.create_track(revision.revision_id, words_per_minute=120)
    segments = service.list_segments(track.track_id)

    assert track.status is NarrationStatus.DRAFT
    assert len(segments) == 2
    assert segments[0].text == "Bridge supports transfer loads."
    assert segments[1].text == "Reinforced concrete is a common structural material."
    assert segments[0].timing_source == "estimated"
    assert any(
        item.code == "pronunciation_pending"
        for item in service.readiness(track.track_id)
    )
    snapshots = service.list_track_pronunciations(track.track_id)
    assert len(snapshots) == 1
    assert snapshots[0].source_entry_id == entry.entry_id
    assert snapshots[0].review_status is PronunciationReviewStatus.PENDING

    service.review_track_pronunciation(
        track.track_id,
        entry.entry_id,
        note="Checked against the approved pronunciation guide.",
    )
    service.set_status(track.track_id, NarrationStatus.IN_REVIEW)
    approved = service.set_status(
        track.track_id, NarrationStatus.APPROVED, note="Narration reviewed."
    )
    assert approved.status is NarrationStatus.APPROVED

    vtt = service.export_subtitles(track.track_id, subtitle_format="vtt")
    srt = service.export_subtitles(track.track_id, subtitle_format="srt")
    assert vtt.startswith("WEBVTT\n\n")
    assert " --> " in vtt
    assert "Reinforced concrete" in vtt
    assert srt.startswith("1\n")
    assert "00:00:" in srt
    assert service.history(track.track_id)[-1]["to_status"] == "approved"
    assert service.pronunciation_hints(track.track_id) == (
        ("reinforced concrete", "/ˌriːɪnˈfɔːrst ˈkɑːnkriːt/", "ipa"),
    )


def test_track_is_immutable_snapshot_of_revision_text(tmp_path):
    database = tmp_path / "snapshot.sqlite3"
    _, draft, revision = _approved_script(database)
    service = NarrationService(NarrationRepository(database))
    track = service.create_track(revision.revision_id)
    assert (
        service.list_segments(track.track_id)[0].text
        == "Bridge supports transfer loads."
    )
    with pytest.raises(ValueError, match="already exists"):
        service.create_track(revision.revision_id)
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE document_sections SET body = 'Changed after revision.' "
            "WHERE document_id = ?",
            (str(draft.document_id),),
        )
    assert (
        service.list_segments(track.track_id)[0].text
        == "Bridge supports transfer loads."
    )


def test_track_requires_currently_approved_script_revision(tmp_path):
    database = tmp_path / "approval.sqlite3"
    _, draft, revision = _approved_script(database)
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE script_drafts SET status = 'draft' WHERE script_id = ?",
            (str(draft.script_id),),
        )
    service = NarrationService(NarrationRepository(database))

    with pytest.raises(ValueError, match="approved script"):
        service.create_track(revision.revision_id)


def test_overlapping_timing_blocks_approval_and_can_be_corrected(tmp_path):
    database = tmp_path / "timing.sqlite3"
    _, _, revision = _approved_script(database)
    service = NarrationService(NarrationRepository(database))
    track = service.create_track(revision.revision_id)
    first, second = service.list_segments(track.track_id)
    service.set_status(track.track_id, NarrationStatus.IN_REVIEW)
    service.set_timing(second.segment_id, 0, 1000, note="Test overlap.")

    assert service.get_track(track.track_id).status is NarrationStatus.DRAFT
    assert any(
        item.code == "overlapping_timing" for item in service.readiness(track.track_id)
    )
    with pytest.raises(ValueError, match="readiness blockers"):
        service.set_status(track.track_id, NarrationStatus.IN_REVIEW)
        service.set_status(track.track_id, NarrationStatus.APPROVED)

    service.set_timing(second.segment_id, first.end_ms + 500, first.end_ms + 2500)
    service.set_status(track.track_id, NarrationStatus.IN_REVIEW)
    service.set_status(track.track_id, NarrationStatus.APPROVED)
    with pytest.raises(ValueError, match="immutable"):
        service.set_timing(first.segment_id, 0, 500)


def test_pronunciation_update_resets_human_review(tmp_path):
    database = tmp_path / "dictionary.sqlite3"
    project, _, _ = _approved_script(database)
    service = NarrationService(NarrationRepository(database))
    entry = service.add_pronunciation(project.project_id, "en", "BIM", "bee-eye-em")
    reviewed = service.review_pronunciation(entry.entry_id, note="Checked.")
    assert reviewed.review_status is PronunciationReviewStatus.REVIEWED
    updated = service.update_pronunciation(
        entry.entry_id, "bim", notation=PronunciationNotation.RESPELLING
    )
    assert updated.review_status is PronunciationReviewStatus.PENDING


def test_narration_cli_creates_and_lists_tracks(tmp_path, capsys):
    from wanger_academy_engine.cli import main

    database = tmp_path / "cli.sqlite3"
    project, _, revision = _approved_script(database)
    result = main(
        [
            "--database",
            str(database),
            "narration",
            "track",
            "create",
            str(revision.revision_id),
        ]
    )
    assert result == 0
    assert "Narration track created:" in capsys.readouterr().out

    result = main(
        [
            "--database",
            str(database),
            "narration",
            "track",
            "list",
            str(project.project_id),
        ]
    )
    assert result == 0
    assert "revision" in capsys.readouterr().out


class _FakeSpeechProvider:
    provider_id = "fake-tts"

    def __init__(self):
        self.requests = []

    def synthesize(self, request):
        self.requests.append(request)
        payload = ("WAV:" + request.text).encode("utf-8")
        return SpeechSynthesisResult(
            provider_id="fake-tts",
            model_id=request.voice,
            audio_bytes=payload,
            media_type="audio/wav",
            duration_ms=2400 + len(self.requests) * 100,
        )

    def list_voices(self, language):
        return ({"id": "fake-voice", "name": "Fake Voice", "locale": language},)


def test_tts_generates_track_audio_and_regenerates_one_segment(tmp_path, monkeypatch):
    from wanger_academy_engine import narration_audio

    database = tmp_path / "tts.sqlite3"
    project, _, revision = _approved_script(database)
    narration = NarrationService(NarrationRepository(database))
    track = narration.create_track(revision.revision_id)
    segments = narration.list_segments(track.track_id)
    files = FileStore(tmp_path / "managed")
    visuals = VisualPlanningService(VisualRepository(database))
    provider = _FakeSpeechProvider()
    monkeypatch.setattr(narration_audio, "_concat_wav", lambda parts: b"".join(parts))

    generated = synthesize_narration_track(
        narration=narration,
        provider=provider,
        files=files,
        visual_service=visuals,
        track_id=track.track_id,
        voice="fake-voice",
        speed=1.0,
        tone="warm",
    )

    assert generated["duration_ms"] == 5100
    assert generated["rights_status"] == "pending"
    assert len(provider.requests) == 2
    assert all(
        item.timing_source == "tts" for item in narration.list_segments(track.track_id)
    )
    assert any(
        item.code == "tts_timing_review" and item.severity == "blocker"
        for item in narration.readiness(track.track_id)
    )
    first_audio = latest_segment_audio(narration, track.track_id)[
        str(segments[0].segment_id)
    ]
    assert files.read(first_audio["path"]).startswith(b"WAV:")
    assert (
        latest_track_audio(narration, visuals, track)["asset_id"]
        == generated["asset_id"]
    )
    audio_asset = next(
        item
        for item in visuals.list_assets(project.project_id)
        if item.asset_id.hex == generated["asset_id"].replace("-", "")
    )
    assert audio_asset.asset_type is VisualAssetType.AUDIO

    with pytest.raises(ValueError, match="keep the existing voice"):
        synthesize_narration_track(
            narration=narration,
            provider=provider,
            files=files,
            visual_service=visuals,
            track_id=track.track_id,
            voice="fake-voice",
            speed=1.1,
            tone="energetic",
            segment_id=segments[0].segment_id,
        )
    regenerated = synthesize_narration_track(
        narration=narration,
        provider=provider,
        files=files,
        visual_service=visuals,
        track_id=track.track_id,
        voice="fake-voice",
        speed=1.0,
        tone="warm",
        segment_id=segments[0].segment_id,
    )
    assert len(provider.requests) == 3
    assert regenerated["asset_id"] != generated["asset_id"]
    latest = latest_segment_audio(narration, track.track_id)
    assert latest[str(segments[0].segment_id)]["speed"] == 1.0
    assert latest[str(segments[1].segment_id)]["speed"] == 1.0
    assert (
        latest_track_audio(narration, visuals, track)["asset_id"]
        == regenerated["asset_id"]
    )


def test_tts_generation_requires_full_track_before_partial_regeneration(tmp_path):
    database = tmp_path / "tts-partial.sqlite3"
    _, _, revision = _approved_script(database)
    narration = NarrationService(NarrationRepository(database))
    track = narration.create_track(revision.revision_id)
    segment = narration.list_segments(track.track_id)[0]
    with pytest.raises(ValueError, match="complete narration once"):
        synthesize_narration_track(
            narration=narration,
            provider=_FakeSpeechProvider(),
            files=FileStore(tmp_path / "managed"),
            visual_service=VisualPlanningService(VisualRepository(database)),
            track_id=track.track_id,
            voice="fake-voice",
            speed=1.0,
            tone="neutral",
            segment_id=segment.segment_id,
        )


def test_v19_database_migrates_narration_timing_without_data_loss(tmp_path):
    database = tmp_path / "v19-narration.sqlite3"
    _, _, revision = _approved_script(database)
    narration = NarrationService(NarrationRepository(database))
    track = narration.create_track(revision.revision_id)
    before = narration.list_segments(track.track_id)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP INDEX idx_narration_segments_order")
        connection.execute(
            "ALTER TABLE narration_segments RENAME TO narration_segments_v20"
        )
        connection.execute(
            """
            CREATE TABLE narration_segments (
                segment_id TEXT PRIMARY KEY,
                track_id TEXT NOT NULL,
                revision_section_id TEXT NOT NULL,
                section_key TEXT NOT NULL,
                title TEXT NOT NULL,
                text TEXT NOT NULL CHECK (length(trim(text)) > 0),
                position INTEGER NOT NULL CHECK (position >= 0),
                word_count INTEGER NOT NULL CHECK (word_count > 0),
                start_ms INTEGER NOT NULL CHECK (start_ms >= 0),
                end_ms INTEGER NOT NULL CHECK (end_ms > start_ms),
                timing_source TEXT NOT NULL CHECK (
                    timing_source IN ('estimated', 'manual')
                ),
                FOREIGN KEY (track_id)
                    REFERENCES narration_tracks(track_id) ON DELETE CASCADE,
                FOREIGN KEY (revision_section_id)
                    REFERENCES document_revision_sections(revision_section_id)
                    ON DELETE RESTRICT,
                UNIQUE (track_id, position)
            )
            """
        )
        connection.execute(
            """
            INSERT INTO narration_segments
            SELECT * FROM narration_segments_v20
            """
        )
        connection.execute("DROP TABLE narration_segments_v20")
        connection.execute(
            """
            CREATE INDEX idx_narration_segments_order
            ON narration_segments(track_id, position, segment_id)
            """
        )
        connection.execute("PRAGMA user_version = 19")

    from wanger_academy_engine.storage import initialize_database

    initialize_database(database)
    after = narration.list_segments(track.track_id)
    assert [(item.text, item.start_ms, item.end_ms) for item in after] == [
        (item.text, item.start_ms, item.end_ms) for item in before
    ]
    assert (
        narration.set_timing(
            after[0].segment_id,
            after[0].start_ms,
            after[0].end_ms,
            timing_source="tts",
        ).timing_source
        == "tts"
    )


def test_espeak_adapter_discovers_local_voices_and_generates_measured_wav(
    monkeypatch,
):
    import subprocess
    import wave

    calls = {"synthesis": None, "input": None}

    def fake_run(args, **kwargs):
        if "--voices=fa" in args:
            return subprocess.CompletedProcess(
                args,
                0,
                stdout=(
                    "Pty Language Age/Gender VoiceName File Other Languages\n"
                    " 5 fa M Persian fa\n"
                    " 5 en-us F English_US en-us\n"
                ),
                stderr="",
            )
        calls["synthesis"] = args
        calls["input"] = kwargs.get("input")
        output_path = os.path.join(kwargs["cwd"], args[args.index("-w") + 1])
        with wave.open(output_path, "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(22050)
            stream.writeframes(b"\x00\x00" * 2205)
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(
        "wanger_academy_engine.narration_providers.subprocess.run", fake_run
    )
    provider = EspeakNGProvider(binary="espeak-ng")
    voices = provider.list_voices("fa")
    assert [item["id"] for item in voices] == ["fa"]
    assert provider.list_voices("fa") == voices

    result = provider.synthesize(
        SpeechSynthesisRequest(
            track_id=__import__("uuid").uuid4(),
            language="fa",
            text="سلام به وانگر",
            voice="fa",
            speed=1.15,
            tone="warm",
        )
    )
    assert result.provider_id == "espeak-ng"
    assert result.media_type == "audio/wav"
    assert result.duration_ms == 100
    assert result.audio_bytes.startswith(b"RIFF")
    assert calls["input"] == "سلام به وانگر".encode()
    assert calls["synthesis"][calls["synthesis"].index("-s") + 1] == "150"
    assert calls["synthesis"][calls["synthesis"].index("-p") + 1] == "45"


def test_tts_web_api_lists_voices_generates_and_streams_audio(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from wanger_academy_engine import narration_audio
    from wanger_academy_engine.web import create_app

    database = tmp_path / "tts-web.sqlite3"
    _, _, revision = _approved_script(database)
    narration = NarrationService(NarrationRepository(database))
    track = narration.create_track(revision.revision_id)
    monkeypatch.setattr(narration_audio, "_concat_wav", lambda parts: b"".join(parts))
    app = create_app(database)
    app.state.tts_provider_factory = _FakeSpeechProvider
    client = TestClient(app)
    bootstrapped = client.post(
        "/api/auth/bootstrap",
        headers={"origin": "http://testserver"},
        json={
            "email": "tts-owner@example.test",
            "password": "correct horse battery staple",
        },
    )
    assert bootstrapped.status_code == 201

    voices = client.get(f"/api/narration/{track.track_id}/voices")
    assert voices.status_code == 200
    assert voices.json()["voices"][0]["id"] == "fake-voice"

    generated = client.post(
        f"/api/narration/{track.track_id}/synthesize",
        headers={"origin": "http://testserver"},
        json={"voice": "fake-voice", "speed": 1.0, "tone": "neutral"},
    )
    assert generated.status_code == 200
    result = generated.json()
    assert result["rights_status"] == "pending"
    visual_service = VisualPlanningService(VisualRepository(database))
    visual_service.set_rights(
        __import__("uuid").UUID(result["asset_id"]),
        RightsStatus.CLEARED,
        note="Reviewed local eSpeak NG voice license.",
    )
    assert client.get(result["audio_url"]).content.startswith(b"WAV:")
    assert client.get(
        f"/api/narration/{track.track_id}/segments/"
        f"{narration.list_segments(track.track_id)[0].segment_id}/audio"
    ).content.startswith(b"WAV:")
    workspace = client.get(f"/api/narration/{track.track_id}")
    assert workspace.status_code == 200
    assert workspace.json()["audio"]["asset_id"] == result["asset_id"]


def _wav_bytes(frame_count, sample_rate=22050):
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(sample_rate)
        stream.writeframes(b"\x00\x00" * frame_count)
    return output.getvalue()


def test_wav_segments_are_joined_without_reencoding():
    combined = _concat_wav([_wav_bytes(1000), _wav_bytes(2000)])
    with wave.open(io.BytesIO(combined), "rb") as stream:
        assert stream.getnframes() == 3000
        assert stream.getframerate() == 22050


def test_wav_assembly_rejects_incompatible_segment_formats():
    with pytest.raises(TTSSynthesisError, match="incompatible audio formats"):
        _concat_wav([_wav_bytes(1000), _wav_bytes(1000, sample_rate=16000)])
