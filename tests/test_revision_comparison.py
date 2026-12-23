import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from uuid import UUID

import pytest

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.citation_services import CitationService
from wanger_academy_engine.claim_models import Claim, EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import ClaimService
from wanger_academy_engine.cli import main
from wanger_academy_engine.models import SourceType
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.services import ProjectService, ResearchService


def _service(database):
    project = ProjectService(ProjectRepository(database)).create_project("Bridge film")
    claims = ClaimService(ClaimRepository(database))
    claim = claims.create_claim("Original claim wording")
    source = ResearchService(ResearchSourceRepository(database)).create_source(
        "Bridge handbook", SourceType.BOOK
    )
    claims.attach_evidence(
        claim.claim_id, source.source_id, relationship=EvidenceRelationship.SUPPORTS
    )
    service = CitationService(
        CitationRepository(database),
        ClaimRepository(database),
        ResearchSourceRepository(database),
    )
    return project, claim, claims, service


def test_revision_comparison_reports_metadata_sections_and_citations(tmp_path):
    database = tmp_path / "revision-diff.sqlite3"
    project, claim, claims, service = _service(database)
    document = service.create_document(project.project_id, "Draft", language="en")
    section = service.add_section(
        document.document_id,
        "intro",
        "Introduction",
        position=0,
        body="First body",
    )
    citation = service.attach(section.section_id, claim.claim_id, locator="p. 1")
    first = service.create_revision(document.document_id)

    service.update_document(document.document_id, title="Revised draft", language="fa")
    service.update_section(section.section_id, title="مقدمه", body="متن بازبینی‌شده")
    service.add_section(document.document_id, "conclusion", "Conclusion", position=1)
    claims.save_claim(
        Claim(
            claim_id=claim.claim_id,
            statement="Revised claim wording",
            context=claim.context,
            created_at=claim.created_at,
            updated_at=claim.updated_at,
        )
    )
    second = service.create_revision(document.document_id)

    changes = service.compare_revisions(first.revision_id, second.revision_id)
    assert [(item.entity, item.action, item.section_key) for item in changes] == [
        ("document", "changed", None),
        ("section", "added", "conclusion"),
        ("section", "changed", "intro"),
        ("citation", "changed", "intro"),
    ]
    assert changes[0].fields == ("title", "language")
    assert changes[2].fields == ("title", "body")
    assert changes[3].fields == ("claim_statement",)
    assert changes[1].item_key is None

    service.detach(citation.citation_id)
    third = service.create_revision(document.document_id)
    removed = service.compare_revisions(second.revision_id, third.revision_id)
    assert [(item.entity, item.action) for item in removed] == [("citation", "removed")]
    assert removed[0].item_key == str(citation.citation_id)


def test_revision_comparison_is_empty_for_identical_snapshots(tmp_path):
    database = tmp_path / "identical-revisions.sqlite3"
    project, _, _, service = _service(database)
    document = service.create_document(project.project_id, "Draft", language="en")
    first = service.create_revision(document.document_id)
    second = service.create_revision(document.document_id)

    assert service.compare_revisions(first.revision_id, second.revision_id) == ()


def test_revision_comparison_rejects_different_documents(tmp_path):
    database = tmp_path / "different-documents.sqlite3"
    project, _, _, service = _service(database)
    first_document = service.create_document(project.project_id, "One", language="en")
    second_document = service.create_document(project.project_id, "Two", language="en")
    first = service.create_revision(first_document.document_id)
    second = service.create_revision(second_document.document_id)

    with pytest.raises(ValueError, match="same document"):
        service.compare_revisions(first.revision_id, second.revision_id)


def _identifier(output, label):
    value = next(
        line.split(": ", 1)[1] for line in output.splitlines() if line.startswith(label)
    )
    return UUID(value)


def test_revision_cli_create_list_show_compare_and_updates(tmp_path, capsys):
    database = tmp_path / "revision-cli.sqlite3"
    project = ProjectService(ProjectRepository(database)).create_project("CLI film")
    common = ["--database", str(database)]

    document_args = common + [
        "document",
        "add",
        str(project.project_id),
        "Draft",
        "--language",
        "en",
    ]
    assert main(document_args) == 0
    document_id = _identifier(capsys.readouterr().out, "Document ID:")

    section_args = common + [
        "document",
        "section",
        "add",
        str(document_id),
        "intro",
        "Introduction",
        "--position",
        "0",
    ]
    assert main(section_args) == 0
    section_id = _identifier(capsys.readouterr().out, "Section ID:")

    update_section_args = common + [
        "document",
        "section",
        "update",
        str(section_id),
        "--body",
        "متن فارسی",
    ]
    assert main(update_section_args) == 0
    assert "Section updated successfully." in capsys.readouterr().out

    update_document_args = common + [
        "document",
        "update",
        str(document_id),
        "--title",
        "Revised",
    ]
    assert main(update_document_args) == 0
    assert "Document updated successfully." in capsys.readouterr().out

    first_args = common + [
        "document",
        "revision",
        "create",
        str(document_id),
        "--note",
        "First save",
    ]
    assert main(first_args) == 0
    first_id = _identifier(capsys.readouterr().out, "Revision ID:")

    second_args = common + ["document", "revision", "create", str(document_id)]
    assert main(second_args) == 0
    second_id = _identifier(capsys.readouterr().out, "Revision ID:")

    list_args = common + ["document", "revision", "list", str(document_id)]
    assert main(list_args) == 0
    assert "Revision 1:" in capsys.readouterr().out

    show_args = common + ["document", "revision", "show", str(first_id)]
    assert main(show_args) == 0
    shown = capsys.readouterr().out
    assert "First save" in shown
    assert "متن فارسی" in shown

    compare_args = common + [
        "document",
        "revision",
        "compare",
        str(first_id),
        str(second_id),
    ]
    assert main(compare_args) == 0
    assert capsys.readouterr().out == "No structural changes.\n"


def test_concurrent_revision_creation_allocates_unique_monotonic_numbers(tmp_path):
    database = tmp_path / "concurrent-revisions.sqlite3"
    project, _, _, service = _service(database)
    document = service.create_document(project.project_id, "Draft", language="en")

    with ThreadPoolExecutor(max_workers=8) as executor:
        revisions = list(
            executor.map(
                lambda _: service.create_revision(document.document_id), range(8)
            )
        )

    assert sorted(item.revision_number for item in revisions) == list(range(1, 9))
    assert len({item.revision_id for item in revisions}) == 8


def test_failed_revision_snapshot_rolls_back_header_and_number(tmp_path):
    database = tmp_path / "atomic-revision.sqlite3"
    project, _, _, service = _service(database)
    document = service.create_document(project.project_id, "Draft", language="en")
    service.add_section(document.document_id, "intro", "Introduction", position=0)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER reject_revision_section
            BEFORE INSERT ON document_revision_sections
            BEGIN
                SELECT RAISE(ABORT, 'forced snapshot failure');
            END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="forced snapshot failure"):
        service.create_revision(document.document_id)

    with sqlite3.connect(database) as connection:
        assert (
            connection.execute("SELECT count(*) FROM document_revisions").fetchone()[0]
            == 0
        )
        connection.execute("DROP TRIGGER reject_revision_section")

    revision = service.create_revision(document.document_id)
    assert revision.revision_number == 1
    assert len(revision.sections) == 1


def test_revision_preserves_evidence_and_bibliography_after_live_edits(tmp_path):
    database = tmp_path / "revision-evidence-snapshot.sqlite3"
    project, claim, claims, service = _service(database)
    sources = ResearchSourceRepository(database)
    source = sources.search_sources("Bridge handbook")[0]
    source = replace(
        source,
        authors=("نویسنده اول", "Second Author"),
        publisher="ناشر",
        publication_date=date(2024, 5, 1),
        doi="10.1234/snapshot",
        url="https://example.org/source",
        language="fa",
        abstract="چکیده فارسی",
    )
    sources.save_source(source)
    passage = next(
        item
        for item in claims.list_evidence_passages(claim.claim_id)
        if item.source_id == source.source_id
    )
    claims.attach_evidence(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.CONTRADICTS,
    )
    second_source = ResearchService(sources).create_source(
        "Bridge code standard", SourceType.BOOK
    )
    claims.attach_evidence(
        claim.claim_id,
        second_source.source_id,
        relationship=EvidenceRelationship.SUPPORTS,
    )

    document = service.create_document(
        project.project_id, "Evidence draft", language="en"
    )
    first_section = service.add_section(
        document.document_id, "intro", "Introduction", position=0
    )
    service.attach(first_section.section_id, claim.claim_id, locator="p. 10")
    second_section = service.add_section(
        document.document_id, "analysis", "Analysis", position=1
    )
    service.attach(second_section.section_id, claim.claim_id, locator="p. 20")
    revision = service.create_revision(document.document_id)

    assert revision.evidence_snapshot_version == 1
    assert len(revision.bibliography) == 2
    frozen_source = next(
        item for item in revision.bibliography if item.source_id == source.source_id
    )
    assert frozen_source.authors == ("نویسنده اول", "Second Author")
    assert frozen_source.publisher == "ناشر"
    assert frozen_source.publication_date == "2024-05-01"
    assert frozen_source.doi == "10.1234/snapshot"
    assert frozen_source.url == "https://example.org/source"
    assert frozen_source.language == "fa"
    assert frozen_source.abstract == "چکیده فارسی"
    assert {item.source_id for item in revision.bibliography} == {
        source.source_id,
        second_source.source_id,
    }
    first_citation_evidence = revision.sections[0].citations[0].evidence
    second_citation_evidence = revision.sections[1].citations[0].evidence
    assert len(first_citation_evidence) == 3
    assert len(second_citation_evidence) == 3
    assert {item.relationship for item in first_citation_evidence} == {
        "supports",
        "contradicts",
    }
    assert passage.evidence_id in {
        item.original_evidence_id for item in first_citation_evidence
    }
    assert all(
        item.revision_citation_evidence_id is not None
        for item in first_citation_evidence + second_citation_evidence
    )
    assert len(
        {item.revision_citation_evidence_id for item in first_citation_evidence}
    ) == len(first_citation_evidence)

    claims.update_evidence_passage(
        passage.evidence_id,
        relationship=EvidenceRelationship.CONTRADICTS,
        location="p. 999",
        excerpt_text="Changed live excerpt",
    )
    sources.save_source(replace(source, title="Edited live catalogue title"))
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            "DELETE FROM research_sources WHERE source_id = ?",
            (str(source.source_id),),
        )

    reread = service.get_revision(revision.revision_id)
    assert reread is not None
    assert reread.evidence_snapshot_version == 1
    assert len(reread.bibliography) == 2
    assert (
        next(
            item for item in reread.bibliography if item.source_id == source.source_id
        ).title
        == "Bridge handbook"
    )
    reread_source = next(
        item for item in reread.bibliography if item.source_id == source.source_id
    )
    assert reread_source.authors == ("نویسنده اول", "Second Author")
    assert reread_source.publisher == "ناشر"
    assert reread_source.publication_date == "2024-05-01"
    assert reread_source.doi == "10.1234/snapshot"
    assert reread_source.url == "https://example.org/source"
    assert reread_source.language == "fa"
    assert reread_source.abstract == "چکیده فارسی"
    assert reread_source.source_created_at == frozen_source.source_created_at
    assert reread_source.source_updated_at == frozen_source.source_updated_at
    reread_first = reread.sections[0].citations[0].evidence
    reread_second = reread.sections[1].citations[0].evidence
    assert len(reread_first) == 3
    assert len(reread_second) == 3
    assert reread_first[0].relationship == "supports"
    assert reread_first[0].location == ""
    assert reread_first[0].excerpt_text is None


def test_version_one_revision_distinguishes_genuinely_empty_evidence(tmp_path):
    database = tmp_path / "empty-evidence-snapshot.sqlite3"
    project, _, claims, service = _service(database)
    unsupported = claims.create_claim("A claim with no evidence passages")
    document = service.create_document(
        project.project_id, "Unreferenced draft", language="en"
    )
    section = service.add_section(document.document_id, "body", "Body", position=0)
    service.attach(section.section_id, unsupported.claim_id)
    revision = service.create_revision(document.document_id)

    assert revision.evidence_snapshot_version == 1
    assert revision.bibliography == ()
    assert revision.sections[0].citations[0].evidence == ()


def test_legacy_revision_remains_marked_unavailable_after_v10_migration(tmp_path):
    database = tmp_path / "legacy-revision-snapshot.sqlite3"
    project, claim, _, service = _service(database)
    document = service.create_document(
        project.project_id, "Legacy draft", language="en"
    )
    section = service.add_section(
        document.document_id, "intro", "Introduction", position=0
    )
    service.attach(section.section_id, claim.claim_id)
    revision = service.create_revision(document.document_id)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE IF EXISTS research_intakes")
        connection.execute("DROP TABLE revision_citation_evidence")
        connection.execute("DROP TABLE revision_bibliography_sources")
        connection.execute("DROP INDEX idx_revision_sections_revision_identity")
        connection.execute(
            "ALTER TABLE document_revisions DROP COLUMN evidence_snapshot_version"
        )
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

        connection.execute("PRAGMA user_version = 8")

    from wanger_academy_engine.storage import initialize_database

    initialize_database(database)
    migrated = service.get_revision(revision.revision_id)

    assert migrated is not None
    assert migrated.evidence_snapshot_version == 0
    assert migrated.bibliography == ()
    assert migrated.sections[0].citations[0].evidence == ()
