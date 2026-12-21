"""CLI commands for educational content planning."""

import argparse
import sys
from uuid import UUID

from wanger_academy_engine.planning_models import ContentPlanStatus
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.planning_services import ContentPlanningService
from wanger_academy_engine.repositories import ProjectRepository


def add_planning_parser(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser("plan", help="design educational content plans")
    actions = parser.add_subparsers(dest="plan_command", required=True)

    create = actions.add_parser("create", help="create a content plan")
    create.add_argument("project_id", type=UUID)
    create.add_argument("title")
    create.add_argument("--audience-profile", required=True)
    create.add_argument("--prior-knowledge", required=True)
    create.add_argument("--scope-in", required=True)
    create.add_argument("--scope-out", required=True)
    create.add_argument("--language", required=True)
    create.add_argument("--target-duration", type=int)

    objective = actions.add_parser("objective", help="add a learning objective")
    objective.add_argument("plan_id", type=UUID)
    objective.add_argument("statement")
    objective.add_argument("--position", type=int, default=0)

    chapter = actions.add_parser("chapter", help="add a narrative chapter")
    chapter.add_argument("plan_id", type=UUID)
    chapter.add_argument("chapter_key")
    chapter.add_argument("title")
    chapter.add_argument("--summary", required=True)
    chapter.add_argument("--position", type=int, required=True)
    chapter.add_argument("--minutes", type=int, required=True)

    link = actions.add_parser("link-claim", help="link a claim to a chapter")
    link.add_argument("chapter_id", type=UUID)
    link.add_argument("claim_id", type=UUID)

    status = actions.add_parser("status", help="change plan review status")
    status.add_argument("plan_id", type=UUID)
    status.add_argument("status", choices=[item.value for item in ContentPlanStatus])

    report = actions.add_parser(
        "report", help="show plan coverage and readiness findings"
    )
    report.add_argument("plan_id", type=UUID)

    listing = actions.add_parser("list", help="list plans for a project")
    listing.add_argument("project_id", type=UUID)


def handle_planning_command(args: argparse.Namespace) -> int:
    service = ContentPlanningService(
        ContentPlanningRepository(args.database),
        ProjectRepository(args.database),
    )
    try:
        if args.plan_command == "create":
            plan = service.create_plan(
                args.project_id,
                args.title,
                audience_profile=args.audience_profile,
                prior_knowledge=args.prior_knowledge,
                scope_in=args.scope_in,
                scope_out=args.scope_out,
                language=args.language,
                target_duration_minutes=args.target_duration,
            )
            print(f"Content plan created: {plan.plan_id}")
            return 0
        if args.plan_command == "objective":
            item = service.add_objective(
                args.plan_id, args.statement, position=args.position
            )
            print(f"Learning objective created: {item.objective_id}")
            return 0
        if args.plan_command == "chapter":
            item = service.add_chapter(
                args.plan_id,
                args.chapter_key,
                args.title,
                args.summary,
                position=args.position,
                estimated_minutes=args.minutes,
            )
            print(f"Chapter created: {item.chapter_id}")
            return 0
        if args.plan_command == "link-claim":
            service.link_claim(args.chapter_id, args.claim_id)
            print("Claim linked to chapter.")
            return 0
        if args.plan_command == "status":
            item = service.set_status(args.plan_id, ContentPlanStatus(args.status))
            print(f"Plan status updated: {item.status.value}")
            return 0
        if args.plan_command == "list":
            items = service.list_plans(args.project_id)
            if not items:
                print("No content plans found.")
            for item in items:
                print(f"{item.plan_id} | {item.status.value} | {item.title}")
            return 0

        result = service.report(args.plan_id)
        plan = result["plan"]
        print(f"Plan: {plan.title}")
        print(f"Status: {plan.status.value}")
        print(f"Learning objectives: {len(result['objectives'])}")
        print(f"Chapters: {len(result['chapters'])}")
        print(f"Estimated duration: {result['duration_minutes']} minutes")
        for item in result["coverage"]:
            print(
                f"{item['chapter_key']}: {item['claim_count']} claims, "
                f"{item['evidenced_claim_count']} evidenced, "
                f"{item['disputed_claim_count']} disputed"
            )
        for finding in result["findings"]:
            print(f"Review finding: {finding}")
        return 0
    except (LookupError, TypeError, ValueError) as exc:
        print(f"Content planning error: {exc}", file=sys.stderr)
        return 1
