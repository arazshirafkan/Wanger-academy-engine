"""CLI commands for script development."""

import argparse
import sys
from uuid import UUID

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.script_development import ScriptDevelopmentService


def add_script_parser(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "script", help="develop traceable documentary scripts"
    )
    actions = parser.add_subparsers(dest="script_command", required=True)

    draft = actions.add_parser(
        "draft", help="create a scaffold from an approved plan"
    )
    draft.add_argument("plan_id", type=UUID)
    draft.add_argument("--title")

    section = actions.add_parser("section", help="edit a script section")
    section.add_argument("section_id", type=UUID)
    section.add_argument("--body", required=True)

    validate = actions.add_parser(
        "validate", help="check script completeness and traceability"
    )
    validate.add_argument("document_id", type=UUID)

    revision = actions.add_parser(
        "revision", help="save an immutable script checkpoint"
    )
    revision.add_argument("document_id", type=UUID)
    revision.add_argument("--note")


def handle_script_command(args: argparse.Namespace) -> int:
    service = ScriptDevelopmentService(
        ContentPlanningRepository(args.database),
        CitationRepository(args.database),
        ProjectRepository(args.database),
        args.database,
    )
    try:
        if args.script_command == "draft":
            document = service.create_draft(args.plan_id, title=args.title)
            print(f"Script scaffold created: {document.document_id}")
            print(f"Language: {document.language}")
            print("Narration must be written by a human.")
            return 0

        if args.script_command == "section":
            section = service.update_section(args.section_id, args.body)
            print(f"Script section updated: {section.section_id}")
            return 0

        if args.script_command == "revision":
            revision = service.create_revision(
                args.document_id, note=args.note
            )
            print(f"Immutable script revision created: {revision.revision_id}")
            print(f"Revision number: {revision.revision_number}")
            return 0

        report = service.validate(args.document_id)
        print(f"Script: {report['document'].title}")
        print(f"Language: {report['document'].language}")
        print(
            f"Sections: {report['section_count']}; "
            f"claim citations: {report['citation_count']}"
        )
        for finding in report["findings"]:
            print(f"Review finding: {finding}")
        if report["findings"]:
            print("Script validation: needs work")
            return 1
        print(
            "Script validation: structurally complete; "
            "factual truth is not certified."
        )
        return 0
    except (LookupError, TypeError, ValueError) as exc:
        print(f"Script development error: {exc}", file=sys.stderr)
        return 1
