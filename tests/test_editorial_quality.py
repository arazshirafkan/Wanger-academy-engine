import pytest

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.citation_services import CitationService
from wanger_academy_engine.claim_models import EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import ClaimService
from wanger_academy_engine.models import SourceType
from wanger_academy_engine.quality_services import EditorialQualityService
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.services import ProjectService, ResearchService


def _document(database, language="en", body="A bridge transfers loads safely."):
    project = ProjectService(ProjectRepository(database)).create_project("Bridge film")
    source = ResearchService(ResearchSourceRepository(database)).create_source(
        "Bridge engineering handbook", SourceType.BOOK
    )
    claims = ClaimService(ClaimRepository(database))
    claim = claims.create_claim("A bridge transfers loads to its supports.")
    claims.attach_evidence(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.SUPPORTS,
        location="page 12",
    )
    citations = CitationService(
        CitationRepository(database),
        ClaimRepository(database),
        ResearchSourceRepository(database),
    )
    document = citations.create_document(
        project.project_id, f"Bridge script {language}", language=language
    )
    section = citations.add_section(
        document.document_id, "opening", "Opening", position=0
    )
    citations.attach(section.section_id, claim.claim_id, locator="page 12")
    citations.update_section(section.section_id, body=body)
    revision = citations.create_revision(document.document_id)
    return project, claim, citations, revision


def test_quality_review_reports_evidence_and_duration_from_immutable_revision(tmp_path):
    database = tmp_path / "quality.sqlite3"
    _, _, _, revision = _document(
        database, body="A bridge transfers loads safely. The deck transfers loads."
    )
    report = EditorialQualityService(CitationRepository(database)).review(
        revision.revision_id, words_per_minute=100
    )
    assert report.word_count == 9
    assert report.words_per_minute == 100
    assert report.estimated_minutes == pytest.approx(0.09)
    assert not any(item.severity == "blocker" for item in report.findings)
    assert "narration_duration_estimate" in {item.code for item in report.findings}


def test_quality_review_flags_unsupported_claims(tmp_path):
    database = tmp_path / "evidence.sqlite3"
    project, _, citations, _ = _document(database)
    unsupported = ClaimService(ClaimRepository(database)).create_claim(
        "An unsupported engineering proposition."
    )
    doc = citations.create_document(project.project_id, "Unsupported", language="en")
    section = citations.add_section(doc.document_id, "claim", "Claim", position=0)
    citations.attach(section.section_id, unsupported.claim_id)
    citations.update_section(section.section_id, body="This claim has no evidence.")
    missing = citations.create_revision(doc.document_id)
    report = EditorialQualityService(CitationRepository(database)).review(
        missing.revision_id
    )
    assert "cited_claim_without_evidence" in {item.code for item in report.findings}


def test_quality_review_detects_repetition_and_supplied_term_variants(tmp_path):
    database = tmp_path / "repetition.sqlite3"
    body = (
        "Reinforced concrete carries loads through its connected structural members. "
        "Reinforced concrete carries loads through its connected structural members. "
        "Reinforced-concrete carries loads through its connected structural members."
    )
    _, _, _, revision = _document(database, body=body)
    report = EditorialQualityService(CitationRepository(database)).review(
        revision.revision_id,
        term_variant_groups=(("reinforced concrete", "reinforced-concrete"),),
    )
    codes = {item.code for item in report.findings}
    assert "terminology_inconsistent" in codes
    assert "repeated_sentence" in codes


def test_bilingual_comparison_checks_section_parity(tmp_path):
    database = tmp_path / "bilingual.sqlite3"
    project, _, citations, english = _document(database, "en")
    persian = citations.create_document(
        project.project_id, "Bridge script fa", language="fa"
    )
    citations.add_section(
        persian.document_id, "closing", "پایان", position=0, body="متن فارسی."
    )
    persian_revision = citations.create_revision(persian.document_id)
    report = EditorialQualityService(CitationRepository(database)).review(
        english.revision_id, compared_revision_id=persian_revision.revision_id
    )
    assert "bilingual_section_missing" in {item.code for item in report.findings}


def test_quality_review_rejects_invalid_wpm_and_same_language_comparison(tmp_path):
    database = tmp_path / "validation.sqlite3"
    project, _, citations, english = _document(database, "en")
    other = citations.create_document(
        project.project_id, "Other English", language="en"
    )
    citations.add_section(
        other.document_id, "opening", "Opening", position=0, body="Text."
    )
    other_revision = citations.create_revision(other.document_id)
    service = EditorialQualityService(CitationRepository(database))
    with pytest.raises(ValueError, match="words_per_minute"):
        service.review(english.revision_id, words_per_minute=10)
    with pytest.raises(ValueError, match="different languages"):
        service.review(
            english.revision_id, compared_revision_id=other_revision.revision_id
        )


def test_quality_review_rejects_invalid_term_variant_group(tmp_path):
    database = tmp_path / "terms.sqlite3"
    _, _, _, revision = _document(database)
    with pytest.raises(ValueError, match="at least two terms"):
        EditorialQualityService(CitationRepository(database)).review(
            revision.revision_id, term_variant_groups=(("only-one",),)
        )



def test_quality_review_uses_revision_evidence_snapshot(tmp_path):
    database = tmp_path / "snapshot.sqlite3"
    _, claim, citations, original_revision = _document(database)
    claims = ClaimRepository(database)
    passage = claims.list_evidence(claim.claim_id)[0]
    claims.update_evidence_passage(
        passage.evidence_id, relationship=EvidenceRelationship.CONTRADICTS
    )
    changed_revision = citations.create_revision(original_revision.document_id)
    service = EditorialQualityService(CitationRepository(database))

    original_report = service.review(original_revision.revision_id)
    changed_report = service.review(changed_revision.revision_id)

    assert "contradicting_evidence" not in {
        item.code for item in original_report.findings
    }
    assert "contradicting_evidence" in {
        item.code for item in changed_report.findings
    }
    assert "no_supporting_passage" in {
        item.code for item in changed_report.findings
    }
