"""SQLite connection and initial schema management."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1


class UnsupportedSchemaVersionError(RuntimeError):
    """Raised when a database schema is newer than this application supports."""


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
        target_release_date TEXT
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
    """Create schema version 1, preserving existing version-1 databases.

    Raises:
        UnsupportedSchemaVersionError: The database has a schema version newer
            than this application supports, or an unexpected negative version.
    """
    with database_connection(database_path) as connection:
        current_version = connection.execute("PRAGMA user_version").fetchone()[0]
        if current_version > SCHEMA_VERSION or current_version < 0:
            raise UnsupportedSchemaVersionError(
                f"Database schema version {current_version} is not supported; "
                f"this application supports versions up to {SCHEMA_VERSION}."
            )
        if current_version == SCHEMA_VERSION:
            return

        for statement in _SCHEMA_STATEMENTS:
            connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
