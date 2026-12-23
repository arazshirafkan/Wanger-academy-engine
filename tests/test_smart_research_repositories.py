"""Persistence and review tests for smart research records."""

import json
import sqlite3
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest
from pypdf import PdfWriter

from wanger_academy_engine.claim_models import EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import ClaimService
from wanger_academy_engine.models import SourceType
from wanger_academy_engine.repositories import ResearchSourceRepository
from wanger_academy_engine.research_intake_models import ResearchReviewStatus
from wanger_academy_engine.research_intake_repositories import ResearchIntakeRepository
from wanger_academy_engine.research_intake_services import ResearchIntakeService
from wanger_academy_engine.smart_research import (
    CandidateClaim,
    CandidateEvidence,
    PotentialContradiction,
    ResearchRecommendation,
    SearchHit,
    SearchReport,
)
from wanger_academy_engine.smart_research_repositories import SmartResearchRepository


def _make_pdf(path, page_count):
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=72, height=72)
    with path.open("wb") as stream:
        writer.write(stream)


def test_search_runs_are_persisted_as_immutable_history(tmp_path):
    database = tmp_path / "search-history.sqlite3"
    repository = SmartResearchRepository(database)
    report = SearchReport(
        "bridge engineering",
        (
            SearchHit(
                "Bridge engineering research",
                "openalex",
                doi="10.1234/bridge",
                url="https://doi.org/10.1234/bridge",
                pdf_url="https://arxiv.org/pdf/2401.00001.pdf",
                publisher="ASCE",
                authors=("A. Author",),
                publication_date=date(2024, 1, 1),
                source_type=SourceType.JOURNAL_ARTICLE,
                cited_by_count=17,
            ),
        ),
        (),
        ("bridge engineering", "مهندسی پل"),
    )

    run_id = repository.save_search_report(report)
    runs = repository.list_search_runs()

    assert len(runs) == 1
    assert runs[0]["run_id"] == str(run_id)
    assert runs[0]["query"] == "bridge engineering"
    assert runs[0]["result_count"] == 1
    assert json.loads(runs[0]["query_variants_json"]) == [
        "bridge engineering",
        "مهندسی پل",
    ]
    with sqlite3.connect(database) as connection:
        result = connection.execute(
            """
            SELECT provider, doi, pdf_url, publisher, cited_by_count, quality_score
            FROM smart_research_results WHERE run_id = ?
            """,
            (str(run_id),),
        ).fetchone()
        assert result == (
            "openalex",
            "10.1234/bridge",
            "https://arxiv.org/pdf/2401.00001.pdf",
            "ASCE",
            17,
            86,
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE smart_research_runs SET query = 'changed' WHERE run_id = ?",
                (str(run_id),),
            )


def test_candidate_conflict_recommendation_persistence_and_review(tmp_path):
    database = tmp_path / "candidate-review.sqlite3"
    sources = ResearchSourceRepository(database)
    intakes = ResearchIntakeRepository(database)
    intake_service = ResearchIntakeService(sources, intakes, database)
    first_pdf = tmp_path / "first.pdf"
    second_pdf = tmp_path / "second.pdf"
    _make_pdf(first_pdf, 1)
    _make_pdf(second_pdf, 2)
    first_intake = intake_service.import_pdf(
        first_pdf, title="Bridge source one", url="https://example.org/one.pdf"
    )
    second_intake = intake_service.import_pdf(
        second_pdf, title="Bridge source two", url="https://example.org/two.pdf"
    )
    first = CandidateClaim(
        "The bridge has a maximum load capacity of 100 tons.",
        CandidateEvidence(
            1,
            0,
            55,
            "The bridge has a maximum load capacity of 100 tons.",
            str(first_intake.source_id),
            str(first_intake.intake_id),
        ),
    )
    second = CandidateClaim(
        "The bridge does not have a maximum load capacity of 100 tons.",
        CandidateEvidence(
            1,
            0,
            63,
            "The bridge does not have a maximum load capacity of 100 tons.",
            str(second_intake.source_id),
            str(second_intake.intake_id),
        ),
    )
    repository = SmartResearchRepository(database)

    candidate_ids = repository.save_candidate_claims([first, second])
    repeated_ids = repository.save_candidate_claims([first, second])
    conflicts = (
        PotentialContradiction(
            first, second, "similar statements have different explicit negation"
        ),
    )
    conflict_ids = repository.save_conflicts(conflicts, candidate_ids)
    recommendations = (
        ResearchRecommendation(
            "geotechnical investigation",
            "appears in evidence but not in the query",
            (1,),
            (str(first_intake.source_id),),
            (
                SearchHit(
                    "Recommended geotechnical study",
                    "crossref",
                    doi="10.1234/geotech",
                ),
            ),
        ),
    )
    recommendation_ids = repository.save_recommendations(
        "bridge foundations", recommendations
    )

    assert len(candidate_ids) == 2
    assert candidate_ids == repeated_ids
    assert len(conflict_ids) == 1
    assert len(recommendation_ids) == 1
    with pytest.raises(ValueError, match="source intake must be accepted"):
        repository.review_candidate(next(iter(candidate_ids.values())), "accept")
    now = datetime.now(UTC)
    intakes.review(first_intake.intake_id, ResearchReviewStatus.ACCEPTED, now)
    intakes.review(second_intake.intake_id, ResearchReviewStatus.ACCEPTED, now)
    for candidate_id in candidate_ids.values():
        assert repository.review_candidate(
            candidate_id, "accept", note="Reviewed passage"
        )
    assert repository.review_conflict(
        conflict_ids[0], "confirm", note="Independent source conflict"
    )
    assert repository.review_recommendation(recommendation_ids[0], "accept")
    assert not repository.review_candidate(uuid4(), "accept")
    with sqlite3.connect(database) as connection:
        statuses = connection.execute(
            "SELECT review_status FROM smart_research_candidates ORDER BY candidate_id"
        ).fetchall()
        event_count = connection.execute(
            "SELECT COUNT(*) FROM smart_research_review_events"
        ).fetchone()[0]
        stored_sources = connection.execute(
            """
            SELECT evidence_sources_json, suggested_sources_json
            FROM smart_research_recommendations
            WHERE recommendation_id = ?
            """,
            (str(recommendation_ids[0]),),
        ).fetchone()

    assert "accepted" in {row[0] for row in statuses}
    assert event_count == 4
    assert json.loads(stored_sources[0]) == [str(first_intake.source_id)]
    suggested_sources = json.loads(stored_sources[1])
    assert suggested_sources[0]["doi"] == "10.1234/geotech"

    listed_candidates = repository.list_candidates(review_status="accepted")
    listed_conflicts = repository.list_conflicts(review_status="confirmed")
    listed_recommendations = repository.list_recommendations(review_status="accepted")
    assert len(listed_candidates) == 2
    assert len(listed_conflicts) == 1
    assert len(listed_recommendations) == 1
    assert listed_recommendations[0]["suggested_source_count"] == 1

    accepted_candidate_id = next(iter(candidate_ids.values()))
    candidate = repository.get_candidate(accepted_candidate_id)
    assert candidate["source_title"] == "Bridge source one"
    assert candidate["intake_review_status"] == "accepted"
    assert "no semantic" in candidate["confidence_rationale"]
    conflict = repository.get_conflict(conflict_ids[0])
    assert conflict is not None
    assert conflict["first_statement"]
    recommendation = repository.get_recommendation(recommendation_ids[0])
    assert recommendation is not None
    assert recommendation["evidence_sources"] == [str(first_intake.source_id)]
    claim_service = ClaimService(ClaimRepository(database))
    canonical_claim = claim_service.create_claim(candidate["statement"])
    location = (
        f"page {candidate['page_number']}, "
        f"chars {candidate['start_offset']}-{candidate['end_offset']}"
    )
    claim_service.add_evidence_passage(
        canonical_claim.claim_id,
        UUID(candidate["source_id"]),
        relationship=EvidenceRelationship.SUPPORTS,
        location=location,
        excerpt_text=candidate["statement"][:500],
    )
    promoted_id = repository.mark_candidate_promoted(
        accepted_candidate_id, canonical_claim.claim_id
    )

    assert promoted_id == canonical_claim.claim_id
    assert repository.get_candidate(accepted_candidate_id)["canonical_claim_id"] == str(
        canonical_claim.claim_id
    )
    assert (
        repository.mark_candidate_promoted(
            accepted_candidate_id, canonical_claim.claim_id
        )
        == canonical_claim.claim_id
    )
    with sqlite3.connect(database) as connection:
        promotion_events = connection.execute(
            """
            SELECT COUNT(*) FROM smart_research_review_events
            WHERE entity_id = ? AND decision = 'promote'
            """,
            (str(accepted_candidate_id),),
        ).fetchone()[0]
    assert promotion_events == 1


def test_review_rejects_invalid_decisions_and_empty_notes(tmp_path):
    repository = SmartResearchRepository(tmp_path / "invalid-review.sqlite3")

    with pytest.raises(ValueError, match="decision must be one of"):
        repository.review_candidate(uuid4(), "maybe")
    with pytest.raises(ValueError, match="review note cannot be empty"):
        repository.review_recommendation(uuid4(), "accept", note=" ")


def test_candidate_promotion_requires_source_intake_to_remain_accepted(tmp_path):


    database = tmp_path / "promotion-review-gate.sqlite3"
    sources = ResearchSourceRepository(database)
    intakes = ResearchIntakeRepository(database)
    pdf_path = tmp_path / "source.pdf"
    _make_pdf(pdf_path, 1)
    intake = ResearchIntakeService(sources, intakes, database).import_pdf(pdf_path)
    repository = SmartResearchRepository(database)
    statement = "The bridge has a maximum load capacity of 100 tons."
    candidate = CandidateClaim(
        statement,
        CandidateEvidence(
            1,
            0,
            len(statement),
            statement,
            str(intake.source_id),
            str(intake.intake_id),
        ),
    )
    candidate_id = next(iter(repository.save_candidate_claims([candidate]).values()))
    intakes.review(intake.intake_id, ResearchReviewStatus.ACCEPTED, datetime.now(UTC))
    assert repository.review_candidate(candidate_id, "accept")
    intakes.review(intake.intake_id, ResearchReviewStatus.REJECTED, datetime.now(UTC))

    with pytest.raises(ValueError, match="source intake must remain accepted"):
        repository.mark_candidate_promoted(candidate_id, uuid4())
