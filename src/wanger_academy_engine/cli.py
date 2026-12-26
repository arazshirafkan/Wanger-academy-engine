"""Command-line parser and entry point."""

import argparse
import os
import sys
import threading
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from uuid import UUID

from wanger_academy_engine import __version__
from wanger_academy_engine.citation_cli import (
    add_document_parser,
    handle_document_command,
)
from wanger_academy_engine.claim_cli import add_claim_parser, handle_claim_command
from wanger_academy_engine.diagnostics import safe_console
from wanger_academy_engine.infrastructure import (
    APIKeyStore,
    DatabaseBackup,
    IdentityStore,
    InfrastructureError,
    JobQueue,
    UsageLedger,
)
from wanger_academy_engine.media_tools import extend_tool_path
from wanger_academy_engine.models import ProjectStatus, SourceRelevance, SourceType
from wanger_academy_engine.narration_cli import (
    add_narration_parser,
    handle_narration_command,
)
from wanger_academy_engine.planning_cli import (
    add_planning_parser,
    handle_planning_command,
)
from wanger_academy_engine.quality_cli import (
    add_quality_parser,
    handle_quality_command,
)
from wanger_academy_engine.render_cli import (
    add_render_parser,
    handle_render_command,
)
from wanger_academy_engine.repositories import (
    InvalidStoredProjectError,
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.research_intake_cli import (
    add_research_intake_parser,
    handle_research_intake_command,
)
from wanger_academy_engine.script_cli import (
    add_script_parser,
    handle_script_command,
)
from wanger_academy_engine.services import (
    ProjectNotFoundError,
    ProjectService,
    ResearchService,
)
from wanger_academy_engine.smart_research_cli import (
    add_smart_research_parser,
    handle_smart_research_command,
)
from wanger_academy_engine.storage import default_database_path
from wanger_academy_engine.visual_cli import add_visual_parser, handle_visual_command
from wanger_academy_engine.workflow_cli import (
    add_workflow_parser,
    handle_workflow_command,
)
from wanger_academy_engine.youtube_analytics_cli import (
    add_analytics_parser,
    handle_analytics_command,
)
from wanger_academy_engine.youtube_cli import add_youtube_parser, handle_youtube_command


def _parse_iso_date(value: str) -> date:
    """Parse a date argument in the exact YYYY-MM-DD format."""
    try:
        parsed_date = date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "expected a valid date in YYYY-MM-DD format"
        ) from exc
    if parsed_date.isoformat() != value:
        raise argparse.ArgumentTypeError("expected a valid date in YYYY-MM-DD format")
    return parsed_date


def _build_parser() -> argparse.ArgumentParser:
    """Build the command tree for the project-management CLI."""
    parser = argparse.ArgumentParser(prog="wanger-academy")
    parser.add_argument(
        "--version",
        action="version",
        version=f"Wanger Academy Engine {__version__}",
    )
    parser.add_argument(
        "--database",
        type=Path,
        help="use this SQLite database file instead of the default database",
    )

    top_level_commands = parser.add_subparsers(dest="command", required=True)
    web_parser = top_level_commands.add_parser(
        "web", help="run the local web interface"
    )
    web_parser.add_argument("--host", default="127.0.0.1")
    web_parser.add_argument(
        "--port", type=int, help="default: 8765, or the next free port"
    )
    web_parser.add_argument(
        "--no-worker",
        action="store_true",
        help="do not render or publish inside this process",
    )
    web_parser.add_argument(
        "--open-browser", action="store_true", help="open the interface when ready"
    )

    doctor_parser = top_level_commands.add_parser(
        "doctor", help="check that this computer has everything the application needs"
    )
    doctor_parser.add_argument(
        "--strict", action="store_true", help="fail when an optional tool is missing"
    )

    infra_parser = top_level_commands.add_parser(
        "infra", help="manage backups and background workers"
    )
    infra_commands = infra_parser.add_subparsers(dest="infra_command", required=True)
    backup_parser = infra_commands.add_parser(
        "backup", help="create a consistent SQLite backup"
    )
    backup_parser.add_argument("destination", type=Path)
    bundle_parser = infra_commands.add_parser(
        "backup-bundle",
        help="create a verified backup of the domain database and SQLite sidecars",
    )
    bundle_parser.add_argument("destination", type=Path)
    restore_bundle_parser = infra_commands.add_parser(
        "restore-bundle",
        help="restore a verified multi-database backup bundle",
    )
    restore_bundle_parser.add_argument("backup", type=Path)
    restore_bundle_parser.add_argument(
        "--safety-backup",
        type=Path,
        help="required when any target database already exists",
    )
    restore_parser = infra_commands.add_parser(
        "restore", help="restore a verified SQLite backup"
    )
    restore_parser.add_argument("backup", type=Path)
    restore_parser.add_argument(
        "--safety-backup",
        type=Path,
        help=(
            "required when the target database exists; preserves its pre-restore state"
        ),
    )
    for name, text in (
        ("backup-full", "back up databases and media into one verified file"),
        ("backup-verify", "check every file and database in a full backup"),
        ("backup-restore", "restore a full backup; stop the application first"),
    ):
        full_parser = infra_commands.add_parser(name, help=text)
        full_parser.add_argument("file", type=Path)
        full_parser.add_argument(
            "--encrypted",
            action="store_true",
            help="ask for the backup passphrase (or read WANGER_BACKUP_PASSPHRASE)",
        )
    recover_parser = infra_commands.add_parser(
        "recover-account",
        help="print a one-hour link that sets a new web password",
    )
    recover_parser.add_argument("email")
    recover_parser.add_argument("--origin", default="http://127.0.0.1:8765")
    enqueue_parser = infra_commands.add_parser(
        "render-enqueue", help="queue a verified render manifest"
    )
    enqueue_parser.add_argument("manifest", type=Path)
    enqueue_parser.add_argument("--priority", type=int, default=0)
    enqueue_parser.add_argument("--idempotency-key")
    worker_parser = infra_commands.add_parser(
        "worker", help="run the render background worker"
    )
    worker_parser.add_argument(
        "--once", action="store_true", help="process at most one ready job"
    )
    worker_parser.add_argument("--idle-sleep", type=float, default=1.0)
    key_parser = infra_commands.add_parser(
        "key", help="manage provider API keys in the OS keyring"
    )
    key_commands = key_parser.add_subparsers(dest="key_command", required=True)
    key_set = key_commands.add_parser(
        "set", help="securely enter or replace a provider key"
    )
    key_set.add_argument("provider")
    key_delete = key_commands.add_parser("delete", help="delete a provider key")
    key_delete.add_argument("provider")
    key_status = key_commands.add_parser(
        "status", help="check whether a provider key exists"
    )
    key_status.add_argument("provider")
    budget_parser = infra_commands.add_parser(
        "budget", help="configure monthly AI provider usage and cost limits"
    )
    budget_commands = budget_parser.add_subparsers(dest="budget_command", required=True)
    budget_set = budget_commands.add_parser("set", help="set monthly provider limits")
    budget_set.add_argument("provider")
    budget_set.add_argument("--monthly-requests", type=int, default=100)
    budget_set.add_argument("--monthly-input-tokens", type=int, default=200000)
    budget_set.add_argument("--monthly-output-tokens", type=int, default=100000)
    budget_set.add_argument("--monthly-cost-usd", type=float)
    budget_set.add_argument("--input-price-per-million", type=float)
    budget_set.add_argument("--output-price-per-million", type=float)
    budget_show = budget_commands.add_parser("show", help="show current month usage")
    budget_show.add_argument("provider")
    project_parser = top_level_commands.add_parser(
        "project", help="manage documentary projects"
    )
    project_commands = project_parser.add_subparsers(
        dest="project_command", required=True
    )

    create_parser = project_commands.add_parser(
        "create", help="create a documentary project"
    )
    create_parser.add_argument("title", help="project title")
    create_parser.add_argument("--summary", help="short project summary")
    create_parser.add_argument("--topic", help="documentary topic")
    create_parser.add_argument("--audience", help="intended audience")
    create_parser.add_argument(
        "--language",
        dest="languages",
        action="append",
        help="two-letter lowercase language code; repeat for multiple languages",
    )
    create_parser.add_argument(
        "--target-release-date",
        type=_parse_iso_date,
        help="target release date in YYYY-MM-DD format",
    )

    list_parser = project_commands.add_parser("list", help="list documentary projects")
    list_parser.add_argument(
        "--archived",
        action="store_true",
        help="list archived projects instead of active projects",
    )

    show_parser = project_commands.add_parser(
        "show", help="show one documentary project"
    )
    show_parser.add_argument("project_id", type=UUID, help="project UUID")

    archive_parser = project_commands.add_parser(
        "archive", help="archive a documentary project"
    )
    archive_parser.add_argument("project_id", type=UUID, help="project UUID")

    unarchive_parser = project_commands.add_parser(
        "unarchive", help="restore an archived documentary project"
    )
    unarchive_parser.add_argument("project_id", type=UUID, help="project UUID")

    restore_parser = project_commands.add_parser(
        "restore", help="restore an archived documentary project"
    )
    restore_parser.add_argument("project_id", type=UUID, help="project UUID")

    update_parser = project_commands.add_parser(
        "update", help="update a documentary project"
    )
    update_parser.add_argument("project_id", type=UUID, help="project UUID")
    update_parser.add_argument("--title", help="new project title")
    summary_group = update_parser.add_mutually_exclusive_group()
    summary_group.add_argument("--summary", help="new project summary")
    summary_group.add_argument(
        "--clear-summary", action="store_true", help="clear the project summary"
    )
    topic_group = update_parser.add_mutually_exclusive_group()
    topic_group.add_argument("--topic", help="new documentary topic")
    topic_group.add_argument(
        "--clear-topic", action="store_true", help="clear the project topic"
    )
    audience_group = update_parser.add_mutually_exclusive_group()
    audience_group.add_argument("--audience", help="new intended audience")
    audience_group.add_argument(
        "--clear-audience", action="store_true", help="clear the project audience"
    )
    languages_group = update_parser.add_mutually_exclusive_group()
    languages_group.add_argument(
        "--language",
        dest="languages",
        action="append",
        help="replace languages; repeat for multiple two-letter lowercase codes",
    )
    languages_group.add_argument(
        "--clear-languages",
        action="store_true",
        help="remove all project languages",
    )
    release_date_group = update_parser.add_mutually_exclusive_group()
    release_date_group.add_argument(
        "--target-release-date",
        type=_parse_iso_date,
        help="new target release date in YYYY-MM-DD format",
    )
    release_date_group.add_argument(
        "--clear-target-release-date",
        action="store_true",
        help="clear the target release date",
    )
    update_parser.add_argument(
        "--status",
        choices=[status.value for status in ProjectStatus],
        help="new project status",
    )

    add_claim_parser(top_level_commands)
    add_document_parser(top_level_commands)
    add_planning_parser(top_level_commands)
    add_workflow_parser(top_level_commands)
    add_script_parser(top_level_commands)
    add_quality_parser(top_level_commands)
    add_visual_parser(top_level_commands)
    add_narration_parser(top_level_commands)
    add_render_parser(top_level_commands)
    add_youtube_parser(top_level_commands)
    add_analytics_parser(top_level_commands)

    research_parser = top_level_commands.add_parser(
        "research", help="manage research sources and project references"
    )
    research_commands = research_parser.add_subparsers(
        dest="research_command", required=True
    )
    source_parser = research_commands.add_parser("source", help="manage source records")
    source_commands = source_parser.add_subparsers(dest="source_command", required=True)
    source_add = source_commands.add_parser("add", help="add a research source")
    source_add.add_argument("title")
    source_add.add_argument(
        "--type",
        dest="source_type",
        required=True,
        choices=[item.value for item in SourceType],
    )
    source_add.add_argument("--author", action="append", default=[])
    source_add.add_argument("--publisher")
    source_add.add_argument("--publication-date", type=_parse_iso_date)
    source_add.add_argument("--doi")
    source_add.add_argument("--url")
    source_add.add_argument("--language")
    source_add.add_argument("--abstract")
    source_show = source_commands.add_parser("show", help="show a source")
    source_show.add_argument("source_id", type=UUID)
    source_update = source_commands.add_parser("update", help="update a source")
    source_update.add_argument("source_id", type=UUID)
    source_update.add_argument("--title")
    source_update.add_argument(
        "--type", dest="source_type", choices=[item.value for item in SourceType]
    )
    source_update.add_argument("--author", action="append")
    source_update.add_argument("--publisher")
    source_update.add_argument("--clear-publisher", action="store_true")
    source_update.add_argument("--publication-date", type=_parse_iso_date)
    source_update.add_argument("--clear-publication-date", action="store_true")
    source_update.add_argument("--doi")
    source_update.add_argument("--clear-doi", action="store_true")
    source_update.add_argument("--url")
    source_update.add_argument("--clear-url", action="store_true")
    source_update.add_argument("--language")
    source_update.add_argument("--clear-language", action="store_true")
    source_update.add_argument("--abstract")
    source_update.add_argument("--clear-abstract", action="store_true")
    for command_name in ("list", "search"):
        command_parser = source_commands.add_parser(command_name)
        command_parser.add_argument("query", nargs="?", default="")
        command_parser.add_argument(
            "--type", dest="source_type", choices=[item.value for item in SourceType]
        )
        command_parser.add_argument("--limit", type=int, default=50)
        command_parser.add_argument("--offset", type=int, default=0)

    project_research = research_commands.add_parser(
        "project", help="manage sources attached to a project"
    )
    project_commands = project_research.add_subparsers(
        dest="project_research_command", required=True
    )
    attach = project_commands.add_parser("attach", help="attach a source to a project")
    attach.add_argument("project_id", type=UUID)
    attach.add_argument("source_id", type=UUID)
    attach.add_argument(
        "--relevance",
        choices=[item.value for item in SourceRelevance],
        default=SourceRelevance.SUPPORTING.value,
    )
    attach.add_argument("--notes")
    detach = project_commands.add_parser(
        "detach", help="detach a source from a project"
    )
    detach.add_argument("project_id", type=UUID)
    detach.add_argument("source_id", type=UUID)
    project_list = project_commands.add_parser("list", help="list a project's sources")
    project_list.add_argument("project_id", type=UUID)
    add_research_intake_parser(research_commands)
    add_smart_research_parser(research_commands)
    return parser


def _full_backup_command(arguments: argparse.Namespace, database: Path) -> int:
    from wanger_academy_engine import backup
    from wanger_academy_engine.secret_vault import SecretVault

    passphrase = None
    if arguments.encrypted:
        passphrase = os.environ.get("WANGER_BACKUP_PASSPHRASE")
        if not passphrase:
            from getpass import getpass

            passphrase = getpass("Backup passphrase: ")
    if arguments.infra_command == "backup-full":
        vault = SecretVault(database.with_name(database.name + ".secrets.sqlite3"))
        result = backup.create_backup(
            database,
            arguments.file,
            passphrase=passphrase,
            master_key=vault.export_key() if passphrase and vault.names() else None,
        )
        print(f"Backup created and verified: {result['path']}")
    elif arguments.infra_command == "backup-verify":
        result = backup.verify_backup(arguments.file, passphrase=passphrase)
        print("The backup is complete and undamaged.")
    else:
        result = backup.prepare_restore(arguments.file, database, passphrase=passphrase)
        done = backup.finish_restore(database)
        print(f"Restored. The earlier data was kept in: {done['previous_data']}")
        if not done["saved_keys_usable"]:
            print("Saved API keys and accounts must be connected again.")
        if not result["file_key_matches"]:
            print("Media is encrypted: set the same WANGER_FILE_ENCRYPTION_KEY.")
    print(f"Databases: {result['databases']}, media files: {result['media_files']}")
    for name in result["missing_media"][:20]:
        print(f"Missing when the backup was made: {name}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments while preserving the original no-argument behavior."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments:
        print(f"Wanger Academy Engine {__version__}")
        return 0

    safe_console()
    extend_tool_path()
    parser = _build_parser()
    parsed_arguments = parser.parse_args(arguments)
    if parsed_arguments.command == "infra":
        database = parsed_arguments.database or default_database_path()
        runtime_database = database.with_name(database.name + ".runtime.sqlite3")
        if parsed_arguments.infra_command == "backup":
            result = DatabaseBackup.backup(database, parsed_arguments.destination)
            print(f"Backup created: {result['path']}")
            print(f"SHA-256: {result['sha256']}")
            return 0
        if parsed_arguments.infra_command in {
            "backup-full",
            "backup-verify",
            "backup-restore",
        }:
            try:
                return _full_backup_command(parsed_arguments, database)
            except InfrastructureError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1
        if parsed_arguments.infra_command == "recover-account":
            identity = IdentityStore(
                database.with_name(database.name + ".identity.sqlite3")
            )
            email = parsed_arguments.email.strip().casefold()
            for account in identity.list_accounts():
                if account["email"].casefold() == email:
                    token = identity.create_reset_token(account["user_id"])
                    print(f"{parsed_arguments.origin.rstrip('/')}/?reset={token}")
                    print("The link works once and expires in one hour.")
                    return 0
            print("No account uses this email.")
            return 1
        if parsed_arguments.infra_command == "backup-bundle":
            result = DatabaseBackup.backup_bundle(
                database, parsed_arguments.destination
            )
            print(f"Backup bundle created: {result['path']}")
            print(f"Databases: {', '.join(result['databases'])}")
            print(f"SHA-256: {result['sha256']}")
            return 0
        if parsed_arguments.infra_command == "restore-bundle":
            result = DatabaseBackup.restore_bundle(
                parsed_arguments.backup,
                database,
                safety_backup_path=parsed_arguments.safety_backup,
            )
            print(f"Database bundle restored: {result['path']}")
            print(f"Databases: {', '.join(result['databases'])}")
            print(f"SHA-256: {result['sha256']}")
            return 0
        if parsed_arguments.infra_command == "restore":
            result = DatabaseBackup.restore(
                parsed_arguments.backup,
                database,
                safety_backup_path=parsed_arguments.safety_backup,
            )
            print(f"Database restored: {result['path']}")
            print(f"Schema version: {result['schema_version']}")
            print(f"SHA-256: {result['sha256']}")
            return 0
        if parsed_arguments.infra_command == "budget":
            ledger = UsageLedger(runtime_database)
            try:
                if parsed_arguments.budget_command == "set":
                    ledger.set_limits(
                        parsed_arguments.provider,
                        monthly_requests=parsed_arguments.monthly_requests,
                        monthly_input_tokens=parsed_arguments.monthly_input_tokens,
                        monthly_output_tokens=parsed_arguments.monthly_output_tokens,
                        monthly_cost_usd=parsed_arguments.monthly_cost_usd,
                        input_price_per_million=(
                            parsed_arguments.input_price_per_million
                        ),
                        output_price_per_million=(
                            parsed_arguments.output_price_per_million
                        ),
                    )
                summary = ledger.summary(parsed_arguments.provider)
            except (ValueError, InfrastructureError) as exc:
                print(f"Usage budget operation failed: {exc}", file=sys.stderr)
                return 1
            print(f"Provider: {summary['provider_id']}")
            print(f"Month: {summary['month']}")
            print(f"Limits: {summary['limits']}")
            print(f"Usage: {summary['usage']}")
            return 0
        if parsed_arguments.infra_command == "key":
            from getpass import getpass

            secrets_store = APIKeyStore()
            try:
                if parsed_arguments.key_command == "set":
                    secret = getpass("API key (input hidden): ")
                    secrets_store.set(parsed_arguments.provider, secret)
                    print(
                        f"API key saved in OS keyring for {parsed_arguments.provider}."
                    )
                elif parsed_arguments.key_command == "delete":
                    secrets_store.delete(parsed_arguments.provider)
                    print(f"API key deleted for {parsed_arguments.provider}.")
                else:
                    status = (
                        "configured"
                        if secrets_store.get(parsed_arguments.provider)
                        else "not configured"
                    )
                    print(f"{parsed_arguments.provider}: {status}")
            except (InfrastructureError, ValueError) as exc:
                print(f"API key operation failed: {exc}", file=sys.stderr)
                return 1
            return 0
        queue = JobQueue(runtime_database)
        if parsed_arguments.infra_command == "render-enqueue":
            manifest = parsed_arguments.manifest.expanduser().resolve()
            if not manifest.is_file():
                print("Render manifest was not found.", file=sys.stderr)
                return 2
            job_id = queue.enqueue(
                "render",
                {
                    "manifest_path": str(manifest),
                    "timeout_seconds": 3600,
                    "threads": 2,
                },
                priority=parsed_arguments.priority,
                idempotency_key=parsed_arguments.idempotency_key,
            )
            print(f"Render job queued: {job_id}")
            return 0
        if parsed_arguments.infra_command == "worker":
            from wanger_academy_engine.job_runtime import build_media_worker

            worker = build_media_worker(database)
            if parsed_arguments.once:
                message = (
                    "Processed a job."
                    if worker.run_once(queue_name="render", lease_seconds=90)
                    else "No ready jobs."
                )
                print(message)
                return 0
            try:
                worker.run_forever(
                    threading.Event(),
                    queue_name="render",
                    idle_sleep_seconds=parsed_arguments.idle_sleep,
                    lease_seconds=90,
                )
            except KeyboardInterrupt:
                print("Worker stopped.")
            return 0

    if parsed_arguments.command == "doctor":
        from wanger_academy_engine.diagnostics import print_checks, run_checks

        result = print_checks(
            run_checks(parsed_arguments.database or default_database_path())
        )
        return result if result != 3 or parsed_arguments.strict else 0
    if parsed_arguments.command == "web":
        from wanger_academy_engine.web import run_web_server

        return run_web_server(
            host=parsed_arguments.host,
            port=parsed_arguments.port,
            database_path=parsed_arguments.database,
            worker=not parsed_arguments.no_worker,
            open_browser=parsed_arguments.open_browser,
        )
    if (
        parsed_arguments.command == "research"
        and parsed_arguments.research_command == "intake"
    ):
        return handle_research_intake_command(parsed_arguments)
    if (
        parsed_arguments.command == "research"
        and parsed_arguments.research_command == "smart"
    ):
        return handle_smart_research_command(parsed_arguments)
    if parsed_arguments.command == "claim":
        return handle_claim_command(parsed_arguments)
    if parsed_arguments.command == "document":
        return handle_document_command(parsed_arguments)
    if parsed_arguments.command == "plan":
        return handle_planning_command(parsed_arguments)
    if parsed_arguments.command == "workflow":
        return handle_workflow_command(parsed_arguments)
    if parsed_arguments.command == "script":
        return handle_script_command(parsed_arguments)
    if parsed_arguments.command == "quality":
        return handle_quality_command(parsed_arguments)
    if parsed_arguments.command == "visual":
        return handle_visual_command(parsed_arguments)
    if parsed_arguments.command == "narration":
        return handle_narration_command(parsed_arguments)
    if parsed_arguments.command == "render":
        return handle_render_command(parsed_arguments)
    if parsed_arguments.command == "youtube":
        return handle_youtube_command(parsed_arguments)
    if parsed_arguments.command == "analytics":
        return handle_analytics_command(parsed_arguments)

    if parsed_arguments.command == "project":
        if parsed_arguments.project_command == "list":
            repository = ProjectRepository(parsed_arguments.database)
            service = ProjectService(repository)
            projects = service.list_projects(archived=parsed_arguments.archived)
            if not projects:
                print("No projects found.")
                return 0

            for index, project in enumerate(projects):
                if index:
                    print()
                print(f"Title: {project.title}")
                print(f"UUID: {project.project_id}")
                print(f"Status: {project.status.value}")
                print(f"Topic: {project.topic or '-'}")
                print(f"Created At: {project.created_at.isoformat()}")
            return 0

        if parsed_arguments.project_command == "show":
            repository = ProjectRepository(parsed_arguments.database)
            service = ProjectService(repository)
            project = service.get_project(parsed_arguments.project_id)
            if project is None:
                print(
                    f"Project {parsed_arguments.project_id} not found.",
                    file=sys.stderr,
                )
                return 1

            print(f"Title: {project.title}")
            print(f"Project ID: {project.project_id}")
            print(f"Summary: {project.summary or '-'}")
            print(f"Topic: {project.topic or '-'}")
            print(f"Languages: {', '.join(sorted(project.languages)) or '-'}")
            print(f"Audience: {project.audience or '-'}")
            print(f"Status: {project.status.value}")
            print(f"Created At: {project.created_at.isoformat()}")
            print(f"Updated At: {project.updated_at.isoformat()}")
            target_release_date = (
                project.target_release_date.isoformat()
                if project.target_release_date is not None
                else "-"
            )
            print(f"Target Release Date: {target_release_date}")
            archived_at = (
                project.archived_at.isoformat()
                if project.archived_at is not None
                else "-"
            )
            print(f"Archived At: {archived_at}")
            print("Stages:")
            for index, stage in enumerate(project.stages, start=1):
                print(f"  Stage {index}:")
                print(f"    Stage Type: {stage.stage_type.value}")
                print(f"    Status: {stage.status.value}")
                print(f"    Notes: {stage.notes or '-'}")
            return 0

        if parsed_arguments.project_command in ("archive", "unarchive", "restore"):
            repository = ProjectRepository(parsed_arguments.database)
            service = ProjectService(repository)
            operation = (
                service.archive_project
                if parsed_arguments.project_command == "archive"
                else service.unarchive_project
            )
            try:
                project = operation(parsed_arguments.project_id)
            except ProjectNotFoundError:
                print(
                    f"Project {parsed_arguments.project_id} not found.",
                    file=sys.stderr,
                )
                return 1

            if parsed_arguments.project_command == "archive":
                print("Project archived successfully.")
            elif parsed_arguments.project_command == "restore":
                print("Project restored successfully.")
            else:
                print("Project unarchived successfully.")
            print(f"Title: {project.title}")
            print(f"UUID: {project.project_id}")
            return 0

        if parsed_arguments.project_command == "update":
            repository = ProjectRepository(parsed_arguments.database)
            service = ProjectService(repository)
            project = service.get_project(parsed_arguments.project_id)
            if project is None:
                print(
                    f"Project {parsed_arguments.project_id} not found.",
                    file=sys.stderr,
                )
                return 1

            changes = {}
            if parsed_arguments.title is not None:
                changes["title"] = parsed_arguments.title
            for field_name in ("summary", "topic", "audience"):
                value = getattr(parsed_arguments, field_name)
                if value is not None:
                    changes[field_name] = value
                elif getattr(parsed_arguments, f"clear_{field_name}"):
                    changes[field_name] = None
            if parsed_arguments.languages is not None:
                changes["languages"] = frozenset(parsed_arguments.languages)
            elif parsed_arguments.clear_languages:
                changes["languages"] = frozenset()
            if parsed_arguments.target_release_date is not None:
                changes["target_release_date"] = parsed_arguments.target_release_date
            elif parsed_arguments.clear_target_release_date:
                changes["target_release_date"] = None
            if parsed_arguments.status is not None:
                changes["status"] = ProjectStatus(parsed_arguments.status)

            if not changes:
                print(
                    "Error updating project: provide at least one field to change.",
                    file=sys.stderr,
                )
                return 2

            try:
                updated_input = replace(project, **changes)
            except (TypeError, ValueError) as exc:
                print(f"Error updating project: {exc}", file=sys.stderr)
                return 2

            try:
                updated_project = service.update_project(updated_input)
            except ProjectNotFoundError:
                print(
                    f"Project {parsed_arguments.project_id} not found.",
                    file=sys.stderr,
                )
                return 1
            except InvalidStoredProjectError:
                raise
            except (TypeError, ValueError) as exc:
                print(f"Error updating project: {exc}", file=sys.stderr)
                return 2

            print("Project updated successfully.")
            print(f"Title: {updated_project.title}")
            print(f"UUID: {updated_project.project_id}")
            return 0

        if parsed_arguments.project_command == "create":
            repository = ProjectRepository(parsed_arguments.database)
            service = ProjectService(repository)
            try:
                project = service.create_project(
                    parsed_arguments.title,
                    summary=parsed_arguments.summary,
                    topic=parsed_arguments.topic,
                    audience=parsed_arguments.audience,
                    languages=frozenset(parsed_arguments.languages or ()),
                    target_release_date=parsed_arguments.target_release_date,
                )
            except (TypeError, ValueError) as exc:
                print(f"Error creating project: {exc}", file=sys.stderr)
                return 2

            print("Project created successfully.")
            print(f"Title: {project.title}")
            print(f"UUID: {project.project_id}")
            return 0

        print(
            "Project commands are not implemented yet.",
            file=sys.stderr,
        )
        return 2

    if parsed_arguments.command == "research":
        repository = ResearchSourceRepository(parsed_arguments.database)
        service = ResearchService(repository)
        if parsed_arguments.research_command == "source":
            action = parsed_arguments.source_command
            if action == "add":
                try:
                    source = service.create_source(
                        parsed_arguments.title,
                        SourceType(parsed_arguments.source_type),
                        authors=tuple(parsed_arguments.author),
                        publisher=parsed_arguments.publisher,
                        publication_date=parsed_arguments.publication_date,
                        doi=parsed_arguments.doi,
                        url=parsed_arguments.url,
                        language=parsed_arguments.language,
                        abstract=parsed_arguments.abstract,
                    )
                except (TypeError, ValueError) as exc:
                    print(f"Error creating source: {exc}", file=sys.stderr)
                    return 2
                print("Research source created successfully.")
                print(f"Source ID: {source.source_id}")
                print(f"Title: {source.title}")
                return 0
            if action == "update":
                source = service.get_source(parsed_arguments.source_id)
                if source is None:
                    print(
                        f"Research source {parsed_arguments.source_id} not found.",
                        file=sys.stderr,
                    )
                    return 1
                changes = {}
                if parsed_arguments.title is not None:
                    changes["title"] = parsed_arguments.title
                if parsed_arguments.source_type is not None:
                    changes["source_type"] = SourceType(parsed_arguments.source_type)
                if parsed_arguments.author is not None:
                    changes["authors"] = tuple(parsed_arguments.author)
                for field_name in (
                    "publisher",
                    "publication_date",
                    "doi",
                    "url",
                    "language",
                    "abstract",
                ):
                    value = getattr(parsed_arguments, field_name)
                    if value is not None:
                        changes[field_name] = value
                    elif getattr(parsed_arguments, f"clear_{field_name}"):
                        changes[field_name] = None
                if not changes:
                    print(
                        "Error updating source: provide at least one field to change.",
                        file=sys.stderr,
                    )
                    return 2
                try:
                    updated = service.save_source(replace(source, **changes))
                except (TypeError, ValueError) as exc:
                    print(f"Error updating source: {exc}", file=sys.stderr)
                    return 2
                print("Research source updated successfully.")
                print(f"Source ID: {updated.source_id}")
                print(f"Title: {updated.title}")
                return 0
            if action == "show":
                source = service.get_source(parsed_arguments.source_id)
                if source is None:
                    print(
                        f"Research source {parsed_arguments.source_id} not found.",
                        file=sys.stderr,
                    )
                    return 1
                print(f"Source ID: {source.source_id}")
                print(f"Title: {source.title}")
                print(f"Type: {source.source_type.value}")
                print(f"Authors: {'; '.join(source.authors) or '-'}")
                print(f"Publisher: {source.publisher or '-'}")
                print(f"Publication Date: {source.publication_date or '-'}")
                print(f"DOI: {source.doi or '-'}")
                print(f"URL: {source.url or '-'}")
                print(f"Language: {source.language or '-'}")
                print(f"Abstract: {source.abstract or '-'}")
                return 0
            results = service.search_sources(
                parsed_arguments.query,
                source_type=SourceType(parsed_arguments.source_type)
                if parsed_arguments.source_type
                else None,
                limit=parsed_arguments.limit,
                offset=parsed_arguments.offset,
            )
            if not results:
                print("No research sources found.")
                return 0
            for index, source in enumerate(results):
                if index:
                    print()
                print(f"Title: {source.title}")
                print(f"Source ID: {source.source_id}")
                print(f"Type: {source.source_type.value}")
                print(f"DOI: {source.doi or '-'}")
            return 0

        action = parsed_arguments.project_research_command
        if action == "attach":
            try:
                association = service.attach_source(
                    parsed_arguments.project_id,
                    parsed_arguments.source_id,
                    relevance=SourceRelevance(parsed_arguments.relevance),
                    notes=parsed_arguments.notes,
                )
            except (LookupError, TypeError, ValueError) as exc:
                print(f"Error attaching source: {exc}", file=sys.stderr)
                return 1
            print("Research source attached successfully.")
            print(f"Project ID: {association.project_id}")
            print(f"Source ID: {association.source_id}")
            return 0
        if action == "detach":
            if service.detach_source(
                parsed_arguments.project_id, parsed_arguments.source_id
            ):
                print("Research source detached successfully.")
                return 0
            print("Project-source association not found.", file=sys.stderr)
            return 1
        associations = service.list_project_sources(parsed_arguments.project_id)
        if not associations:
            print("No research sources attached to this project.")
            return 0
        for association in associations:
            source = service.get_source(association.source_id)
            print(f"Title: {source.title if source else '[missing source]'}")
            print(f"Source ID: {association.source_id}")
            print(f"Relevance: {association.relevance.value}")
            print(f"Notes: {association.notes or '-'}")
            print()
        return 0

    return 0
