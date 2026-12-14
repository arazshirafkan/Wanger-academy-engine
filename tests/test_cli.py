"""Tests for the initial command-line entry point."""

import ast
import inspect
import subprocess
import sys
import tomllib
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest

from wanger_academy_engine import cli as cli_module
from wanger_academy_engine.cli import _build_parser, main
from wanger_academy_engine.models import DocumentaryProject
from wanger_academy_engine.repositories import ProjectRepository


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
    assert arguments.target_release_date == date(2027, 8, 9)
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


def test_project_create_works_with_a_temporary_database(
    tmp_path: Path,
    capsys,
) -> None:
    database_path = tmp_path / "project-create.sqlite3"

    assert (
        main(
            [
                "--database",
                str(database_path),
                "project",
                "create",
                "Test",
            ]
        )
        == 0
    )

    assert "Project created successfully." in capsys.readouterr().out
    assert ProjectRepository(database_path).list_all()[0].title == "Test"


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


def test_project_create_forwards_all_options_to_service(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    database_path = tmp_path / "forwarded.sqlite3"
    repository_paths = []
    service_calls = []
    project = DocumentaryProject(title="Forwarded documentary")

    class RecordingRepository:
        def __init__(self, database_path=None) -> None:
            repository_paths.append(database_path)

    class RecordingService:
        def __init__(self, repository) -> None:
            self.repository = repository

        def create_project(self, title, **kwargs):
            service_calls.append((title, kwargs))
            return project

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", RecordingService)

    result = main(
        [
            "--database",
            str(database_path),
            "project",
            "create",
            "Forwarded documentary",
            "--summary",
            "Summary",
            "--topic",
            "Engineering",
            "--audience",
            "Students",
            "--language",
            "en",
            "--language",
            "fa",
            "--target-release-date",
            "2028-04-05",
        ]
    )

    assert result == 0
    assert repository_paths == [database_path]
    assert service_calls == [
        (
            "Forwarded documentary",
            {
                "summary": "Summary",
                "topic": "Engineering",
                "audience": "Students",
                "languages": frozenset({"en", "fa"}),
                "target_release_date": date(2028, 4, 5),
            },
        )
    ]
    output = capsys.readouterr().out
    assert "Forwarded documentary" in output
    assert str(project.project_id) in output


def test_project_create_without_database_option_uses_repository_default(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    repository_paths = []
    project = DocumentaryProject(title="Default database documentary")

    class RecordingRepository:
        def __init__(self, database_path=None) -> None:
            repository_paths.append(database_path)

    class RecordingService:
        def __init__(self, repository) -> None:
            self.repository = repository

        def create_project(self, title, **kwargs):
            return project

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", RecordingService)

    assert main(["project", "create", "Default database documentary"]) == 0

    assert repository_paths == [None]
    assert str(project.project_id) in capsys.readouterr().out


def test_project_create_persists_and_restores_project_with_sqlite(
    tmp_path, capsys
) -> None:
    database_path = tmp_path / "integration" / "projects.sqlite3"

    result = main(
        [
            "--database",
            str(database_path),
            "project",
            "create",
            "SQLite documentary",
            "--summary",
            "Saved summary",
            "--topic",
            "Documentary topic",
            "--audience",
            "General audience",
            "--language",
            "en",
            "--language",
            "fa",
            "--target-release-date",
            "2028-04-05",
        ]
    )

    output = capsys.readouterr().out
    project_id_line = next(
        line for line in output.splitlines() if line.startswith("UUID: ")
    )
    project_id = UUID(project_id_line.removeprefix("UUID: "))
    stored_project = ProjectRepository(database_path).get_by_id(project_id)

    assert result == 0
    assert database_path.is_file()
    assert "SQLite documentary" in output
    assert stored_project is not None
    assert stored_project.title == "SQLite documentary"
    assert stored_project.summary == "Saved summary"
    assert stored_project.topic == "Documentary topic"
    assert stored_project.audience == "General audience"
    assert stored_project.languages == frozenset({"en", "fa"})
    assert stored_project.target_release_date == date(2028, 4, 5)


def test_invalid_target_release_date_is_reported_by_argparse(
    tmp_path: Path,
    capsys,
) -> None:
    database_path = tmp_path / "must-not-be-created.sqlite3"

    with pytest.raises(SystemExit) as result:
        main(
            [
                "--database",
                str(database_path),
                "project",
                "create",
                "Invalid date project",
                "--target-release-date",
                "2027-02-30",
            ]
        )

    assert result.value.code == 2
    assert "YYYY-MM-DD" in capsys.readouterr().err
    assert not database_path.exists()


@pytest.mark.parametrize(
    ("title", "languages", "expected_error"),
    [
        ("   ", [], "title must not be empty"),
        ("Invalid language project", ["EN"], "two lowercase letters"),
    ],
)
def test_project_create_reports_model_validation_errors_without_saving(
    tmp_path: Path,
    capsys,
    title: str,
    languages: list[str],
    expected_error: str,
) -> None:
    database_path = tmp_path / "invalid-input.sqlite3"
    arguments = ["--database", str(database_path), "project", "create", title]
    for language in languages:
        arguments.extend(["--language", language])

    assert main(arguments) == 2

    error_output = capsys.readouterr().err
    assert "Error creating project:" in error_output
    assert expected_error in error_output
    assert ProjectRepository(database_path).list_all() == ()


def test_cli_does_not_import_or_call_sqlite_directly() -> None:
    cli_tree = ast.parse(inspect.getsource(cli_module))

    assert not any(
        isinstance(node, ast.Import)
        and any(alias.name == "sqlite3" for alias in node.names)
        for node in ast.walk(cli_tree)
    )
    assert not any(
        isinstance(node, ast.Attribute) and node.attr in {"execute", "executemany"}
        for node in ast.walk(cli_tree)
    )
