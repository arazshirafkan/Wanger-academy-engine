"""SQLite connection and initial schema management."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

SCHEMA_VERSION = 2


class UnsupportedSchemaVersionError(RuntimeError):
    """Raised when a database schema is newer than this application supports."""


class DatabaseMigrationError(RuntimeError):
    """Raised when an existing database cannot be migrated safely."""


_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE projects (
        project_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        summary TEXT,
        topic TEXT,
        audience TEXT,
        status TEXT NOT NULL CHECK (
            status IN ('active', 'on_hold', 'completed', 'archived')
        ),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        target_release_date TEXT,
        archived_at TEXT
    )
    """,
    """
    CREATE TABLE project_stages (
        project_id TEXT NOT NULL,
        stage_type TEXT NOT NULL CHECK (
            stage_type IN ('research', 'writing', 'production', 'review', 'publication')
        ),
        status TEXT NOT NULL CHECK (
            status IN ('pending', 'in_progress', 'complete')
        ),
        notes TEXT,
        stage_order INTEGER NOT NULL,
        FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE,
        UNIQUE (project_id, stage_type),
        UNIQUE (project_id, stage_order)
    )
    """,
    """
    CREATE TABLE project_languages (
        project_id TEXT NOT NULL,
        language_code TEXT NOT NULL CHECK (language_code GLOB '[a-z][a-z]'),
        FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE,
        UNIQUE (project_id, language_code)
    )
    """,
    """
    CREATE TABLE project_archive_events (
        event_id INTEGER PRIMARY KEY,
        project_id TEXT NOT NULL,
        event_type TEXT NOT NULL CHECK (event_type IN ('archive', 'restore')),
        occurred_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX idx_project_archive_events_history
    ON project_archive_events (
        project_id,
        occurred_at DESC,
        event_id DESC
    )
    """,
)


def default_database_path() -> Path:
    """Return the default database path under the repository's data directory."""
    project_root = Path(__file__).resolve().parents[2]
    return project_root / "data" / "wanger_academy.db"


@contextmanager
def database_connection(
    database_path: str | Path | None = None,
) -> Iterator[sqlite3.Connection]:
    """Open a foreign-key-enabled connection and one transaction, then close it.

    Successful operations are committed when the context exits. Exceptions cause
    a rollback and are re-raised. The database's parent directory is created only
    when this function is called, never when the module is imported.
    """
    path = Path(database_path) if database_path is not None else default_database_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            connection.execute("BEGIN")
            yield connection
    finally:
        connection.close()


def initialize_database(database_path: str | Path | None = None) -> None:
    """Create schema version 2 or atomically upgrade a version-1 database.

    Raises:
        DatabaseMigrationError: A legacy project cannot be migrated safely.
        UnsupportedSchemaVersionError: The database has a negative or newer
            schema version than this application supports.
    """
    with database_connection(database_path) as connection:
        current_version = connection.execute("PRAGMA user_version").fetchone()[0]
        if current_version < 0 or current_version > SCHEMA_VERSION:
            raise UnsupportedSchemaVersionError(
                f"Database schema version {current_version} is not supported; "
                f"this application supports versions up to {SCHEMA_VERSION}."
            )
        if current_version == SCHEMA_VERSION:
            return

        if current_version == 0:
            for statement in _SCHEMA_STATEMENTS:
                connection.execute(statement)
        elif current_version == 1:
            _migrate_v1_to_v2(connection)

        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _migrate_v1_to_v2(connection: sqlite3.Connection) -> None:
    """Add archive persistence and migrate legacy archived status rows."""
    connection.execute("ALTER TABLE projects ADD COLUMN archived_at TEXT")
    connection.execute(
        """
        CREATE TABLE project_archive_events (
            event_id INTEGER PRIMARY KEY,
            project_id TEXT NOT NULL,
            event_type TEXT NOT NULL CHECK (event_type IN ('archive', 'restore')),
            occurred_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX idx_project_archive_events_history
        ON project_archive_events (
            project_id,
            occurred_at DESC,
            event_id DESC
        )
        """
    )

    legacy_archived_projects = connection.execute(
        "SELECT project_id, updated_at FROM projects WHERE status = 'archived'"
    ).fetchall()
    validated_rows = [
        (project_id, _validate_legacy_archive_timestamp(project_id, updated_at))
        for project_id, updated_at in legacy_archived_projects
    ]

    for project_id, occurred_at in validated_rows:
        connection.execute(
            """
            INSERT INTO project_archive_events (
                project_id, event_type, occurred_at
            ) VALUES (?, 'archive', ?)
            """,
            (project_id, occurred_at),
        )
        connection.execute(
            """
            UPDATE projects
            SET archived_at = ?, status = 'active'
            WHERE project_id = ? AND status = 'archived'
            """,
            (occurred_at, project_id),
        )


def _validate_legacy_archive_timestamp(project_id: str, value: object) -> str:
    """Return a usable legacy timestamp or abort the whole migration."""
    try:
        if not isinstance(value, str):
            raise TypeError("updated_at must be stored as text")
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("updated_at must be timezone-aware")
        return parsed.astimezone(UTC).isoformat()
    except (OverflowError, TypeError, ValueError) as exc:
        raise DatabaseMigrationError(
            f"Cannot migrate archived project {project_id!r}: "
            f"invalid updated_at timestamp: {exc}"
        ) from exc
