"""Tests for Research Management domain, persistence, services, and CLI."""

import sqlite3
from datetime import UTC, date
from uuid import UUID, uuid4

import pytest

from wanger_academy_engine.cli import main
from wanger_academy_engine.models import (
    DocumentaryProject,
    ResearchSource,
    SourceRelevance,
    SourceType,
    normalize_doi,
)
from wanger_academy_engine.repositories import (
    DuplicateDOIError,
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.services import (
    ProjectService,
    ResearchProjectNotFoundError,
    ResearchService,
)
from wanger_academy_engine.storage import SCHEMA_VERSION, initialize_database


def make_source(**kwargs):
    values = {
        "title": "  Structural Design of Bridges ",
        "source_type": SourceType.BOOK,
        "authors": (" Ada Lovelace ", "Grace Hopper"),
        "publication_date": date(2020, 5, 1),
        "doi": "https://doi.org/10.1234/AbC.1",
        "url": "https://example.org/book",
        "language": "en",
    }
    values.update(kwargs)
    return ResearchSource(**values)


def test_doi_normalization_accepts_bare_and_url_forms():
    assert normalize_doi(" DOI:10.1234/AbC.1 ") == "10.1234/abc.1"
    assert normalize_doi("https://doi.org/10.1234/AbC.1") == "10.1234/abc.1"


@pytest.mark.parametrize("doi", ["", "not-a-doi", "10.12/invalid space"])
def test_doi_normalization_rejects_invalid_values(doi):
    with pytest.raises(ValueError):
        normalize_doi(doi)


def test_research_source_normalizes_and_validates_fields():
    source = make_source()
    assert source.title == "Structural Design of Bridges"
    assert source.authors == ("Ada Lovelace", "Grace Hopper")
    assert source.created_at.tzinfo is UTC


def test_research_source_rejects_invalid_url_and_language():
    with pytest.raises(ValueError, match="HTTP"):
        make_source(url="file:///tmp/source.pdf")
    with pytest.raises(ValueError, match="two-letter"):
        make_source(language="ENG")


def test_research_source_normalizes_blank_optional_metadata():
    source = make_source(doi="", url="  ", language=" ")
    assert source.doi is None
    assert source.url is None
    assert source.language is None


def test_schema_v3_migrates_to_v12_without_changing_existing_project(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    initialize_database(path)
    project = DocumentaryProject(title="Existing project")
    ProjectRepository(path).save(project)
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

        connection.execute("PRAGMA user_version = 3")
        connection.execute("DROP TABLE research_sources")
        connection.execute("DROP TABLE project_sources")
        connection.execute("DROP INDEX IF EXISTS idx_research_sources_doi")
        connection.execute("DROP INDEX IF EXISTS idx_research_sources_title")
        connection.execute("DROP INDEX IF EXISTS idx_research_sources_type")
        connection.execute("DROP INDEX IF EXISTS idx_project_sources_source")
    initialize_database(path)
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone()[0] == 19
    assert ProjectRepository(path).get_by_id(project.project_id) == project


def test_schema_v4_repository_round_trip_and_doi_uniqueness(tmp_path):
    repository = ResearchSourceRepository(tmp_path / "research.sqlite3")
    source = make_source()
    repository.save_source(source)
    assert repository.get_source(source.source_id) == source
    assert repository.find_by_doi("10.1234/abc.1") == source
    with pytest.raises(DuplicateDOIError):
        repository.save_source(make_source(source_id=uuid4(), doi="10.1234/ABC.1"))


def test_repository_update_preserves_original_creation_timestamp(tmp_path):
    repository = ResearchSourceRepository(tmp_path / "source-update.sqlite3")
    original = make_source()
    repository.save_source(original)
    replacement = ResearchSource(
        source_id=original.source_id,
        title="Updated title",
        source_type=original.source_type,
        created_at=original.created_at.replace(year=original.created_at.year - 1),
    )

    repository.save_source(replacement)

    stored = repository.get_source(original.source_id)
    assert stored is not None
    assert stored.title == "Updated title"
    assert stored.created_at == original.created_at


def test_research_search_matches_title_author_doi_and_url(tmp_path):
    repository = ResearchSourceRepository(tmp_path / "search.sqlite3")
    source = make_source()
    repository.save_source(source)
    assert repository.search_sources("structural") == (source,)
    assert repository.search_sources("Lovelace") == (source,)
    assert repository.search_sources("10.1234/abc") == (source,)
    assert repository.search_sources("example.org") == (source,)
    assert repository.search_sources(source_type=SourceType.BOOK) == (source,)


def test_source_can_attach_to_multiple_projects_and_detach_without_deleting(tmp_path):
    path = tmp_path / "associations.sqlite3"
    projects = ProjectRepository(path)
    research = ResearchSourceRepository(path)
    first = DocumentaryProject(title="Bridge documentary")
    second = DocumentaryProject(title="Tunnel documentary")
    projects.save(first)
    projects.save(second)
    source = make_source(doi=None)
    research.save_source(source)
    research.attach_to_project(
        first.project_id,
        source.source_id,
        relevance=SourceRelevance.PRIMARY,
        notes="Core design reference",
    )
    research.attach_to_project(second.project_id, source.source_id)
    assert len(research.list_for_project(first.project_id)) == 1
    assert len(research.list_for_project(second.project_id)) == 1
    assert research.detach_from_project(first.project_id, source.source_id)
    assert research.get_source(source.source_id) == source
    assert research.list_for_project(first.project_id) == ()


def test_project_delete_cascades_association_but_preserves_source(tmp_path):
    path = tmp_path / "cascade.sqlite3"
    project_repository = ProjectRepository(path)
    research = ResearchSourceRepository(path)
    project = DocumentaryProject(title="Bridge documentary")
    source = make_source(doi=None)
    project_repository.save(project)
    research.save_source(source)
    research.attach_to_project(project.project_id, source.source_id)
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            "DELETE FROM projects WHERE project_id = ?", (str(project.project_id),)
        )
    assert research.get_source(source.source_id) == source
    assert research.list_for_project(project.project_id) == ()


def test_service_maps_missing_project_to_domain_error(tmp_path):
    service = ResearchService(ResearchSourceRepository(tmp_path / "service.sqlite3"))
    source = make_source(doi=None)
    service.save_source(source)
    with pytest.raises(ResearchProjectNotFoundError):
        service.attach_source(uuid4(), source.source_id)


def test_cli_can_add_and_search_source(tmp_path, capsys):
    database = tmp_path / "cli.sqlite3"
    assert (
        main(
            [
                "--database",
                str(database),
                "research",
                "source",
                "add",
                "Bridge Engineering",
                "--type",
                "book",
                "--author",
                "A. Author",
                "--doi",
                "10.1234/bridge",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "Research source created" in output
    assert (
        main(["--database", str(database), "research", "source", "search", "Bridge"])
        == 0
    )
    assert "Bridge Engineering" in capsys.readouterr().out


def test_cli_database_schema_is_current(tmp_path):
    path = tmp_path / "schema.sqlite3"
    initialize_database(path)
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_cli_can_update_source_and_preserves_creation_timestamp(tmp_path, capsys):
    database = tmp_path / "update-source.sqlite3"
    assert (
        main(
            [
                "--database",
                str(database),
                "research",
                "source",
                "add",
                "Original title",
                "--type",
                "book",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    source_id = next(
        line.split(": ", 1)[1]
        for line in output.splitlines()
        if line.startswith("Source ID: ")
    )
    repository = ResearchSourceRepository(database)
    original = repository.get_source(UUID(source_id))
    assert original is not None

    assert (
        main(
            [
                "--database",
                str(database),
                "research",
                "source",
                "update",
                source_id,
                "--title",
                "Updated title",
                "--author",
                "New Author",
            ]
        )
        == 0
    )
    updated = repository.get_source(original.source_id)
    assert updated is not None
    assert updated.title == "Updated title"
    assert updated.authors == ("New Author",)
    assert updated.created_at == original.created_at
    assert updated.updated_at >= original.updated_at
    assert "Research source updated successfully." in capsys.readouterr().out


def test_project_archive_keeps_research_associations(tmp_path):
    path = tmp_path / "archive-association.sqlite3"
    projects = ProjectRepository(path)
    research = ResearchSourceRepository(path)
    project = DocumentaryProject(title="Archive-safe project")
    source = make_source(doi=None)
    projects.save(project)
    research.save_source(source)
    research.attach_to_project(project.project_id, source.source_id)

    ProjectService(projects).archive_project(project.project_id)

    assert len(research.list_for_project(project.project_id)) == 1
    assert research.get_source(source.source_id) == source
