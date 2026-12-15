"""Tests for project-to-SQLite row conversion helpers."""

import sqlite3
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from uuid import UUID

import pytest

from wanger_academy_engine import repositories, storage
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
    _language_row_values,
    _project_from_rows,
    _project_row_values,
    _stage_row_values,
)
from wanger_academy_engine.storage import database_connection

_PROJECT_COLUMNS = (
    "project_id",
    "title",
    "summary",
    "topic",
    "audience",
    "status",
    "created_at",
    "updated_at",
    "target_release_date",
    "archived_at",
)
_STAGE_COLUMNS = (
    "project_id",
    "stage_type",
    "status",
    "notes",
    "stage_order",
)
_LANGUAGE_COLUMNS = ("project_id", "language_code")


def _row(values: dict[str, object]) -> sqlite3.Row:
    """Build a named SQLite row from values without using a project database."""
    selections = ", ".join(f"? AS {column}" for column in values)
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        result = connection.execute(
            f"SELECT {selections}", tuple(values.values())
        ).fetchone()
        assert result is not None
        return result
    finally:
        connection.close()


def _sample_project(
    *,
    status: ProjectStatus = ProjectStatus.ON_HOLD,
    languages: frozenset[str] = frozenset({"en", "fa"}),
    stages: tuple[PipelineStage, ...] | None = None,
    archived_at: datetime | None = None,
) -> DocumentaryProject:
    created_at = datetime(2026, 4, 5, 6, 7, 8, 123456, tzinfo=UTC)
    if stages is None:
        stages = tuple(
            PipelineStage(
                stage_type=stage_type,
                status=stage_status,
                notes=f"Notes for {stage_type.value}",
            )
            for stage_type, stage_status in zip(
                StageType,
                (
                    StageStatus.COMPLETE,
                    StageStatus.IN_PROGRESS,
                    StageStatus.PENDING,
                    StageStatus.COMPLETE,
                    StageStatus.IN_PROGRESS,
                ),
                strict=True,
            )
        )
    return DocumentaryProject(
        title="Documentary title",
        project_id=UUID("12345678-1234-5678-1234-567812345678"),
        summary="A project summary",
        topic="Infrastructure",
        audience="Engineering students",
        status=status,
        created_at=created_at,
        updated_at=created_at + timedelta(hours=2),
        target_release_date=date(2027, 8, 9),
        archived_at=archived_at,
        languages=languages,
        stages=stages,
    )


def _serialized_rows(
    project: DocumentaryProject,
) -> tuple[sqlite3.Row, list[sqlite3.Row], list[sqlite3.Row]]:
    project_values = dict(
        zip(_PROJECT_COLUMNS, _project_row_values(project), strict=True)
    )
    project_row = _row(project_values)
    stage_rows = [
        _row(dict(zip(_STAGE_COLUMNS, values, strict=True)))
        for stage_order, stage in enumerate(project.stages)
        for values in [_stage_row_values(str(project.project_id), stage, stage_order)]
    ]
    language_rows = [
        _row(dict(zip(_LANGUAGE_COLUMNS, values, strict=True)))
        for language_code in sorted(project.languages)
        for values in [_language_row_values(str(project.project_id), language_code)]
    ]
    return project_row, stage_rows, language_rows


def _restore(
    project: DocumentaryProject | None = None,
    *,
    project_values: dict[str, object] | None = None,
    stage_rows: list[sqlite3.Row] | None = None,
    language_rows: list[sqlite3.Row] | None = None,
) -> DocumentaryProject:
    project = project or _sample_project()
    serialized_project_row, serialized_stages, serialized_languages = _serialized_rows(
        project
    )
    row_values = (
        dict(project_values)
        if project_values is not None
        else {column: serialized_project_row[column] for column in _PROJECT_COLUMNS}
    )
    return _project_from_rows(
        _row(row_values),
        serialized_stages if stage_rows is None else stage_rows,
        serialized_languages if language_rows is None else language_rows,
    )


def test_full_project_round_trip_preserves_all_fields() -> None:
    project = _sample_project()
    project_row, stage_rows, language_rows = _serialized_rows(project)

    restored = _project_from_rows(project_row, stage_rows, language_rows)

    assert restored == project
    assert restored.languages == frozenset({"en", "fa"})
    assert restored.target_release_date == date(2027, 8, 9)
    assert restored.stages == project.stages


def test_empty_languages_round_trip_as_empty_frozenset() -> None:
    project = _sample_project(languages=frozenset())
    project_row, stage_rows, language_rows = _serialized_rows(project)

    restored = _project_from_rows(project_row, stage_rows, language_rows)

    assert language_rows == []
    assert restored.languages == frozenset()
    assert restored == project


def test_default_stages_round_trip() -> None:
    project = DocumentaryProject(title="Default stages")
    project_row, stage_rows, language_rows = _serialized_rows(project)

    restored = _project_from_rows(project_row, stage_rows, language_rows)

    assert restored == project
    assert tuple(stage.stage_type for stage in restored.stages) == tuple(StageType)
    assert all(stage.status is StageStatus.PENDING for stage in restored.stages)


def test_all_optional_project_fields_round_trip() -> None:
    project = _sample_project()
    project_row, stage_rows, language_rows = _serialized_rows(project)

    restored = _project_from_rows(project_row, stage_rows, language_rows)

    assert restored.summary == "A project summary"
    assert restored.topic == "Infrastructure"
    assert restored.audience == "Engineering students"
    assert restored.target_release_date == project.target_release_date


def test_utc_datetime_preservation_and_normalization() -> None:
    offset = timezone(timedelta(hours=4))
    local_time = datetime(2026, 4, 5, 10, 7, 8, 123456, tzinfo=offset)
    project = _sample_project()
    project = DocumentaryProject(
        title=project.title,
        project_id=project.project_id,
        created_at=local_time,
        updated_at=local_time + timedelta(hours=2),
        stages=project.stages,
    )

    project_row, stage_rows, language_rows = _serialized_rows(project)
    restored = _project_from_rows(project_row, stage_rows, language_rows)

    assert project_row["created_at"] == "2026-04-05T06:07:08.123456+00:00"
    assert restored.created_at.tzinfo is UTC
    assert restored.updated_at.tzinfo is UTC
    assert restored == project


def test_uuid_is_serialized_as_canonical_text_and_restored() -> None:
    project = _sample_project()
    values = _project_row_values(project)

    assert values[0] == "12345678-1234-5678-1234-567812345678"
    assert isinstance(values[0], str)
    assert _restore(project) == project


def test_date_is_serialized_as_iso_text_and_restored() -> None:
    project = _sample_project()
    values = _project_row_values(project)

    assert values[_PROJECT_COLUMNS.index("target_release_date")] == "2027-08-09"
    assert _restore(project).target_release_date == date(2027, 8, 9)


def test_archived_at_is_serialized_as_utc_iso_text_and_restored() -> None:
    archived_at = datetime(
        2026, 4, 5, 10, 7, 8, 123456, tzinfo=timezone(timedelta(hours=4))
    )
    project = _sample_project(archived_at=archived_at)
    values = _project_row_values(project)

    assert values[_PROJECT_COLUMNS.index("archived_at")] == (
        "2026-04-05T06:07:08.123456+00:00"
    )
    assert _restore(project).archived_at == datetime(
        2026, 4, 5, 6, 7, 8, 123456, tzinfo=UTC
    )


def test_archived_at_none_is_serialized_as_sql_null_and_restored() -> None:
    project = _sample_project()
    values = _project_row_values(project)

    assert values[_PROJECT_COLUMNS.index("archived_at")] is None
    assert _restore(project).archived_at is None


@pytest.mark.parametrize("status", list(ProjectStatus))
def test_project_status_enum_values_round_trip(status: ProjectStatus) -> None:
    project = _sample_project(status=status)
    values = _project_row_values(project)

    assert values[5] == status.value
    assert _restore(project).status is status


@pytest.mark.parametrize("status", list(StageStatus))
def test_stage_status_enum_values_round_trip(status: StageStatus) -> None:
    stages = tuple(
        PipelineStage(stage_type=stage_type, status=status) for stage_type in StageType
    )
    project = _sample_project(stages=stages)
    _, stage_rows, _ = _serialized_rows(project)

    assert [row["status"] for row in stage_rows] == [status.value] * len(StageType)
    assert _restore(project).stages == stages


def test_stage_type_enum_values_and_stage_fields_are_serialized() -> None:
    project = _sample_project()
    _, stage_rows, _ = _serialized_rows(project)

    assert [row["stage_type"] for row in stage_rows] == [
        stage_type.value for stage_type in StageType
    ]
    assert [row["stage_order"] for row in stage_rows] == list(range(len(StageType)))
    assert [stage.notes for stage in _restore(project).stages] == [
        f"Notes for {stage_type.value}" for stage_type in StageType
    ]


def test_language_row_serialization() -> None:
    assert _language_row_values("project-id", "fa") == ("project-id", "fa")


def test_stage_row_serialization_preserves_values_and_order() -> None:
    stage = PipelineStage(
        StageType.WRITING,
        status=StageStatus.IN_PROGRESS,
        notes="Draft underway",
    )

    assert _stage_row_values("project-id", stage, 1) == (
        "project-id",
        "writing",
        "in_progress",
        "Draft underway",
        1,
    )


def test_project_row_serialization_keeps_optional_values_as_none() -> None:
    project = DocumentaryProject(title="Minimal")
    values = _project_row_values(project)

    assert values[2:5] == (None, None, None)
    assert values[-1] is None


def test_malformed_uuid_is_rejected_with_chained_cause() -> None:
    project = _sample_project()
    values = dict(zip(_PROJECT_COLUMNS, _project_row_values(project), strict=True))
    values["project_id"] = "not-a-uuid"

    with pytest.raises(InvalidStoredProjectError, match="project_id") as error:
        _restore(project_values=values)

    assert error.value.__cause__ is not None


@pytest.mark.parametrize(
    ("field_name", "value", "message"),
    [
        ("target_release_date", "2027-02-30", "target_release_date"),
        ("created_at", "not-a-datetime", "created_at"),
        ("updated_at", "2026-01-01T10:00:00", "updated_at"),
    ],
)
def test_invalid_date_or_datetime_is_rejected(
    field_name: str,
    value: str,
    message: str,
) -> None:
    project = _sample_project()
    values = dict(zip(_PROJECT_COLUMNS, _project_row_values(project), strict=True))
    values[field_name] = value

    with pytest.raises(InvalidStoredProjectError, match=message) as error:
        _restore(project_values=values)

    assert error.value.__cause__ is not None


def test_naive_datetime_is_rejected() -> None:
    project = _sample_project()
    values = dict(zip(_PROJECT_COLUMNS, _project_row_values(project), strict=True))
    values["created_at"] = "2026-04-05T06:07:08"

    with pytest.raises(InvalidStoredProjectError, match="timezone offset"):
        _restore(project_values=values)


@pytest.mark.parametrize(
    ("field_name", "value", "message"),
    [
        ("status", "unknown", "status"),
        ("stage_type", "unknown", "stage row"),
        ("stage_status", "unknown", "stage row"),
    ],
)
def test_invalid_project_or_stage_enum_is_rejected(
    field_name: str,
    value: str,
    message: str,
) -> None:
    project = _sample_project()
    project_values = dict(
        zip(_PROJECT_COLUMNS, _project_row_values(project), strict=True)
    )
    _, serialized_stages, _ = _serialized_rows(project)
    stage_values = [
        {column: row[column] for column in _STAGE_COLUMNS} for row in serialized_stages
    ]

    if field_name == "status":
        project_values["status"] = value
    else:
        column_name = "status" if field_name == "stage_status" else field_name
        stage_values[0][column_name] = value
    changed_stage_rows = [_row(values) for values in stage_values]

    with pytest.raises(InvalidStoredProjectError, match=message):
        _restore(
            project,
            project_values=project_values,
            stage_rows=changed_stage_rows,
        )


@pytest.mark.parametrize("language_code", ["EN", "e", "eng", "en-US"])
def test_invalid_language_code_is_rejected(language_code: str) -> None:
    project = _sample_project(languages=frozenset())
    language_rows = [
        _row(
            dict(
                zip(
                    _LANGUAGE_COLUMNS,
                    (str(project.project_id), language_code),
                    strict=True,
                )
            )
        )
    ]

    with pytest.raises(InvalidStoredProjectError, match="languages") as error:
        _restore(project, language_rows=language_rows)

    assert error.value.__cause__ is not None


def test_duplicate_language_rows_are_rejected() -> None:
    project = _sample_project(languages=frozenset())
    language_values = dict(
        zip(_LANGUAGE_COLUMNS, (str(project.project_id), "en"), strict=True)
    )
    duplicate_rows = [_row(language_values), _row(language_values)]

    with pytest.raises(InvalidStoredProjectError, match="duplicate language"):
        _restore(project, language_rows=duplicate_rows)


def test_missing_stage_rows_are_rejected() -> None:
    project = _sample_project()
    _, stage_rows, _ = _serialized_rows(project)

    with pytest.raises(InvalidStoredProjectError, match="expected 5 stage rows"):
        _restore(project, stage_rows=stage_rows[:-1])


def test_duplicate_stage_rows_are_rejected() -> None:
    project = _sample_project()
    _, stage_rows, _ = _serialized_rows(project)
    repeated_values = {column: stage_rows[0][column] for column in _STAGE_COLUMNS}
    repeated_values["stage_order"] = 4
    duplicate_rows = [*stage_rows[:4], _row(repeated_values)]

    with pytest.raises(InvalidStoredProjectError, match="duplicate stage type"):
        _restore(project, stage_rows=duplicate_rows)


def test_incorrect_stage_order_is_rejected() -> None:
    project = _sample_project()
    _, stage_rows, _ = _serialized_rows(project)

    with pytest.raises(InvalidStoredProjectError, match="stage_order"):
        _restore(project, stage_rows=[stage_rows[1], stage_rows[0], *stage_rows[2:]])


def test_duplicate_stage_order_is_rejected() -> None:
    project = _sample_project()
    _, stage_rows, _ = _serialized_rows(project)
    changed_values = {column: stage_rows[1][column] for column in _STAGE_COLUMNS}
    changed_values["stage_order"] = 0

    with pytest.raises(InvalidStoredProjectError, match="stage_order"):
        _restore(
            project,
            stage_rows=[stage_rows[0], _row(changed_values), *stage_rows[2:]],
        )


@pytest.mark.parametrize(
    ("field_name", "value", "stage_notes"),
    [
        ("title", " Padded title ", False),
        ("summary", "   ", False),
        ("topic", "Topic ", False),
        ("audience", "Audience\n", False),
        ("notes", " Padded notes ", True),
        ("notes", "   ", True),
    ],
)
def test_text_that_domain_normalization_would_change_is_rejected(
    field_name: str,
    value: str,
    stage_notes: bool,
) -> None:
    project = _sample_project()
    project_values = dict(
        zip(_PROJECT_COLUMNS, _project_row_values(project), strict=True)
    )
    _, serialized_stages, _ = _serialized_rows(project)
    stage_values = [
        {column: row[column] for column in _STAGE_COLUMNS} for row in serialized_stages
    ]
    if stage_notes:
        stage_values[0][field_name] = value
        changed_stage_rows = [_row(stage) for stage in stage_values]
    else:
        project_values[field_name] = value
        changed_stage_rows = serialized_stages

    with pytest.raises(InvalidStoredProjectError):
        _restore(
            project,
            project_values=project_values,
            stage_rows=changed_stage_rows,
        )


def test_stage_notes_and_statuses_are_preserved() -> None:
    project = _sample_project()

    restored = _restore(project)

    assert [stage.status for stage in restored.stages] == [
        stage.status for stage in project.stages
    ]
    assert [stage.notes for stage in restored.stages] == [
        stage.notes for stage in project.stages
    ]


def test_stage_row_for_different_project_is_rejected_with_chained_cause() -> None:
    project = _sample_project()
    _, stage_rows, _ = _serialized_rows(project)
    changed_values = {column: stage_rows[0][column] for column in _STAGE_COLUMNS}
    changed_values["project_id"] = "different-project-id"
    changed_stage_rows = [_row(changed_values), *stage_rows[1:]]

    with pytest.raises(InvalidStoredProjectError, match="project_id") as error:
        _restore(project, stage_rows=changed_stage_rows)

    assert isinstance(error.value.__cause__, ValueError)


def test_language_row_for_different_project_is_rejected_with_chained_cause() -> None:
    project = _sample_project()
    _, _, language_rows = _serialized_rows(project)
    changed_values = {column: language_rows[0][column] for column in _LANGUAGE_COLUMNS}
    changed_values["project_id"] = "different-project-id"
    changed_language_rows = [_row(changed_values), *language_rows[1:]]

    with pytest.raises(InvalidStoredProjectError, match="project_id") as error:
        _restore(project, language_rows=changed_language_rows)

    assert isinstance(error.value.__cause__, ValueError)


def test_missing_required_project_column_is_rejected_with_original_cause() -> None:
    project = _sample_project()
    project_row, _, _ = _serialized_rows(project)
    project_values = {
        column: project_row[column] for column in _PROJECT_COLUMNS if column != "title"
    }

    with pytest.raises(InvalidStoredProjectError, match="title") as error:
        _restore(project, project_values=project_values)

    assert isinstance(error.value.__cause__, IndexError)


@pytest.mark.parametrize("row_kind", ["stage", "language"])
def test_missing_required_child_column_is_rejected_with_original_cause(
    row_kind: str,
) -> None:
    project = _sample_project()
    _, stage_rows, language_rows = _serialized_rows(project)

    if row_kind == "stage":
        changed_values = {
            column: stage_rows[0][column]
            for column in _STAGE_COLUMNS
            if column != "project_id"
        }
        changed_stage_rows = [_row(changed_values), *stage_rows[1:]]
        kwargs = {"stage_rows": changed_stage_rows}
    else:
        changed_values = {
            column: language_rows[0][column]
            for column in _LANGUAGE_COLUMNS
            if column != "project_id"
        }
        changed_language_rows = [_row(changed_values), *language_rows[1:]]
        kwargs = {"language_rows": changed_language_rows}

    with pytest.raises(InvalidStoredProjectError, match="row 0") as error:
        _restore(project, **kwargs)

    assert isinstance(error.value.__cause__, IndexError)


def test_repository_saves_and_restores_complete_project(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "complete.sqlite3")
    project = _sample_project()

    repository.save(project)

    assert repository.get_by_id(project.project_id) == project


def test_repository_round_trips_archived_at_and_unarchived_projects(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "archived-at.sqlite3")
    archived_at = datetime(2026, 8, 9, 10, 7, 8, tzinfo=timezone(timedelta(hours=4)))
    archived_project = _sample_project()
    unarchived_project = DocumentaryProject(
        title="Not archived",
        project_id=UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
    )

    repository.save(archived_project)
    repository.save(unarchived_project)
    repository.set_archive_state(
        archived_project.project_id,
        archived=True,
        occurred_at=archived_at,
    )

    restored_archived = repository.get_by_id(archived_project.project_id)
    restored_unarchived = repository.get_by_id(unarchived_project.project_id)
    assert restored_archived is not None
    assert restored_archived.archived_at == datetime(2026, 8, 9, 6, 7, 8, tzinfo=UTC)
    assert restored_archived.updated_at == datetime(2026, 8, 9, 6, 7, 8, tzinfo=UTC)
    assert restored_archived == replace(
        archived_project,
        archived_at=datetime(2026, 8, 9, 6, 7, 8, tzinfo=UTC),
        updated_at=datetime(2026, 8, 9, 6, 7, 8, tzinfo=UTC),
    )
    assert restored_unarchived == unarchived_project
    assert restored_unarchived is not None
    assert restored_unarchived.archived_at is None


def test_repository_archive_and_restore_record_events_and_preserve_project(
    tmp_path,
) -> None:
    database_path = tmp_path / "archive-restore.sqlite3"
    repository = ProjectRepository(database_path)
    project = _sample_project(status=ProjectStatus.ON_HOLD)
    archive_time = datetime(2026, 8, 9, 10, 11, 12, tzinfo=UTC)
    restore_time = datetime(2026, 8, 10, 11, 12, 13, tzinfo=UTC)
    repository.save(project)

    archived = repository.set_archive_state(
        project.project_id,
        archived=True,
        occurred_at=archive_time,
    )

    expected_archived = replace(
        project,
        archived_at=archive_time,
        updated_at=archive_time,
    )
    assert archived == expected_archived
    assert archived is not None
    assert archived.status is project.status
    assert archived.languages == project.languages
    assert archived.stages == project.stages
    assert repository.get_by_id(project.project_id) == expected_archived

    restored = repository.set_archive_state(
        project.project_id,
        archived=False,
        occurred_at=restore_time,
    )
    expected_restored = replace(
        expected_archived,
        archived_at=None,
        updated_at=restore_time,
    )

    assert restored == expected_restored
    assert restored is not None
    assert restored.status is project.status
    assert restored.languages == project.languages
    assert restored.stages == project.stages
    assert restored.title == project.title
    assert restored.summary == project.summary
    assert restored.topic == project.topic
    assert restored.audience == project.audience
    assert restored.target_release_date == project.target_release_date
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


def test_repository_archive_and_restore_are_idempotent(tmp_path) -> None:
    database_path = tmp_path / "archive-idempotence.sqlite3"
    repository = ProjectRepository(database_path)
    project = _sample_project()
    archive_time = datetime(2026, 8, 9, tzinfo=UTC)
    repeated_archive_time = datetime(2026, 8, 10, tzinfo=UTC)
    restore_time = datetime(2026, 8, 11, tzinfo=UTC)
    repeated_restore_time = datetime(2026, 8, 12, tzinfo=UTC)
    repository.save(project)

    archived = repository.set_archive_state(
        project.project_id,
        archived=True,
        occurred_at=archive_time,
    )
    archived_again = repository.set_archive_state(
        project.project_id,
        archived=True,
        occurred_at=repeated_archive_time,
    )
    assert archived_again == archived
    assert archived_again is not None
    assert archived_again.archived_at == archive_time
    assert archived_again.updated_at == archive_time

    restored = repository.set_archive_state(
        project.project_id,
        archived=False,
        occurred_at=restore_time,
    )
    restored_again = repository.set_archive_state(
        project.project_id,
        archived=False,
        occurred_at=repeated_restore_time,
    )
    assert restored_again == restored
    assert restored_again is not None
    assert restored_again.archived_at is None
    assert restored_again.updated_at == restore_time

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


def test_repository_archive_missing_project_returns_none_without_event(
    tmp_path,
) -> None:
    database_path = tmp_path / "archive-missing.sqlite3"
    repository = ProjectRepository(database_path)
    missing_id = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")

    assert (
        repository.set_archive_state(
            missing_id,
            archived=True,
            occurred_at=datetime(2026, 8, 9, tzinfo=UTC),
        )
        is None
    )
    with database_connection(database_path) as connection:
        event_count = connection.execute(
            "SELECT COUNT(*) FROM project_archive_events"
        ).fetchone()[0]
    assert event_count == 0


@pytest.mark.parametrize("failure_point", ["event_insert", "project_update"])
def test_repository_archive_rolls_back_on_each_write_failure(
    tmp_path,
    failure_point: str,
) -> None:
    database_path = tmp_path / f"archive-rollback-{failure_point}.sqlite3"
    repository = ProjectRepository(database_path)
    project = _sample_project()
    repository.save(project)
    with database_connection(database_path) as connection:
        if failure_point == "event_insert":
            connection.execute(
                """
                CREATE TRIGGER reject_archive_event
                BEFORE INSERT ON project_archive_events
                BEGIN
                    SELECT RAISE(ABORT, 'forced archive event failure');
                END
                """
            )
        else:
            connection.execute(
                """
                CREATE TRIGGER reject_archive_project_update
                BEFORE UPDATE OF archived_at ON projects
                BEGIN
                    SELECT RAISE(ABORT, 'forced archive update failure');
                END
                """
            )

    with pytest.raises(sqlite3.IntegrityError, match="forced archive"):
        repository.set_archive_state(
            project.project_id,
            archived=True,
            occurred_at=datetime(2026, 8, 9, tzinfo=UTC),
        )

    assert repository.get_by_id(project.project_id) == project
    with database_connection(database_path) as connection:
        event_count = connection.execute(
            "SELECT COUNT(*) FROM project_archive_events"
        ).fetchone()[0]
    assert event_count == 0


def test_repository_save_cannot_change_existing_archive_state(tmp_path) -> None:
    database_path = tmp_path / "save-archive-guard.sqlite3"
    repository = ProjectRepository(database_path)
    project = _sample_project()
    repository.save(project)
    archived_at = datetime(2026, 8, 9, tzinfo=UTC)
    archived_project = repository.set_archive_state(
        project.project_id,
        archived=True,
        occurred_at=archived_at,
    )
    assert archived_project is not None

    repository.save(archived_project)
    assert repository.get_by_id(project.project_id) == archived_project

    attempted_unarchive = replace(
        archived_project,
        archived_at=None,
        updated_at=datetime(2026, 8, 10, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="use set_archive_state"):
        repository.save(attempted_unarchive)

    assert repository.get_by_id(project.project_id) == archived_project
    with database_connection(database_path) as connection:
        events = connection.execute(
            "SELECT event_type FROM project_archive_events WHERE project_id = ?",
            (str(project.project_id),),
        ).fetchall()
    assert events == [("archive",)]


def test_repository_save_accepts_new_active_project(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "save-new-active.sqlite3")
    project = DocumentaryProject(title="New active project")

    repository.save(project)

    assert repository.get_by_id(project.project_id) == project
    assert project.archived_at is None


def test_repository_save_rejects_new_archived_project_without_inserting_row(
    tmp_path,
) -> None:
    database_path = tmp_path / "save-new-archived.sqlite3"
    repository = ProjectRepository(database_path)
    archived_at = datetime(2026, 8, 9, tzinfo=UTC)
    project = DocumentaryProject(
        title="Must not be inserted archived",
        created_at=datetime(2026, 8, 8, tzinfo=UTC),
        updated_at=datetime(2026, 8, 8, tzinfo=UTC),
        archived_at=archived_at,
    )

    with pytest.raises(
        ValueError, match="new projects cannot be saved with archived_at"
    ):
        repository.save(project)

    with database_connection(database_path) as connection:
        project_count = connection.execute(
            "SELECT COUNT(*) FROM projects WHERE project_id = ?",
            (str(project.project_id),),
        ).fetchone()[0]
        event_count = connection.execute(
            "SELECT COUNT(*) FROM project_archive_events WHERE project_id = ?",
            (str(project.project_id),),
        ).fetchone()[0]
    assert project_count == 0
    assert event_count == 0


def test_repository_saves_and_restores_minimal_project(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "minimal.sqlite3")
    project = DocumentaryProject(title="Minimal project")

    repository.save(project)

    restored = repository.get_by_id(project.project_id)
    assert restored == project
    assert restored is not None
    assert restored.languages == frozenset()
    assert restored.stages == project.stages


def test_repository_preserves_optional_fields_languages_and_stage_data(
    tmp_path,
) -> None:
    repository = ProjectRepository(tmp_path / "fields.sqlite3")
    project = _sample_project()

    repository.save(project)
    restored = repository.get_by_id(project.project_id)

    assert restored == project
    assert restored is not None
    assert restored.summary == project.summary
    assert restored.topic == project.topic
    assert restored.audience == project.audience
    assert restored.target_release_date == project.target_release_date
    assert restored.languages == project.languages
    assert tuple(
        (stage.stage_type, stage.status, stage.notes) for stage in restored.stages
    ) == tuple(
        (stage.stage_type, stage.status, stage.notes) for stage in project.stages
    )


def test_repository_saves_project_with_empty_languages(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "empty-languages.sqlite3")
    project = _sample_project(languages=frozenset())

    repository.save(project)

    restored = repository.get_by_id(project.project_id)
    assert restored is not None
    assert restored.languages == frozenset()
    assert restored == project


def test_repository_returns_none_for_unknown_uuid_and_rejects_non_uuid(
    tmp_path,
) -> None:
    repository = ProjectRepository(tmp_path / "lookup.sqlite3")

    assert repository.get_by_id(UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")) is None
    with pytest.raises(TypeError, match="project_id must be a UUID"):
        repository.get_by_id("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")  # type: ignore[arg-type]


def test_repository_rejects_non_project_on_save_before_database_access(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = ProjectRepository(tmp_path / "invalid-input.sqlite3")
    connection_calls = []

    def unexpected_database_connection(*args, **kwargs):
        connection_calls.append((args, kwargs))
        raise AssertionError("database connection must not be accessed")

    monkeypatch.setattr(
        repositories, "database_connection", unexpected_database_connection
    )

    with pytest.raises(TypeError, match="DocumentaryProject") as error:
        repository.save("not a project")  # type: ignore[arg-type]

    assert type(error.value) is TypeError
    assert connection_calls == []


def test_repository_upsert_inserts_then_updates_without_duplicate_projects(
    tmp_path,
) -> None:
    database_path = tmp_path / "upsert.sqlite3"
    repository = ProjectRepository(database_path)
    original = _sample_project()
    updated = DocumentaryProject(
        title="Updated title",
        project_id=original.project_id,
        summary="Updated summary",
        created_at=original.created_at,
        updated_at=original.updated_at + timedelta(days=1),
        languages=frozenset({"de"}),
    )

    repository.save(original)
    repository.save(updated)

    assert repository.get_by_id(original.project_id) == updated
    with database_connection(database_path) as connection:
        count = connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    assert count == 1


def test_repository_update_replaces_stages_and_languages(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "replace-children.sqlite3")
    original = _sample_project()
    changed_stages = tuple(
        PipelineStage(
            stage_type=stage_type,
            status=StageStatus.COMPLETE,
            notes=f"Updated {stage_type.value}",
        )
        for stage_type in StageType
    )
    updated = DocumentaryProject(
        title=original.title,
        project_id=original.project_id,
        created_at=original.created_at,
        updated_at=original.updated_at + timedelta(days=1),
        languages=frozenset({"de"}),
        stages=changed_stages,
    )

    repository.save(original)
    repository.save(updated)

    assert repository.get_by_id(original.project_id) == updated


def test_repository_rolls_back_project_and_child_replacements_on_failure(
    tmp_path,
) -> None:
    database_path = tmp_path / "rollback-save.sqlite3"
    repository = ProjectRepository(database_path)
    original = _sample_project()
    updated = DocumentaryProject(
        title="Must roll back",
        project_id=original.project_id,
        created_at=original.created_at,
        updated_at=original.updated_at + timedelta(days=1),
        languages=frozenset({"de"}),
    )
    repository.save(original)
    with database_connection(database_path) as connection:
        connection.execute(
            """
            CREATE TRIGGER reject_stage_insert
            BEFORE INSERT ON project_stages
            BEGIN
                SELECT RAISE(ABORT, 'forced stage insert failure');
            END
            """
        )

    with pytest.raises(sqlite3.IntegrityError, match="forced stage insert failure"):
        repository.save(updated)

    assert repository.get_by_id(original.project_id) == original


def test_repository_lists_projects_in_requested_order_and_handles_empty_list(
    tmp_path,
) -> None:
    repository = ProjectRepository(tmp_path / "ordering.sqlite3")
    first = DocumentaryProject(
        title="First",
        project_id=UUID("00000000-0000-0000-0000-000000000002"),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    same_time_lower_id = DocumentaryProject(
        title="Tie breaker",
        project_id=UUID("00000000-0000-0000-0000-000000000001"),
        created_at=first.created_at,
        updated_at=first.updated_at,
    )
    newest = DocumentaryProject(
        title="Newest",
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
        updated_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    empty_repository = ProjectRepository(tmp_path / "empty-list.sqlite3")

    assert empty_repository.list_all() == ()
    for project in (first, newest, same_time_lower_id):
        repository.save(project)

    assert repository.list_all() == (newest, same_time_lower_id, first)


def test_repository_lists_projects_by_archive_state(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "archive-filter.sqlite3")
    active = DocumentaryProject(title="Active project")
    archived = DocumentaryProject(title="Archived project")
    repository.save(active)
    repository.save(archived)
    archived_time = datetime(2099, 2, 3, 4, 5, tzinfo=UTC)
    archived = repository.set_archive_state(
        archived.project_id,
        archived=True,
        occurred_at=archived_time,
    )

    assert archived is not None
    all_projects = repository.list_all()
    active_projects = repository.list_all(archived=False)
    archived_projects = repository.list_all(archived=True)

    assert {project.project_id for project in all_projects} == {
        active.project_id,
        archived.project_id,
    }
    assert active_projects == (active,)
    assert archived_projects == (archived,)


def test_repository_lists_many_projects_with_three_select_queries(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path = tmp_path / "batch-list.sqlite3"
    repository = ProjectRepository(database_path)
    projects = tuple(
        DocumentaryProject(title=f"Project {index}", languages=frozenset({"en"}))
        for index in range(8)
    )
    for project in projects:
        repository.save(project)

    statements: list[str] = []
    original_connection = database_connection

    @contextmanager
    def traced_connection(path=None):
        with original_connection(path) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    monkeypatch.setattr(
        "wanger_academy_engine.repositories.database_connection", traced_connection
    )

    listed = repository.list_all()

    selects = [
        statement
        for statement in statements
        if statement.lstrip().upper().startswith("SELECT")
    ]
    assert len(listed) == len(projects)
    assert len(selects) == 3


def test_repository_keeps_child_rows_associated_with_each_project(tmp_path) -> None:
    repository = ProjectRepository(tmp_path / "separate-projects.sqlite3")
    project_one = DocumentaryProject(title="One", languages=frozenset({"en"}))
    project_two = DocumentaryProject(title="Two", languages=frozenset({"fa"}))
    repository.save(project_one)
    repository.save(project_two)

    restored_by_id = {project.project_id: project for project in repository.list_all()}

    assert restored_by_id[project_one.project_id] == project_one
    assert restored_by_id[project_two.project_id] == project_two
    assert restored_by_id[project_one.project_id].languages == frozenset({"en"})
    assert restored_by_id[project_two.project_id].languages == frozenset({"fa"})


def test_repository_list_rejects_orphaned_child_rows(tmp_path) -> None:
    database_path = tmp_path / "orphan.sqlite3"
    repository = ProjectRepository(database_path)
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute(
            "INSERT INTO project_languages (project_id, language_code) VALUES (?, ?)",
            ("missing-project", "en"),
        )

    with pytest.raises(InvalidStoredProjectError, match="orphan language"):
        repository.list_all()


def test_repository_default_path_uses_storage_default_without_real_database(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = storage.default_database_path().parents[1]
    assert storage.default_database_path() == (
        project_root / "data" / "wanger_academy.db"
    )

    safe_default_path = tmp_path / "data" / "default-test.sqlite3"
    monkeypatch.setattr(storage, "default_database_path", lambda: safe_default_path)
    actual_initialize = repositories.initialize_database
    effective_paths = []

    def initialize_spy(database_path=None) -> None:
        effective_paths.append(
            database_path
            if database_path is not None
            else storage.default_database_path()
        )
        actual_initialize(database_path)

    monkeypatch.setattr(repositories, "initialize_database", initialize_spy)

    ProjectRepository()

    assert effective_paths == [safe_default_path]
    assert safe_default_path.is_file()


def test_repository_custom_path_is_passed_to_database_initialization(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    custom_path = tmp_path / "custom" / "projects.sqlite3"
    initialized_paths = []
    monkeypatch.setattr(
        repositories,
        "initialize_database",
        lambda database_path=None: initialized_paths.append(database_path),
    )

    ProjectRepository(custom_path)

    assert initialized_paths == [custom_path]


def test_get_by_id_rejects_corrupted_project_and_chains_cause(tmp_path) -> None:
    database_path = tmp_path / "corrupt-read.sqlite3"
    repository = ProjectRepository(database_path)
    project = _sample_project()
    repository.save(project)
    with database_connection(database_path) as connection:
        connection.execute(
            "UPDATE projects SET title = ? WHERE project_id = ?",
            ("   ", str(project.project_id)),
        )

    with pytest.raises(InvalidStoredProjectError, match="title") as error:
        repository.get_by_id(project.project_id)

    assert isinstance(error.value.__cause__, ValueError)


def test_list_all_rejects_corrupted_required_project_data(tmp_path) -> None:
    database_path = tmp_path / "corrupt-list.sqlite3"
    repository = ProjectRepository(database_path)
    project = _sample_project()
    repository.save(project)
    with database_connection(database_path) as connection:
        connection.execute(
            "UPDATE projects SET target_release_date = ? WHERE project_id = ?",
            ("2027-02-30", str(project.project_id)),
        )

    with pytest.raises(InvalidStoredProjectError, match="target_release_date"):
        repository.list_all()


def test_list_all_rejects_orphaned_stage_rows(tmp_path) -> None:
    database_path = tmp_path / "orphan-stage.sqlite3"
    repository = ProjectRepository(database_path)
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute(
            """
            INSERT INTO project_stages (
                project_id, stage_type, status, notes, stage_order
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("missing-project", "research", "pending", None, 0),
        )

    with pytest.raises(InvalidStoredProjectError, match="orphan stage"):
        repository.list_all()


def test_list_all_does_not_ignore_corrupt_project_among_multiple_projects(
    tmp_path,
) -> None:
    database_path = tmp_path / "corrupt-multiple.sqlite3"
    repository = ProjectRepository(database_path)
    valid_project = DocumentaryProject(title="Valid project")
    corrupt_project = DocumentaryProject(title="Will be corrupted")
    repository.save(valid_project)
    repository.save(corrupt_project)
    with database_connection(database_path) as connection:
        connection.execute(
            "UPDATE projects SET title = ? WHERE project_id = ?",
            ("  ", str(corrupt_project.project_id)),
        )

    with pytest.raises(InvalidStoredProjectError, match="title"):
        repository.list_all()
