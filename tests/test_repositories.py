"""Tests for project-to-SQLite row conversion helpers."""

import sqlite3
from datetime import UTC, date, datetime, timedelta, timezone
from uuid import UUID

import pytest

from wanger_academy_engine.models import (
    DocumentaryProject,
    PipelineStage,
    ProjectStatus,
    StageStatus,
    StageType,
)
from wanger_academy_engine.repositories import (
    InvalidStoredProjectError,
    _language_row_values,
    _project_from_rows,
    _project_row_values,
    _stage_row_values,
)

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

    assert values[-1] == "2027-08-09"
    assert _restore(project).target_release_date == date(2027, 8, 9)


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
