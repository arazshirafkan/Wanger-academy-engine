"""SQLite row conversion helpers for documentary projects."""

import sqlite3
from collections.abc import Sequence
from datetime import UTC, date, datetime
from uuid import UUID

from wanger_academy_engine.models import (
    DocumentaryProject,
    PipelineStage,
    ProjectStatus,
    StageStatus,
    StageType,
)


class InvalidStoredProjectError(ValueError):
    """Raised when persisted project data cannot be reconstructed safely."""


def _project_row_values(project: DocumentaryProject) -> tuple[object, ...]:
    """Return project fields in the same order as the projects table columns."""
    if not isinstance(project, DocumentaryProject):
        raise TypeError("project must be a DocumentaryProject")

    return (
        str(project.project_id),
        project.title,
        project.summary,
        project.topic,
        project.audience,
        project.status.value,
        _datetime_to_text(project.created_at),
        _datetime_to_text(project.updated_at),
        (
            project.target_release_date.isoformat()
            if project.target_release_date is not None
            else None
        ),
    )


def _stage_row_values(
    project_id: str,
    stage: PipelineStage,
    stage_order: int,
) -> tuple[object, ...]:
    """Return a stage's fields with its explicit deterministic order."""
    if not isinstance(project_id, str):
        raise TypeError("project_id must be a string")
    if not isinstance(stage, PipelineStage):
        raise TypeError("stage must be a PipelineStage")
    if type(stage_order) is not int or stage_order < 0:
        raise ValueError("stage_order must be a non-negative integer")

    return (
        project_id,
        stage.stage_type.value,
        stage.status.value,
        stage.notes,
        stage_order,
    )


def _language_row_values(
    project_id: str,
    language_code: str,
) -> tuple[str, str]:
    """Return a project's language row values."""
    return project_id, language_code


def _project_from_rows(
    project_row: sqlite3.Row,
    stage_rows: Sequence[sqlite3.Row],
    language_rows: Sequence[sqlite3.Row],
) -> DocumentaryProject:
    """Rebuild an immutable project, rejecting malformed or lossy stored data."""
    raw_project_id: object = "<missing>"
    try:
        raw_project_id = project_row["project_id"]
        if not isinstance(raw_project_id, str):
            raise TypeError("project_id must be stored as text")
        project_id = UUID(raw_project_id)
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        raise InvalidStoredProjectError(
            f"Invalid stored project_id {raw_project_id!r}: {exc}"
        ) from exc

    title = _stored_text(project_row, "title", project_id, optional=False)
    summary = _stored_text(project_row, "summary", project_id, optional=True)
    topic = _stored_text(project_row, "topic", project_id, optional=True)
    audience = _stored_text(project_row, "audience", project_id, optional=True)

    try:
        status = ProjectStatus(project_row["status"])
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        raise InvalidStoredProjectError(
            f"Invalid stored status for project {project_id}: {exc}"
        ) from exc

    created_at = _stored_datetime(project_row, "created_at", project_id)
    updated_at = _stored_datetime(project_row, "updated_at", project_id)
    target_release_date = _stored_date(project_row, "target_release_date", project_id)

    languages: set[str] = set()
    for index, language_row in enumerate(language_rows):
        try:
            child_project_id = language_row["project_id"]
            if child_project_id != str(project_id):
                raise ValueError(
                    f"project_id {child_project_id!r} does not match parent "
                    f"project_id {str(project_id)!r}"
                )
            language_code = language_row["language_code"]
            if not isinstance(language_code, str):
                raise TypeError("language_code must be stored as text")
            if language_code in languages:
                raise ValueError(f"duplicate language code {language_code!r}")
            languages.add(language_code)
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise InvalidStoredProjectError(
                f"Invalid language row {index} for project {project_id}: {exc}"
            ) from exc

    if len(stage_rows) != len(StageType):
        cause = ValueError(
            f"expected {len(StageType)} stage rows, found {len(stage_rows)}"
        )
        raise InvalidStoredProjectError(
            f"Invalid stages for project {project_id}: {cause}"
        ) from cause

    stages: list[PipelineStage] = []
    seen_stage_types: set[StageType] = set()
    for expected_order, stage_row in enumerate(stage_rows):
        try:
            child_project_id = stage_row["project_id"]
            if child_project_id != str(project_id):
                raise ValueError(
                    f"project_id {child_project_id!r} does not match parent "
                    f"project_id {str(project_id)!r}"
                )
            stage_order = stage_row["stage_order"]
            if type(stage_order) is not int or stage_order != expected_order:
                raise ValueError(
                    f"stage_order must be {expected_order}, found {stage_order!r}"
                )

            stage_type = StageType(stage_row["stage_type"])
            if stage_type in seen_stage_types:
                raise ValueError(f"duplicate stage type {stage_type.value!r}")
            expected_stage_type = tuple(StageType)[expected_order]
            if stage_type is not expected_stage_type:
                raise ValueError(
                    f"expected stage type {expected_stage_type.value!r}, "
                    f"found {stage_type.value!r}"
                )
            seen_stage_types.add(stage_type)

            stage_status = StageStatus(stage_row["status"])
            notes = _stored_stage_notes(stage_row, project_id, expected_order)
            stages.append(
                PipelineStage(
                    stage_type=stage_type,
                    status=stage_status,
                    notes=notes,
                )
            )
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise InvalidStoredProjectError(
                f"Invalid stage row {expected_order} for project {project_id}: {exc}"
            ) from exc

    try:
        return DocumentaryProject(
            title=title,
            project_id=project_id,
            summary=summary,
            topic=topic,
            audience=audience,
            status=status,
            created_at=created_at,
            updated_at=updated_at,
            target_release_date=target_release_date,
            languages=frozenset(languages),
            stages=tuple(stages),
        )
    except (TypeError, ValueError) as exc:
        invalid_field = "languages or project timestamps"
        if "language" in str(exc):
            invalid_field = "languages"
        elif "updated_at" in str(exc):
            invalid_field = "updated_at"
        raise InvalidStoredProjectError(
            f"Invalid stored {invalid_field} for project {project_id}: {exc}"
        ) from exc


def _datetime_to_text(value: datetime) -> str:
    """Serialize an aware datetime in UTC using ISO 8601 text."""
    if not isinstance(value, datetime):
        raise TypeError("datetime fields must contain datetime values")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime fields must be timezone-aware")
    return value.astimezone(UTC).isoformat()


def _stored_text(
    row: sqlite3.Row,
    field_name: str,
    project_id: UUID,
    *,
    optional: bool,
) -> str | None:
    """Read text without accepting values model construction would normalize."""
    try:
        value = row[field_name]
        if value is None and optional:
            return None
        if not isinstance(value, str):
            raise TypeError(f"{field_name} must be stored as text")
        if not value or value.strip() != value:
            raise ValueError(f"{field_name} is empty or has surrounding whitespace")
        return value
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        raise InvalidStoredProjectError(
            f"Invalid stored {field_name} for project {project_id}: {exc}"
        ) from exc


def _stored_datetime(
    row: sqlite3.Row,
    field_name: str,
    project_id: UUID,
) -> datetime:
    """Parse an ISO datetime and require an actual timezone offset."""
    try:
        value = row[field_name]
        if not isinstance(value, str):
            raise TypeError(f"{field_name} must be stored as text")
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f"{field_name} must include a timezone offset")
        return parsed.astimezone(UTC)
    except (IndexError, KeyError, TypeError, ValueError, OverflowError) as exc:
        raise InvalidStoredProjectError(
            f"Invalid stored {field_name} for project {project_id}: {exc}"
        ) from exc


def _stored_date(
    row: sqlite3.Row,
    field_name: str,
    project_id: UUID,
) -> date | None:
    """Parse an optional ISO date value."""
    try:
        value = row[field_name]
        if value is None:
            return None
        if not isinstance(value, str):
            raise TypeError(f"{field_name} must be stored as text")
        return date.fromisoformat(value)
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        raise InvalidStoredProjectError(
            f"Invalid stored {field_name} for project {project_id}: {exc}"
        ) from exc


def _stored_stage_notes(
    row: sqlite3.Row,
    project_id: UUID,
    stage_order: int,
) -> str | None:
    """Read optional stage notes without silently trimming or discarding them."""
    try:
        notes = row["notes"]
        if notes is None:
            return None
        if not isinstance(notes, str):
            raise TypeError("notes must be stored as text")
        if not notes or notes.strip() != notes:
            raise ValueError("notes are empty or have surrounding whitespace")
        return notes
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        raise InvalidStoredProjectError(
            f"Invalid notes for stage {stage_order} of project {project_id}: {exc}"
        ) from exc
