"""CLI commands for script development."""

import argparse
import os
import sys
from uuid import UUID

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.script_development import ScriptDevelopmentService
from wanger_academy_engine.script_generation import ScriptGenerationService
from wanger_academy_engine.script_generation_repositories import (
    ScriptGenerationRepository,
)
from wanger_academy_engine.script_providers import (
    OpenAICompatibleProvider,
    ProviderConfigurationError,
)


def add_script_parser(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser("script", help="develop traceable documentary scripts")
    actions = parser.add_subparsers(dest="script_command", required=True)

    draft = actions.add_parser("draft", help="create a scaffold from an approved plan")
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

    generate = actions.add_parser(
        "generate", help="generate AI narration drafts from an approved plan"
    )
    generate.add_argument("document_id", type=UUID)
    generate.add_argument("--base-url")
    generate.add_argument("--model")
    generate.add_argument("--provider-id")
    generate.add_argument("--timeout", type=float, default=120)
    generate.add_argument("--max-output-tokens", type=int, default=1200)
    generate.add_argument(
        "--overwrite",
        action="store_true",
        help="replace existing section narration with newly generated drafts",
    )

    review = actions.add_parser(
        "review", help="accept or reject an AI-generated section after human review"
    )
    review.add_argument("section_id", type=UUID)
    review.add_argument("--decision", choices=("accept", "reject"), required=True)
    review.add_argument("--note")

    generations = actions.add_parser(
        "generations", help="list provider and review history for a script"
    )
    generations.add_argument("document_id", type=UUID)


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
            revision = service.create_revision(args.document_id, note=args.note)
            print(f"Immutable script revision created: {revision.revision_id}")
            print(f"Revision number: {revision.revision_number}")
            return 0

        if args.script_command == "review":
            decision = "accepted" if args.decision == "accept" else "rejected"
            status = service.review_section(
                args.section_id, decision=decision, note=args.note
            )
            print(f"AI narration review recorded: {status}")
            return 0

        if args.script_command == "generations":
            records = service.list_generations(args.document_id)
            if not records:
                print("No AI generations recorded.")
                return 0
            for record in records:
                print(
                    f"{record['generation_id']} | {record['provider_id']} | "
                    f"{record['model_id']} | "
                    f"{record['accepted_sections']}/"
                    f"{record['section_count']} accepted, "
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
            if not base_url or not model_id:
                raise ProviderConfigurationError(
                    "set WANGER_AI_BASE_URL and WANGER_AI_MODEL, or pass "
                    "--base-url and --model; API keys belong in WANGER_AI_API_KEY"
                )
            provider = OpenAICompatibleProvider(
                provider_id=provider_id,
                base_url=base_url,
                model_id=model_id,
                api_key=api_key,
                timeout_seconds=args.timeout,
            )
            generator = ScriptGenerationService(
                ContentPlanningRepository(args.database),
                ClaimRepository(args.database),
                CitationRepository(args.database),
                ScriptGenerationRepository(args.database),
                provider,
            )
            result = generator.generate_document(
                args.document_id,
                max_output_tokens=args.max_output_tokens,
                overwrite=args.overwrite,
            )
            print(f"Generation saved: {result.generation_id}")
            print(f"Provider: {result.provider_id}; model: {result.model_id}")
            print(f"Sections generated: {result.section_count}")
            print("All generated sections require human review before validation.")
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
        print("Script validation: structurally complete;")
        print("Factual truth is not certified.")
        return 0
    except (LookupError, TypeError, ValueError, RuntimeError) as exc:
        print(f"Script development error: {exc}", file=sys.stderr)
        return 1
