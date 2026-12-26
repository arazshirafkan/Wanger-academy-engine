"""Tests for the initial command-line entry point."""

import ast
import inspect
import subprocess
import sys
import tomllib
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import UUID

import pytest

from wanger_academy_engine import __version__
from wanger_academy_engine import cli as cli_module
from wanger_academy_engine.cli import _build_parser, main
from wanger_academy_engine.models import (
    DocumentaryProject,
    PipelineStage,
    ProjectStatus,
    StageStatus,
    StageType,
)
from wanger_academy_engine.repositories import (
    InvalidStoredProjectError,
    ProjectRepository,
)
from wanger_academy_engine.services import ProjectNotFoundError


def _install_update_cli_fakes(
    monkeypatch: pytest.MonkeyPatch,
    project: DocumentaryProject | None,
    *,
    get_error: Exception | None = None,
    update_error: Exception | None = None,
) -> dict[str, list]:
    calls: dict[str, list] = {"paths": [], "get": [], "updates": []}

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            calls["paths"].append(path)

    class RecordingService:
        def __init__(self, repository) -> None:
            self.repository = repository

        def get_project(self, project_id):
            calls["get"].append(project_id)
            if get_error is not None:
                raise get_error
            return project

        def update_project(self, updated_project):
            calls["updates"].append(updated_project)
            if update_error is not None:
                raise update_error
            return updated_project

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", RecordingService)
    return calls


def _update_test_project() -> DocumentaryProject:
    created_at = datetime(2024, 1, 2, 3, 4, tzinfo=UTC)
    return DocumentaryProject(
        title="Original documentary",
        project_id=UUID("12345678-1234-5678-1234-567812345678"),
        summary="Original summary",
        topic="Original topic",
        languages=frozenset({"en", "fa"}),
        audience="Original audience",
        status=ProjectStatus.ACTIVE,
        created_at=created_at,
        updated_at=datetime(2024, 1, 3, 3, 4, tzinfo=UTC),
        target_release_date=date(2025, 5, 6),
        stages=(
            PipelineStage(StageType.RESEARCH, StageStatus.COMPLETE, "Notes"),
            *tuple(PipelineStage(stage_type) for stage_type in list(StageType)[1:]),
        ),
    )


def test_main_prints_name_and_version(capsys) -> None:
    assert main([]) == 0
    assert capsys.readouterr().out == f"Wanger Academy Engine {__version__}\n"


def test_module_entry_point_runs_successfully() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "wanger_academy_engine"],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    assert result.stdout == f"Wanger Academy Engine {__version__}\n"


def test_version_option_prints_name_and_version(capsys) -> None:
    with pytest.raises(SystemExit) as result:
        main(["--version"])

    assert result.value.code == 0
    assert capsys.readouterr().out == f"Wanger Academy Engine {__version__}\n"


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
    assert arguments.archived is False


def test_parser_recognizes_archived_project_list() -> None:
    arguments = _build_parser().parse_args(["project", "list", "--archived"])

    assert arguments.project_command == "list"
    assert arguments.archived is True


def test_parser_recognizes_project_show_with_uuid() -> None:
    project_id = UUID("12345678-1234-5678-1234-567812345678")

    arguments = _build_parser().parse_args(["project", "show", str(project_id)])

    assert arguments.command == "project"
    assert arguments.project_command == "show"
    assert arguments.project_id == project_id


@pytest.mark.parametrize("command", ["archive", "unarchive", "restore"])
def test_parser_recognizes_archive_commands_with_uuid(command: str) -> None:
    project_id = UUID("12345678-1234-5678-1234-567812345678")

    arguments = _build_parser().parse_args(["project", command, str(project_id)])

    assert arguments.project_command == command
    assert arguments.project_id == project_id


def test_parser_recognizes_project_update_options(tmp_path: Path) -> None:
    project_id = UUID("12345678-1234-5678-1234-567812345678")
    database_path = tmp_path / "update-parser.sqlite3"

    arguments = _build_parser().parse_args(
        [
            "--database",
            str(database_path),
            "project",
            "update",
            str(project_id),
            "--title",
            "New title",
            "--summary",
            "New summary",
            "--topic",
            "New topic",
            "--audience",
            "New audience",
            "--language",
            "en",
            "--language",
            "fa",
            "--target-release-date",
            "2028-04-05",
            "--status",
            ProjectStatus.ON_HOLD.value,
        ]
    )

    assert arguments.project_command == "update"
    assert arguments.project_id == project_id
    assert arguments.database == database_path
    assert arguments.title == "New title"
    assert arguments.summary == "New summary"
    assert arguments.topic == "New topic"
    assert arguments.audience == "New audience"
    assert arguments.languages == ["en", "fa"]
    assert arguments.target_release_date == date(2028, 4, 5)
    assert arguments.status == ProjectStatus.ON_HOLD.value


@pytest.mark.parametrize("status", list(ProjectStatus))
def test_update_parser_accepts_each_project_status(status: ProjectStatus) -> None:
    arguments = _build_parser().parse_args(
        [
            "project",
            "update",
            "12345678-1234-5678-1234-567812345678",
            "--status",
            status.value,
        ]
    )

    assert arguments.status == status.value


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--summary", "text", "--clear-summary"], "not allowed with argument"),
        (["--topic", "text", "--clear-topic"], "not allowed with argument"),
        (["--audience", "text", "--clear-audience"], "not allowed with argument"),
        (["--language", "en", "--clear-languages"], "not allowed with argument"),
        (
            ["--target-release-date", "2028-04-05", "--clear-target-release-date"],
            "not allowed with argument",
        ),
    ],
)
def test_update_parser_rejects_set_and_clear_options_together(
    options: list[str],
    message: str,
    capsys,
) -> None:
    with pytest.raises(SystemExit) as result:
        main(
            [
                "project",
                "update",
                "12345678-1234-5678-1234-567812345678",
                *options,
            ]
        )

    assert result.value.code == 2
    assert message in capsys.readouterr().err


def test_incomplete_project_create_shows_argparse_error(capsys) -> None:
    with pytest.raises(SystemExit) as result:
        main(["project", "create"])

    assert result.value.code == 2
    error_output = capsys.readouterr().err
    assert "usage:" in error_output
    assert "title" in error_output


def test_project_list_empty_uses_temporary_database(
    tmp_path: Path,
    capsys,
) -> None:
    database_path = tmp_path / "empty-project-list.sqlite3"

    assert main(["--database", str(database_path), "project", "list"]) == 0

    assert capsys.readouterr().out == "No projects found.\n"
    assert database_path.is_file()


def test_project_list_displays_projects_in_service_order(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "custom-list.sqlite3"
    repository_paths = []
    first = DocumentaryProject(
        title="First returned",
        project_id=UUID("11111111-1111-4111-8111-111111111111"),
        topic="Infrastructure",
        status=ProjectStatus.ON_HOLD,
        created_at=datetime(2025, 1, 2, 3, 4, tzinfo=UTC),
    )
    second = DocumentaryProject(
        title="Second returned",
        project_id=UUID("22222222-2222-4222-8222-222222222222"),
        topic=None,
        created_at=datetime(2024, 6, 7, 8, 9, tzinfo=UTC),
    )
    third = DocumentaryProject(
        title="Third returned",
        project_id=UUID("33333333-3333-4333-8333-333333333333"),
        topic="   ",
    )

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            repository_paths.append(path)

    class RecordingService:
        def __init__(self, repository) -> None:
            self.repository = repository

        def list_projects(self, *, archived=False):
            return (first, second, third)

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", RecordingService)

    assert main(["--database", str(database_path), "project", "list"]) == 0

    output = capsys.readouterr().out
    assert repository_paths == [database_path]
    assert (
        output.index("Title: First returned")
        < output.index("Title: Second returned")
        < output.index("Title: Third returned")
    )
    assert "UUID: 11111111-1111-4111-8111-111111111111" in output
    assert "Status: on_hold" in output
    assert "Topic: Infrastructure" in output
    assert "Created At: 2025-01-02T03:04:00+00:00" in output
    assert "UUID: 22222222-2222-4222-8222-222222222222" in output
    assert "Topic: -" in output
    assert "Created At: 2024-06-07T08:09:00+00:00" in output
    assert "Title: Third returned" in output
    assert "Created At: " + third.created_at.isoformat() in output
    assert output.count("Topic: -") == 2


def test_project_list_default_database_path_uses_repository_default(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    repository_paths = []

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            repository_paths.append(path)

    class EmptyService:
        def __init__(self, repository) -> None:
            self.repository = repository

        def list_projects(self, *, archived=False):
            return ()

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", EmptyService)

    assert main(["project", "list"]) == 0

    assert repository_paths == [None]
    assert capsys.readouterr().out == "No projects found.\n"


def test_project_list_propagates_service_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = RuntimeError("listing failed")

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            pass

    class FailingService:
        def __init__(self, repository) -> None:
            pass

        def list_projects(self, *, archived=False):
            raise error

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", FailingService)

    with pytest.raises(RuntimeError, match="listing failed") as result:
        main(["project", "list"])

    assert result.value is error


@pytest.mark.parametrize(
    ("arguments", "expected_archived"),
    [
        (["project", "list"], False),
        (["project", "list", "--archived"], True),
    ],
)
def test_project_list_selects_archive_state_through_service(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    arguments: list[str],
    expected_archived: bool,
) -> None:
    calls = []

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            pass

    class RecordingService:
        def __init__(self, repository) -> None:
            pass

        def list_projects(self, *, archived):
            calls.append(archived)
            return ()

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", RecordingService)

    assert main(arguments) == 0
    assert calls == [expected_archived]
    assert capsys.readouterr().out == "No projects found.\n"


def test_project_list_integrates_with_repository_and_custom_database(
    tmp_path: Path,
    capsys,
) -> None:
    database_path = tmp_path / "list-integration" / "projects.sqlite3"
    repository = ProjectRepository(database_path)
    repository.save(
        DocumentaryProject(
            title="Persisted documentary",
            topic="History",
            created_at=datetime(2025, 2, 3, 4, 5, tzinfo=UTC),
            updated_at=datetime(2025, 2, 3, 4, 5, tzinfo=UTC),
        )
    )

    assert main(["--database", str(database_path), "project", "list"]) == 0

    output = capsys.readouterr().out
    assert "Title: Persisted documentary" in output
    assert "Status: active" in output
    assert "Topic: History" in output
    assert "Created At: 2025-02-03T04:05:00+00:00" in output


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


def test_project_show_displays_all_project_fields_and_stages(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    tmp_path: Path,
) -> None:
    project_id = UUID("12345678-1234-5678-1234-567812345678")
    project = DocumentaryProject(
        title="Full documentary",
        project_id=project_id,
        summary="A complete summary",
        topic="History",
        languages=frozenset({"fa", "en"}),
        audience="Researchers",
        status=ProjectStatus.ON_HOLD,
        created_at=datetime(2025, 1, 2, 3, 4, tzinfo=UTC),
        updated_at=datetime(2025, 2, 3, 4, 5, tzinfo=UTC),
        target_release_date=date(2026, 6, 7),
        stages=(
            PipelineStage(
                StageType.RESEARCH,
                StageStatus.COMPLETE,
                "Sources collected",
            ),
            PipelineStage(StageType.WRITING, StageStatus.IN_PROGRESS, "Drafting"),
            PipelineStage(StageType.PRODUCTION, notes="Filming scheduled"),
            PipelineStage(StageType.REVIEW),
            PipelineStage(StageType.PUBLICATION),
        ),
    )
    database_path = tmp_path / "show.sqlite3"
    repository_paths = []
    service_calls = []

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            repository_paths.append(path)

    class RecordingService:
        def __init__(self, repository) -> None:
            self.repository = repository

        def get_project(self, requested_id):
            service_calls.append(requested_id)
            return project

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", RecordingService)

    assert (
        main(["--database", str(database_path), "project", "show", str(project_id)])
        == 0
    )

    output = capsys.readouterr().out
    assert repository_paths == [database_path]
    assert service_calls == [project_id]
    assert "Title: Full documentary" in output
    assert f"Project ID: {project_id}" in output
    assert "Summary: A complete summary" in output
    assert "Topic: History" in output
    assert "Languages: en, fa" in output
    assert "Audience: Researchers" in output
    assert "Status: on_hold" in output
    assert "Created At: 2025-01-02T03:04:00+00:00" in output
    assert "Updated At: 2025-02-03T04:05:00+00:00" in output
    assert "Target Release Date: 2026-06-07" in output
    assert "Archived At: -" in output
    for stage_type in StageType:
        assert f"Stage Type: {stage_type.value}" in output
    assert "Status: complete" in output
    assert "Status: in_progress" in output
    assert "Notes: Sources collected" in output
    assert "Notes: Drafting" in output
    assert "Notes: Filming scheduled" in output
    assert (
        sum(
            line.startswith("  Stage ") and not line.startswith("    ")
            for line in output.splitlines()
        )
        == 5
    )


def test_project_show_displays_none_optional_values_as_dashes(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    project = DocumentaryProject(title="Minimal documentary")

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            pass

    class RecordingService:
        def __init__(self, repository) -> None:
            pass

        def get_project(self, project_id):
            return project

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", RecordingService)

    assert main(["project", "show", str(project.project_id)]) == 0

    output = capsys.readouterr().out
    assert "Summary: -" in output
    assert "Topic: -" in output
    assert "Languages: -" in output
    assert "Audience: -" in output
    assert "Target Release Date: -" in output
    assert output.count("Notes: -") == 5


def test_project_show_not_found_prints_message_and_returns_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    project_id = UUID("12345678-1234-5678-1234-567812345678")
    calls = []

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            pass

    class MissingService:
        def __init__(self, repository) -> None:
            pass

        def get_project(self, requested_id):
            calls.append(requested_id)
            return None

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", MissingService)

    assert main(["project", "show", str(project_id)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"Project {project_id} not found.\n"
    assert calls == [project_id]


def test_project_show_rejects_invalid_uuid_before_repository_or_service(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    def unexpected_call(*args, **kwargs):
        raise AssertionError("repository or service should not be constructed")

    monkeypatch.setattr(cli_module, "ProjectRepository", unexpected_call)
    monkeypatch.setattr(cli_module, "ProjectService", unexpected_call)

    with pytest.raises(SystemExit) as result:
        main(["project", "show", "not-a-uuid"])

    assert result.value.code == 2
    assert "invalid UUID" in capsys.readouterr().err


def test_project_show_without_database_option_uses_repository_default(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    project = DocumentaryProject(title="Default database show")
    repository_paths = []

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            repository_paths.append(path)

    class RecordingService:
        def __init__(self, repository) -> None:
            self.repository = repository

        def get_project(self, project_id):
            return project

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", RecordingService)

    assert main(["project", "show", str(project.project_id)]) == 0

    assert repository_paths == [None]
    assert "Title: Default database show" in capsys.readouterr().out


def test_project_show_with_custom_database_reads_from_sqlite(
    tmp_path: Path,
    capsys,
) -> None:
    database_path = tmp_path / "show-integration" / "projects.sqlite3"
    repository = ProjectRepository(database_path)
    project = DocumentaryProject(
        title="Stored show documentary",
        summary="Persisted summary",
        languages=frozenset({"fa", "en"}),
    )
    repository.save(project)

    assert (
        main(
            [
                "--database",
                str(database_path),
                "project",
                "show",
                str(project.project_id),
            ]
        )
        == 0
    )

    output = capsys.readouterr().out
    assert "Title: Stored show documentary" in output
    assert "Project ID: " + str(project.project_id) in output
    assert "Summary: Persisted summary" in output
    assert "Languages: en, fa" in output


@pytest.mark.parametrize(
    ("command", "method_name", "success_message"),
    [
        ("archive", "archive_project", "Project archived successfully."),
        ("unarchive", "unarchive_project", "Project unarchived successfully."),
        ("restore", "unarchive_project", "Project restored successfully."),
    ],
)
def test_project_archive_commands_call_service_and_report_success(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    tmp_path: Path,
    command: str,
    method_name: str,
    success_message: str,
) -> None:
    project = DocumentaryProject(title="Archive target")
    database_path = tmp_path / f"{command}.sqlite3"
    paths = []
    calls = []

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            paths.append(path)

    class RecordingService:
        def __init__(self, repository) -> None:
            pass

        def archive_project(self, project_id):
            calls.append(("archive_project", project_id))
            return project

        def unarchive_project(self, project_id):
            calls.append(("unarchive_project", project_id))
            return project

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", RecordingService)

    assert (
        main(
            [
                "--database",
                str(database_path),
                "project",
                command,
                str(project.project_id),
            ]
        )
        == 0
    )

    assert paths == [database_path]
    assert calls == [(method_name, project.project_id)]
    output = capsys.readouterr().out
    assert success_message in output
    assert f"Title: {project.title}" in output
    assert f"UUID: {project.project_id}" in output


@pytest.mark.parametrize("command", ["archive", "unarchive", "restore"])
def test_project_archive_commands_report_missing_project(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    command: str,
) -> None:
    project_id = UUID("12345678-1234-5678-1234-567812345678")

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            pass

    class MissingService:
        def __init__(self, repository) -> None:
            pass

        def archive_project(self, requested_id):
            raise ProjectNotFoundError(f"Project {requested_id} was not found.")

        def unarchive_project(self, requested_id):
            raise ProjectNotFoundError(f"Project {requested_id} was not found.")

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", MissingService)

    assert main(["project", command, str(project_id)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"Project {project_id} not found.\n"


@pytest.mark.parametrize("command", ["archive", "unarchive", "restore"])
def test_project_archive_commands_reject_invalid_uuid_before_database_access(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    command: str,
) -> None:
    def unexpected_access(*args, **kwargs):
        raise AssertionError("repository or service should not be constructed")

    monkeypatch.setattr(cli_module, "ProjectRepository", unexpected_access)
    monkeypatch.setattr(cli_module, "ProjectService", unexpected_access)

    with pytest.raises(SystemExit) as result:
        main(["project", command, "not-a-uuid"])

    assert result.value.code == 2
    assert "invalid UUID" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["archive", "unarchive", "restore"])
def test_project_archive_commands_propagate_unexpected_service_errors(
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    error = RuntimeError("archive operation failed")

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            pass

    class FailingService:
        def __init__(self, repository) -> None:
            pass

        def archive_project(self, project_id):
            raise error

        def unarchive_project(self, project_id):
            raise error

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", FailingService)

    with pytest.raises(RuntimeError, match="archive operation failed") as result:
        main(["project", command, "12345678-1234-5678-1234-567812345678"])

    assert result.value is error


def test_archive_cli_list_and_show_integrate_with_temporary_sqlite(
    tmp_path: Path,
    capsys,
) -> None:
    database_path = tmp_path / "archive-cli-integration" / "projects.sqlite3"
    repository = ProjectRepository(database_path)
    archived = DocumentaryProject(
        title="Archived documentary",
        languages=frozenset({"en", "fa"}),
    )
    active = DocumentaryProject(title="Active documentary")
    repository.save(archived)
    repository.save(active)

    assert (
        main(
            [
                "--database",
                str(database_path),
                "project",
                "archive",
                str(archived.project_id),
            ]
        )
        == 0
    )
    archive_time = (
        ProjectRepository(database_path).get_by_id(archived.project_id).archived_at
    )
    assert archive_time is not None
    capsys.readouterr()

    assert main(["--database", str(database_path), "project", "list"]) == 0
    active_output = capsys.readouterr().out
    assert "Title: Active documentary" in active_output
    assert "Title: Archived documentary" not in active_output

    assert (
        main(
            [
                "--database",
                str(database_path),
                "project",
                "list",
                "--archived",
            ]
        )
        == 0
    )
    archived_output = capsys.readouterr().out
    assert "Title: Archived documentary" in archived_output
    assert "Title: Active documentary" not in archived_output

    assert (
        main(
            [
                "--database",
                str(database_path),
                "project",
                "show",
                str(archived.project_id),
            ]
        )
        == 0
    )
    show_output = capsys.readouterr().out
    assert "Title: Archived documentary" in show_output
    assert f"Archived At: {archive_time.isoformat()}" in show_output

    assert (
        main(
            [
                "--database",
                str(database_path),
                "project",
                "unarchive",
                str(archived.project_id),
            ]
        )
        == 0
    )
    assert "Project unarchived successfully." in capsys.readouterr().out
    restored = ProjectRepository(database_path).get_by_id(archived.project_id)
    assert restored is not None
    assert restored.archived_at is None


def test_project_show_propagates_unexpected_service_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = RuntimeError("lookup failed")

    class RecordingRepository:
        def __init__(self, path=None) -> None:
            pass

    class FailingService:
        def __init__(self, repository) -> None:
            pass

        def get_project(self, project_id):
            raise error

    monkeypatch.setattr(cli_module, "ProjectRepository", RecordingRepository)
    monkeypatch.setattr(cli_module, "ProjectService", FailingService)

    with pytest.raises(RuntimeError, match="lookup failed") as result:
        main(["project", "show", "12345678-1234-5678-1234-567812345678"])

    assert result.value is error


def test_project_show_propagates_repository_construction_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = RuntimeError("repository initialization failed")

    def fail_repository_initialization(path=None):
        raise error

    monkeypatch.setattr(cli_module, "ProjectRepository", fail_repository_initialization)

    with pytest.raises(
        RuntimeError, match="repository initialization failed"
    ) as result:
        main(["project", "show", "12345678-1234-5678-1234-567812345678"])

    assert result.value is error


def test_project_update_changes_only_requested_fields(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    tmp_path: Path,
) -> None:
    original = _update_test_project()
    original_values = (
        original.title,
        original.summary,
        original.topic,
        original.languages,
        original.audience,
        original.status,
        original.created_at,
        original.updated_at,
        original.target_release_date,
        original.stages,
    )
    calls = _install_update_cli_fakes(monkeypatch, original)
    database_path = tmp_path / "update-one-field.sqlite3"

    result = main(
        [
            "--database",
            str(database_path),
            "project",
            "update",
            str(original.project_id),
            "--title",
            "Revised documentary",
        ]
    )

    assert result == 0
    assert calls["paths"] == [database_path]
    assert calls["get"] == [original.project_id]
    assert len(calls["updates"]) == 1
    updated = calls["updates"][0]
    assert updated.title == "Revised documentary"
    assert updated.project_id == original.project_id
    assert updated.created_at == original.created_at
    assert updated.summary == original.summary
    assert updated.topic == original.topic
    assert updated.languages == original.languages
    assert updated.audience == original.audience
    assert updated.status == original.status
    assert updated.target_release_date == original.target_release_date
    assert updated.stages == original.stages
    assert (
        original.title,
        original.summary,
        original.topic,
        original.languages,
        original.audience,
        original.status,
        original.created_at,
        original.updated_at,
        original.target_release_date,
        original.stages,
    ) == original_values
    output = capsys.readouterr().out
    assert "Project updated successfully." in output
    assert "Title: Revised documentary" in output
    assert f"UUID: {original.project_id}" in output


def test_project_update_clears_nullable_fields_explicitly(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    original = _update_test_project()
    calls = _install_update_cli_fakes(monkeypatch, original)

    assert (
        main(
            [
                "project",
                "update",
                str(original.project_id),
                "--clear-summary",
                "--clear-topic",
                "--clear-audience",
                "--clear-target-release-date",
            ]
        )
        == 0
    )

    updated = calls["updates"][0]
    assert updated.summary is None
    assert updated.topic is None
    assert updated.audience is None
    assert updated.target_release_date is None
    assert updated.languages == original.languages
    assert updated.stages == original.stages
    assert capsys.readouterr().out.startswith("Project updated successfully.")


def test_project_update_replaces_entire_language_set(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    original = _update_test_project()
    calls = _install_update_cli_fakes(monkeypatch, original)

    assert (
        main(
            [
                "project",
                "update",
                str(original.project_id),
                "--language",
                "de",
                "--language",
                "es",
            ]
        )
        == 0
    )

    assert calls["updates"][0].languages == frozenset({"de", "es"})
    assert capsys.readouterr().out.startswith("Project updated successfully.")


def test_project_update_preserves_languages_when_option_is_absent(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    original = _update_test_project()
    calls = _install_update_cli_fakes(monkeypatch, original)

    assert (
        main(
            [
                "project",
                "update",
                str(original.project_id),
                "--topic",
                "New topic",
            ]
        )
        == 0
    )

    updated = calls["updates"][0]
    assert updated.languages == original.languages
    assert updated.topic == "New topic"
    assert calls["paths"] == [None]
    assert capsys.readouterr().out.startswith("Project updated successfully.")


def test_project_update_sets_valid_target_release_date(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    original = _update_test_project()
    calls = _install_update_cli_fakes(monkeypatch, original)

    assert (
        main(
            [
                "project",
                "update",
                str(original.project_id),
                "--target-release-date",
                "2029-12-31",
            ]
        )
        == 0
    )

    assert calls["updates"][0].target_release_date == date(2029, 12, 31)
    assert capsys.readouterr().out.startswith("Project updated successfully.")


def test_project_update_can_clear_all_languages(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    original = _update_test_project()
    calls = _install_update_cli_fakes(monkeypatch, original)

    assert (
        main(
            [
                "project",
                "update",
                str(original.project_id),
                "--clear-languages",
            ]
        )
        == 0
    )

    assert calls["updates"][0].languages == frozenset()
    assert capsys.readouterr().out.startswith("Project updated successfully.")


def test_project_update_changes_status_and_preserves_stages(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    original = _update_test_project()
    calls = _install_update_cli_fakes(monkeypatch, original)

    assert (
        main(
            [
                "project",
                "update",
                str(original.project_id),
                "--status",
                ProjectStatus.ON_HOLD.value,
            ]
        )
        == 0
    )

    updated = calls["updates"][0]
    assert updated.status is ProjectStatus.ON_HOLD
    assert updated.stages == original.stages
    assert updated.project_id == original.project_id
    assert updated.created_at == original.created_at
    assert capsys.readouterr().out.startswith("Project updated successfully.")


def test_project_update_rejects_empty_change_set(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    original = _update_test_project()
    calls = _install_update_cli_fakes(monkeypatch, original)

    assert main(["project", "update", str(original.project_id)]) == 2

    assert calls["get"] == [original.project_id]
    assert calls["updates"] == []
    assert "provide at least one field" in capsys.readouterr().err


def test_project_update_missing_project_reports_not_found(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    project_id = UUID("12345678-1234-5678-1234-567812345678")
    calls = _install_update_cli_fakes(monkeypatch, None)

    assert main(["project", "update", str(project_id), "--title", "Changed"]) == 1

    assert calls["get"] == [project_id]
    assert calls["updates"] == []
    assert capsys.readouterr().err == f"Project {project_id} not found.\n"


def test_project_update_maps_project_removed_before_save_to_not_found(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    original = _update_test_project()
    calls = _install_update_cli_fakes(
        monkeypatch,
        original,
        update_error=ProjectNotFoundError("deleted during update"),
    )

    assert (
        main(
            [
                "project",
                "update",
                str(original.project_id),
                "--title",
                "Changed",
            ]
        )
        == 1
    )

    assert len(calls["updates"]) == 1
    assert capsys.readouterr().err == f"Project {original.project_id} not found.\n"


@pytest.mark.parametrize(
    ("options", "expected_message"),
    [
        (["--title", "   "], "title must not be empty"),
        (["--language", "EN"], "two lowercase letters"),
    ],
)
def test_project_update_reports_model_validation_errors_without_saving(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    options: list[str],
    expected_message: str,
) -> None:
    original = _update_test_project()
    calls = _install_update_cli_fakes(monkeypatch, original)

    assert main(["project", "update", str(original.project_id), *options]) == 2

    assert calls["updates"] == []
    error_output = capsys.readouterr().err
    assert "Error updating project:" in error_output
    assert expected_message in error_output


def test_project_update_rejects_invalid_uuid_before_database_access(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    calls = _install_update_cli_fakes(monkeypatch, _update_test_project())

    with pytest.raises(SystemExit) as result:
        main(["project", "update", "not-a-uuid", "--title", "Changed"])

    assert result.value.code == 2
    assert calls["paths"] == []
    assert calls["get"] == []
    assert "invalid UUID" in capsys.readouterr().err


def test_project_update_rejects_invalid_date_before_database_access(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    calls = _install_update_cli_fakes(monkeypatch, _update_test_project())

    with pytest.raises(SystemExit) as result:
        main(
            [
                "project",
                "update",
                "12345678-1234-5678-1234-567812345678",
                "--target-release-date",
                "2028-02-30",
            ]
        )

    assert result.value.code == 2
    assert calls["paths"] == []
    assert "YYYY-MM-DD" in capsys.readouterr().err


def test_project_update_rejects_status_not_in_project_enum(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    calls = _install_update_cli_fakes(monkeypatch, _update_test_project())

    with pytest.raises(SystemExit) as result:
        main(
            [
                "project",
                "update",
                "12345678-1234-5678-1234-567812345678",
                "--status",
                "paused",
            ]
        )

    assert result.value.code == 2
    assert calls["paths"] == []
    assert "invalid choice" in capsys.readouterr().err


def test_project_update_propagates_unexpected_service_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = _update_test_project()
    get_error = RuntimeError("initial lookup failed")
    calls = _install_update_cli_fakes(monkeypatch, original, get_error=get_error)

    with pytest.raises(RuntimeError, match="initial lookup failed") as result:
        main(
            [
                "project",
                "update",
                str(original.project_id),
                "--title",
                "Changed",
            ]
        )

    assert result.value is get_error
    assert calls["updates"] == []


def test_project_update_propagates_unexpected_save_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = _update_test_project()
    save_error = RuntimeError("repository save failed")
    calls = _install_update_cli_fakes(
        monkeypatch,
        original,
        update_error=save_error,
    )

    with pytest.raises(RuntimeError, match="repository save failed") as result:
        main(
            [
                "project",
                "update",
                str(original.project_id),
                "--title",
                "Changed",
            ]
        )

    assert result.value is save_error
    assert len(calls["updates"]) == 1


def test_project_update_does_not_hide_corrupt_repository_data_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = _update_test_project()
    error = InvalidStoredProjectError("invalid database record")
    calls = _install_update_cli_fakes(
        monkeypatch,
        original,
        update_error=error,
    )

    with pytest.raises(InvalidStoredProjectError) as result:
        main(
            [
                "project",
                "update",
                str(original.project_id),
                "--title",
                "Changed",
            ]
        )

    assert result.value is error
    assert len(calls["updates"]) == 1


def test_project_update_with_sqlite_preserves_other_project_and_timestamps(
    tmp_path: Path,
    capsys,
) -> None:
    database_path = tmp_path / "update-integration" / "projects.sqlite3"
    repository = ProjectRepository(database_path)
    original = _update_test_project()
    other = DocumentaryProject(
        title="Untouched documentary",
        created_at=datetime(2023, 5, 6, tzinfo=UTC),
        updated_at=datetime(2023, 5, 7, tzinfo=UTC),
    )
    repository.save(original)
    repository.save(other)

    assert (
        main(
            [
                "--database",
                str(database_path),
                "project",
                "update",
                str(original.project_id),
                "--title",
                "Persisted revised title",
                "--language",
                "de",
                "--clear-topic",
            ]
        )
        == 0
    )

    updated = repository.get_by_id(original.project_id)
    untouched = repository.get_by_id(other.project_id)
    assert updated is not None
    assert untouched == other
    assert updated.title == "Persisted revised title"
    assert updated.topic is None
    assert updated.languages == frozenset({"de"})
    assert updated.project_id == original.project_id
    assert updated.created_at == original.created_at
    assert updated.updated_at > original.updated_at
    assert updated.stages == original.stages
    assert "Project updated successfully." in capsys.readouterr().out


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
