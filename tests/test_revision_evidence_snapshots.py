import sqlite3
from dataclasses import replace
from datetime import date
from pathlib import Path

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


def _fixture(database: Path):
    project = ProjectService(ProjectRepository(database)).create_project(
        "Snapshot test"
    )
    sources = ResearchService(ResearchSourceRepository(database))
    source = sources.create_source(
        "منبع مهندسی پل",
        SourceType.BOOK,
        authors=("نویسنده اول", "Second Author"),
        publisher="ناشر",
        publication_date=date(2024, 5, 1),
        doi="10.1234/snapshot",
        url="https://example.org/source",
        language="fa",
        abstract="چکیده فارسی",
    )
    claims = ClaimService(ClaimRepository(database))
    claim = claims.create_claim("A bridge transfers loads to supports.")
    first = claims.add_evidence_passage(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.SUPPORTS,
        location="صفحه ۱۲",
        excerpt_text="متن شاهد اول",
        notes="یادداشت اول",
    )
    second = claims.add_evidence_passage(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.CONTRADICTS,
        location="Table 4",
        excerpt_text="Second evidence excerpt",
    )
    documents = CitationService(
        CitationRepository(database),
        ClaimRepository(database),
        ResearchSourceRepository(database),
    )
    document = documents.create_document(project.project_id, "Draft", language="en")
    section_a = documents.add_section(
        document.document_id, "intro", "Introduction", position=0
    )
    section_b = documents.add_section(
        document.document_id, "body", "Main body", position=1
    )
    documents.attach(section_a.section_id, claim.claim_id, locator="paragraph 1")
    documents.attach(section_b.section_id, claim.claim_id, locator="paragraph 4")
    return sources, claims, source, first, second, documents, document


def test_revision_freezes_repeated_citation_evidence_and_deduplicates_sources(tmp_path):
    database = tmp_path / "revision-evidence.sqlite3"
    _sources, _claims, source, first, second, documents, document = _fixture(database)

    revision = documents.create_revision(document.document_id)

    assert revision.evidence_snapshot_version == 1
    assert len(revision.bibliography_sources) == 1
    bibliography = revision.bibliography_sources[0]
    assert bibliography.source_id == source.source_id
    assert bibliography.authors == ("نویسنده اول", "Second Author")
    assert bibliography.abstract == "چکیده فارسی"
    assert bibliography.doi == "10.1234/snapshot"
    citations = [
        citation for section in revision.sections for citation in section.citations
    ]
    assert len(citations) == 2
    assert [len(citation.evidence) for citation in citations] == [2, 2]
    assert {
        evidence.original_evidence_id
        for citation in citations
        for evidence in citation.evidence
    } == {first.evidence_id, second.evidence_id}


def test_revision_snapshots_survive_live_source_and_passage_mutations(tmp_path):
    database = tmp_path / "revision-stability.sqlite3"
    sources, claims, source, first, second, documents, document = _fixture(database)
    revision = documents.create_revision(document.document_id)

    claims.update_evidence_passage(
        first.evidence_id,
        relationship=EvidenceRelationship.CONTEXTUALIZES,
        excerpt_text="Changed live excerpt",
    )
    sources.save_source(replace(source, title="Changed live source title"))
    with sqlite3.connect(database) as connection:
        connection.execute(
            "DELETE FROM research_sources WHERE source_id = ?", (str(source.source_id),)
        )

    historical = documents.get_revision(revision.revision_id)
    assert historical is not None
    assert historical.bibliography_sources[0].title == "منبع مهندسی پل"
    historical_evidence = [
        evidence
        for section in historical.sections
        for citation in section.citations
        for evidence in citation.evidence
    ]
    assert len(historical_evidence) == 4
    assert all(
        evidence.original_evidence_id in {first.evidence_id, second.evidence_id}
        for evidence in historical_evidence
    )
    assert (
        next(
            evidence
            for evidence in historical_evidence
            if evidence.original_evidence_id == first.evidence_id
        ).excerpt_text
        == "متن شاهد اول"
    )



def test_v8_revision_migrates_as_legacy_without_backfilling_live_evidence(tmp_path):
    database = tmp_path / "legacy-revision.sqlite3"
    _, _, _, _, _, documents, document = _fixture(database)
    revision = documents.create_revision(document.document_id)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE revision_citation_evidence")
        connection.execute("DROP TABLE revision_bibliography_sources")
        connection.execute("DROP INDEX idx_revision_sections_composite_owner")
        connection.execute(
            "ALTER TABLE document_revisions DROP COLUMN evidence_snapshot_version"
        )
        connection.execute("PRAGMA user_version = 8")

    initialize_database(database)
    legacy = documents.get_revision(revision.revision_id)

    assert legacy is not None
    assert legacy.evidence_snapshot_version == 0
    assert legacy.bibliography_sources == ()
    assert all(
        citation.evidence == ()
        for section in legacy.sections
        for citation in section.citations
    )

    current = documents.create_revision(document.document_id)
    assert current.evidence_snapshot_version == 1
    assert len(current.bibliography_sources) == 1
