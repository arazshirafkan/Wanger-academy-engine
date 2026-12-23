"""Tests for Claim Management domain, persistence, services, migration, and CLI."""

import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from wanger_academy_engine.claim_models import (
    Claim,
    ClaimEvidence,
    EvidenceRelationship,
    EvidenceSummary,
    summarize_evidence,
)
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import (
    ClaimNotFoundError,
    ClaimProjectNotFoundError,
    ClaimService,
    ClaimSourceNotFoundError,
)
from wanger_academy_engine.cli import main
from wanger_academy_engine.models import ResearchSource, SourceType
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.services import ProjectService, ResearchService
from wanger_academy_engine.storage import SCHEMA_VERSION, initialize_database


def make_source():
    return ResearchSource(title="Evidence source", source_type=SourceType.BOOK)


def test_claim_normalizes_text_and_timestamps_to_utc():
    claim = Claim(
        statement="  Concrete reaches specified strength  ",
        context="  Standard curing  ",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 2, tzinfo=UTC),
    )
    assert claim.statement == "Concrete reaches specified strength"
    assert claim.context == "Standard curing"
    assert claim.created_at.tzinfo is UTC


@pytest.mark.parametrize("statement", ["", "   "])
def test_claim_rejects_empty_statement(statement):
    with pytest.raises(ValueError, match="statement"):
        Claim(statement=statement)


def test_claim_rejects_naive_or_reversed_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        Claim(statement="Claim", created_at=datetime(2024, 1, 1))
    with pytest.raises(ValueError, match="earlier"):
        Claim(
            statement="Claim",
            created_at=datetime(2024, 1, 2, tzinfo=UTC),
            updated_at=datetime(2024, 1, 1, tzinfo=UTC),
        )


@pytest.mark.parametrize(
    ("relationships", "expected"),
    [
        ([], EvidenceSummary.INSUFFICIENT),
        ([EvidenceRelationship.CONTEXTUALIZES], EvidenceSummary.INSUFFICIENT),
        ([EvidenceRelationship.SUPPORTS], EvidenceSummary.SUPPORTED),
        ([EvidenceRelationship.CONTRADICTS], EvidenceSummary.CONTRADICTED),
        (
            [EvidenceRelationship.SUPPORTS, EvidenceRelationship.CONTRADICTS],
            EvidenceSummary.MIXED,
        ),
        (
            [
                EvidenceRelationship.SUPPORTS,
                EvidenceRelationship.CONTEXTUALIZES,
            ],
            EvidenceSummary.SUPPORTED,
        ),
    ],
)
def test_evidence_summary_truth_table(relationships, expected):
    claim_id = uuid4()
    items = [
        ClaimEvidence(
            claim_id=claim_id,
            source_id=uuid4(),
            relationship=relationship,
        )
        for relationship in relationships
    ]
    assert summarize_evidence(items) is expected


def test_schema_v4_migrates_to_v12_and_preserves_existing_records(tmp_path):
    path = tmp_path / "legacy-v4.sqlite3"
    project_repository = ProjectRepository(path)
    project = ProjectService(project_repository).create_project("Existing project")
    source_repository = ResearchSourceRepository(path)
    source = make_source()
    source_repository.save_source(source)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE IF EXISTS research_intakes")
        connection.execute("DROP TABLE revision_citation_evidence")
        connection.execute("DROP TABLE revision_bibliography_sources")
        connection.execute("DROP INDEX idx_revision_sections_revision_identity")
        connection.execute(
            "ALTER TABLE document_revisions DROP COLUMN evidence_snapshot_version"
        )
        connection.execute("DROP TABLE document_revision_citations")
        connection.execute("DROP TABLE document_revision_sections")
        connection.execute("DROP TABLE document_revisions")
        connection.execute("DROP TABLE citations")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.execute("DROP TABLE document_sections")
        connection.execute("DROP TABLE content_documents")
        connection.execute("DROP TABLE claim_evidence_passages")
        connection.execute("DROP TABLE project_claims")
        connection.execute("DROP TABLE claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
                for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")

        connection.execute("PRAGMA user_version = 4")
    initialize_database(path)
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 19
        assert (
            connection.execute(
                "SELECT title FROM projects WHERE project_id = ?",
                (str(project.project_id),),
            ).fetchone()[0]
            == "Existing project"
        )
        assert (
            connection.execute(
                "SELECT title FROM research_sources WHERE source_id = ?",
                (str(source.source_id),),
            ).fetchone()[0]
            == "Evidence source"
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    assert SCHEMA_VERSION == 19


def test_claim_repository_round_trip_search_and_timestamp_preservation(tmp_path):
    repository = ClaimRepository(tmp_path / "claims.sqlite3")
    created = Claim(
        statement="A bridge has a natural frequency",
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 2, tzinfo=UTC),
    )
    repository.save(created)
    changed = Claim(
        claim_id=created.claim_id,
        statement="A bridge has several natural frequencies",
        context="Depending on its mode shape",
        created_at=datetime(2020, 1, 1, tzinfo=UTC),
        updated_at=datetime(2024, 1, 3, tzinfo=UTC),
    )
    repository.save(changed)
    stored = repository.get(created.claim_id)
    assert stored is not None
    assert stored.statement == changed.statement
    assert stored.created_at == created.created_at
    assert repository.search("mode shape") == (stored,)


def test_evidence_and_project_associations_are_reusable_and_detachable(tmp_path):
    path = tmp_path / "relationships.sqlite3"
    projects = ProjectService(ProjectRepository(path))
    project = projects.create_project("Documentary")
    research = ResearchService(ResearchSourceRepository(path))
    source = research.create_source("A source", SourceType.BOOK)
    claims = ClaimService(ClaimRepository(path))
    claim = claims.create_claim("The structure responds dynamically")
    evidence = claims.attach_evidence(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.SUPPORTS,
        location="p. 12, section 3",
        notes="Relevant experimental result",
    )
    assert evidence.location == "p. 12, section 3"
    assert claims.evidence_summary(claim.claim_id) is EvidenceSummary.SUPPORTED
    association = claims.attach_to_project(project.project_id, claim.claim_id)
    assert association.claim_id == claim.claim_id
    assert claims.list_for_project(project.project_id) == (association,)
    assert claims.detach_from_project(project.project_id, claim.claim_id)
    assert claims.get_claim(claim.claim_id) == claim
    assert claims.detach_evidence_passage(evidence.evidence_id)
    assert claims.evidence_summary(claim.claim_id) is EvidenceSummary.INSUFFICIENT


def test_missing_claim_source_and_project_are_reported(tmp_path):
    claims = ClaimService(ClaimRepository(tmp_path / "missing.sqlite3"))
    claim = claims.create_claim("A testable proposition")
    with pytest.raises(ClaimSourceNotFoundError):
        claims.attach_evidence(
            claim.claim_id, uuid4(), relationship=EvidenceRelationship.SUPPORTS
        )
    with pytest.raises(ClaimProjectNotFoundError):
        claims.attach_to_project(uuid4(), uuid4())
    project_repository = ProjectRepository(tmp_path / "missing.sqlite3")
    project = ProjectService(project_repository).create_project("Existing project")
    with pytest.raises(ClaimNotFoundError):
        claims.attach_to_project(project.project_id, uuid4())
    with pytest.raises(ClaimProjectNotFoundError):
        claims.attach_to_project(uuid4(), claim.claim_id)
    with pytest.raises(ClaimNotFoundError):
        claims.evidence_summary(uuid4())


def test_cli_creates_claim_and_displays_derived_summary(tmp_path, capsys):
    database = tmp_path / "cli.sqlite3"
    assert (
        main(
            [
                "--database",
                str(database),
                "claim",
                "add",
                "A testable claim",
                "--context",
                "Bounded context",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    claim_id = output.split("Claim ID: ", 1)[1].splitlines()[0]
    assert main(["--database", str(database), "claim", "show", claim_id]) == 0
    shown = capsys.readouterr().out
    assert "Statement: A testable claim" in shown
    assert "Evidence Summary: insufficient" in shown


def test_cli_rejects_invalid_relationship_before_database_access(tmp_path):
    database = tmp_path / "must-not-exist.sqlite3"
    with pytest.raises(SystemExit) as result:
        main(
            [
                "--database",
                str(database),
                "claim",
                "evidence",
                "attach",
                str(uuid4()),
                str(uuid4()),
                "--relationship",
                "proves",
            ]
        )
    assert result.value.code == 2
    assert not database.exists()


def test_deleting_project_preserves_claim_and_source_records(tmp_path):
    path = tmp_path / "delete-project.sqlite3"
    project_repository = ProjectRepository(path)
    project = ProjectService(project_repository).create_project("Temporary")
    source_repository = ResearchSourceRepository(path)
    source = make_source()
    source_repository.save_source(source)
    claim_repository = ClaimRepository(path)
    claim = Claim(statement="Reusable claim")
    claim_repository.save(claim)
    claim_repository.attach_to_project(project.project_id, claim.claim_id)
    claim_repository.attach_evidence(
        claim.claim_id, source.source_id, relationship=EvidenceRelationship.SUPPORTS
    )
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            "DELETE FROM projects WHERE project_id = ?",
            (str(project.project_id),),
        )
    assert claim_repository.get(claim.claim_id) is not None
    assert source_repository.get_source(source.source_id) is not None
    assert claim_repository.list_for_project(project.project_id) == ()


def test_multiple_evidence_passages_same_source_are_independent(tmp_path):
    path = tmp_path / "multiple-passages.sqlite3"
    source = make_source()
    ResearchSourceRepository(path).save_source(source)
    claims = ClaimService(ClaimRepository(path))
    claim = claims.create_claim("A proposition with mixed evidence")
    first = claims.add_evidence_passage(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.SUPPORTS,
        location="p. 10",
        excerpt_text="A short supporting excerpt",
    )
    second = claims.add_evidence_passage(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.CONTRADICTS,
        location="p. 22",
        notes="A contradictory observation",
    )
    assert first.evidence_id != second.evidence_id
    assert claims.list_evidence_passages(claim.claim_id, limit=10) == (first, second)
    assert claims.evidence_summary(claim.claim_id) is EvidenceSummary.MIXED

    updated = claims.update_evidence_passage(
        first.evidence_id,
        relationship=EvidenceRelationship.CONTEXTUALIZES,
        excerpt_text=None,
    )
    assert updated.evidence_id == first.evidence_id
    assert updated.added_at == first.added_at
    assert updated.updated_at > first.updated_at
    assert updated.excerpt_text is None
    assert claims.evidence_summary(claim.claim_id) is EvidenceSummary.CONTRADICTED

    assert claims.detach_evidence_passage(first.evidence_id)
    remaining = claims.list_evidence_passages(claim.claim_id, limit=10)
    assert remaining == (second,)
    assert claims.get_evidence_passage(first.evidence_id) is None


def test_evidence_passage_pagination_and_source_lookup(tmp_path):
    path = tmp_path / "passage-pagination.sqlite3"
    source = make_source()
    ResearchSourceRepository(path).save_source(source)
    claims = ClaimService(ClaimRepository(path))
    claim = claims.create_claim("Pagination proposition")
    created = [
        claims.add_evidence_passage(
            claim.claim_id,
            source.source_id,
            relationship=EvidenceRelationship.SUPPORTS,
            location=f"p. {index}",
        )
        for index in range(3)
    ]
    assert claims.list_evidence_passages(claim.claim_id, limit=2, offset=0) == tuple(
        created[:2]
    )
    assert claims.list_evidence_passages(claim.claim_id, limit=2, offset=2) == tuple(
        created[2:]
    )
    assert claims.list_evidence_passages_for_source(
        source.source_id, limit=10
    ) == tuple(created)


def test_evidence_excerpt_limit_and_location_normalization():
    from wanger_academy_engine.claim_models import EvidencePassage

    passage = EvidencePassage(
        claim_id=uuid4(),
        source_id=uuid4(),
        relationship=EvidenceRelationship.SUPPORTS,
        location="  p. 2  ",
    )
    assert passage.location == "p. 2"
    with pytest.raises(ValueError, match="500"):
        EvidencePassage(
            claim_id=uuid4(),
            source_id=uuid4(),
            relationship=EvidenceRelationship.SUPPORTS,
            excerpt_text="x" * 501,
        )


def test_cli_add_show_update_and_detach_evidence_passage(tmp_path, capsys):
    path = tmp_path / "passage-cli.sqlite3"
    source = make_source()
    ResearchSourceRepository(path).save_source(source)
    claim = ClaimService(ClaimRepository(path)).create_claim("CLI proposition")

    assert (
        main(
            [
                "--database",
                str(path),
                "claim",
                "evidence",
                "add",
                str(claim.claim_id),
                str(source.source_id),
                "--relationship",
                "supports",
                "--location",
                "p. 4",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    evidence_id = output.split("Evidence ID: ", 1)[1].splitlines()[0]

    assert (
        main(["--database", str(path), "claim", "evidence", "show", evidence_id]) == 0
    )
    assert "Location: p. 4" in capsys.readouterr().out

    assert (
        main(
            [
                "--database",
                str(path),
                "claim",
                "evidence",
                "update",
                evidence_id,
                "--clear-location",
                "--notes",
                "Reviewed",
            ]
        )
        == 0
    )
    assert "updated successfully" in capsys.readouterr().out

    assert (
        main(["--database", str(path), "claim", "evidence", "detach", evidence_id]) == 0
    )
    assert "detached successfully" in capsys.readouterr().out
