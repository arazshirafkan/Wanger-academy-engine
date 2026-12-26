"""Tests for SQLite connection and schema management."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import pytest

from wanger_academy_engine import storage
from wanger_academy_engine.models import DocumentaryProject
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.storage import (
    SCHEMA_VERSION,
    DatabaseMigrationError,
    UnsupportedSchemaVersionError,
    database_connection,
    default_database_path,
    initialize_database,
)


def _drop_v17_analytics_schema(connection: sqlite3.Connection) -> None:
    for table in (
        "youtube_analytics_daily_metrics",
        "youtube_analytics_snapshots",
    ):
        connection.execute(f"DROP TRIGGER IF EXISTS {table}_no_update")
        connection.execute(f"DROP TRIGGER IF EXISTS {table}_no_delete")
        connection.execute(f"DROP TABLE IF EXISTS {table}")


def _create_v1_database(database_path: Path) -> None:
    """Create the exact pre-migration schema for upgrade tests."""
    with sqlite3.connect(database_path) as connection:
        connection.execute(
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
            """
        )
        connection.execute(
            """
            CREATE TABLE project_stages (
                project_id TEXT NOT NULL,
                stage_type TEXT NOT NULL CHECK (
                    stage_type IN (
                        'research', 'writing', 'production', 'review', 'publication'
                    )
                ),
                status TEXT NOT NULL CHECK (
                    status IN ('pending', 'in_progress', 'complete')
                ),
                notes TEXT,
                stage_order INTEGER NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(project_id)
                    ON DELETE CASCADE,
                UNIQUE (project_id, stage_type),
                UNIQUE (project_id, stage_order)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE project_languages (
                project_id TEXT NOT NULL,
                language_code TEXT NOT NULL CHECK (
                    language_code GLOB '[a-z][a-z]'
                ),
                FOREIGN KEY (project_id) REFERENCES projects(project_id)
                    ON DELETE CASCADE,
                UNIQUE (project_id, language_code)
            )
            """
        )
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        _drop_v17_analytics_schema(connection)

        connection.execute("PRAGMA user_version = 1")


def _create_v2_database(database_path: Path) -> None:
    """Create the exact schema-v2 shape used by migration tests."""
    _create_v1_database(database_path)
    with sqlite3.connect(database_path) as connection:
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
            ON project_archive_events (project_id, occurred_at DESC, event_id DESC)
            """
        )
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        _drop_v17_analytics_schema(connection)

        connection.execute("PRAGMA user_version = 2")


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
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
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
        assert {
            "projects",
            "project_stages",
            "project_languages",
            "project_archive_events",
        } <= tables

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
            "archived_at",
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
        event_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(project_archive_events)")
        }
        assert event_columns == {"event_id", "project_id", "event_type", "occurred_at"}
        assert (
            connection.execute(
                "PRAGMA foreign_key_list(project_archive_events)"
            ).fetchall()
            == []
        )
        indexes = {
            row[1]
            for row in connection.execute("PRAGMA index_list(project_archive_events)")
        }
        assert "idx_project_archive_events_history" in indexes
        archived_at_info = next(
            row
            for row in connection.execute("PRAGMA table_info(projects)")
            if row[1] == "archived_at"
        )
        assert archived_at_info[2] == "TEXT"
        assert archived_at_info[3] == 0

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


def test_v1_database_migrates_and_preserves_non_archived_project(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "existing.sqlite3"
    _create_v1_database(database_path)
    with database_connection(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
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


def test_v1_migration_converts_archived_rows_and_preserves_relationships(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "legacy-archive.sqlite3"
    _create_v1_database(database_path)
    archived_time = "2026-01-03T04:05:06+00:00"
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO projects (
                project_id, title, summary, status, created_at, updated_at
            ) VALUES ('legacy-archived', 'Archive me', 'summary', 'archived', ?, ?)
            """,
            ("2026-01-01T00:00:00+00:00", archived_time),
        )
        connection.execute(
            """
            INSERT INTO projects (
                project_id, title, status, created_at, updated_at
            ) VALUES (
                'legacy-active', 'Keep active', 'active',
                '2026-01-01T00:00:00+00:00', '2026-01-02T00:00:00+00:00'
            )
            """
        )
        connection.execute(
            """
            INSERT INTO project_stages (
                project_id, stage_type, status, notes, stage_order
            ) VALUES ('legacy-archived', 'research', 'complete', 'Saved note', 0)
            """
        )
        connection.execute(
            "INSERT INTO project_languages (project_id, language_code) "
            "VALUES ('legacy-archived', 'fa')"
        )

    initialize_database(database_path)

    with database_connection(database_path) as connection:
        archived_row = connection.execute(
            """
            SELECT status, archived_at, updated_at
            FROM projects WHERE project_id = 'legacy-archived'
            """
        ).fetchone()
        active_row = connection.execute(
            """
            SELECT status, archived_at FROM projects
            WHERE project_id = 'legacy-active'
            """
        ).fetchone()
        events = connection.execute(
            """
            SELECT project_id, event_type, occurred_at
            FROM project_archive_events
            """
        ).fetchall()
        stage = connection.execute(
            "SELECT notes FROM project_stages WHERE project_id = 'legacy-archived'"
        ).fetchone()
        language = connection.execute(
            """
            SELECT language_code FROM project_languages
            WHERE project_id = 'legacy-archived'
            """
        ).fetchone()

    assert archived_row == ("active", archived_time, archived_time)
    assert active_row == ("active", None)
    assert events == [("legacy-archived", "archive", archived_time)]
    assert stage == ("Saved note",)
    assert language == ("fa",)


def test_v1_migration_normalizes_legacy_archive_timestamp_to_utc(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "legacy-non-utc-archive.sqlite3"
    _create_v1_database(database_path)
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO projects (
                project_id, title, status, created_at, updated_at
            ) VALUES (
                'legacy-offset', 'Offset archive', 'archived', ?, ?
            )
            """,
            (
                "2026-03-04T10:06:07+00:00",
                "2026-03-04T05:06:07-05:00",
            ),
        )

    initialize_database(database_path)

    with database_connection(database_path) as connection:
        project = connection.execute(
            """
            SELECT status, archived_at FROM projects
            WHERE project_id = 'legacy-offset'
            """
        ).fetchone()
        event = connection.execute(
            """
            SELECT occurred_at FROM project_archive_events
            WHERE project_id = 'legacy-offset' AND event_type = 'archive'
            """
        ).fetchone()

    expected_utc = "2026-03-04T10:06:07+00:00"
    assert project == ("active", expected_utc)
    assert event == (expected_utc,)


def test_reinitializing_v2_does_not_duplicate_legacy_events(tmp_path: Path) -> None:
    database_path = tmp_path / "reinitialize-v2.sqlite3"
    _create_v1_database(database_path)
    timestamp = "2026-02-03T04:05:06+00:00"
    with sqlite3.connect(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute(
            """
            INSERT INTO projects (
                project_id, title, status, created_at, updated_at
            ) VALUES ('legacy-archived', 'Archived', 'archived', ?, ?)
            """,
            (timestamp, timestamp),
        )

    initialize_database(database_path)
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        event_count = connection.execute(
            "SELECT COUNT(*) FROM project_archive_events"
        ).fetchone()[0]
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert event_count == 1
    assert version == SCHEMA_VERSION


def test_v1_migration_rejects_invalid_legacy_archived_timestamp(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "invalid-legacy-timestamp.sqlite3"
    _create_v1_database(database_path)
    with sqlite3.connect(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute(
            """
            INSERT INTO projects (
                project_id, title, status, created_at, updated_at
            ) VALUES ('bad-archive', 'Bad timestamp', 'archived', 'now', 'invalid')
            """
        )

    with pytest.raises(DatabaseMigrationError, match="bad-archive.*updated_at"):
        initialize_database(database_path)

    with sqlite3.connect(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        status = connection.execute(
            "SELECT status FROM projects WHERE project_id = 'bad-archive'"
        ).fetchone()[0]
    assert version == 1
    assert "archived_at" not in columns
    assert "project_archive_events" not in tables
    assert status == "archived"


def test_migration_preflight_rejects_user_trigger_before_any_ddl(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "migration-trigger-preflight.sqlite3"
    _create_v1_database(database_path)
    timestamp = "2026-03-04T05:06:07+00:00"
    with sqlite3.connect(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute(
            """
            INSERT INTO projects (
                project_id, title, status, created_at, updated_at
            ) VALUES ('legacy-archived', 'Archived', 'archived', ?, ?)
            """,
            (timestamp, timestamp),
        )
        connection.execute(
            """
            CREATE TRIGGER reject_legacy_archive_update
            BEFORE UPDATE OF status ON projects
            WHEN OLD.status = 'archived' AND NEW.status = 'active'
            BEGIN
                SELECT RAISE(ABORT, 'forced migration failure');
            END
            """
        )

    with pytest.raises(DatabaseMigrationError, match="reject_legacy_archive_update"):
        initialize_database(database_path)

    with sqlite3.connect(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        status = connection.execute(
            "SELECT status FROM projects WHERE project_id = 'legacy-archived'"
        ).fetchone()[0]
    assert version == 1
    assert "archived_at" not in columns
    assert "project_archive_events" not in tables
    assert status == "archived"


def test_v2_migration_preserves_data_through_v7(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "v2-to-v3.sqlite3"
    _create_v2_database(database_path)
    archived_at = "2026-05-06T07:08:09+00:00"
    with sqlite3.connect(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute(
            """
            INSERT INTO projects (
                project_id, title, summary, status, created_at, updated_at,
                target_release_date, archived_at
            ) VALUES (
                'v2-project', 'Preserve project', 'summary', 'archived',
                '2026-01-01T00:00:00+00:00', ?, '2027-01-02', NULL
            )
            """,
            (archived_at,),
        )
        connection.execute(
            """
            INSERT INTO project_stages (
                project_id, stage_type, status, notes, stage_order
            ) VALUES ('v2-project', 'research', 'complete', 'keep stage', 0)
            """
        )
        connection.execute(
            "INSERT INTO project_languages (project_id, language_code) "
            "VALUES ('v2-project', 'fa')"
        )
        connection.execute(
            """
            INSERT INTO project_archive_events (project_id, event_type, occurred_at)
            VALUES ('v2-project', 'restore', '2026-04-05T06:07:08+00:00')
            """
        )
        connection.execute("CREATE INDEX custom_project_title_idx ON projects(title)")

    initialize_database(database_path)

    with database_connection(database_path) as connection:
        project = connection.execute(
            "SELECT status, archived_at FROM projects WHERE project_id = 'v2-project'"
        ).fetchone()
        stage = connection.execute(
            "SELECT notes FROM project_stages WHERE project_id = 'v2-project'"
        ).fetchone()
        language = connection.execute(
            """
            SELECT language_code FROM project_languages
            WHERE project_id = 'v2-project'
            """
        ).fetchone()
        events = connection.execute(
            """
            SELECT event_type, occurred_at FROM project_archive_events
            WHERE project_id = 'v2-project'
            ORDER BY event_id
            """
        ).fetchall()
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        index_names = {
            row[1] for row in connection.execute("PRAGMA index_list(projects)")
        }
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO projects (
                    project_id, title, status, created_at, updated_at
                ) VALUES ('invalid-archived', 'Invalid', 'archived', 'now', 'now')
                """
            )
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()

    assert project == ("active", archived_at)
    assert stage == ("keep stage",)
    assert language == ("fa",)
    assert events == [
        ("restore", "2026-04-05T06:07:08+00:00"),
        ("archive", archived_at),
    ]
    assert version == 22
    assert "custom_project_title_idx" in index_names
    assert violations == []


def test_v2_migration_preflight_rejects_user_trigger_without_schema_changes(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "v2-trigger-preflight.sqlite3"
    _create_v2_database(database_path)
    with sqlite3.connect(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute(
            """
            CREATE TRIGGER custom_trigger
            AFTER UPDATE ON projects
            BEGIN
                SELECT 1;
            END
            """
        )

    with pytest.raises(DatabaseMigrationError, match="custom_trigger"):
        initialize_database(database_path)

    with sqlite3.connect(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        project_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'projects'"
        ).fetchone()[0]
    assert version == 2
    assert "'archived'" in project_sql


def test_v1_migration_rolls_back_after_success_before_commit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path = tmp_path / "migration-precommit-rollback.sqlite3"
    _create_v1_database(database_path)
    timestamp = "2026-03-04T05:06:07-05:00"
    with sqlite3.connect(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute(
            """
            INSERT INTO projects (
                project_id, title, status, created_at, updated_at
            ) VALUES ('legacy-archived', 'Archived', 'archived', ?, ?)
            """,
            ("2026-03-04T10:06:07+00:00", timestamp),
        )

    original_database_connection = storage.database_connection

    @contextmanager
    def fail_before_commit(database_path: Path | None = None, *, immediate=False):
        with original_database_connection(
            database_path, immediate=immediate
        ) as connection:
            yield connection
            if not immediate:  # The version check before the migration.
                return
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(projects)")
            }
            project = connection.execute(
                """
                SELECT status, archived_at FROM projects
                WHERE project_id = 'legacy-archived'
                """
            ).fetchone()
            event_count = connection.execute(
                """
                SELECT COUNT(*) FROM project_archive_events
                WHERE project_id = 'legacy-archived'
                """
            ).fetchone()[0]
            version = connection.execute("PRAGMA user_version").fetchone()[0]

            assert "archived_at" in columns
            assert project == ("active", "2026-03-04T10:06:07+00:00")
            assert event_count == 1
            assert version == 22
            raise RuntimeError("forced failure after migration before commit")

    monkeypatch.setattr(storage, "database_connection", fail_before_commit)

    with pytest.raises(RuntimeError, match="after migration before commit"):
        initialize_database(database_path)

    with sqlite3.connect(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        project = connection.execute(
            """
            SELECT status FROM projects WHERE project_id = 'legacy-archived'
            """
        ).fetchone()

    assert version == 1
    assert "archived_at" not in columns
    assert "project_archive_events" not in tables
    assert project == ("archived",)


def test_schema_v5_migrates_to_v12_and_preserves_existing_data(tmp_path: Path) -> None:
    database_path = tmp_path / "v5-to-v10.sqlite3"
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute(
            "INSERT INTO projects "
            "(project_id, title, status, created_at, updated_at) "
            "VALUES ('legacy-v5', 'Existing v5 project', 'active', 'now', 'now')"
        )
        connection.execute("DROP TABLE revision_citation_evidence")
        connection.execute("DROP TABLE revision_bibliography_sources")
        connection.execute("DROP INDEX idx_revision_sections_revision_identity")
        connection.execute(
            "ALTER TABLE document_revisions DROP COLUMN evidence_snapshot_version"
        )
        connection.execute("DROP TABLE document_revision_citations")
        connection.execute("DROP TABLE document_revision_sections")
        connection.execute("DROP TABLE document_revisions")
        connection.execute("DROP TABLE citations")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.execute("DROP TABLE document_sections")
        connection.execute("DROP TABLE content_documents")
        connection.execute("DROP TABLE claim_evidence_passages")
        connection.execute(
            """
            CREATE TABLE claim_evidence (
                claim_id TEXT NOT NULL,
                source_id TEXT NOT NULL,
                relationship TEXT NOT NULL CHECK (
                    relationship IN ('supports', 'contradicts', 'contextualizes')
                ),
                location TEXT,
                notes TEXT,
                added_at TEXT NOT NULL,
                PRIMARY KEY (claim_id, source_id),
                FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE,
                FOREIGN KEY (source_id) REFERENCES research_sources(source_id)
                    ON DELETE CASCADE
            )
            """
        )
        connection.execute("DROP TABLE IF EXISTS research_intakes")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        _drop_v17_analytics_schema(connection)

        connection.execute("PRAGMA user_version = 5")

    initialize_database(database_path)
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        project = connection.execute(
            "SELECT title FROM projects WHERE project_id = 'legacy-v5'"
        ).fetchone()
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()

    assert version == 22
    assert project == ("Existing v5 project",)
    assert {
        "content_documents",
        "document_sections",
        "citations",
        "document_revisions",
        "document_revision_sections",
        "document_revision_citations",
    } <= tables
    assert violations == []


def test_schema_v6_to_v7_failure_rolls_back_all_ddl(tmp_path, monkeypatch):
    database_path = tmp_path / "v6-migration-rollback.sqlite3"
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute("DROP TABLE revision_citation_evidence")
        connection.execute("DROP TABLE revision_bibliography_sources")
        connection.execute("DROP INDEX idx_revision_sections_revision_identity")
        connection.execute(
            "ALTER TABLE document_revisions DROP COLUMN evidence_snapshot_version"
        )
        connection.execute("DROP TABLE document_revision_citations")
        connection.execute("DROP TABLE document_revision_sections")
        connection.execute("DROP TABLE document_revisions")
        connection.execute("ALTER TABLE document_sections DROP COLUMN body")
        connection.execute("DROP TABLE claim_evidence_passages")
        connection.execute(
            """
            CREATE TABLE claim_evidence (
                claim_id TEXT NOT NULL,
                source_id TEXT NOT NULL,
                relationship TEXT NOT NULL CHECK (
                    relationship IN ('supports', 'contradicts', 'contextualizes')
                ),
                location TEXT,
                notes TEXT,
                added_at TEXT NOT NULL,
                PRIMARY KEY (claim_id, source_id),
                FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE,
                FOREIGN KEY (source_id) REFERENCES research_sources(source_id)
                    ON DELETE CASCADE
            )
            """
        )
        connection.execute("DROP TABLE IF EXISTS research_intakes")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        _drop_v17_analytics_schema(connection)

        connection.execute("PRAGMA user_version = 6")

    original_migration = storage._migrate_v6_to_v7

    def fail_after_migration(connection):
        original_migration(connection)
        raise RuntimeError("forced failure after v7 DDL")

    monkeypatch.setattr(storage, "_migrate_v6_to_v7", fail_after_migration)
    with pytest.raises(RuntimeError, match="after v7 DDL"):
        initialize_database(database_path)

    with database_connection(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        section_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(document_sections)")
        }
        revision_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name LIKE 'document_revision%'"
            )
        }

    assert version == 6
    assert "body" not in section_columns
    assert revision_tables == set()


def test_newer_schema_version_is_rejected_without_downgrade(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "newer.sqlite3"
    with sqlite3.connect(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        future_version = SCHEMA_VERSION + 1
        connection.execute(f"PRAGMA user_version = {future_version}")

    with pytest.raises(
        UnsupportedSchemaVersionError, match=f"version {future_version}"
    ):
        initialize_database(database_path)

    with sqlite3.connect(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert version == future_version


def test_negative_schema_version_is_rejected(tmp_path: Path) -> None:
    database_path = tmp_path / "negative-version.sqlite3"
    with sqlite3.connect(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")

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
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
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


def test_schema_v6_migrates_to_v7_and_preserves_document_data(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "v6-to-v7.sqlite3"
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute(
            "INSERT INTO projects "
            "(project_id, title, status, created_at, updated_at) "
            "VALUES ('project-v6', 'Project', 'active', 'now', 'now')"
        )
        connection.execute(
            """INSERT INTO content_documents
            (document_id, project_id, title, language, document_type,
             created_at, updated_at)
            VALUES ('doc-v6', 'project-v6', 'Script', 'fa', 'script', 'now', 'now')"""
        )
        connection.execute(
            """INSERT INTO document_sections
            (section_id, document_id, section_key, title, position,
             created_at, updated_at)
            VALUES ('section-v6', 'doc-v6', 'intro', 'Introduction', 0, 'now', 'now')"""
        )
        connection.execute("DROP TABLE revision_citation_evidence")
        connection.execute("DROP TABLE revision_bibliography_sources")
        connection.execute("DROP INDEX idx_revision_sections_revision_identity")
        connection.execute(
            "ALTER TABLE document_revisions DROP COLUMN evidence_snapshot_version"
        )
        connection.execute("DROP TABLE document_revision_citations")
        connection.execute("DROP TABLE document_revision_sections")
        connection.execute("DROP TABLE document_revisions")
        connection.execute("ALTER TABLE document_sections DROP COLUMN body")
        connection.execute("DROP TABLE claim_evidence_passages")
        connection.execute(
            """
            CREATE TABLE claim_evidence (
                claim_id TEXT NOT NULL,
                source_id TEXT NOT NULL,
                relationship TEXT NOT NULL CHECK (
                    relationship IN ('supports', 'contradicts', 'contextualizes')
                ),
                location TEXT,
                notes TEXT,
                added_at TEXT NOT NULL,
                PRIMARY KEY (claim_id, source_id),
                FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE,
                FOREIGN KEY (source_id) REFERENCES research_sources(source_id)
                    ON DELETE CASCADE
            )
            """
        )
        connection.execute("DROP TABLE IF EXISTS research_intakes")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        _drop_v17_analytics_schema(connection)

        connection.execute("PRAGMA user_version = 6")

    initialize_database(database_path)
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        section = connection.execute(
            "SELECT section_key, title, body FROM document_sections "
            "WHERE section_id = 'section-v6'"
        ).fetchone()
        revision_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND (name LIKE 'document_revision_%' OR name = 'document_revisions')"
            )
        }
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()

    assert version == 22
    assert section == ("intro", "Introduction", "")
    assert {
        "document_revisions",
        "document_revision_sections",
        "document_revision_citations",
    } <= revision_tables
    assert violations == []


def test_schema_v7_migrates_evidence_rows_to_deterministic_passages(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "v7-to-v10.sqlite3"
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute("DROP TABLE revision_citation_evidence")
        connection.execute("DROP TABLE revision_bibliography_sources")
        connection.execute("DROP INDEX idx_revision_sections_revision_identity")
        connection.execute(
            "ALTER TABLE document_revisions DROP COLUMN evidence_snapshot_version"
        )
        connection.execute("DROP TABLE claim_evidence_passages")
        connection.execute(
            """
            CREATE TABLE claim_evidence (
                claim_id TEXT NOT NULL,
                source_id TEXT NOT NULL,
                relationship TEXT NOT NULL CHECK (
                    relationship IN ('supports', 'contradicts', 'contextualizes')
                ),
                location TEXT,
                notes TEXT,
                added_at TEXT NOT NULL,
                PRIMARY KEY (claim_id, source_id),
                FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE,
                FOREIGN KEY (source_id) REFERENCES research_sources(source_id)
                    ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """INSERT INTO claims
            (claim_id, statement, context, created_at, updated_at)
            VALUES ('claim-1', 'A proposition', NULL, '2026-01-01T00:00:00+00:00',
                    '2026-01-01T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO research_sources
            (source_id, title, source_type, authors_json, created_at, updated_at)
            VALUES ('source-1', 'A source', 'book', '[]',
                    '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO claim_evidence
            (claim_id, source_id, relationship, location, notes, added_at)
            VALUES ('claim-1', 'source-1', 'supports', 'p. 10', 'legacy note',
                    '2026-01-02T03:04:05+00:00')"""
        )
        connection.execute("DROP TABLE IF EXISTS research_intakes")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        _drop_v17_analytics_schema(connection)

        connection.execute("PRAGMA user_version = 7")

    initialize_database(database_path)
    initialize_database(database_path)

    with database_connection(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        old_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='claim_evidence'"
        ).fetchone()
        row = connection.execute(
            """SELECT evidence_id, claim_id, source_id, relationship, location,
                      excerpt_text, notes, added_at, updated_at
               FROM claim_evidence_passages"""
        ).fetchone()
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()

    assert version == 22
    assert old_table is None
    namespace = uuid5(NAMESPACE_URL, "https://wanger-academy.invalid/schema/evidence")
    expected_id = str(
        uuid5(namespace, "wanger-academy:evidence-passage:v1:claim-1:source-1")
    )
    assert row == (
        expected_id,
        "claim-1",
        "source-1",
        "supports",
        "p. 10",
        None,
        "legacy note",
        "2026-01-02T03:04:05+00:00",
        "2026-01-02T03:04:05+00:00",
    )
    assert violations == []


def test_schema_v7_to_v8_failure_rolls_back_table_and_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_path = tmp_path / "v7-rollback.sqlite3"
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute("DROP TABLE revision_citation_evidence")
        connection.execute("DROP TABLE revision_bibliography_sources")
        connection.execute("DROP INDEX idx_revision_sections_revision_identity")
        connection.execute(
            "ALTER TABLE document_revisions DROP COLUMN evidence_snapshot_version"
        )
        connection.execute("DROP TABLE claim_evidence_passages")
        connection.execute(
            """CREATE TABLE claim_evidence (
                claim_id TEXT NOT NULL,
                source_id TEXT NOT NULL,
                relationship TEXT NOT NULL,
                location TEXT,
                notes TEXT,
                added_at TEXT NOT NULL,
                PRIMARY KEY (claim_id, source_id)
            )"""
        )
        connection.execute(
            """INSERT INTO claims
            (claim_id, statement, context, created_at, updated_at)
            VALUES ('rollback-claim', 'Rollback proposition', NULL, 'now', 'now')"""
        )
        connection.execute(
            """INSERT INTO research_sources
            (source_id, title, source_type, authors_json, created_at, updated_at)
            VALUES ('rollback-source', 'Rollback source', 'book', '[]', 'now', 'now')"""
        )
        connection.execute(
            """INSERT INTO claim_evidence
            (claim_id, source_id, relationship, location, notes, added_at)
            VALUES ('rollback-claim', 'rollback-source', 'supports', 'p. 1',
                    'must survive rollback', '2026-01-01T00:00:00+00:00')"""
        )
        connection.execute("DROP TABLE IF EXISTS research_intakes")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        _drop_v17_analytics_schema(connection)

        connection.execute("PRAGMA user_version = 7")

    original = storage._migrate_v7_to_v8

    def fail_after_copy(connection):
        original(connection)
        raise RuntimeError("forced failure after v8 migration")

    monkeypatch.setattr(storage, "_migrate_v7_to_v8", fail_after_copy)
    with pytest.raises(RuntimeError, match="after v8 migration"):
        initialize_database(database_path)

    with database_connection(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        old_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='claim_evidence'"
        ).fetchone()
        preserved = connection.execute(
            "SELECT notes FROM claim_evidence WHERE claim_id = 'rollback-claim'"
        ).fetchone()
        new_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='claim_evidence_passages'"
        ).fetchone()

    assert version == 7
    assert old_exists is not None
    assert preserved == ("must survive rollback",)
    assert new_exists is None


def test_schema_v8_to_v9_failure_rolls_back_snapshot_ddl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_path = tmp_path / "v8-rollback.sqlite3"
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        connection.execute("DROP TABLE revision_citation_evidence")
        connection.execute("DROP TABLE revision_bibliography_sources")
        connection.execute("DROP INDEX idx_revision_sections_revision_identity")
        connection.execute(
            "ALTER TABLE document_revisions DROP COLUMN evidence_snapshot_version"
        )
        connection.execute("DROP TABLE IF EXISTS research_intakes")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        _drop_v17_analytics_schema(connection)

        connection.execute("PRAGMA user_version = 8")

    original = storage._migrate_v8_to_v9

    def fail_after_snapshot_creation(connection):
        original(connection)
        raise RuntimeError("forced failure after v9 snapshot creation")

    monkeypatch.setattr(storage, "_migrate_v8_to_v9", fail_after_snapshot_creation)
    with pytest.raises(RuntimeError, match="after v9 snapshot creation"):
        initialize_database(database_path)

    with database_connection(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(document_revisions)")
        }
        snapshot_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name IN ('revision_bibliography_sources', "
                "'revision_citation_evidence')"
            )
        }
        indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' "
                "AND name = 'idx_revision_sections_revision_identity'"
            )
        }

    assert version == 8
    assert "evidence_snapshot_version" not in columns
    assert snapshot_tables == set()
    assert indexes == set()


def _drop_v15_narration_schema(connection: sqlite3.Connection) -> None:
    for trigger in (
        "narration_events_no_update",
        "narration_events_no_delete",
        "narration_pronunciation_events_no_update",
        "narration_pronunciation_events_no_delete",
        "narration_track_identity_immutable",
        "narration_segment_text_immutable",
        "narration_pronunciation_snapshot_immutable",
    ):
        connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    for table in (
        "narration_events",
        "narration_pronunciation_snapshots",
        "narration_segments",
        "narration_pronunciation_events",
        "narration_tracks",
        "narration_pronunciation_entries",
    ):
        connection.execute(f"DROP TABLE IF EXISTS {table}")


def test_schema_v14_migrates_to_v18_without_losing_project_data(tmp_path: Path):
    database_path = tmp_path / "v14-to-v15.sqlite3"
    initialize_database(database_path)
    project = DocumentaryProject(title="Narration migration project")
    ProjectRepository(database_path).save(project)
    with database_connection(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        _drop_v15_narration_schema(connection)
        _drop_v17_analytics_schema(connection)

        connection.execute("PRAGMA user_version = 14")

    initialize_database(database_path)

    with database_connection(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        stored_project = ProjectRepository(database_path).get_by_id(project.project_id)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()

    assert version == 22
    assert {
        "narration_tracks",
        "narration_segments",
        "narration_pronunciation_entries",
        "narration_pronunciation_events",
        "narration_pronunciation_snapshots",
        "narration_events",
    } <= tables
    assert stored_project == project
    assert violations == []


def test_schema_v14_to_v15_migration_rolls_back_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    database_path = tmp_path / "v14-rollback.sqlite3"
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")
        _drop_v15_narration_schema(connection)
        _drop_v17_analytics_schema(connection)

        connection.execute("PRAGMA user_version = 14")

    def fail_migration(connection: sqlite3.Connection) -> None:
        connection.execute("CREATE TABLE narration_partial (id INTEGER)")
        raise RuntimeError("forced narration migration failure")

    monkeypatch.setattr(storage, "_migrate_v14_to_v15", fail_migration)
    with pytest.raises(RuntimeError, match="forced narration migration failure"):
        initialize_database(database_path)

    with database_connection(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        partial = connection.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type='table' AND name='narration_partial'"
        ).fetchone()
        tracks = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='narration_tracks'"
        ).fetchone()

    assert version == 14
    assert partial is None
    assert tracks is None


def test_v20_to_v21_migration_adds_team_tables_and_preserves_projects(tmp_path):
    database_path = tmp_path / "team-migration.sqlite3"
    from wanger_academy_engine.repositories import ProjectRepository
    from wanger_academy_engine.services import ProjectService

    project = ProjectService(ProjectRepository(database_path)).create_project(
        "Legacy team migration project"
    )
    with sqlite3.connect(database_path) as connection:
        for table in (
            "stage_approvals",
            "script_comments",
            "team_activity",
            "project_workspaces",
            "workspace_invitations",
            "workspace_memberships",
            "workspaces",
        ):
            connection.execute(f"DROP TABLE {table}")
        connection.execute("PRAGMA user_version = 20")

    initialize_database(database_path)

    with sqlite3.connect(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        preserved = connection.execute(
            "SELECT title FROM projects WHERE project_id=?",
            (str(project.project_id),),
        ).fetchone()
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()

    assert version == 22
    assert {
        "workspaces",
        "workspace_memberships",
        "workspace_invitations",
        "project_workspaces",
        "team_activity",
        "script_comments",
        "stage_approvals",
    } <= tables
    assert preserved == ("Legacy team migration project",)
    assert violations == []
