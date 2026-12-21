import sqlite3
from uuid import uuid4

import pytest

from wanger_academy_engine.citation_models import DocumentType
from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.citation_services import CitationService
from wanger_academy_engine.claim_models import EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import ClaimService
from wanger_academy_engine.models import SourceType
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.services import ProjectService, ResearchService
from wanger_academy_engine.storage import initialize_database


def _setup(database):
    project = ProjectService(ProjectRepository(database)).create_project(
        "Bridge documentary"
    )
    sources = ResearchService(ResearchSourceRepository(database))
    source = sources.create_source("Bridge Engineering Handbook", SourceType.BOOK)
    claims = ClaimService(ClaimRepository(database))
    claim = claims.create_claim("A bridge transfers loads to its supports.")
    claims.attach_evidence(
        claim.claim_id, source.source_id, relationship=EvidenceRelationship.SUPPORTS
    )
    service = CitationService(
        CitationRepository(database),
        ClaimRepository(database),
        ResearchSourceRepository(database),
    )
    return project, source, claim, service


def test_fresh_database_uses_schema_v7(tmp_path):
    database = tmp_path / "fresh.sqlite3"
    initialize_database(database)
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 7
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert {"content_documents", "document_sections", "citations"} <= tables


def test_document_sections_citations_bibliography_and_validation(tmp_path):
    database = tmp_path / "citations.sqlite3"
    project, source, claim, service = _setup(database)
    document = service.create_document(
        project.project_id, "Bridge script", language="en"
    )
    assert document.document_type is DocumentType.SCRIPT
    section = service.add_section(
        document.document_id, "intro", "Introduction", position=0
    )
    citation = service.attach(section.section_id, claim.claim_id, locator="paragraph 2")
    assert service.list_citations(section.section_id) == (citation,)
    assert service.bibliography(document.document_id) == (source,)
    assert service.validate(document.document_id) == ()


def test_claim_without_evidence_is_warning_and_not_in_bibliography(tmp_path):
    database = tmp_path / "warning.sqlite3"
    project, source, claim, service = _setup(database)
    claims = ClaimService(ClaimRepository(database))
    unsupported = claims.create_claim("An unreferenced proposition.")
    document = service.create_document(
        project.project_id, "Notes", language="fa", document_type=DocumentType.NOTES
    )
    section = service.add_section(document.document_id, "body", "Body", position=0)
    service.attach(section.section_id, unsupported.claim_id)
    findings = service.validate(document.document_id)
    assert [finding.code for finding in findings] == ["cited_claim_without_evidence"]
    assert service.bibliography(document.document_id) == ()


def test_empty_document_and_empty_section_findings(tmp_path):
    database = tmp_path / "empty.sqlite3"
    project, _, _, service = _setup(database)
    document = service.create_document(project.project_id, "Draft", language="en")
    assert service.validate(document.document_id)[0].code == "empty_document"
    service.add_section(document.document_id, "opening", "Opening", position=0)
    assert service.validate(document.document_id)[0].code == "empty_section"


def test_invalid_document_language_is_rejected():
    from wanger_academy_engine.citation_models import ContentDocument

    with pytest.raises(ValueError):
        ContentDocument(project_id=uuid4(), title="Draft", language="ENG")


def test_duplicate_citation_target_is_rejected(tmp_path):
    database = tmp_path / "duplicate.sqlite3"
    project, _, claim, service = _setup(database)
    document = service.create_document(project.project_id, "Draft", language="en")
    section = service.add_section(document.document_id, "body", "Body", position=0)
    service.attach(section.section_id, claim.claim_id, locator="p. 1")
    with pytest.raises(sqlite3.IntegrityError):
        service.attach(section.section_id, claim.claim_id, locator="p. 1")



def test_document_and_section_updates_preserve_stable_identity(tmp_path):
    database = tmp_path / "document-updates.sqlite3"
    project, _, _, service = _setup(database)
    document = service.create_document(
        project.project_id, "Bridge script", language="en"
    )
    first = service.add_section(
        document.document_id, "intro", "Introduction", position=0
    )
    second = service.add_section(
        document.document_id, "body", "Main body", position=1
    )

    updated_document = service.update_document(
        document.document_id,
        title="نسخه بازبینی‌شده",
        language="fa",
        document_type=DocumentType.NOTES,
    )
    updated_second = service.update_section(
        second.section_id,
        title="متن اصلی",
        body="این بخش شامل متن فارسی و English است.",
        position=0,
    )

    assert updated_document.document_id == document.document_id
    assert updated_document.created_at == document.created_at
    assert updated_document.title == "نسخه بازبینی‌شده"
    assert updated_document.language == "fa"
    assert updated_document.document_type is DocumentType.NOTES
    assert updated_second.section_id == second.section_id
    assert updated_second.created_at == second.created_at
    assert updated_second.body == "این بخش شامل متن فارسی و English است."
    assert updated_second.position == 0
    section_ids = [
        item.section_id for item in service.list_sections(document.document_id)
    ]
    assert section_ids == [
        second.section_id,
        first.section_id,
    ]


def test_section_update_rejects_position_outside_existing_slots(tmp_path):
    database = tmp_path / "invalid-section-position.sqlite3"
    project, _, _, service = _setup(database)
    document = service.create_document(project.project_id, "Draft", language="en")
    section = service.add_section(
        document.document_id, "intro", "Introduction", position=0
    )

    with pytest.raises(ValueError, match="position"):
        service.update_section(section.section_id, position=1)
