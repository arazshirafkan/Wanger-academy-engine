"""CLI surface for provider-neutral smart research discovery and analysis."""

import argparse
import sys
import tempfile
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.repositories import ResearchSourceRepository
from wanger_academy_engine.research_intake_repositories import ResearchIntakeRepository
from wanger_academy_engine.research_intake_services import (
    ResearchIntakeError,
    ResearchIntakeService,
)
from wanger_academy_engine.smart_research import (
    SmartResearchError,
    SmartResearchService,
    detect_potential_contradictions,
    extract_candidate_claims,
    recommend_complementary_topics,
)
from wanger_academy_engine.smart_research_acquisition import (
    download_open_access_pdf,
)
from wanger_academy_engine.smart_research_repositories import (
    SmartResearchRepository,
)


def add_smart_research_parser(commands: argparse._SubParsersAction) -> None:
    """Add smart-search and evidence-analysis commands to research."""
    smart = commands.add_parser(
        "smart", help="discover scholarly sources and analyse extracted PDF text"
    )
    actions = smart.add_subparsers(dest="smart_command", required=True)
    search = actions.add_parser("search", help="search public scholarly providers")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=20)
    import_doi = actions.add_parser(
        "import-doi", help="import a discovered result through the DOI intake workflow"
    )
    import_doi.add_argument("identifier")
    fetch_pdf = actions.add_parser(
        "fetch-pdf", help="download a permitted PDF from an approved open-access host"
    )
    fetch_pdf.add_argument("url")
    fetch_pdf.add_argument("--title", required=True)
    fetch_pdf.add_argument("--doi")
    fetch_pdf.add_argument("--author", action="append", default=[])
    fetch_pdf.add_argument("--publisher")
    fetch_pdf.add_argument("--language", choices=("fa", "en"))
    fetch_pdf.add_argument("--confirm-open-access", action="store_true", required=True)
    claims = actions.add_parser(
        "claims", help="extract candidate claims from an existing PDF intake"
    )
    claims.add_argument("intake_ids", nargs="+", type=UUID)
    claims.add_argument("--query", required=True, help="topic used for gap suggestions")
    history = actions.add_parser("history", help="list saved scholarly search runs")
    history.add_argument("--limit", type=int, default=20)
    candidate_review = actions.add_parser(
        "review-candidate", help="accept or reject an extracted claim candidate"
    )
    candidate_review.add_argument("candidate_id", type=UUID)
    candidate_review.add_argument(
        "--decision", choices=("accept", "reject"), required=True
    )
    candidate_review.add_argument("--note")
    conflict_review = actions.add_parser(
        "review-conflict", help="confirm or dismiss a potential contradiction"
    )
    conflict_review.add_argument("conflict_id", type=UUID)
    conflict_review.add_argument(
        "--decision", choices=("confirm", "dismiss"), required=True
    )
    conflict_review.add_argument("--note")
    recommendation_review = actions.add_parser(
        "review-recommendation", help="accept or ignore a complementary topic"
    )
    recommendation_review.add_argument("recommendation_id", type=UUID)
    recommendation_review.add_argument(
        "--decision", choices=("accept", "ignore"), required=True
    )
    recommendation_review.add_argument("--note")


def handle_smart_research_command(arguments: argparse.Namespace) -> int:
    """Run smart research commands with explicit network and storage boundaries."""
    try:
        if arguments.smart_command == "search":
            report = SmartResearchService().search(
                arguments.query, limit=arguments.limit
            )
            run_id = SmartResearchRepository(arguments.database).save_search_report(
                report
            )
            for failure in report.failures:
                print(
                    f"Provider warning [{failure.provider}]: {failure.message}",
                    file=sys.stderr,
                )
            print(f"Saved search run ID: {run_id}")
            if not report.results:
                print("No scholarly results were returned.")
                return 1 if report.failures else 0
            for index, hit in enumerate(report.results, start=1):
                print(f"{index}. {hit.title}")
                print(f"   Provider: {hit.provider}")
                print(f"   DOI: {hit.doi or '-'}")
                print(f"   Authors: {'; '.join(hit.authors) or '-'}")
                print(f"   Published: {hit.publication_date or '-'}")
                cited_by = hit.cited_by_count if hit.cited_by_count is not None else "-"
                print(f"   Cited by: {cited_by}")
                print(f"   URL: {hit.url or '-'}")
                print(f"   Open-access PDF: {hit.pdf_url or '-'}")
            print(
                "\nSearch ranking is heuristic metadata triage, not a measure "
                "of scientific validity."
            )
            return 0

        repository = SmartResearchRepository(arguments.database)
        if arguments.smart_command == "history":
            for run in repository.list_search_runs(limit=arguments.limit):
                print(
                    f"{run['run_id']} | {run['started_at']} | "
                    f"{run['result_count']} results | {run['query']}"
                )
            return 0
        if arguments.smart_command == "review-candidate":
            reviewed = repository.review_candidate(
                arguments.candidate_id, arguments.decision, note=arguments.note
            )
            print("Candidate review saved." if reviewed else "Candidate not found.")
            return 0 if reviewed else 1
        if arguments.smart_command == "review-conflict":
            reviewed = repository.review_conflict(
                arguments.conflict_id, arguments.decision, note=arguments.note
            )
            print("Conflict review saved." if reviewed else "Conflict not found.")
            return 0 if reviewed else 1
        if arguments.smart_command == "review-recommendation":
            reviewed = repository.review_recommendation(
                arguments.recommendation_id, arguments.decision, note=arguments.note
            )
            print(
                "Recommendation review saved."
                if reviewed
                else "Recommendation not found."
            )
            return 0 if reviewed else 1

        if arguments.smart_command == "fetch-pdf":
            payload = download_open_access_pdf(arguments.url)
            sources = ResearchSourceRepository(arguments.database)
            intakes = ResearchIntakeRepository(arguments.database)
            intake_service = ResearchIntakeService(sources, intakes, arguments.database)
            with tempfile.TemporaryDirectory() as temporary_directory:
                pdf_path = Path(temporary_directory) / "open-access-source.pdf"
                pdf_path.write_bytes(payload)
                intake = intake_service.import_pdf(
                    pdf_path,
                    title=arguments.title,
                    authors=tuple(arguments.author),
                    doi=arguments.doi,
                    url=arguments.url,
                    publisher=arguments.publisher,
                    language=arguments.language,
                    submitted_value=arguments.url,
                    provider="open_access_pdf",
                )
            print("Open-access PDF imported with content-addressed provenance.")
            print(f"Intake ID: {intake.intake_id}")
            print(f"Source ID: {intake.source_id}")
            print(f"SHA-256: {intake.sha256}")
            print(f"Review status: {intake.review_status.value}")
            return 0

        if arguments.smart_command == "import-doi":
            sources = ResearchSourceRepository(arguments.database)
            intakes = ResearchIntakeRepository(arguments.database)
            intake_service = ResearchIntakeService(sources, intakes, arguments.database)
            intake = intake_service.import_doi(arguments.identifier)
            source = sources.get_source(intake.source_id)
            print("DOI imported into the research catalogue.")
            print(f"Intake ID: {intake.intake_id}")
            print(f"Source ID: {intake.source_id}")
            print(f"Title: {source.title if source else '[missing source]'}")
            print(f"Review status: {intake.review_status.value}")
            return 0

        sources = ResearchSourceRepository(arguments.database)
        intakes = ResearchIntakeRepository(arguments.database)
        intake_service = ResearchIntakeService(sources, intakes, arguments.database)
        all_candidates = []
        for intake_id in arguments.intake_ids:
            intake = intake_service.get_intake(intake_id)
            if intake is None:
                print(f"Research intake {intake_id} not found.", file=sys.stderr)
                return 1
            if intake.kind.value != "pdf":
                print(f"Research intake {intake_id} is not a PDF.", file=sys.stderr)
                return 2
            source = sources.get_source(intake.source_id)
            pages = intake_service.read_extracted_pages(intake_id)
            candidates = extract_candidate_claims(
                pages,
                source_id=str(intake.source_id),
                intake_id=str(intake.intake_id),
            )
            all_candidates.extend(candidates)
            print(
                f"\nSource: {source.title if source else intake.source_id} "
                f"({intake.source_id})"
            )
            print(f"Candidate claims: {len(candidates)}")
            for index, claim in enumerate(candidates, start=1):
                print(
                    f"{index}. [page {claim.evidence.page}, "
                    f"chars {claim.evidence.start}-{claim.evidence.end}] {claim.text}"
                )
        candidate_ids = repository.save_candidate_claims(all_candidates)
        for claim in all_candidates:
            evidence = claim.evidence
            candidate_key = (
                evidence.intake_id,
                evidence.page,
                evidence.start,
                evidence.end,
            )
            print(f"Saved candidate ID: {candidate_ids[candidate_key]}")
        conflicts = detect_potential_contradictions(
            all_candidates, require_distinct_sources=True
        )
        conflict_ids = repository.save_conflicts(conflicts, candidate_ids)
        print(
            f"\nPotential cross-source contradictions requiring human review: "
            f"{len(conflicts)}"
        )
        for index, conflict in enumerate(conflicts, start=1):
            print(f"{index}. ID {conflict_ids[index - 1]}: {conflict.reason}")
            print(
                f"   A: source {conflict.first.evidence.source_id}, "
                f"page {conflict.first.evidence.page}: {conflict.first.text}"
            )
            print(
                f"   B: source {conflict.second.evidence.source_id}, "
                f"page {conflict.second.evidence.page}: {conflict.second.text}"
            )
        recommendations = recommend_complementary_topics(
            arguments.query, all_candidates
        )
        recommendation_ids = repository.save_recommendations(
            arguments.query, recommendations
        )
        print(
            f"\nPersisted candidates: {len(candidate_ids)}; "
            f"potential conflicts: {len(conflict_ids)}; "
            f"recommendations: {len(recommendation_ids)}"
        )
        print("\nComplementary research topics:")
        for index, item in enumerate(recommendations):
            print(
                f"- ID {recommendation_ids[index]} | {item.term}: {item.reason}; "
                f"source IDs {', '.join(item.evidence_sources) or '-'}; "
                f"pages {', '.join(map(str, item.evidence_pages))}"
            )
        print(
            "\nThese are rule-based candidates and review leads, not verified "
            "claims or proven contradictions."
        )
        return 0
    except (
        SmartResearchError,
        ResearchIntakeError,
        TypeError,
        ValueError,
        OSError,
    ) as exc:
        print(f"Smart research error: {exc}", file=sys.stderr)
        return 2
