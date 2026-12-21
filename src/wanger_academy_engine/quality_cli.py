"""CLI commands for deterministic editorial quality review."""

import argparse
from uuid import UUID

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.quality_services import EditorialQualityService


def add_quality_parser(commands: argparse._SubParsersAction) -> None:
    quality = commands.add_parser(
        "quality", help="run deterministic editorial checks on saved revisions"
    )
    actions = quality.add_subparsers(dest="quality_command", required=True)
    check = actions.add_parser("check", help="review an immutable document revision")
    check.add_argument("revision_id", type=UUID)
    check.add_argument("--compare-revision", type=UUID)
    check.add_argument("--words-per-minute", type=int)
    check.add_argument(
        "--term-variant",
        action="append",
        default=[],
        metavar="TERM1|TERM2[|TERM3...]",
        help="known inconsistent spellings; repeat for separate terminology groups",
    )


def handle_quality_command(args: argparse.Namespace) -> int:
    groups = tuple(tuple(value.split("|")) for value in args.term_variant)
    try:
        report = EditorialQualityService(
            CitationRepository(args.database)
        ).review(
            args.revision_id,
            compared_revision_id=args.compare_revision,
            words_per_minute=args.words_per_minute,
            term_variant_groups=groups,
        )
    except (LookupError, TypeError, ValueError) as exc:
        print(f"Quality review failed: {exc}")
        return 2

    print("Editorial quality review (deterministic; not a scientific truth verdict)")
    print(f"Revision: {report.revision_id}")
    print(f"Document: {report.document_id}")
    print(f"Language: {report.language}")
    print(f"Sections: {report.section_count}")
    print(f"Words: {report.word_count}")
    print(
        f"Estimated narration: {report.estimated_minutes:.1f} minutes "
        f"at {report.words_per_minute} words/minute"
    )
    if report.compared_revision_id:
        print(f"Compared revision: {report.compared_revision_id}")
    if not report.findings:
        print("No deterministic review findings.")
        return 0
    for finding in report.findings:
        location = f" section={finding.section_key}" if finding.section_key else ""
        citation = f" citation={finding.citation_id}" if finding.citation_id else ""
        print(
            f"[{finding.severity.upper()}] {finding.code}"
            f"{location}{citation}: {finding.message}"
        )
    blockers = sum(item.severity == "blocker" for item in report.findings)
    warnings = sum(item.severity == "warning" for item in report.findings)
    print(f"Summary: {blockers} blocker(s), {warnings} warning(s)")
    return 0
