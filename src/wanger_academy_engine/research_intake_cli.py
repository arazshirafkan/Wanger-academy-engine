"""CLI commands for controlled research intake and human review."""

import argparse
import sys
from datetime import date
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.models import SourceType
from wanger_academy_engine.repositories import ResearchSourceRepository
from wanger_academy_engine.research_intake_models import ResearchReviewStatus
from wanger_academy_engine.research_intake_repositories import ResearchIntakeRepository
from wanger_academy_engine.research_intake_services import (
    MetadataNotFoundError,
    ResearchIntakeError,
    ResearchIntakeService,
)


def _parse_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD")
    return parsed


def add_research_intake_parser(research_commands: argparse._SubParsersAction) -> None:
    """Add the research intake command family to the existing research parser."""
    intake = research_commands.add_parser(
        "intake", help="import DOI metadata, register URLs, and extract local PDFs"
    )
    commands = intake.add_subparsers(dest="intake_command", required=True)

    doi = commands.add_parser("doi", help="retrieve public metadata for a DOI")
    doi.add_argument("identifier")

    url = commands.add_parser("url", help="register a user-supplied web reference")
    url.add_argument("url")
    url.add_argument("--title", required=True)
    url.add_argument("--author", action="append", default=[])
    url.add_argument("--publisher")
    url.add_argument("--publication-date", type=_parse_date)
    url.add_argument("--language")

    pdf = commands.add_parser("pdf", help="store and extract text from a local PDF")
    pdf.add_argument("path", type=Path)
    pdf.add_argument("--title")
    pdf.add_argument(
        "--type",
        dest="source_type",
        choices=[item.value for item in SourceType],
        default=SourceType.OTHER.value,
    )
    pdf.add_argument("--author", action="append", default=[])
    pdf.add_argument("--doi")
    pdf.add_argument("--url")
    pdf.add_argument("--publisher")
    pdf.add_argument("--language")

    show = commands.add_parser("show", help="show intake provenance and review state")
    show.add_argument("intake_id", type=UUID)

    listing = commands.add_parser("list", help="list research intake records")
    listing.add_argument(
        "--review-status",
        choices=[item.value for item in ResearchReviewStatus],
    )
    listing.add_argument("--limit", type=int, default=50)
    listing.add_argument("--offset", type=int, default=0)

    review = commands.add_parser("review", help="accept or reject imported metadata")
    review.add_argument("intake_id", type=UUID)
    review.add_argument("--decision", required=True, choices=("accept", "reject"))

    text = commands.add_parser("text", help="print extracted PDF text")
    text.add_argument("intake_id", type=UUID)


def _print_intake(intake, source) -> None:
    print(f"Intake ID: {intake.intake_id}")
    print(f"Source ID: {intake.source_id}")
    print(f"Source title: {source.title if source else '[missing source]'}")
    print(f"Kind: {intake.kind.value}")
    print(f"Provider: {intake.provider}")
    print(f"Submitted value: {intake.submitted_value}")
    print(f"Retrieved at: {intake.retrieved_at.isoformat()}")
    print(f"Review status: {intake.review_status.value}")
    print(
        f"Reviewed at: {intake.reviewed_at.isoformat() if intake.reviewed_at else '-'}"
    )
    if intake.kind.value == "pdf":
        print(f"Original filename: {intake.original_filename or '-'}")
        print(f"SHA-256: {intake.sha256}")
        print(f"Stored file: {intake.file_path}")
        print(f"Pages: {intake.page_count}")
        print(f"Extraction status: {intake.extraction_status.value}")
        print(f"Extracted text: {intake.extracted_text_path or '-'}")


def handle_research_intake_command(arguments: argparse.Namespace) -> int:
    """Execute a research intake command without mixing it into the main CLI."""
    database = arguments.database
    sources = ResearchSourceRepository(database)
    intakes = ResearchIntakeRepository(database)
    service = ResearchIntakeService(sources, intakes, database)

    try:
        if arguments.intake_command == "doi":
            intake = service.import_doi(arguments.identifier)
            print("DOI metadata intake completed.")
            source = sources.get_source(intake.source_id)
            _print_intake(intake, source)
            return 0

        if arguments.intake_command == "url":
            intake = service.import_url(
                arguments.url,
                title=arguments.title,
                authors=tuple(arguments.author),
                publisher=arguments.publisher,
                publication_date=arguments.publication_date,
                language=arguments.language,
            )
            print("URL reference registered. The remote page was not fetched.")
            source = sources.get_source(intake.source_id)
            _print_intake(intake, source)
            return 0

        if arguments.intake_command == "pdf":
            intake = service.import_pdf(
                arguments.path,
                title=arguments.title,
                source_type=SourceType(arguments.source_type),
                authors=tuple(arguments.author),
                doi=arguments.doi,
                url=arguments.url,
                publisher=arguments.publisher,
                language=arguments.language,
            )
            print("Local PDF intake completed.")
            source = sources.get_source(intake.source_id)
            _print_intake(intake, source)
            return 0

        if arguments.intake_command == "show":
            intake = service.get_intake(arguments.intake_id)
            if intake is None:
                print(
                    f"Research intake {arguments.intake_id} not found.",
                    file=sys.stderr,
                )
                return 1
            _print_intake(intake, sources.get_source(intake.source_id))
            return 0

        if arguments.intake_command == "list":
            status = (
                ResearchReviewStatus(arguments.review_status)
                if arguments.review_status
                else None
            )
            records = service.list_intakes(
                review_status=status, limit=arguments.limit, offset=arguments.offset
            )
            if not records:
                print("No research intake records found.")
                return 0
            for index, intake in enumerate(records):
                if index:
                    print()
                source = sources.get_source(intake.source_id)
                print(
                    f"{intake.intake_id} | {intake.kind.value} | "
                    f"{source.title if source else '[missing source]'} | "
                    f"{intake.review_status.value} | {intake.provider}"
                )
            return 0

        if arguments.intake_command == "review":
            decision = (
                ResearchReviewStatus.ACCEPTED
                if arguments.decision == "accept"
                else ResearchReviewStatus.REJECTED
            )
            intake = service.review_intake(arguments.intake_id, decision)
            if intake is None:
                print(
                    f"Research intake {arguments.intake_id} not found.",
                    file=sys.stderr,
                )
                return 1
            print(f"Research intake marked {intake.review_status.value}.")
            print(
                "This records metadata review only; it does not verify "
                "scientific truth."
            )
            return 0

        if arguments.intake_command == "text":
            print(service.read_extracted_text(arguments.intake_id))
            return 0

    except MetadataNotFoundError as exc:
        print(f"Research metadata not found: {exc}", file=sys.stderr)
        return 1
    except (ResearchIntakeError, TypeError, ValueError, OSError) as exc:
        print(f"Research intake error: {exc}", file=sys.stderr)
        return 2

    return 2
