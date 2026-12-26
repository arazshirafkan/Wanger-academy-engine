"""SQLite row conversion helpers for documentary projects."""

import json
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.models import (
    DocumentaryProject,
    PipelineStage,
    ProjectSource,
    ProjectStatus,
    ResearchSource,
    SourceRelevance,
    SourceType,
    StageStatus,
    StageType,
    normalize_doi,
)
from wanger_academy_engine.storage import database_connection, initialize_database


class InvalidStoredProjectError(ValueError):
    """Raised when persisted project data cannot be reconstructed safely."""


class ProjectRepository:
    """Persist documentary projects and their child rows in SQLite."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def save(self, project: DocumentaryProject) -> None:
        """Insert or update a project and replace its child rows atomically."""
        if not isinstance(project, DocumentaryProject):
            raise TypeError("project must be a DocumentaryProject")

        project_values = _project_row_values(project)
        project_id = str(project.project_id)
        stage_values = tuple(
            _stage_row_values(project_id, stage, stage_order)
            for stage_order, stage in enumerate(project.stages)
        )
        language_values = tuple(
            _language_row_values(project_id, language_code)
            for language_code in sorted(project.languages)
        )

        with database_connection(self._database_path, immediate=True) as connection:
            existing_project = connection.execute(
                "SELECT archived_at FROM projects WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            if existing_project is None and project.archived_at is not None:
                raise ValueError(
                    "new projects cannot be saved with archived_at; "
                    "save the project first, then use set_archive_state()"
                )
            if (
                existing_project is not None
                and existing_project[0] != project_values[-1]
            ):
                raise ValueError(
                    "archived_at cannot be changed through save(); "
                    "use set_archive_state()"
                )

            connection.execute(
                """
                INSERT INTO projects (
                    project_id, title, summary, topic, audience, status,
                    created_at, updated_at, target_release_date, archived_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    title = excluded.title,
                    summary = excluded.summary,
                    topic = excluded.topic,
                    audience = excluded.audience,
                    status = excluded.status,
                    created_at = excluded.created_at,
                    updated_at = excluded.updated_at,
                    target_release_date = excluded.target_release_date
                """,
                project_values,
            )
            connection.execute(
                "DELETE FROM project_stages WHERE project_id = ?", (project_id,)
            )
            connection.executemany(
                """
                INSERT INTO project_stages (
                    project_id, stage_type, status, notes, stage_order
                ) VALUES (?, ?, ?, ?, ?)
                """,
                stage_values,
            )
            connection.execute(
                "DELETE FROM project_languages WHERE project_id = ?", (project_id,)
            )
            connection.executemany(
                """
                INSERT INTO project_languages (project_id, language_code)
                VALUES (?, ?)
                """,
                language_values,
            )

    def set_archive_state(
        self,
        project_id: UUID,
        *,
        archived: bool,
        occurred_at: datetime,
    ) -> DocumentaryProject | None:
        """Atomically transition archive state and append its history event.

        Return ``None`` if the project does not exist. Repeating the requested
        state returns the current project without changing timestamps or adding
        an event.
        """
        if not isinstance(project_id, UUID):
            raise TypeError("project_id must be a UUID")
        if type(archived) is not bool:
            raise TypeError("archived must be a bool")
        occurred_at_text = _datetime_to_text(occurred_at)
        stored_project_id = str(project_id)

        with database_connection(self._database_path, immediate=True) as connection:
            connection.row_factory = sqlite3.Row
            if archived:
                cursor = connection.execute(
                    """
                    UPDATE projects
                    SET archived_at = ?, updated_at = ?
                    WHERE project_id = ? AND archived_at IS NULL
                    """,
                    (occurred_at_text, occurred_at_text, stored_project_id),
                )
                event_type = "archive"
            else:
                cursor = connection.execute(
                    """
                    UPDATE projects
                    SET archived_at = NULL, updated_at = ?
                    WHERE project_id = ? AND archived_at IS NOT NULL
                    """,
                    (occurred_at_text, stored_project_id),
                )
                event_type = "restore"

            if cursor.rowcount == 1:
                connection.execute(
                    """
                    INSERT INTO project_archive_events (
                        project_id, event_type, occurred_at
                    ) VALUES (?, ?, ?)
                    """,
                    (stored_project_id, event_type, occurred_at_text),
                )

            project_row = connection.execute(
                "SELECT * FROM projects WHERE project_id = ?",
                (stored_project_id,),
            ).fetchone()
            if project_row is None:
                return None

            stage_rows = connection.execute(
                """
                SELECT * FROM project_stages
                WHERE project_id = ?
                ORDER BY stage_order ASC
                """,
                (stored_project_id,),
            ).fetchall()
            language_rows = connection.execute(
                """
                SELECT * FROM project_languages
                WHERE project_id = ?
                ORDER BY language_code ASC
                """,
                (stored_project_id,),
            ).fetchall()

            return _project_from_rows(project_row, stage_rows, language_rows)

    def get_by_id(self, project_id: UUID) -> DocumentaryProject | None:
        """Return one project by UUID, or ``None`` when it does not exist."""
        if not isinstance(project_id, UUID):
            raise TypeError("project_id must be a UUID")

        stored_project_id = str(project_id)
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            project_row = connection.execute(
                "SELECT * FROM projects WHERE project_id = ?",
                (stored_project_id,),
            ).fetchone()
            if project_row is None:
                return None

            stage_rows = connection.execute(
                """
                SELECT * FROM project_stages
                WHERE project_id = ?
                ORDER BY stage_order ASC
                """,
                (stored_project_id,),
            ).fetchall()
            language_rows = connection.execute(
                """
                SELECT * FROM project_languages
                WHERE project_id = ?
                ORDER BY language_code ASC
                """,
                (stored_project_id,),
            ).fetchall()

        return _project_from_rows(project_row, stage_rows, language_rows)

    def list_all(
        self,
        archived: bool | None = None,
    ) -> tuple[DocumentaryProject, ...]:
        """List projects by archive state in stable order using three queries.

        ``None`` returns both archived and unarchived projects; ``True`` and
        ``False`` select only the matching archive state.
        """
        if archived is not None and type(archived) is not bool:
            raise TypeError("archived must be a bool or None")

        project_filter = ""
        child_filter = ""
        if archived is not None:
            archive_predicate = "IS NOT NULL" if archived else "IS NULL"
            project_filter = f"WHERE archived_at {archive_predicate}"
            child_filter = f"WHERE p.archived_at {archive_predicate}"

        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            project_rows = connection.execute(
                f"""
                SELECT * FROM projects
                {project_filter}
                ORDER BY created_at DESC, project_id ASC
                """
            ).fetchall()
            if archived is None:
                stage_rows = connection.execute(
                    """
                    SELECT * FROM project_stages
                    ORDER BY project_id ASC, stage_order ASC
                    """
                ).fetchall()
                language_rows = connection.execute(
                    """
                    SELECT * FROM project_languages
                    ORDER BY project_id ASC, language_code ASC
                    """
                ).fetchall()
            else:
                stage_rows = connection.execute(
                    f"""
                    SELECT s.* FROM project_stages AS s
                    JOIN projects AS p ON p.project_id = s.project_id
                    {child_filter}
                    ORDER BY s.project_id ASC, s.stage_order ASC
                    """
                ).fetchall()
                language_rows = connection.execute(
                    f"""
                    SELECT l.* FROM project_languages AS l
                    JOIN projects AS p ON p.project_id = l.project_id
                    {child_filter}
                    ORDER BY l.project_id ASC, l.language_code ASC
                    """
                ).fetchall()

        projects_by_id = {row["project_id"]: row for row in project_rows}
        stages_by_id: defaultdict[object, list[sqlite3.Row]] = defaultdict(list)
        languages_by_id: defaultdict[object, list[sqlite3.Row]] = defaultdict(list)
        for row in stage_rows:
            stages_by_id[row["project_id"]].append(row)
        for row in language_rows:
            languages_by_id[row["project_id"]].append(row)

        for child_rows, child_kind in (
            (stages_by_id, "stage"),
            (languages_by_id, "language"),
        ):
            for child_project_id in child_rows:
                if child_project_id not in projects_by_id:
                    cause = ValueError(
                        f"orphan {child_kind} rows reference project "
                        f"{child_project_id!r}"
                    )
                    raise InvalidStoredProjectError(str(cause)) from cause

        return tuple(
            _project_from_rows(
                project_row,
                stages_by_id[project_row["project_id"]],
                languages_by_id[project_row["project_id"]],
            )
            for project_row in project_rows
        )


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
        (
            _datetime_to_text(project.archived_at)
            if project.archived_at is not None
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
    archived_at = _stored_optional_datetime(project_row, "archived_at", project_id)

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
            archived_at=archived_at,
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


def _stored_optional_datetime(
    row: sqlite3.Row,
    field_name: str,
    project_id: UUID,
) -> datetime | None:
    """Read an optional ISO datetime and require an actual timezone offset."""
    try:
        value = row[field_name]
        if value is None:
            return None
        if not isinstance(value, str):
            raise TypeError(f"{field_name} must be stored as text or None")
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


class InvalidStoredResearchSourceError(ValueError):
    """Raised when persisted research-source data cannot be reconstructed."""


class DuplicateDOIError(ValueError):
    """Raised when another source already owns the normalized DOI."""


class MissingResearchProjectError(LookupError):
    """Raised when an association references a missing project."""


class MissingResearchSourceError(LookupError):
    """Raised when an association references a missing source."""


class ResearchSourceRepository:
    """Persist reusable research sources and project-source associations."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def save_source(self, source: ResearchSource) -> None:
        if not isinstance(source, ResearchSource):
            raise TypeError("source must be a ResearchSource")
        values = (
            str(source.source_id),
            source.title,
            source.source_type.value,
            json.dumps(source.authors, ensure_ascii=False),
            source.publisher,
            source.publication_date.isoformat() if source.publication_date else None,
            source.doi,
            normalize_doi(source.doi) if source.doi else None,
            source.url,
            source.language,
            source.abstract,
            _datetime_to_text(source.accessed_at) if source.accessed_at else None,
            _datetime_to_text(source.created_at),
            _datetime_to_text(source.updated_at),
        )
        try:
            with database_connection(self._database_path, immediate=True) as connection:
                connection.execute(
                    """
                    INSERT INTO research_sources (
                        source_id, title, source_type, authors_json, publisher,
                        publication_date, doi, doi_normalized, url, language,
                        abstract, accessed_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_id) DO UPDATE SET
                        title=excluded.title, source_type=excluded.source_type,
                        authors_json=excluded.authors_json,
                        publisher=excluded.publisher,
                        publication_date=excluded.publication_date, doi=excluded.doi,
                        doi_normalized=excluded.doi_normalized, url=excluded.url,
                        language=excluded.language, abstract=excluded.abstract,
                        accessed_at=excluded.accessed_at, updated_at=excluded.updated_at
                    """,
                    values,
                )
        except sqlite3.IntegrityError as exc:
            if source.doi is not None and "doi" in str(exc).lower():
                raise DuplicateDOIError(
                    f"Another research source already uses DOI {source.doi!r}."
                ) from exc
            raise

    def get_source(self, source_id: UUID) -> ResearchSource | None:
        if not isinstance(source_id, UUID):
            raise TypeError("source_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM research_sources WHERE source_id = ?",
                (str(source_id),),
            ).fetchone()
        return _research_source_from_row(row) if row is not None else None

    def find_by_doi(self, doi: str) -> ResearchSource | None:
        normalized = normalize_doi(doi)
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM research_sources WHERE doi_normalized = ?",
                (normalized,),
            ).fetchone()
        return _research_source_from_row(row) if row is not None else None

    def search_sources(
        self,
        query: str = "",
        *,
        source_type: SourceType | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[ResearchSource, ...]:
        if not isinstance(query, str):
            raise TypeError("query must be a string")
        if source_type is not None and not isinstance(source_type, SourceType):
            raise TypeError("source_type must be a SourceType or None")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        if type(offset) is not int or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        clauses = []
        parameters: list[object] = []
        if query.strip():
            pattern = f"%{query.strip()}%"
            clauses.append(
                "(title LIKE ? COLLATE NOCASE OR authors_json LIKE ? COLLATE NOCASE "
                "OR COALESCE(doi, '') LIKE ? COLLATE NOCASE "
                "OR COALESCE(url, '') LIKE ? COLLATE NOCASE)"
            )
            parameters.extend([pattern] * 4)
        if source_type is not None:
            clauses.append("source_type = ?")
            parameters.append(source_type.value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        parameters.extend((limit, offset))
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"SELECT * FROM research_sources{where} "
                "ORDER BY title COLLATE NOCASE ASC, source_id ASC LIMIT ? OFFSET ?",
                parameters,
            ).fetchall()
        return tuple(_research_source_from_row(row) for row in rows)

    def attach_to_project(
        self,
        project_id: UUID,
        source_id: UUID,
        *,
        relevance: SourceRelevance = SourceRelevance.SUPPORTING,
        notes: str | None = None,
        added_at: datetime | None = None,
    ) -> ProjectSource:
        association = ProjectSource(
            project_id=project_id,
            source_id=source_id,
            relevance=relevance,
            notes=notes,
            added_at=added_at or datetime.now(UTC),
        )
        with database_connection(self._database_path, immediate=True) as connection:
            project_exists = connection.execute(
                "SELECT 1 FROM projects WHERE project_id = ?", (str(project_id),)
            ).fetchone()
            if project_exists is None:
                raise MissingResearchProjectError(
                    f"Project {project_id} was not found."
                )
            source_exists = connection.execute(
                "SELECT 1 FROM research_sources WHERE source_id = ?", (str(source_id),)
            ).fetchone()
            if source_exists is None:
                raise MissingResearchSourceError(
                    f"Research source {source_id} was not found."
                )
            connection.execute(
                """
                INSERT INTO project_sources (
                    project_id, source_id, relevance, notes, added_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(project_id, source_id) DO UPDATE SET
                    relevance=excluded.relevance, notes=excluded.notes
                """,
                (
                    str(project_id),
                    str(source_id),
                    relevance.value,
                    association.notes,
                    _datetime_to_text(association.added_at),
                ),
            )
            stored_added_at = connection.execute(
                """
                SELECT added_at FROM project_sources
                WHERE project_id = ? AND source_id = ?
                """,
                (str(project_id), str(source_id)),
            ).fetchone()[0]
        return ProjectSource(
            project_id=project_id,
            source_id=source_id,
            relevance=relevance,
            notes=association.notes,
            added_at=datetime.fromisoformat(stored_added_at),
        )

    def detach_from_project(self, project_id: UUID, source_id: UUID) -> bool:
        if not isinstance(project_id, UUID) or not isinstance(source_id, UUID):
            raise TypeError("project_id and source_id must be UUID values")
        with database_connection(self._database_path, immediate=True) as connection:
            cursor = connection.execute(
                "DELETE FROM project_sources WHERE project_id = ? AND source_id = ?",
                (str(project_id), str(source_id)),
            )
        return cursor.rowcount > 0

    def list_for_project(self, project_id: UUID) -> tuple[ProjectSource, ...]:
        if not isinstance(project_id, UUID):
            raise TypeError("project_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT project_id, source_id, relevance, notes, added_at
                FROM project_sources WHERE project_id = ?
                ORDER BY added_at ASC, source_id ASC
                """,
                (str(project_id),),
            ).fetchall()
        return tuple(_project_source_from_row(row) for row in rows)


def _research_source_from_row(row: sqlite3.Row) -> ResearchSource:
    try:
        return ResearchSource(
            source_id=UUID(row["source_id"]),
            title=row["title"],
            source_type=SourceType(row["source_type"]),
            authors=tuple(json.loads(row["authors_json"])),
            publisher=row["publisher"],
            publication_date=(
                date.fromisoformat(row["publication_date"])
                if row["publication_date"]
                else None
            ),
            doi=row["doi"],
            url=row["url"],
            language=row["language"],
            abstract=row["abstract"],
            accessed_at=(
                datetime.fromisoformat(row["accessed_at"])
                if row["accessed_at"]
                else None
            ),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise InvalidStoredResearchSourceError(
            f"Invalid stored research source: {exc}"
        ) from exc


def _project_source_from_row(row: sqlite3.Row) -> ProjectSource:
    try:
        return ProjectSource(
            project_id=UUID(row["project_id"]),
            source_id=UUID(row["source_id"]),
            relevance=SourceRelevance(row["relevance"]),
            notes=row["notes"],
            added_at=datetime.fromisoformat(row["added_at"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidStoredResearchSourceError(
            f"Invalid stored project-source association: {exc}"
        ) from exc
