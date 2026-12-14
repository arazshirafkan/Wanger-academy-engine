"""Command-line parser and entry point."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

from wanger_academy_engine import __version__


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
        help="target release date in YYYY-MM-DD format",
    )

    project_commands.add_parser("list", help="list documentary projects")

    show_parser = project_commands.add_parser(
        "show", help="show one documentary project"
    )
    show_parser.add_argument("project_id", type=UUID, help="project UUID")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments while preserving the original no-argument behavior."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments:
        print(f"Wanger Academy Engine {__version__}")
        return 0

    parser = _build_parser()
    parsed_arguments = parser.parse_args(arguments)
    if parsed_arguments.command == "project":
        print(
            "Project commands are not implemented yet.",
            file=sys.stderr,
        )
        return 2

    return 0
