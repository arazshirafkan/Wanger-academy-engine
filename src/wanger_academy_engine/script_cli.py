"""CLI commands for script development."""

import argparse
import os
from uuid import UUID

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.infrastructure import (
    APIKeyStore,
    BudgetedProvider,
    InfrastructureError,
    UsageLedger,
)
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.script_generation import ScriptGenerationService
from wanger_academy_engine.script_generation_repositories import (
    ScriptGenerationRepository,
)
from wanger_academy_engine.script_models import ScriptDraftStatus
from wanger_academy_engine.script_providers import OpenAICompatibleProvider
from wanger_academy_engine.script_repositories import ScriptDevelopmentRepository
from wanger_academy_engine.script_services import ScriptDevelopmentService
from wanger_academy_engine.storage import default_database_path


def add_script_parser(commands: argparse._SubParsersAction) -> None:
    script = commands.add_parser("script", help="develop traceable documentary scripts")
    actions = script.add_subparsers(dest="script_command", required=True)
    create = actions.add_parser("create", help="create a draft from an approved plan")
    create.add_argument("plan_id", type=UUID)
    listing = actions.add_parser("list", help="list scripts for a project")
    listing.add_argument("project_id", type=UUID)
    show = actions.add_parser("show", help="show a script draft and its history")
    show.add_argument("script_id", type=UUID)
    status = actions.add_parser("status", help="change a script review status")
    status.add_argument("script_id", type=UUID)
    status.add_argument("status", choices=[item.value for item in ScriptDraftStatus])
    status.add_argument("--note")

    generate = actions.add_parser(
        "generate", help="generate AI narration drafts from an approved script plan"
    )
    generate.add_argument("script_id", type=UUID)
    generate.add_argument("--base-url")
    generate.add_argument("--model")
    generate.add_argument("--provider-id")
    generate.add_argument("--timeout", type=float, default=120)
    generate.add_argument("--max-output-tokens", type=int, default=1200)
    generate.add_argument("--overwrite", action="store_true")

    review = actions.add_parser(
        "review", help="accept or reject an AI-generated section during script review"
    )
    review.add_argument("section_id", type=UUID)
    review.add_argument("--decision", choices=("accept", "reject"), required=True)
    review.add_argument("--note")

    generations = actions.add_parser(
        "generations", help="list AI generation and review history for a script"
    )
    generations.add_argument("script_id", type=UUID)


def handle_script_command(args: argparse.Namespace) -> int:
    scripts = ScriptDevelopmentRepository(args.database)
    plans = ContentPlanningRepository(args.database)
    service = ScriptDevelopmentService(scripts, plans)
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
            print(f"Status: {item.status.value}")
            print()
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
            print(f"{event['event_type']}: {from_status} -> {to_status}")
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
    if args.script_command == "review":
        try:
            decision = "accepted" if args.decision == "accept" else "rejected"
            result = ScriptGenerationRepository(args.database).review_section(
                args.section_id, decision=decision, note=args.note
            )
        except (LookupError, TypeError, ValueError) as exc:
            print(f"Script section review failed: {exc}")
            return 1
        print(f"AI narration review recorded: {result}")
        return 0
    if args.script_command == "generations":
        records = ScriptGenerationRepository(args.database).list_for_script(
            args.script_id
        )
        if not records:
            print("No AI generations recorded.")
            return 0
        for record in records:
            print(
                f"{record['generation_id']} | {record['provider_id']} | "
                f"{record['model_id']} | "
                f"{record['accepted_sections']}/{record['section_count']} accepted, "
                f"{record['pending_sections']} pending, "
                f"{record['rejected_sections']} rejected"
            )
        return 0
    if args.script_command == "generate":
        base_url = args.base_url or os.environ.get("WANGER_AI_BASE_URL")
        model_id = args.model or os.environ.get("WANGER_AI_MODEL")
        provider_id = (
            args.provider_id
            or os.environ.get("WANGER_AI_PROVIDER_ID")
            or "openai-compatible"
        )
        api_key = os.environ.get("WANGER_AI_API_KEY")
        if not api_key:
            try:
                api_key = APIKeyStore().get(provider_id)
            except InfrastructureError:
                api_key = None
        if not base_url or not model_id:
            print(
                "Error: set WANGER_AI_BASE_URL and WANGER_AI_MODEL, or pass "
                "--base-url and --model. Store credentials with "
                "'wanger-academy infra key set <provider-id>' or WANGER_AI_API_KEY."
            )
            return 1
        try:
            provider = OpenAICompatibleProvider(
                provider_id=provider_id,
                base_url=base_url,
                model_id=model_id,
                api_key=api_key,
                timeout_seconds=args.timeout,
            )
            runtime_database = (
                args.database or default_database_path()
            ).with_name(
                (args.database or default_database_path()).name + ".runtime.sqlite3"
            )
            budgeted_provider = BudgetedProvider(
                provider, UsageLedger(runtime_database)
            )
            generator = ScriptGenerationService(
                scripts,
                plans,
                CitationRepository(args.database),
                ClaimRepository(args.database),
                ScriptGenerationRepository(args.database),
                budgeted_provider,
            )
            result = generator.generate_script(
                args.script_id,
                max_output_tokens=args.max_output_tokens,
                overwrite=args.overwrite,
            )
        except (LookupError, TypeError, ValueError, RuntimeError) as exc:
            print(f"Script generation failed: {exc}")
            return 1
        print(f"Generation saved: {result.generation_id}")
        print(f"Script: {result.script_id}")
        print(f"Provider: {result.provider_id}; model: {result.model_id}")
        print(f"Sections generated: {result.section_count}")
        print("Generated narration remains a draft until human review and approval.")
        return 0
    return 2
