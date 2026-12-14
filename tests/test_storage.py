"""Tests for SQLite connection and schema management."""

import sqlite3
from pathlib import Path

import pytest

from wanger_academy_engine import storage
from wanger_academy_engine.storage import (
    SCHEMA_VERSION,
    UnsupportedSchemaVersionError,
    database_connection,
    default_database_path,
    initialize_database,
)


def test_default_database_path_is_under_project_root() -> None:
    project_root = Path(__file__).resolve().parents[1]

    assert default_database_path() == project_root / "data" / "wanger_academy.db"


def test_initialize_database_creates_database_and_parent_directories(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "nested" / "database" / "wanger_academy.db"

    initialize_database(database_path)

    assert database_path.is_file()
    assert database_path.parent.is_dir()
    with database_connection(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert version == SCHEMA_VERSION


def test_custom_database_path_is_used(tmp_path: Path) -> None:
    database_path = tmp_path / "custom.sqlite3"

    initialize_database(database_path)

    assert database_path.is_file()
    assert not (tmp_path / "data" / "wanger_academy.db").exists()


def test_connection_enables_foreign_keys(tmp_path: Path) -> None:
    with database_connection(tmp_path / "foreign-keys.sqlite3") as connection:
        enabled = connection.execute("PRAGMA foreign_keys").fetchone()[0]

    assert enabled == 1


def test_initialization_creates_expected_tables_and_constraints(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "schema.sqlite3"
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"projects", "project_stages", "project_languages"} <= tables

        project_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(projects)")
        }
        assert project_columns == {
            "project_id",
            "title",
            "summary",
            "topic",
            "audience",
            "status",
            "created_at",
            "updated_at",
            "target_release_date",
        }
        stage_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(project_stages)")
        }
        assert stage_columns == {
            "project_id",
            "stage_type",
            "status",
            "notes",
            "stage_order",
        }
        language_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(project_languages)")
        }
        assert language_columns == {"project_id", "language_code"}

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO projects "
                "(project_id, title, status, created_at, updated_at) "
                "VALUES ('bad-status', 'Title', 'unknown', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO project_languages (project_id, language_code) "
                "VALUES ('missing-project', 'en')"
            )


def test_reinitializing_version_one_database_preserves_existing_data(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "existing.sqlite3"
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        connection.execute(
            "INSERT INTO projects "
            "(project_id, title, status, created_at, updated_at) "
            "VALUES ('project-1', 'Keep me', 'active', '2026-01-01T00:00:00+00:00', "
            "'2026-01-01T00:00:00+00:00')"
        )

    initialize_database(database_path)

    with database_connection(database_path) as connection:
        row = connection.execute(
            "SELECT title FROM projects WHERE project_id = 'project-1'"
        ).fetchone()
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert row == ("Keep me",)
    assert version == SCHEMA_VERSION


def test_newer_schema_version_is_rejected_without_downgrade(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "newer.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA user_version = 2")

    with pytest.raises(UnsupportedSchemaVersionError, match="version 2"):
        initialize_database(database_path)

    with sqlite3.connect(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert version == 2


def test_negative_schema_version_is_rejected(tmp_path: Path) -> None:
    database_path = tmp_path / "negative-version.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA user_version = -1")

    with pytest.raises(UnsupportedSchemaVersionError, match="version -1"):
        initialize_database(database_path)

    with sqlite3.connect(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert version == -1


@pytest.mark.parametrize("stage_type", ["invalid", "Research"])
def test_invalid_stage_type_is_rejected(
    tmp_path: Path,
    stage_type: str,
) -> None:
    database_path = tmp_path / f"invalid-stage-{stage_type}.sqlite3"
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        connection.execute(
            "INSERT INTO projects "
            "(project_id, title, status, created_at, updated_at) "
            "VALUES ('project-1', 'Title', 'active', 'now', 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO project_stages "
                "(project_id, stage_type, status, stage_order) "
                "VALUES ('project-1', ?, 'pending', 0)",
                (stage_type,),
            )


@pytest.mark.parametrize("status", ["waiting", "IN_PROGRESS"])
def test_invalid_stage_status_is_rejected(
    tmp_path: Path,
    status: str,
) -> None:
    database_path = tmp_path / f"invalid-status-{status}.sqlite3"
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        connection.execute(
            "INSERT INTO projects "
            "(project_id, title, status, created_at, updated_at) "
            "VALUES ('project-1', 'Title', 'active', 'now', 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO project_stages "
                "(project_id, stage_type, status, stage_order) "
                "VALUES ('project-1', 'research', ?, 0)",
                (status,),
            )


@pytest.mark.parametrize("language_code", ["EN", "e", "eng", "en-US"])
def test_invalid_language_code_is_rejected(
    tmp_path: Path,
    language_code: str,
) -> None:
    database_path = tmp_path / f"invalid-language-{language_code}.sqlite3"
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        connection.execute(
            "INSERT INTO projects "
            "(project_id, title, status, created_at, updated_at) "
            "VALUES ('project-1', 'Title', 'active', 'now', 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO project_languages (project_id, language_code) "
                "VALUES ('project-1', ?)",
                (language_code,),
            )


@pytest.mark.parametrize(
    ("duplicate_stage_type", "duplicate_stage_order"),
    [("research", 1), ("writing", 0)],
)
def test_duplicate_project_stage_type_or_order_is_rejected(
    tmp_path: Path,
    duplicate_stage_type: str,
    duplicate_stage_order: int,
) -> None:
    database_path = tmp_path / "duplicate-stage.sqlite3"
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        connection.execute(
            "INSERT INTO projects "
            "(project_id, title, status, created_at, updated_at) "
            "VALUES ('project-1', 'Title', 'active', 'now', 'now')"
        )
        connection.execute(
            "INSERT INTO project_stages "
            "(project_id, stage_type, status, stage_order) "
            "VALUES ('project-1', 'research', 'pending', 0)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO project_stages "
                "(project_id, stage_type, status, stage_order) "
                "VALUES ('project-1', ?, 'pending', ?)",
                (duplicate_stage_type, duplicate_stage_order),
            )


def test_duplicate_project_language_is_rejected(tmp_path: Path) -> None:
    database_path = tmp_path / "duplicate-language.sqlite3"
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        connection.execute(
            "INSERT INTO projects "
            "(project_id, title, status, created_at, updated_at) "
            "VALUES ('project-1', 'Title', 'active', 'now', 'now')"
        )
        connection.execute(
            "INSERT INTO project_languages (project_id, language_code) "
            "VALUES ('project-1', 'en')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO project_languages (project_id, language_code) "
                "VALUES ('project-1', 'en')"
            )


def test_foreign_key_cascade_removes_stage_and_language_rows(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "cascade.sqlite3"
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        connection.execute(
            "INSERT INTO projects "
            "(project_id, title, status, created_at, updated_at) "
            "VALUES ('project-1', 'Title', 'active', 'now', 'now')"
        )
        connection.execute(
            "INSERT INTO project_stages "
            "(project_id, stage_type, status, stage_order) "
            "VALUES ('project-1', 'research', 'pending', 0)"
        )
        connection.execute(
            "INSERT INTO project_languages (project_id, language_code) "
            "VALUES ('project-1', 'en')"
        )
        connection.execute("DELETE FROM projects WHERE project_id = 'project-1'")
        stage_count = connection.execute(
            "SELECT COUNT(*) FROM project_stages WHERE project_id = 'project-1'"
        ).fetchone()[0]
        language_count = connection.execute(
            "SELECT COUNT(*) FROM project_languages WHERE project_id = 'project-1'"
        ).fetchone()[0]

    assert stage_count == 0
    assert language_count == 0


def test_failed_schema_initialization_rolls_back_partial_tables(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path = tmp_path / "failed-init.sqlite3"
    monkeypatch.setattr(
        storage,
        "_SCHEMA_STATEMENTS",
        (*storage._SCHEMA_STATEMENTS, "CREATE TABL invalid_sql"),
    )

    with pytest.raises(sqlite3.OperationalError):
        initialize_database(database_path)

    with database_connection(database_path) as connection:
        table_count = connection.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'"
        ).fetchone()[0]
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert table_count == 0
    assert version == 0


def test_connection_rolls_back_on_exception_and_closes(tmp_path: Path) -> None:
    database_path = tmp_path / "rollback.sqlite3"
    initialize_database(database_path)
    opened_connection: sqlite3.Connection | None = None

    with pytest.raises(RuntimeError, match="force rollback"):
        with database_connection(database_path) as connection:
            opened_connection = connection
            connection.execute(
                "INSERT INTO projects "
                "(project_id, title, status, created_at, updated_at) "
                "VALUES ('rolled-back', 'Title', 'active', 'now', 'now')"
            )
            raise RuntimeError("force rollback")

    assert opened_connection is not None
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        opened_connection.execute("SELECT 1")

    with database_connection(database_path) as connection:
        row = connection.execute(
            "SELECT project_id FROM projects WHERE project_id = 'rolled-back'"
        ).fetchone()
    assert row is None


def test_connection_closes_after_successful_context_exit(tmp_path: Path) -> None:
    database_path = tmp_path / "successful-close.sqlite3"
    opened_connection: sqlite3.Connection | None = None

    with database_connection(database_path) as connection:
        opened_connection = connection
        connection.execute("CREATE TABLE closure_check (value INTEGER)")

    assert opened_connection is not None
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        opened_connection.execute("SELECT 1")
