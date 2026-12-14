"""Tests for the initial command-line entry point."""

import subprocess
import sys
import tomllib
from pathlib import Path
from uuid import UUID

import pytest

from wanger_academy_engine.cli import _build_parser, main


def test_main_prints_name_and_version(capsys) -> None:
    assert main([]) == 0
    assert capsys.readouterr().out == "Wanger Academy Engine 0.1.0\n"


def test_module_entry_point_runs_successfully() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "wanger_academy_engine"],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    assert result.stdout == "Wanger Academy Engine 0.1.0\n"


def test_version_option_prints_name_and_version(capsys) -> None:
    with pytest.raises(SystemExit) as result:
        main(["--version"])

    assert result.value.code == 0
    assert capsys.readouterr().out == "Wanger Academy Engine 0.1.0\n"


def test_parser_recognizes_project_create_and_its_arguments(tmp_path: Path) -> None:
    database_path = tmp_path / "projects.sqlite3"

    arguments = _build_parser().parse_args(
        [
            "--database",
            str(database_path),
            "project",
            "create",
            "Documentary title",
            "--summary",
            "A short summary",
            "--topic",
            "Infrastructure",
            "--audience",
            "Engineering students",
            "--language",
            "en",
            "--language",
            "fa",
            "--target-release-date",
            "2027-08-09",
        ]
    )

    assert arguments.command == "project"
    assert arguments.project_command == "create"
    assert arguments.title == "Documentary title"
    assert arguments.summary == "A short summary"
    assert arguments.topic == "Infrastructure"
    assert arguments.audience == "Engineering students"
    assert arguments.languages == ["en", "fa"]
    assert arguments.target_release_date == "2027-08-09"
    assert arguments.database == database_path


def test_parser_recognizes_project_list() -> None:
    arguments = _build_parser().parse_args(["project", "list"])

    assert arguments.command == "project"
    assert arguments.project_command == "list"


def test_parser_recognizes_project_show_with_uuid() -> None:
    project_id = UUID("12345678-1234-5678-1234-567812345678")

    arguments = _build_parser().parse_args(["project", "show", str(project_id)])

    assert arguments.command == "project"
    assert arguments.project_command == "show"
    assert arguments.project_id == project_id


def test_incomplete_project_create_shows_argparse_error(capsys) -> None:
    with pytest.raises(SystemExit) as result:
        main(["project", "create"])

    assert result.value.code == 2
    error_output = capsys.readouterr().err
    assert "usage:" in error_output
    assert "title" in error_output


def test_project_command_is_explicitly_not_implemented_yet(capsys) -> None:
    assert main(["project", "list"]) == 2
    assert "not implemented yet" in capsys.readouterr().err


def test_project_create_is_not_implemented_yet(capsys) -> None:
    assert main(["project", "create", "Test"]) == 2
    assert "not implemented yet" in capsys.readouterr().err


def test_project_show_is_not_implemented_yet(capsys) -> None:
    project_id = UUID("12345678-1234-5678-1234-567812345678")

    assert main(["project", "show", str(project_id)]) == 2
    assert "not implemented yet" in capsys.readouterr().err


def test_database_option_after_subcommand_is_rejected(capsys, tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as result:
        main(["project", "list", "--database", str(tmp_path / "projects.sqlite3")])

    assert result.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_console_script_is_configured_in_pyproject() -> None:
    project_root = Path(__file__).resolve().parents[1]
    pyproject = tomllib.loads((project_root / "pyproject.toml").read_text())

    assert pyproject["project"]["scripts"]["wanger-academy"] == (
        "wanger_academy_engine.cli:main"
    )
