"""Tests for revision-bound narration, pronunciation review, and subtitles."""

import pytest

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.claim_models import EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import ClaimService
from wanger_academy_engine.models import SourceType
from wanger_academy_engine.narration_models import (
    NarrationStatus,
    PronunciationNotation,
    PronunciationReviewStatus,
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
