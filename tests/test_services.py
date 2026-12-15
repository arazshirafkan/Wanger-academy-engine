"""Tests for project service use cases."""

from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import UUID

import pytest

from wanger_academy_engine.models import (
    DocumentaryProject,
    ProjectStatus,
    StageStatus,
    StageType,
)
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.services import (
    ProjectNotFoundError,
    ProjectService,
)


class FakeProjectRepository:
    """Small repository fake that records project saves."""

    def __init__(self) -> None:
        self.saved_projects = []
        self.save_calls = 0
        self.save_error = None
        self.project_to_return = None
        self.projects_to_return = ()
        self.get_error = None
        self.list_error = None
        self.get_calls = []
        self.list_calls = 0
        self.list_archive_filters = []
        self.archive_calls = []
        self.archive_error = None

    def save(self, project: DocumentaryProject) -> None:
        self.save_calls += 1
        if self.save_error is not None:
            raise self.save_error
        self.saved_projects.append(project)

    def get_by_id(self, project_id: UUID) -> DocumentaryProject | None:
        self.get_calls.append(project_id)
        if self.get_error is not None:
            raise self.get_error
        return self.project_to_return

    def list_all(
        self,
        archived: bool | None = None,
    ) -> tuple[DocumentaryProject, ...]:
        self.list_calls += 1
        self.list_archive_filters.append(archived)
        if self.list_error is not None:
            raise self.list_error
        return self.projects_to_return

    def set_archive_state(
        self,
        project_id: UUID,
        *,
        archived: bool,
        occurred_at: datetime,
    ) -> DocumentaryProject | None:
        self.archive_calls.append((project_id, archived, occurred_at))
        if self.archive_error is not None:
            raise self.archive_error
        project = self.project_to_return
        if project is None:
            return None
        if archived and project.archived_at is None:
            return replace(project, archived_at=occurred_at, updated_at=occurred_at)
        if not archived and project.archived_at is not None:
            return replace(project, archived_at=None, updated_at=occurred_at)
        return project


def test_create_project_transfers_fields_and_saves_once() -> None:
    repository = FakeProjectRepository()
    service = ProjectService(repository)  # type: ignore[arg-type]

    project = service.create_project(
        "  Documentary title  ",
        summary="A short summary",
        topic="Infrastructure",
        languages=frozenset({"en", "fa"}),
        audience="Engineering students",
        target_release_date=date(2027, 8, 9),
    )

    assert project.title == "Documentary title"
    assert project.summary == "A short summary"
    assert project.topic == "Infrastructure"
    assert project.languages == frozenset({"en", "fa"})
    assert project.audience == "Engineering students"
    assert project.target_release_date == date(2027, 8, 9)
    assert repository.saved_projects == [project]


def test_create_project_uses_domain_model_defaults() -> None:
    repository = FakeProjectRepository()
    service = ProjectService(repository)  # type: ignore[arg-type]

    project = service.create_project("Minimal project")

    assert isinstance(project.project_id, UUID)
    assert project.summary is None
    assert project.topic is None
    assert project.languages == frozenset()
    assert project.audience is None
    assert project.status is ProjectStatus.ACTIVE
    assert project.target_release_date is None
    assert tuple(stage.stage_type for stage in project.stages) == tuple(StageType)
    assert all(stage.status is StageStatus.PENDING for stage in project.stages)
    assert len(repository.saved_projects) == 1
    assert repository.saved_projects[0] is project


@pytest.mark.parametrize(
    ("title", "languages", "error_type"),
    [
        ("   ", frozenset(), ValueError),
        ("Valid title", frozenset({"EN"}), ValueError),
    ],
)
def test_invalid_project_input_is_rejected_before_repository_save(
    title: str,
    languages: frozenset[str],
    error_type: type[Exception],
) -> None:
    repository = FakeProjectRepository()
    service = ProjectService(repository)  # type: ignore[arg-type]

    with pytest.raises(error_type):
        service.create_project(title, languages=languages)

    assert repository.saved_projects == []


def test_get_project_returns_existing_project_and_calls_repository_once() -> None:
    repository = FakeProjectRepository()
    project = DocumentaryProject(title="Existing project")
    repository.project_to_return = project
    service = ProjectService(repository)  # type: ignore[arg-type]

    result = service.get_project(project.project_id)

    assert result is project
    assert repository.get_calls == [project.project_id]


def test_get_project_returns_none_for_unknown_id() -> None:
    repository = FakeProjectRepository()
    missing_id = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    service = ProjectService(repository)  # type: ignore[arg-type]

    result = service.get_project(missing_id)

    assert result is None
    assert repository.get_calls == [missing_id]


def test_get_project_propagates_repository_error_unchanged() -> None:
    repository = FakeProjectRepository()
    expected_error = RuntimeError("repository read failed")
    repository.get_error = expected_error
    service = ProjectService(repository)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError) as error:
        service.get_project(UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"))

    assert error.value is expected_error
    assert len(repository.get_calls) == 1


def test_list_projects_returns_empty_tuple_and_calls_repository_once() -> None:
    repository = FakeProjectRepository()
    service = ProjectService(repository)  # type: ignore[arg-type]

    result = service.list_projects()

    assert result == ()
    assert repository.list_calls == 1
    assert repository.list_archive_filters == [None]


def test_list_projects_preserves_repository_values_and_order() -> None:
    repository = FakeProjectRepository()
    first = DocumentaryProject(title="First project")
    second = DocumentaryProject(title="Second project")
    repository.projects_to_return = (second, first)
    service = ProjectService(repository)  # type: ignore[arg-type]

    result = service.list_projects()

    assert result is repository.projects_to_return
    assert result == (second, first)
    assert repository.list_calls == 1
    assert repository.list_archive_filters == [None]


@pytest.mark.parametrize("archived", [None, True, False])
def test_list_projects_forwards_archive_filter(archived: bool | None) -> None:
    repository = FakeProjectRepository()
    projects = (DocumentaryProject(title="Filtered project"),)
    repository.projects_to_return = projects
    service = ProjectService(repository)  # type: ignore[arg-type]

    result = service.list_projects(archived=archived)

    assert result is projects
    assert repository.list_calls == 1
    assert repository.list_archive_filters == [archived]


def test_list_projects_propagates_repository_error_unchanged() -> None:
    repository = FakeProjectRepository()
    expected_error = RuntimeError("repository list failed")
    repository.list_error = expected_error
    service = ProjectService(repository)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError) as error:
        service.list_projects()

    assert error.value is expected_error
    assert repository.list_calls == 1


def test_update_project_success_saves_and_returns_new_model_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = FakeProjectRepository()
    stored_created_at = datetime(2025, 1, 2, tzinfo=UTC)
    stored_project = DocumentaryProject(
        title="Original title",
        created_at=stored_created_at,
        updated_at=datetime(2025, 1, 3, tzinfo=UTC),
    )
    input_project = DocumentaryProject(
        title="Updated title",
        project_id=stored_project.project_id,
        created_at=datetime(2025, 2, 1, tzinfo=UTC),
        updated_at=datetime(2025, 2, 2, tzinfo=UTC),
        summary="Updated summary",
    )
    repository.project_to_return = stored_project
    fixed_now = datetime(2026, 6, 7, 8, 9, tzinfo=UTC)

    class FixedDateTime:
        @staticmethod
        def now(tz=None) -> datetime:
            assert tz is UTC
            return fixed_now

    monkeypatch.setattr("wanger_academy_engine.services.datetime", FixedDateTime)
    service = ProjectService(repository)  # type: ignore[arg-type]

    result = service.update_project(input_project)

    assert result is repository.saved_projects[0]
    assert result is not input_project
    assert result.title == "Updated title"
    assert result.summary == "Updated summary"
    assert result.created_at == stored_created_at
    assert result.updated_at == fixed_now
    assert repository.get_calls == [stored_project.project_id]
    assert repository.save_calls == 1
    assert repository.saved_projects == [result]


def test_update_project_preserves_stored_archive_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = FakeProjectRepository()
    archived_at = datetime(2026, 1, 2, tzinfo=UTC)
    stored_project = DocumentaryProject(
        title="Archived project",
        archived_at=archived_at,
        created_at=datetime(2025, 1, 1, tzinfo=UTC),
        updated_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    update_input = replace(stored_project, title="Updated title", archived_at=None)
    repository.project_to_return = stored_project

    class FixedDateTime:
        @staticmethod
        def now(tz=None) -> datetime:
            assert tz is UTC
            return datetime(2026, 2, 1, tzinfo=UTC)

    monkeypatch.setattr("wanger_academy_engine.services.datetime", FixedDateTime)
    service = ProjectService(repository)  # type: ignore[arg-type]

    updated = service.update_project(update_input)

    assert updated.archived_at == archived_at
    assert repository.saved_projects == [updated]
    assert repository.archive_calls == []


def test_update_project_does_not_mutate_input_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = FakeProjectRepository()
    stored_project = DocumentaryProject(
        title="Stored title",
        created_at=datetime(2025, 1, 1, tzinfo=UTC),
        updated_at=datetime(2025, 1, 2, tzinfo=UTC),
    )
    input_project = DocumentaryProject(
        title="New title",
        project_id=stored_project.project_id,
        created_at=datetime(2025, 2, 1, tzinfo=UTC),
        updated_at=datetime(2025, 2, 2, tzinfo=UTC),
    )
    repository.project_to_return = stored_project
    fixed_now = datetime(2026, 6, 7, 8, 9, tzinfo=UTC)

    class FixedDateTime:
        @staticmethod
        def now(tz=None) -> datetime:
            return fixed_now

    monkeypatch.setattr("wanger_academy_engine.services.datetime", FixedDateTime)
    service = ProjectService(repository)  # type: ignore[arg-type]
    original_values = (
        input_project.title,
        input_project.created_at,
        input_project.updated_at,
    )

    result = service.update_project(input_project)

    assert (
        input_project.title,
        input_project.created_at,
        input_project.updated_at,
    ) == original_values
    assert result.created_at == stored_project.created_at
    assert result.updated_at == fixed_now


def test_update_project_missing_record_raises_and_does_not_save() -> None:
    repository = FakeProjectRepository()
    project = DocumentaryProject(title="Missing project")
    service = ProjectService(repository)  # type: ignore[arg-type]

    with pytest.raises(ProjectNotFoundError, match=str(project.project_id)):
        service.update_project(project)

    assert repository.get_calls == [project.project_id]
    assert repository.save_calls == 0
    assert repository.saved_projects == []


def test_update_project_propagates_get_error_unchanged() -> None:
    repository = FakeProjectRepository()
    expected_error = RuntimeError("repository get failed")
    repository.get_error = expected_error
    project = DocumentaryProject(title="Project")
    service = ProjectService(repository)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError) as error:
        service.update_project(project)

    assert error.value is expected_error
    assert repository.get_calls == [project.project_id]
    assert repository.save_calls == 0


def test_update_project_propagates_save_error_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = FakeProjectRepository()
    project = DocumentaryProject(title="Existing project")
    repository.project_to_return = project
    expected_error = RuntimeError("repository save failed")
    repository.save_error = expected_error

    class FixedDateTime:
        @staticmethod
        def now(tz=None) -> datetime:
            assert tz is UTC
            return datetime(2030, 1, 1, tzinfo=UTC)

    monkeypatch.setattr("wanger_academy_engine.services.datetime", FixedDateTime)
    service = ProjectService(repository)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError) as error:
        service.update_project(project)

    assert error.value is expected_error
    assert repository.get_calls == [project.project_id]
    assert repository.save_calls == 1


def test_update_project_rejects_non_model_before_repository_access() -> None:
    repository = FakeProjectRepository()
    service = ProjectService(repository)  # type: ignore[arg-type]

    with pytest.raises(TypeError, match="DocumentaryProject"):
        service.update_project("not a project")  # type: ignore[arg-type]

    assert repository.get_calls == []
    assert repository.save_calls == 0


def test_update_project_model_validation_error_prevents_save(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = FakeProjectRepository()
    stored_project = DocumentaryProject(
        title="Stored project",
        created_at=datetime(2025, 1, 1, tzinfo=UTC),
        updated_at=datetime(2025, 1, 2, tzinfo=UTC),
    )
    input_project = DocumentaryProject(
        title="Input project",
        project_id=stored_project.project_id,
        created_at=datetime(2030, 1, 1, tzinfo=UTC),
        updated_at=datetime(2030, 1, 2, tzinfo=UTC),
    )
    repository.project_to_return = stored_project
    before_creation = datetime(2024, 12, 31, tzinfo=UTC)

    class FixedDateTime:
        @staticmethod
        def now(tz=None) -> datetime:
            return before_creation

    monkeypatch.setattr("wanger_academy_engine.services.datetime", FixedDateTime)
    service = ProjectService(repository)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="updated_at must not be earlier"):
        service.update_project(input_project)

    assert repository.get_calls == [stored_project.project_id]
    assert repository.save_calls == 0


def test_archive_project_sends_one_utc_timestamp_and_returns_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = FakeProjectRepository()
    project = DocumentaryProject(
        title="Project",
        status=ProjectStatus.ON_HOLD,
        languages=frozenset({"en", "fa"}),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        updated_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    repository.project_to_return = project
    fixed_now = datetime(2026, 3, 4, 10, 6, 7, tzinfo=UTC)

    class FixedDateTime:
        @staticmethod
        def now(tz=None) -> datetime:
            assert tz is UTC
            return fixed_now

    monkeypatch.setattr("wanger_academy_engine.services.datetime", FixedDateTime)
    service = ProjectService(repository)  # type: ignore[arg-type]

    archived = service.archive_project(project.project_id)

    assert archived == replace(
        project,
        archived_at=fixed_now,
        updated_at=fixed_now,
    )
    assert archived.archived_at == fixed_now
    assert archived.updated_at == fixed_now
    assert archived.status is project.status
    assert archived.languages == project.languages
    assert archived.stages == project.stages
    assert archived is not project
    assert repository.archive_calls == [(project.project_id, True, fixed_now)]


def test_unarchive_project_sends_one_utc_timestamp_and_returns_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = FakeProjectRepository()
    archived_at = datetime(2026, 3, 3, tzinfo=UTC)
    project = DocumentaryProject(
        title="Archived project",
        archived_at=archived_at,
        status=ProjectStatus.COMPLETED,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        updated_at=archived_at,
    )
    repository.project_to_return = project
    fixed_now = datetime(2026, 3, 4, 10, 6, 7, tzinfo=UTC)

    class FixedDateTime:
        @staticmethod
        def now(tz=None) -> datetime:
            assert tz is UTC
            return fixed_now

    monkeypatch.setattr("wanger_academy_engine.services.datetime", FixedDateTime)
    service = ProjectService(repository)  # type: ignore[arg-type]

    restored = service.unarchive_project(project.project_id)

    assert restored == replace(project, archived_at=None, updated_at=fixed_now)
    assert restored.archived_at is None
    assert restored.updated_at == fixed_now
    assert restored.status is project.status
    assert restored.stages == project.stages
    assert restored is not project
    assert repository.archive_calls == [(project.project_id, False, fixed_now)]


@pytest.mark.parametrize("method_name", ["archive_project", "unarchive_project"])
def test_archive_service_missing_project_raises_not_found(
    method_name: str,
) -> None:
    repository = FakeProjectRepository()
    project_id = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    service = ProjectService(repository)  # type: ignore[arg-type]

    with pytest.raises(ProjectNotFoundError, match=str(project_id)):
        getattr(service, method_name)(project_id)

    assert repository.archive_calls[0][:2] == (
        project_id,
        method_name == "archive_project",
    )


@pytest.mark.parametrize("method_name", ["archive_project", "unarchive_project"])
def test_archive_service_rejects_non_uuid_before_repository_access(
    method_name: str,
) -> None:
    repository = FakeProjectRepository()
    service = ProjectService(repository)  # type: ignore[arg-type]

    with pytest.raises(TypeError, match="project_id must be a UUID"):
        getattr(service, method_name)("not-a-uuid")

    assert repository.archive_calls == []


@pytest.mark.parametrize("method_name", ["archive_project", "unarchive_project"])
def test_archive_service_propagates_repository_error_unchanged(
    method_name: str,
) -> None:
    repository = FakeProjectRepository()
    expected_error = RuntimeError("archive persistence failed")
    repository.archive_error = expected_error
    service = ProjectService(repository)  # type: ignore[arg-type]
    project_id = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")

    with pytest.raises(RuntimeError) as error:
        getattr(service, method_name)(project_id)

    assert error.value is expected_error
    assert repository.archive_calls[0][:2] == (
        project_id,
        method_name == "archive_project",
    )


def test_integration_create_project_then_get_from_sqlite(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "service-create.sqlite3")
    service = ProjectService(repository)

    created = service.create_project(
        "Integrated documentary",
        summary="Persisted through the real repository",
        languages=frozenset({"en", "fa"}),
    )

    assert service.get_project(created.project_id) == created


def test_integration_list_projects_returns_all_created_projects(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "service-list.sqlite3")
    service = ProjectService(repository)
    first = service.create_project("First integration project")
    second = service.create_project("Second integration project")
    third = service.create_project("Third integration project")

    listed = service.list_projects()

    assert isinstance(listed, tuple)
    assert len(listed) == 3
    assert {project.project_id for project in listed} == {
        first.project_id,
        second.project_id,
        third.project_id,
    }


def test_integration_list_projects_filters_archive_state(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "service-list-archive-filter.sqlite3")
    service = ProjectService(repository)
    active = service.create_project("Active integration project")
    archived = service.create_project("Archived integration project")
    service.archive_project(archived.project_id)

    all_projects = service.list_projects()
    active_projects = service.list_projects(archived=False)
    archived_projects = service.list_projects(archived=True)

    assert {project.project_id for project in all_projects} == {
        active.project_id,
        archived.project_id,
    }
    assert tuple(project.project_id for project in active_projects) == (
        active.project_id,
    )
    assert tuple(project.project_id for project in archived_projects) == (
        archived.project_id,
    )


def test_integration_update_persists_changes_and_preserves_other_project(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = ProjectRepository(tmp_path / "service-update.sqlite3")
    service = ProjectService(repository)
    original = service.create_project("Original title", summary="Original summary")
    other_project = service.create_project("Untouched project")
    original_snapshot = (original.title, original.summary, original.created_at)
    fixed_now = datetime(2099, 1, 2, 3, 4, 5, tzinfo=UTC)

    class FixedDateTime:
        @staticmethod
        def now(tz=None) -> datetime:
            assert tz is UTC
            return fixed_now

    monkeypatch.setattr("wanger_academy_engine.services.datetime", FixedDateTime)
    update_input = replace(
        original,
        title="Updated title",
        summary="Updated summary",
        updated_at=datetime(2098, 1, 1, tzinfo=UTC),
    )

    updated = service.update_project(update_input)
    restored = service.get_project(original.project_id)
    restored_other = service.get_project(other_project.project_id)

    assert restored == updated
    assert updated.title == "Updated title"
    assert updated.summary == "Updated summary"
    assert updated.created_at == original.created_at
    assert updated.updated_at == fixed_now
    assert updated.updated_at != original.updated_at
    assert (original.title, original.summary, original.created_at) == original_snapshot
    assert restored_other == other_project


def test_integration_update_missing_project_raises_not_found(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "service-missing.sqlite3")
    service = ProjectService(repository)
    missing_project = DocumentaryProject(title="Not stored")

    with pytest.raises(ProjectNotFoundError, match=str(missing_project.project_id)):
        service.update_project(missing_project)

    assert service.list_projects() == ()


def test_integration_archive_restore_records_two_events_atomically(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from wanger_academy_engine.storage import database_connection

    database_path = tmp_path / "service-archive-restore.sqlite3"
    repository = ProjectRepository(database_path)
    service = ProjectService(repository)
    project = service.create_project(
        "Archive integration",
        summary="Preserve this project",
        languages=frozenset({"en", "fa"}),
    )
    archive_time = datetime(2027, 3, 4, 10, 6, 7, tzinfo=UTC)
    restore_time = datetime(2027, 3, 5, 11, 12, 13, tzinfo=UTC)

    class FixedDateTime:
        current = archive_time

        @classmethod
        def now(cls, tz=None) -> datetime:
            assert tz is UTC
            return cls.current

    monkeypatch.setattr("wanger_academy_engine.services.datetime", FixedDateTime)
    archived = service.archive_project(project.project_id)

    assert service.get_project(project.project_id) == archived
    assert archived.archived_at == archive_time
    assert archived.updated_at == archive_time

    FixedDateTime.current = restore_time
    restored = service.unarchive_project(project.project_id)

    assert service.get_project(project.project_id) == restored
    assert restored.archived_at is None
    assert restored.updated_at == restore_time
    assert restored.title == project.title
    assert restored.summary == project.summary
    assert restored.languages == project.languages
    assert restored.stages == project.stages

    with database_connection(database_path) as connection:
        events = connection.execute(
            """
            SELECT event_type, occurred_at FROM project_archive_events
            WHERE project_id = ? ORDER BY event_id ASC
            """,
            (str(project.project_id),),
        ).fetchall()

    assert events == [
        ("archive", archive_time.isoformat()),
        ("restore", restore_time.isoformat()),
    ]
