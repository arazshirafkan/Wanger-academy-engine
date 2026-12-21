"""Command-line interface for workflow orchestration."""

import argparse
import sys
from datetime import date
from uuid import UUID

from wanger_academy_engine.models import StageStatus, StageType
from wanger_academy_engine.workflow import (
    TaskPriority,
    TaskStatus,
    WorkflowError,
    WorkflowRepository,
    WorkflowService,
)


def add_workflow_parser(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser("workflow", help="manage project workflow")
    groups = parser.add_subparsers(dest="workflow_command", required=True)

    task = groups.add_parser("task", help="manage workflow tasks")
    task_commands = task.add_subparsers(dest="task_command", required=True)
    add = task_commands.add_parser("add", help="create a task")
    add.add_argument("project_id", type=UUID)
    add.add_argument("stage", choices=[item.value for item in StageType])
    add.add_argument("title")
    add.add_argument("--description")
    add.add_argument(
        "--priority",
        choices=[item.value for item in TaskPriority],
        default=TaskPriority.NORMAL.value,
    )
    add.add_argument("--due-date", type=_parse_date)
    listing = task_commands.add_parser("list", help="list project tasks")
    listing.add_argument("project_id", type=UUID)
    listing.add_argument("--stage", choices=[item.value for item in StageType])
    status = task_commands.add_parser("status", help="change a task status")
    status.add_argument("task_id", type=UUID)
    status.add_argument("status", choices=[item.value for item in TaskStatus])
    status.add_argument("--note")

    dependency = groups.add_parser("dependency", help="manage task dependencies")
    dependency_commands = dependency.add_subparsers(
        dest="dependency_command", required=True
    )
    for action in ("add", "remove"):
        command = dependency_commands.add_parser(action)
        command.add_argument("task_id", type=UUID)
        command.add_argument("depends_on_task_id", type=UUID)

    blocker = groups.add_parser("blocker", help="manage workflow blockers")
    blocker_commands = blocker.add_subparsers(dest="blocker_command", required=True)
    blocker_add = blocker_commands.add_parser("add")
    blocker_add.add_argument("project_id", type=UUID)
    blocker_add.add_argument("stage", choices=[item.value for item in StageType])
    blocker_add.add_argument("description")
    blocker_add.add_argument("--task-id", type=UUID)
    blocker_list = blocker_commands.add_parser("list")
    blocker_list.add_argument("project_id", type=UUID)
    blocker_list.add_argument("--open-only", action="store_true")
    blocker_resolve = blocker_commands.add_parser("resolve")
    blocker_resolve.add_argument("blocker_id", type=UUID)
    blocker_resolve.add_argument("--note", required=True)

    stage = groups.add_parser("stage", help="transition a workflow stage")
    stage.add_argument("project_id", type=UUID)
    stage.add_argument("stage", choices=[item.value for item in StageType])
    stage.add_argument("status", choices=[item.value for item in StageStatus])
    stage.add_argument("--note")

    progress = groups.add_parser("progress", help="show workflow progress")
    progress.add_argument("project_id", type=UUID)
    history = groups.add_parser("history", help="show workflow event history")
    history.add_argument("project_id", type=UUID)
    history.add_argument("--limit", type=int, default=100)


def handle_workflow_command(arguments: argparse.Namespace) -> int:
    service = WorkflowService(WorkflowRepository(arguments.database))
    try:
        action = arguments.workflow_command
        if action == "task":
            if arguments.task_command == "add":
                task = service.create_task(
                    arguments.project_id,
                    StageType(arguments.stage),
                    arguments.title,
                    description=arguments.description,
                    priority=TaskPriority(arguments.priority),
                    due_date=arguments.due_date,
                )
                print("Workflow task created successfully.")
                print(f"Task ID: {task.task_id}")
                print(f"Title: {task.title}")
                return 0
            if arguments.task_command == "status":
                task = service.set_task_status(
                    arguments.task_id, TaskStatus(arguments.status), arguments.note
                )
                print(f"Task status: {task.status.value}")
                print(f"Task ID: {task.task_id}")
                return 0
            tasks = service.list_tasks(
                arguments.project_id,
                StageType(arguments.stage) if arguments.stage else None,
            )
            if not tasks:
                print("No workflow tasks found.")
                return 0
            for task in tasks:
                print(f"{task.title} [{task.stage_type.value}]")
                print(f"  ID: {task.task_id}")
                print(f"  Status: {task.status.value}; priority: {task.priority.value}")
                print(
                    f"  Dependencies: {len(task.dependencies)}; "
                    f"open blockers: {task.unresolved_blockers}"
                )
                print(f"  Due: {task.due_date.isoformat() if task.due_date else '-'}")
            return 0

        if action == "dependency":
            if arguments.dependency_command == "add":
                service.add_dependency(arguments.task_id, arguments.depends_on_task_id)
                print("Task dependency added.")
            else:
                removed = service.remove_dependency(
                    arguments.task_id, arguments.depends_on_task_id
                )
                print(
                    "Task dependency removed." if removed else "Dependency not found."
                )
                return 0 if removed else 1
            return 0

        if action == "blocker":
            if arguments.blocker_command == "add":
                blocker = service.add_blocker(
                    arguments.project_id,
                    StageType(arguments.stage),
                    arguments.description,
                    arguments.task_id,
                )
                print("Workflow blocker recorded.")
                print(f"Blocker ID: {blocker.blocker_id}")
                return 0
            if arguments.blocker_command == "resolve":
                blocker = service.resolve_blocker(arguments.blocker_id, arguments.note)
                print("Workflow blocker resolved.")
                print(f"Blocker ID: {blocker.blocker_id}")
                return 0
            blockers = service.list_blockers(
                arguments.project_id, unresolved_only=arguments.open_only
            )
            if not blockers:
                print("No workflow blockers found.")
                return 0
            for blocker in blockers:
                state = "resolved" if blocker.resolved_at else "open"
                print(f"{blocker.description} [{state}]")
                print(f"  ID: {blocker.blocker_id}; stage: {blocker.stage_type.value}")
                print(f"  Task: {blocker.task_id or '-'}")
                if blocker.resolution_note:
                    print(f"  Resolution: {blocker.resolution_note}")
            return 0

        if action == "stage":
            service.transition_stage(
                arguments.project_id,
                StageType(arguments.stage),
                StageStatus(arguments.status),
                arguments.note,
            )
            print("Workflow stage updated successfully.")
            return 0

        if action == "progress":
            report = service.progress(arguments.project_id)
            print(f"Project ID: {report['project_id']}")
            print(f"Progress: {report['progress_percent']}%")
            print(
                f"Tasks: {report['completed_tasks']}/{report['total_tasks']} completed"
            )
            print(f"Open blockers: {report['open_blockers']}")
            for stage in report["stages"]:
                print(
                    f"{stage['stage_type']}: {stage['progress_percent']}% "
                    f"({stage['completed_tasks']}/{stage['total_tasks']}; "
                    f"{stage['open_blockers']} blockers; {stage['status']})"
                )
            return 0

        events = service.events(arguments.project_id, arguments.limit)
        if not events:
            print("No workflow events found.")
            return 0
        for event in events:
            print(
                f"{event.occurred_at.isoformat()} | {event.entity_type} "
                f"{event.entity_id} | {event.event_type} | "
                f"{event.from_state or '-'} -> {event.to_state or '-'}"
            )
            if event.note:
                print(f"  {event.note}")
        return 0
    except WorkflowError as exc:
        print(f"Workflow error: {exc}", file=sys.stderr)
        return 1
    except (TypeError, ValueError) as exc:
        print(f"Invalid workflow input: {exc}", file=sys.stderr)
        return 2


def _parse_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD")
    return parsed
