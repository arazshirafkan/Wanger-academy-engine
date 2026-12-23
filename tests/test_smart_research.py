"""Tests for provider-neutral smart research discovery and analysis."""

import json
import sqlite3
from datetime import date

import pytest
from pypdf import PdfWriter

from wanger_academy_engine.models import DocumentaryProject, SourceType
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.research_intake_repositories import ResearchIntakeRepository
from wanger_academy_engine.research_intake_services import ResearchIntakeService
from wanger_academy_engine.smart_research import (
    CandidateClaim,
    CandidateEvidence,
    CrossrefSearchProvider,
    OpenAlexSearchProvider,
    SearchHit,
    SearchProviderError,
    SearchReport,
    SmartResearchService,
    assess_source_quality,
    build_bilingual_query_variants,
    detect_potential_contradictions,
    extract_candidate_claims,
    recommend_complementary_topics,
)
from wanger_academy_engine.storage import SCHEMA_VERSION, initialize_database


def test_source_quality_assessment_exposes_metadata_signals_not_certainty():
    complete = SearchHit(
        title="Bridge engineering paper",
        provider="crossref",
        doi="10.1234/bridge",
        url="https://doi.org/10.1234/bridge",
        pdf_url="https://arxiv.org/pdf/2401.00001.pdf",
        publisher="ASCE",
        authors=("A. Author",),
        publication_date=date(2024, 1, 1),
        source_type=SourceType.JOURNAL_ARTICLE,
        cited_by_count=100,
    )
    sparse = SearchHit("Unknown source", "openalex")

    assessment = assess_source_quality(complete)
    sparse_assessment = assess_source_quality(sparse)

    assert assessment.score == 90
    assert "DOI metadata present" in assessment.signals
    assert "Publisher or venue metadata present" in assessment.signals
    assert sparse_assessment.score == 0
    assert "No DOI metadata" in sparse_assessment.warnings
    assert "Citation metadata unavailable" in sparse_assessment.warnings


def test_bilingual_query_expansion_preserves_original_and_translates_domain_terms():
    assert build_bilingual_query_variants("bridge seismic engineering") == (
        "bridge seismic engineering",
        "پل لرزه ای مهندسی",
    )
    assert build_bilingual_query_variants("پل لرزه‌ای") == (
        "پل لرزه‌ای",
        "bridge seismic",
    )
    assert build_bilingual_query_variants("unmapped phrase") == ("unmapped phrase",)


def test_search_calls_each_provider_with_original_and_bilingual_variants():
    calls = []

    class Provider:
        name = "test"

        def search(self, query, limit):
            calls.append(query)
            return [SearchHit(f"Study of {query}", self.name)]

    report = SmartResearchService([Provider()]).search(
        "bridge seismic engineering", limit=5
    )

    assert calls == [
        "bridge seismic engineering",
        "پل لرزه ای مهندسی",
    ]
    assert report.query_variants == tuple(calls)
    assert len(report.results) == 2


def test_crossref_provider_normalizes_scholarly_metadata():
    payload = {
        "message": {
            "items": [
                {
                    "DOI": "10.5555/bridge.2024",
                    "title": ["Bridge load behaviour"],
                    "author": [{"given": "Ada", "family": "Lovelace"}],
                    "published": {"date-parts": [[2024, 5, 2]]},
                    "URL": "https://doi.org/10.5555/bridge.2024",
                    "publisher": "ASCE",
                    "link": [
                        {
                            "URL": "https://arxiv.org/pdf/2401.00001.pdf",
                            "content-type": "application/pdf",
                        }
                    ],
                    "type": "journal-article",
                }
            ]
        }
    }
    provider = CrossrefSearchProvider(http_get=lambda url: json.dumps(payload).encode())

    results = provider.search("bridge loads", 10)

    assert len(results) == 1
    assert results[0].doi == "10.5555/bridge.2024"
    assert results[0].publisher == "ASCE"
    assert results[0].pdf_url == "https://arxiv.org/pdf/2401.00001.pdf"
    assert results[0].authors == ("Ada Lovelace",)
    assert results[0].publication_date.isoformat() == "2024-05-02"


def test_openalex_provider_extracts_authorship_and_citation_count():
    payload = {
        "results": [
            {
                "title": "Concrete durability",
                "doi": "https://doi.org/10.1234/concrete",
                "publication_date": "2022-03-01",
                "authorships": [{"author": {"display_name": "Research Group"}}],
                "primary_location": {
                    "landing_page_url": "https://example.org/paper",
                    "source": {"display_name": "Journal of Bridge Engineering"},
                },
                "best_oa_location": {"pdf_url": "https://arxiv.org/pdf/2401.00001.pdf"},
                "cited_by_count": 12,
            }
        ]
    }
    provider = OpenAlexSearchProvider(http_get=lambda url: json.dumps(payload).encode())

    hit = provider.search("concrete", 5)[0]

    assert hit.doi == "10.1234/concrete"
    assert hit.authors == ("Research Group",)
    assert hit.pdf_url == "https://arxiv.org/pdf/2401.00001.pdf"
    assert hit.publisher == "Journal of Bridge Engineering"
    assert hit.cited_by_count == 12
    assert hit.publication_date.isoformat() == "2022-03-01"


def test_search_isolates_provider_failure_and_deduplicates_by_doi():
    class Provider:
        def __init__(self, name, results=None, error=False):
            self.name = name
            self.results = results or []
            self.error = error

        def search(self, query, limit):
            if self.error:
                raise SearchProviderError("temporarily unavailable")
            return self.results[:limit]

    providers = [
        Provider("first", [SearchHit("Bridge design", "first", doi="10.1234/a")]),
        Provider(
            "second",
            [
                SearchHit(
                    "Bridge design research",
                    "second",
                    doi="10.1234/a",
                    cited_by_count=10,
                )
            ],
        ),
        Provider("offline", error=True),
    ]
    report = SmartResearchService(providers).search("bridge design", limit=10)

    assert isinstance(report, SearchReport)
    assert len(report.results) == 1
    assert report.results[0].provider == "second"
    assert len(report.failures) == 1
    assert report.failures[0].provider == "offline"


def test_search_validates_query_and_limit():
    service = SmartResearchService(providers=[])
    with pytest.raises(ValueError):
        service.search(" ")
    with pytest.raises(ValueError):
        service.search("bridge", limit=0)


def test_candidate_extraction_preserves_exact_page_and_offsets():
    first = "The bridge has a measured maximum load capacity of 120 tons."
    second = (
        "A descriptive paragraph containing no technical finding "
        "or numerical observation."
    )
    claims = extract_candidate_claims([first, second])

    assert len(claims) == 1
    assert claims[0].text == first
    assert claims[0].evidence.page == 1
    assert claims[0].evidence.start == 0
    assert claims[0].evidence.end == len(first)
    assert claims[0].evidence.text == first


def test_candidate_extraction_enforces_document_size_limit():
    with pytest.raises(ValueError, match="character limit"):
        extract_candidate_claims(["x" * 100], max_characters=10)


def test_contradiction_detector_flags_polarity_and_numeric_conflicts():
    claims = extract_candidate_claims(
        [
            "The bridge has a maximum load capacity of 100 tons.",
            "The bridge does not have a maximum load capacity of 100 tons.",
            "The bridge has a maximum load capacity of 200 tons.",
        ]
    )

    conflicts = detect_potential_contradictions(claims)

    assert any("negation" in item.reason for item in conflicts)
    assert any("numeric" in item.reason for item in conflicts)
    assert all(item.review_required for item in conflicts)


def test_contradiction_detector_normalizes_units_and_overlapping_ranges():
    def claim(text, source_id):
        return CandidateClaim(
            text,
            CandidateEvidence(
                page=1,
                start=0,
                end=len(text),
                text=text,
                source_id=source_id,
            ),
        )

    equivalent_pairs = (
        (
            claim("Concrete compressive strength is 10 mm.", "source-a"),
            claim("Concrete compressive strength is 1 cm.", "source-b"),
        ),
        (
            claim("Concrete compressive strength is 1,000 kPa.", "source-a"),
            claim("Concrete compressive strength is 1 MPa.", "source-b"),
        ),
        (
            claim("Concrete compressive strength is 1,000 kPa.", "source-a"),
            claim("Concrete compressive strength is 1 MPa.", "source-b"),
        ),
        (
            claim("Concrete compressive strength is 10-20 MPa.", "source-a"),
            claim("Concrete compressive strength is 15 MPa.", "source-b"),
        ),
        (
            claim("Concrete compressive strength is 100 kPa.", "source-a"),
            claim("Concrete compressive strength is 100 kN.", "source-b"),
        ),
    )
    assert all(detect_potential_contradictions(pair) == () for pair in equivalent_pairs)

    pressure_conflict = detect_potential_contradictions(
        (
            claim("Concrete compressive strength is 100 kPa.", "source-a"),
            claim("Concrete compressive strength is 2 MPa.", "source-b"),
        )
    )
    range_conflict = detect_potential_contradictions(
        (
            claim("Concrete compressive strength is 10-20 MPa.", "source-a"),
            claim("Concrete compressive strength is 30 MPa.", "source-b"),
        )
    )

    assert len(pressure_conflict) == 1
    assert "pressure" in pressure_conflict[0].reason
    assert len(range_conflict) == 1


def test_contradiction_detector_ignores_unrelated_claims():
    claims = (
        CandidateClaim(
            "Concrete gains strength over time.",
            CandidateEvidence(1, 0, 37, "Concrete gains strength over time."),
        ),
        CandidateClaim(
            "Wind speed increased in the region.",
            CandidateEvidence(2, 0, 37, "Wind speed increased in the region."),
        ),
    )

    assert detect_potential_contradictions(claims) == ()


def test_recommendations_are_deterministic_and_include_page_rationale():
    claims = extract_candidate_claims(
        [
            "Bridge foundations require geotechnical investigation and soil testing.",
            "Geotechnical investigation measures soil settlement and bearing capacity.",
        ],
        source_id="paper-1",
    )

    recommendations = recommend_complementary_topics("bridge foundations", claims)

    assert recommendations
    assert recommendations == recommend_complementary_topics(
        "bridge foundations", claims
    )
    assert all(item.evidence_pages for item in recommendations)
    assert all(item.evidence_sources == ("paper-1",) for item in recommendations)
    assert all(item.term not in {"bridge", "foundations"} for item in recommendations)


def test_recommendations_validate_inputs():
    with pytest.raises(ValueError):
        recommend_complementary_topics("", [])
    with pytest.raises(ValueError):
        recommend_complementary_topics("bridge", [], limit=0)


def test_recommend_sources_searches_evidence_gaps_and_returns_concrete_sources():
    class Provider:
        name = "test"

        def search(self, query, limit):
            term = query.split()[-1]
            return [
                SearchHit(
                    title=f"Independent study of {term}",
                    provider=self.name,
                    doi=f"10.1234/{term}",
                )
            ][:limit]

    claims = extract_candidate_claims(
        [
            "Bridge foundations require geotechnical investigation and soil testing.",
            "Geotechnical investigation measures soil settlement and bearing capacity.",
        ],
        source_id="paper-1",
    )
    service = SmartResearchService([Provider()])

    recommendations = service.recommend_sources(
        "bridge foundations", claims, limit=2, sources_per_topic=1
    )

    assert len(recommendations) == 2
    assert all(item.suggested_sources for item in recommendations)
    assert all(item.suggested_sources[0].provider == "test" for item in recommendations)
    assert all(item.evidence_sources == ("paper-1",) for item in recommendations)


def test_research_intake_can_recover_exact_pdf_page_boundaries(tmp_path):
    pdf_path = tmp_path / "two-pages.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.add_blank_page(width=72, height=72)
    with pdf_path.open("wb") as stream:
        writer.write(stream)

    database = tmp_path / "research.sqlite3"
    service = ResearchIntakeService(
        ResearchSourceRepository(database),
        ResearchIntakeRepository(database),
        database,
    )
    intake = service.import_pdf(pdf_path)

    assert service.read_extracted_pages(intake.intake_id) == ("", "")


def test_cross_source_mode_ignores_same_source_and_flags_independent_sources():
    first = CandidateClaim(
        "The bridge has a maximum load capacity of 100 tons.",
        CandidateEvidence(
            1,
            0,
            55,
            "The bridge has a maximum load capacity of 100 tons.",
            "source-a",
        ),
    )
    same_source = CandidateClaim(
        "The bridge does not have a maximum load capacity of 100 tons.",
        CandidateEvidence(
            2,
            0,
            63,
            "The bridge does not have a maximum load capacity of 100 tons.",
            "source-a",
        ),
    )
    other_source = CandidateClaim(
        "The bridge does not have a maximum load capacity of 100 tons.",
        CandidateEvidence(
            1,
            0,
            63,
            "The bridge does not have a maximum load capacity of 100 tons.",
            "source-b",
        ),
    )

    assert (
        detect_potential_contradictions(
            [first, same_source], require_distinct_sources=True
        )
        == ()
    )
    assert detect_potential_contradictions(
        [first, other_source], require_distinct_sources=True
    )


def test_schema_v15_migration_adds_smart_research_tables_and_preserves_data(
    tmp_path,
):
    database = tmp_path / "v15-migration.sqlite3"
    project = DocumentaryProject(title="Preserved project")
    ProjectRepository(database).save(project)

    with sqlite3.connect(database) as connection:
        for table in (
            "smart_research_review_events",
            "smart_research_recommendations",
            "smart_research_conflicts",
            "smart_research_candidates",
            "smart_research_results",
            "smart_research_runs",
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

        connection.execute("PRAGMA user_version = 15")

    initialize_database(database)

    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()

    assert version == SCHEMA_VERSION == 19
    assert "smart_research_runs" in tables
    assert "smart_research_results" in tables
    assert "smart_research_candidates" in tables
    assert "smart_research_conflicts" in tables
    assert "smart_research_recommendations" in tables
    assert "smart_research_review_events" in tables
    assert violations == []
    assert ProjectRepository(database).get_by_id(project.project_id) == project


def test_persian_candidate_extraction_preserves_page_offsets_and_punctuation():
    first = "ظرفیت باربری پی برابر با ۱۲۰ تن است؛ این مقدار اندازه‌گیری شده است؟"
    claims = extract_candidate_claims([first])
    assert claims
    assert claims[0].text == first.split("؛", 1)[0] + "؛"
    assert claims[0].evidence.page == 1
    assert first[claims[0].evidence.start : claims[0].evidence.end] == claims[0].text


def test_persian_digits_and_mass_units_are_normalized_for_conflicts():
    equivalent = extract_candidate_claims(
        [
            "ظرفیت باربری پی برابر با ۱۲۰ تن است.",
            "ظرفیت باربری پی برابر با ۱۲۰۰۰۰ کیلوگرم است.",
        ]
    )
    conflicting = extract_candidate_claims(
        [
            "ظرفیت باربری پی برابر با ۱۲۰ تن است.",
            "ظرفیت باربری پی برابر با ۱۵۰۰۰۰ کیلوگرم است.",
        ]
    )

    assert detect_potential_contradictions(equivalent) == ()
    assert detect_potential_contradictions(conflicting)


def test_persian_negation_is_detected_in_candidate_conflicts():
    claims = extract_candidate_claims(
        [
            "ظرفیت باربری پی برابر با ۱۰۰ تن است.",
            "ظرفیت باربری پی برابر با ۱۰۰ تن نیست.",
        ]
    )
    conflicts = detect_potential_contradictions(claims)
    assert any("negation" in conflict.reason for conflict in conflicts)


def test_bilingual_query_expansion_covers_structural_and_geotechnical_terms():
    assert build_bilingual_query_variants("seismic retrofit of shear walls") == (
        "seismic retrofit of shear walls",
        "بهسازی لرزه ای of دیوارهای برشی",
    )
    assert build_bilingual_query_variants("liquefaction and pile foundation") == (
        "liquefaction and pile foundation",
        "روانگرایی and پی شمعی",
    )


@pytest.mark.parametrize("citation_count", [-1, 1.5, True, "many"])
def test_source_quality_rejects_invalid_citation_counts(citation_count):
    assessment = assess_source_quality(
        SearchHit("A source", "test", cited_by_count=citation_count)
    )

    assert "Citation metadata is invalid" in assessment.warnings
    assert not any("Citation metadata available" in item for item in assessment.signals)


def test_search_normalizes_invalid_citation_metadata_from_injected_provider():
    class Provider:
        name = "test"

        def search(self, query, limit):
            return [
                SearchHit(
                    "A source with invalid citations",
                    self.name,
                    cited_by_count="many",
                )
            ][:limit]

    report = SmartResearchService([Provider()]).search("bridge")

    assert len(report.results) == 1
    assert report.results[0].cited_by_count is None
    assert report.failures == ()
