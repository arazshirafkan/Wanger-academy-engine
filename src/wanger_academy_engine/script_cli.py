"""CLI commands for script development."""

import argparse
from uuid import UUID

from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.script_models import ScriptDraftStatus
from wanger_academy_engine.script_repositories import ScriptDevelopmentRepository
from wanger_academy_engine.script_services import ScriptDevelopmentService


def add_script_parser(commands: argparse._SubParsersAction) -> None:
    script = commands.add_parser(
        "script", help="develop traceable documentary scripts"
    )
    actions = script.add_subparsers(dest="script_command", required=True)
    create = actions.add_parser(
        "create", help="create a draft from an approved plan"
    )
    create.add_argument("plan_id", type=UUID)
    listing = actions.add_parser("list", help="list scripts for a project")
    listing.add_argument("project_id", type=UUID)
    show = actions.add_parser("show", help="show a script draft and its history")
    show.add_argument("script_id", type=UUID)
    status = actions.add_parser("status", help="change a script review status")
    status.add_argument("script_id", type=UUID)
    status.add_argument(
        "status", choices=[item.value for item in ScriptDraftStatus]
    )
    status.add_argument("--note")


def handle_script_command(args: argparse.Namespace) -> int:
    service = ScriptDevelopmentService(
        ScriptDevelopmentRepository(args.database),
        ContentPlanningRepository(args.database),
    )
    if args.script_command == "create":
        try:
            item = service.create_from_plan(args.plan_id)
        except (LookupError, ValueError) as exc:
            print(f"Error: {exc}")
            return 1
        print("Outline-derived script draft created.")
        print(f"Script ID: {item.script_id}")
        print(f"Document ID: {item.document_id}")
        print(f"Status: {item.status.value}")
        print(f"Template Version: {item.template_version}")
        return 0
    if args.script_command == "list":
        items = service.list_for_project(args.project_id)
        if not items:
            print("No script drafts found.")
            return 0
        for item in items:
            print(f"Script ID: {item.script_id}")
            print(f"Plan ID: {item.plan_id}")
            print(f"Document ID: {item.document_id}")
            print(f"Status: {item.status.value}\n")
        return 0
    if args.script_command == "show":
        item = service.get(args.script_id)
        if item is None:
            print(f"Script draft {args.script_id} not found.")
            return 1
        print(f"Script ID: {item.script_id}")
        print(f"Plan ID: {item.plan_id}")
        print(f"Document ID: {item.document_id}")
        print(f"Status: {item.status.value}")
        print(f"Template Version: {item.template_version}")
        for event in service.history(item.script_id):
            from_status = event["from_status"] or "-"
            to_status = event["to_status"] or "-"
            print(
                f"{event['event_type']}: {from_status} -> {to_status}"
            )
        print("Edit sections and citations with the document commands.")
        return 0
    if args.script_command == "status":
        try:
            item = service.set_status(
                args.script_id, ScriptDraftStatus(args.status), note=args.note
            )
        except (LookupError, ValueError) as exc:
            print(f"Error: {exc}")
            return 1
        print(f"Script status updated: {item.status.value}")
        return 0
    return 2
