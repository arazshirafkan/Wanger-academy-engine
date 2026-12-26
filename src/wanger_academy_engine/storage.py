"""SQLite connection and initial schema management."""

import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

SCHEMA_VERSION = 22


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
            status IN ('active', 'on_hold', 'completed')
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


def _data_directory() -> Path:
    """The per-user data folder for installations outside a source checkout."""
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "WangerAcademy"


def default_database_path() -> Path:
    """Return the checkout's data folder, or the user's data folder when installed.

    An installed wheel must not keep projects inside its Python environment,
    where an upgrade or a new environment would lose them.
    """
    root = Path(__file__).resolve().parents[2]
    local = root / "data" / "wanger_academy.db"
    if (root / "pyproject.toml").is_file() or local.is_file():
        return local
    return _data_directory() / "wanger_academy.db"


class ScopedConnection(sqlite3.Connection):
    """A connection whose ``with`` block ends the transaction and closes it.

    A plain connection stays open after ``with``. The files then remain in use
    until Python happens to collect it, which blocks a restore on Windows.
    """

    def __exit__(self, *details):
        try:
            return super().__exit__(*details)
        finally:
            self.close()


@contextmanager
def database_connection(
    database_path: str | Path | None = None, *, immediate: bool = False
) -> Iterator[sqlite3.Connection]:
    """Open a foreign-key-enabled connection and one transaction, then close it.

    Successful operations are committed when the context exits. Exceptions cause
    a rollback and are re-raised. The database's parent directory is created only
    when this function is called, never when the module is imported.
    """
    path = Path(database_path) if database_path is not None else default_database_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(path, timeout=30)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield connection
    finally:
        connection.close()


def initialize_database(database_path: str | Path | None = None) -> None:
    """Create schema version 22 or atomically upgrade a supported older database.

    Raises:
        DatabaseMigrationError: A legacy database cannot be migrated safely.
        UnsupportedSchemaVersionError: The database has a negative or newer
            schema version than this application supports.
    """
    with database_connection(database_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version == SCHEMA_VERSION:
        return
    # A second program starting now waits here and then finds the finished upgrade.
    with database_connection(database_path, immediate=True) as connection:
        current_version = connection.execute("PRAGMA user_version").fetchone()[0]
        if current_version < 0 or current_version > SCHEMA_VERSION:
            raise UnsupportedSchemaVersionError(
                f"Database schema version {current_version} is not supported; "
                f"this application supports versions up to {SCHEMA_VERSION}."
            )
        if current_version == SCHEMA_VERSION:
            return

        if current_version in (1, 2):
            user_triggers = connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'trigger'
                  AND name NOT LIKE 'sqlite_%'
                ORDER BY name
                """
            ).fetchall()
            if user_triggers:
                trigger_names = ", ".join(row[0] for row in user_triggers)
                raise DatabaseMigrationError(
                    "Cannot migrate database while user-defined trigger(s) exist: "
                    f"{trigger_names}"
                )

        if current_version == 0:
            for statement in _SCHEMA_STATEMENTS:
                connection.execute(statement)
            connection.execute("PRAGMA user_version = 3")
            _migrate_v3_to_v4(connection)
            connection.execute("PRAGMA user_version = 4")
            _migrate_v4_to_v5(connection)
            connection.execute("PRAGMA user_version = 5")
            _migrate_v5_to_v6(connection)
            connection.execute("PRAGMA user_version = 6")
            _migrate_v6_to_v7(connection)
            connection.execute("PRAGMA user_version = 7")
            _migrate_v7_to_v8(connection)
            connection.execute("PRAGMA user_version = 8")
            _migrate_v8_to_v9(connection)
            connection.execute("PRAGMA user_version = 9")
            _migrate_v9_to_v10(connection)
            connection.execute("PRAGMA user_version = 10")
            _migrate_v10_to_v11(connection)
            connection.execute("PRAGMA user_version = 11")
            _migrate_v11_to_v12(connection)
            connection.execute("PRAGMA user_version = 12")
            _migrate_v12_to_v13(connection)
            connection.execute("PRAGMA user_version = 13")
            _migrate_v13_to_v14(connection)
            connection.execute("PRAGMA user_version = 14")
            _migrate_v14_to_v15(connection)
            connection.execute("PRAGMA user_version = 15")
            _migrate_v15_to_v16(connection)
            connection.execute("PRAGMA user_version = 16")
            _migrate_v16_to_v17(connection)
            connection.execute("PRAGMA user_version = 17")
            _migrate_v17_to_v18(connection)
            connection.execute("PRAGMA user_version = 18")
            if SCHEMA_VERSION >= 19:
                _migrate_v18_to_v19(connection)
                connection.execute("PRAGMA user_version = 19")
            if SCHEMA_VERSION >= 20:
                _migrate_v19_to_v20(connection)
                connection.execute("PRAGMA user_version = 20")
            if SCHEMA_VERSION >= 21:
                _migrate_v20_to_v21(connection)
                connection.execute("PRAGMA user_version = 21")
            if SCHEMA_VERSION >= 22:
                _migrate_v21_to_v22(connection)
                connection.execute("PRAGMA user_version = 22")
            return

        if current_version == 1:
            _migrate_v1_to_v2(connection)
            connection.execute("PRAGMA user_version = 2")
            current_version = 2

        if current_version == 2:
            _migrate_v2_to_v3(connection)
            connection.execute("PRAGMA user_version = 3")
            current_version = 3

        if current_version == 3:
            _migrate_v3_to_v4(connection)
            connection.execute("PRAGMA user_version = 4")
            current_version = 4

        if current_version == 4:
            _migrate_v4_to_v5(connection)
            connection.execute("PRAGMA user_version = 5")
            current_version = 5

        if current_version == 5:
            _migrate_v5_to_v6(connection)
            connection.execute("PRAGMA user_version = 6")
            current_version = 6

        if current_version == 6:
            _migrate_v6_to_v7(connection)
            connection.execute("PRAGMA user_version = 7")
            current_version = 7

        if current_version == 7:
            _migrate_v7_to_v8(connection)
            connection.execute("PRAGMA user_version = 8")
            current_version = 8

        if current_version == 8:
            _migrate_v8_to_v9(connection)
            connection.execute("PRAGMA user_version = 9")
            current_version = 9

        if current_version == 9:
            _migrate_v9_to_v10(connection)
            connection.execute("PRAGMA user_version = 10")
            current_version = 10

        if current_version == 10:
            _migrate_v10_to_v11(connection)
            connection.execute("PRAGMA user_version = 11")
            current_version = 11

        if current_version == 11:
            _migrate_v11_to_v12(connection)
            connection.execute("PRAGMA user_version = 12")
            current_version = 12

        if current_version == 12:
            _migrate_v12_to_v13(connection)
            connection.execute("PRAGMA user_version = 13")
            current_version = 13

        if current_version == 13:
            _migrate_v13_to_v14(connection)
            connection.execute("PRAGMA user_version = 14")
            current_version = 14

        if current_version == 14:
            _migrate_v14_to_v15(connection)
            connection.execute("PRAGMA user_version = 15")
            current_version = 15

        if current_version == 15:
            _migrate_v15_to_v16(connection)
            connection.execute("PRAGMA user_version = 16")
            current_version = 16

        if current_version == 16:
            _migrate_v16_to_v17(connection)
            connection.execute("PRAGMA user_version = 17")
            current_version = 17

        if current_version == 17:
            _migrate_v17_to_v18(connection)
            connection.execute("PRAGMA user_version = 18")
            current_version = 18

        if current_version == 18:
            _migrate_v18_to_v19(connection)
            connection.execute("PRAGMA user_version = 19")
            current_version = 19

        if current_version == 19:
            _migrate_v19_to_v20(connection)
            connection.execute("PRAGMA user_version = 20")
            current_version = 20

        if current_version == 20:
            _migrate_v20_to_v21(connection)
            connection.execute("PRAGMA user_version = 21")
            current_version = 21

        if current_version == 21:
            _migrate_v21_to_v22(connection)
            connection.execute("PRAGMA user_version = 22")


def _migrate_v2_to_v3(connection: sqlite3.Connection) -> None:
    """Rebuild project tables to remove archived from the status CHECK.

    SQLite cannot alter a CHECK constraint in place. The two child tables are
    rebuilt alongside projects so their foreign keys continue to reference the
    replacement parent table. Existing user indexes on rebuilt tables are
    recreated. User-defined triggers are rejected by the migration preflight.
    """
    legacy_archived_projects = connection.execute(
        """
        SELECT project_id, updated_at, archived_at
        FROM projects
        WHERE status = 'archived'
        ORDER BY project_id
        """
    ).fetchall()
    for project_id, updated_at, archived_at in legacy_archived_projects:
        archive_timestamp = _validate_legacy_archive_timestamp(
            project_id, archived_at if archived_at is not None else updated_at
        )
        connection.execute(
            """
            INSERT INTO project_archive_events (
                project_id, event_type, occurred_at
            ) VALUES (?, 'archive', ?)
            """,
            (project_id, archive_timestamp),
        )
        connection.execute(
            """
            UPDATE projects
            SET status = 'active', archived_at = ?
            WHERE project_id = ? AND status = 'archived'
            """,
            (archive_timestamp, project_id),
        )

    rebuilt_tables = ("projects", "project_stages", "project_languages")
    for (table_name,) in connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
        ORDER BY name
        """
    ).fetchall():
        if table_name in rebuilt_tables:
            continue
        quoted_table = table_name.replace('"', '""')
        foreign_keys = connection.execute(
            f'PRAGMA foreign_key_list("{quoted_table}")'
        ).fetchall()
        for foreign_key in foreign_keys:
            if foreign_key[2] in rebuilt_tables:
                raise DatabaseMigrationError(
                    f"Cannot rebuild schema v3: table {table_name!r} references "
                    f"{foreign_key[2]!r} and is not part of the migration."
                )

    custom_indexes = connection.execute(
        """
        SELECT sql
        FROM sqlite_master
        WHERE type = 'index'
          AND sql IS NOT NULL
          AND tbl_name IN (?, ?, ?)
        ORDER BY name
        """,
        rebuilt_tables,
    ).fetchall()

    connection.execute(
        """
        CREATE TABLE projects_new (
            project_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            summary TEXT,
            topic TEXT,
            audience TEXT,
            status TEXT NOT NULL CHECK (
                status IN ('active', 'on_hold', 'completed')
            ),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            target_release_date TEXT,
            archived_at TEXT
        )
        """
    )
    connection.execute(
        """
        INSERT INTO projects_new (
            project_id, title, summary, topic, audience, status,
            created_at, updated_at, target_release_date, archived_at
        )
        SELECT
            project_id, title, summary, topic, audience, status,
            created_at, updated_at, target_release_date, archived_at
        FROM projects
        """
    )
    connection.execute(
        """
        CREATE TABLE project_stages_new (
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
            FOREIGN KEY (project_id)
                REFERENCES projects_new(project_id) ON DELETE CASCADE,
            UNIQUE (project_id, stage_type),
            UNIQUE (project_id, stage_order)
        )
        """
    )
    connection.execute(
        """
        INSERT INTO project_stages_new (
            project_id, stage_type, status, notes, stage_order
        )
        SELECT project_id, stage_type, status, notes, stage_order
        FROM project_stages
        """
    )
    connection.execute(
        """
        CREATE TABLE project_languages_new (
            project_id TEXT NOT NULL,
            language_code TEXT NOT NULL CHECK (language_code GLOB '[a-z][a-z]'),
            FOREIGN KEY (project_id)
                REFERENCES projects_new(project_id) ON DELETE CASCADE,
            UNIQUE (project_id, language_code)
        )
        """
    )
    connection.execute(
        """
        INSERT INTO project_languages_new (project_id, language_code)
        SELECT project_id, language_code FROM project_languages
        """
    )

    connection.execute("DROP TABLE project_stages")
    connection.execute("DROP TABLE project_languages")
    connection.execute("DROP TABLE projects")
    connection.execute("ALTER TABLE projects_new RENAME TO projects")
    connection.execute("ALTER TABLE project_stages_new RENAME TO project_stages")
    connection.execute("ALTER TABLE project_languages_new RENAME TO project_languages")

    for (statement,) in custom_indexes:
        connection.execute(statement)

    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v3 migration: "
            f"{violations!r}"
        )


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


def _migrate_v3_to_v4(connection: sqlite3.Connection) -> None:
    """Add reusable research-source records and project associations."""
    connection.execute(
        """
        CREATE TABLE research_sources (
            source_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            source_type TEXT NOT NULL CHECK (source_type IN (
                'journal_article', 'book', 'book_chapter', 'conference_paper',
                'technical_report', 'standard', 'thesis', 'dataset', 'website',
                'other'
            )),
            authors_json TEXT NOT NULL,
            publisher TEXT,
            publication_date TEXT,
            doi TEXT,
            doi_normalized TEXT,
            url TEXT,
            language TEXT CHECK (language IS NULL OR language GLOB '[a-z][a-z]'),
            abstract TEXT,
            accessed_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """CREATE UNIQUE INDEX idx_research_sources_doi
        ON research_sources(doi_normalized)
        WHERE doi_normalized IS NOT NULL"""
    )
    connection.execute(
        """CREATE INDEX idx_research_sources_title
        ON research_sources(title COLLATE NOCASE, source_id)"""
    )
    connection.execute(
        """CREATE INDEX idx_research_sources_type
        ON research_sources(source_type, title COLLATE NOCASE, source_id)"""
    )
    connection.execute(
        """
        CREATE TABLE project_sources (
            project_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            relevance TEXT NOT NULL CHECK (
                relevance IN ('primary', 'supporting', 'background', 'disputed')
            ),
            notes TEXT,
            added_at TEXT NOT NULL,
            PRIMARY KEY (project_id, source_id),
            FOREIGN KEY (project_id) REFERENCES projects(project_id)
                ON DELETE CASCADE,
            FOREIGN KEY (source_id) REFERENCES research_sources(source_id)
                ON DELETE CASCADE
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_project_sources_source
        ON project_sources(source_id, project_id)"""
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v4 migration: "
            f"{violations!r}"
        )


def _migrate_v4_to_v5(connection: sqlite3.Connection) -> None:
    """Add reusable claims and their evidence/project associations."""
    connection.execute(
        """
        CREATE TABLE claims (
            claim_id TEXT PRIMARY KEY,
            statement TEXT NOT NULL CHECK (length(trim(statement)) > 0),
            context TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_claims_statement
        ON claims(statement COLLATE NOCASE, claim_id)"""
    )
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
        """CREATE INDEX idx_claim_evidence_source
        ON claim_evidence(source_id, claim_id)"""
    )
    connection.execute(
        """
        CREATE TABLE project_claims (
            project_id TEXT NOT NULL,
            claim_id TEXT NOT NULL,
            notes TEXT,
            added_at TEXT NOT NULL,
            PRIMARY KEY (project_id, claim_id),
            FOREIGN KEY (project_id) REFERENCES projects(project_id)
                ON DELETE CASCADE,
            FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_project_claims_claim
        ON project_claims(claim_id, project_id)"""
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v5 migration: "
            f"{violations!r}"
        )


def _migrate_v5_to_v6(connection: sqlite3.Connection) -> None:
    """Add document sections and claim citations without duplicating source data."""
    connection.execute(
        """
        CREATE TABLE content_documents (
            document_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            language TEXT NOT NULL CHECK (language GLOB '[a-z][a-z]'),
            document_type TEXT NOT NULL CHECK (
                document_type IN ('script', 'notes')
            ),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(project_id)
                ON DELETE CASCADE
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_content_documents_project
        ON content_documents(project_id, title COLLATE NOCASE, document_id)"""
    )
    connection.execute(
        """
        CREATE TABLE document_sections (
            section_id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL,
            section_key TEXT NOT NULL CHECK (length(trim(section_key)) > 0),
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            position INTEGER NOT NULL CHECK (position >= 0),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (document_id) REFERENCES content_documents(document_id)
                ON DELETE CASCADE,
            UNIQUE (document_id, section_key),
            UNIQUE (document_id, position)
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_document_sections_order
        ON document_sections(document_id, position, section_id)"""
    )
    connection.execute(
        """
        CREATE TABLE citations (
            citation_id TEXT PRIMARY KEY,
            section_id TEXT NOT NULL,
            claim_id TEXT NOT NULL,
            locator TEXT NOT NULL DEFAULT '',
            note TEXT,
            position INTEGER NOT NULL CHECK (position >= 0),
            created_at TEXT NOT NULL,
            FOREIGN KEY (section_id) REFERENCES document_sections(section_id)
                ON DELETE CASCADE,
            FOREIGN KEY (claim_id) REFERENCES claims(claim_id)
                ON DELETE RESTRICT,
            UNIQUE (section_id, claim_id, locator),
            UNIQUE (section_id, position)
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_citations_claim
        ON citations(claim_id, section_id, position)"""
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v6 migration: "
            f"{violations!r}"
        )


def _migrate_v6_to_v7(connection: sqlite3.Connection) -> None:
    """Add plain-text section bodies and immutable document revision snapshots."""
    connection.execute(
        "ALTER TABLE document_sections ADD COLUMN body TEXT NOT NULL DEFAULT ''"
    )
    connection.execute("""
        CREATE TABLE document_revisions (
            revision_id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL,
            revision_number INTEGER NOT NULL CHECK (revision_number > 0),
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            language TEXT NOT NULL CHECK (language GLOB '[a-z][a-z]'),
            document_type TEXT NOT NULL CHECK (document_type IN ('script', 'notes')),
            change_note TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (document_id) REFERENCES content_documents(document_id)
                ON DELETE RESTRICT,
            UNIQUE (document_id, revision_number)
        )
    """)
    connection.execute("""CREATE INDEX idx_document_revisions_history
        ON document_revisions(document_id, revision_number DESC)""")
    connection.execute("""
        CREATE TABLE document_revision_sections (
            revision_section_id TEXT PRIMARY KEY,
            revision_id TEXT NOT NULL,
            original_section_id TEXT NOT NULL,
            section_key TEXT NOT NULL CHECK (length(trim(section_key)) > 0),
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            body TEXT NOT NULL,
            position INTEGER NOT NULL CHECK (position >= 0),
            FOREIGN KEY (revision_id) REFERENCES document_revisions(revision_id)
                ON DELETE CASCADE,
            UNIQUE (revision_id, section_key),
            UNIQUE (revision_id, position)
        )
    """)
    connection.execute("""CREATE INDEX idx_document_revision_sections_order
        ON document_revision_sections(revision_id, position, revision_section_id)""")
    connection.execute("""
        CREATE TABLE document_revision_citations (
            revision_citation_id TEXT PRIMARY KEY,
            revision_section_id TEXT NOT NULL,
            original_citation_id TEXT NOT NULL,
            original_claim_id TEXT NOT NULL,
            claim_statement_snapshot TEXT NOT NULL
                CHECK (length(trim(claim_statement_snapshot)) > 0),
            locator TEXT NOT NULL DEFAULT '',
            note TEXT,
            position INTEGER NOT NULL CHECK (position >= 0),
            FOREIGN KEY (revision_section_id)
                REFERENCES document_revision_sections(revision_section_id)
                ON DELETE CASCADE,
            UNIQUE (revision_section_id, position),
            UNIQUE (revision_section_id, original_claim_id, locator)
        )
    """)
    connection.execute(
        """CREATE INDEX idx_document_revision_citations_order
        ON document_revision_citations(
            revision_section_id, position, revision_citation_id
        )"""
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        message = (
            "Foreign-key integrity check failed during schema v7 migration: "
            f"{violations!r}"
        )
        raise DatabaseMigrationError(message)


def _migrate_v7_to_v8(connection: sqlite3.Connection) -> None:
    """Replace pair-keyed claim evidence with individually identified passages."""
    legacy_rows = connection.execute(
        """
        SELECT claim_id, source_id, relationship, location, notes, added_at
        FROM claim_evidence
        ORDER BY claim_id, source_id
        """
    ).fetchall()

    connection.execute(
        """
        CREATE TABLE claim_evidence_passages (
            evidence_id TEXT PRIMARY KEY,
            claim_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            relationship TEXT NOT NULL CHECK (
                relationship IN ('supports', 'contradicts', 'contextualizes')
            ),
            location TEXT NOT NULL DEFAULT '',
            excerpt_text TEXT CHECK (
                excerpt_text IS NULL OR length(excerpt_text) <= 500
            ),
            notes TEXT,
            added_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE CASCADE,
            FOREIGN KEY (source_id) REFERENCES research_sources(source_id)
                ON DELETE CASCADE
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_claim_evidence_passages_claim_history
        ON claim_evidence_passages(claim_id, added_at, evidence_id)"""
    )
    connection.execute(
        """CREATE INDEX idx_claim_evidence_passages_source
        ON claim_evidence_passages(source_id, claim_id, added_at, evidence_id)"""
    )
    connection.execute(
        """CREATE INDEX idx_claim_evidence_passages_relationship
        ON claim_evidence_passages(claim_id, relationship)"""
    )

    namespace = uuid5(NAMESPACE_URL, "https://wanger-academy.invalid/schema/evidence")
    for claim_id, source_id, relationship, location, notes, added_at in legacy_rows:
        evidence_id = str(
            uuid5(
                namespace,
                f"wanger-academy:evidence-passage:v1:{claim_id}:{source_id}",
            )
        )
        connection.execute(
            """
            INSERT INTO claim_evidence_passages (
                evidence_id, claim_id, source_id, relationship, location,
                excerpt_text, notes, added_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                evidence_id,
                claim_id,
                source_id,
                relationship,
                location or "",
                notes,
                added_at,
                added_at,
            ),
        )

    copied_count = connection.execute(
        "SELECT COUNT(*) FROM claim_evidence_passages"
    ).fetchone()[0]
    if copied_count != len(legacy_rows):
        raise DatabaseMigrationError(
            "Evidence passage migration row-count mismatch: "
            f"expected {len(legacy_rows)}, copied {copied_count}."
        )

    for claim_id, source_id, relationship, location, notes, added_at in legacy_rows:
        expected_id = str(
            uuid5(
                namespace,
                f"wanger-academy:evidence-passage:v1:{claim_id}:{source_id}",
            )
        )
        copied = connection.execute(
            """
            SELECT evidence_id, claim_id, source_id, relationship, location,
                   notes, added_at, updated_at
            FROM claim_evidence_passages
            WHERE claim_id = ? AND source_id = ?
            """,
            (claim_id, source_id),
        ).fetchone()
        expected = (
            expected_id,
            claim_id,
            source_id,
            relationship,
            location or "",
            notes,
            added_at,
            added_at,
        )
        if copied != expected:
            raise DatabaseMigrationError(
                "Evidence passage migration validation failed for "
                f"claim/source pair {claim_id!r}/{source_id!r}."
            )

    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v8 migration: "
            f"{violations!r}"
        )

    connection.execute("DROP TABLE claim_evidence")


def _migrate_v8_to_v9(connection: sqlite3.Connection) -> None:
    """Add immutable evidence and bibliography snapshots to document revisions."""
    revision_counts = {
        table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in (
            "document_revisions",
            "document_revision_sections",
            "document_revision_citations",
        )
    }

    connection.execute(
        """ALTER TABLE document_revisions
        ADD COLUMN evidence_snapshot_version INTEGER NOT NULL DEFAULT 0
        CHECK (evidence_snapshot_version IN (0, 1))"""
    )
    connection.execute(
        """CREATE UNIQUE INDEX idx_revision_sections_revision_identity
        ON document_revision_sections(revision_id, revision_section_id)"""
    )
    connection.execute(
        """
        CREATE TABLE revision_bibliography_sources (
            revision_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            title TEXT NOT NULL,
            source_type TEXT NOT NULL,
            authors_json TEXT NOT NULL,
            publisher TEXT,
            publication_date TEXT,
            doi TEXT,
            url TEXT,
            language TEXT,
            abstract TEXT,
            accessed_at TEXT,
            source_created_at TEXT NOT NULL,
            source_updated_at TEXT NOT NULL,
            PRIMARY KEY (revision_id, source_id),
            FOREIGN KEY (revision_id)
                REFERENCES document_revisions(revision_id) ON DELETE CASCADE
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE revision_citation_evidence (
            revision_citation_evidence_id TEXT PRIMARY KEY,
            revision_id TEXT NOT NULL,
            revision_section_id TEXT NOT NULL,
            original_citation_id TEXT NOT NULL,
            original_claim_id TEXT NOT NULL,
            original_evidence_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            relationship TEXT NOT NULL CHECK (
                relationship IN ('supports', 'contradicts', 'contextualizes')
            ),
            location TEXT NOT NULL,
            excerpt_text TEXT CHECK (
                excerpt_text IS NULL OR length(excerpt_text) <= 500
            ),
            notes TEXT,
            evidence_added_at TEXT NOT NULL,
            evidence_updated_at TEXT NOT NULL,
            FOREIGN KEY (revision_id, revision_section_id)
                REFERENCES document_revision_sections(
                    revision_id, revision_section_id
                ) ON DELETE CASCADE,
            FOREIGN KEY (revision_id, source_id)
                REFERENCES revision_bibliography_sources(revision_id, source_id)
                ON DELETE CASCADE
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_revision_citation_evidence_order
        ON revision_citation_evidence(
            revision_id, revision_section_id, original_citation_id,
            original_claim_id, evidence_added_at,
            revision_citation_evidence_id
        )"""
    )
    connection.execute(
        """CREATE INDEX idx_revision_citation_evidence_source
        ON revision_citation_evidence(revision_id, source_id)"""
    )
    connection.execute(
        """CREATE INDEX idx_revision_citation_evidence_original
        ON revision_citation_evidence(original_evidence_id)"""
    )

    for table, expected in revision_counts.items():
        actual = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if actual != expected:
            raise DatabaseMigrationError(
                f"Schema v9 migration changed {table} row count: "
                f"expected {expected}, found {actual}."
            )

    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v9 migration: "
            f"{violations!r}"
        )


def _migrate_v9_to_v10(connection: sqlite3.Connection) -> None:
    """Add provenance, local artifact, and human-review records for research intake."""
    connection.execute(
        """
        CREATE TABLE research_intakes (
            intake_id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            intake_kind TEXT NOT NULL CHECK (
                intake_kind IN ('doi', 'url', 'pdf')
            ),
            input_key TEXT NOT NULL CHECK (
                length(input_key) = 64 AND input_key NOT GLOB '*[^0-9a-f]*'
            ),
            submitted_value TEXT NOT NULL,
            provider TEXT NOT NULL,
            retrieved_at TEXT NOT NULL,
            review_status TEXT NOT NULL CHECK (
                review_status IN ('pending', 'accepted', 'rejected')
            ),
            reviewed_at TEXT,
            original_filename TEXT,
            sha256 TEXT CHECK (
                sha256 IS NULL OR (
                    length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'
                )
            ),
            file_path TEXT,
            extracted_text_path TEXT,
            page_count INTEGER CHECK (page_count IS NULL OR page_count > 0),
            extraction_status TEXT NOT NULL CHECK (
                extraction_status IN ('not_applicable', 'complete', 'empty')
            ),
            created_at TEXT NOT NULL,
            UNIQUE (intake_kind, input_key),
            FOREIGN KEY (source_id) REFERENCES research_sources(source_id)
                ON DELETE RESTRICT,
            CHECK (
                (review_status = 'pending' AND reviewed_at IS NULL)
                OR
                (review_status IN ('accepted', 'rejected') AND reviewed_at IS NOT NULL)
            ),
            CHECK (
                (intake_kind = 'pdf' AND sha256 IS NOT NULL AND file_path IS NOT NULL
                    AND original_filename IS NOT NULL AND page_count IS NOT NULL)
                OR
                (intake_kind <> 'pdf' AND sha256 IS NULL AND file_path IS NULL
                    AND extracted_text_path IS NULL AND page_count IS NULL
                    AND original_filename IS NULL)
            ),
            CHECK (
                (intake_kind = 'pdf' AND extraction_status = 'complete'
                    AND extracted_text_path IS NOT NULL)
                OR
                (intake_kind = 'pdf' AND extraction_status = 'empty'
                    AND extracted_text_path IS NULL)
                OR
                (intake_kind <> 'pdf' AND extraction_status = 'not_applicable')
            )
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_research_intakes_source
        ON research_intakes(source_id, retrieved_at DESC, intake_id)"""
    )
    connection.execute(
        """CREATE INDEX idx_research_intakes_review
        ON research_intakes(review_status, retrieved_at DESC, intake_id)"""
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v10 migration: "
            f"{violations!r}"
        )


def _migrate_v10_to_v11(connection: sqlite3.Connection) -> None:
    """Add structured educational content plans and claim traceability."""
    connection.execute("""
        CREATE TABLE content_plans (
            plan_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            audience_profile TEXT NOT NULL CHECK (length(trim(audience_profile)) > 0),
            prior_knowledge TEXT NOT NULL CHECK (length(trim(prior_knowledge)) > 0),
            scope_in TEXT NOT NULL CHECK (length(trim(scope_in)) > 0),
            scope_out TEXT NOT NULL CHECK (length(trim(scope_out)) > 0),
            language TEXT NOT NULL CHECK (language GLOB '[a-z][a-z]'),
            target_duration_minutes INTEGER CHECK (
                target_duration_minutes IS NULL OR target_duration_minutes > 0
            ),
            status TEXT NOT NULL CHECK (status IN ('draft', 'in_review', 'approved')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
        )
    """)
    connection.execute(
        """CREATE INDEX idx_content_plans_project
        ON content_plans(project_id, created_at, plan_id)"""
    )
    connection.execute("""
        CREATE TABLE plan_learning_objectives (
            objective_id TEXT PRIMARY KEY,
            plan_id TEXT NOT NULL,
            statement TEXT NOT NULL CHECK (length(trim(statement)) > 0),
            position INTEGER NOT NULL CHECK (position >= 0),
            FOREIGN KEY (plan_id) REFERENCES content_plans(plan_id) ON DELETE CASCADE,
            UNIQUE (plan_id, position)
        )
    """)
    connection.execute("""
        CREATE TABLE plan_chapters (
            chapter_id TEXT PRIMARY KEY,
            plan_id TEXT NOT NULL,
            chapter_key TEXT NOT NULL CHECK (length(trim(chapter_key)) > 0),
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            summary TEXT NOT NULL CHECK (length(trim(summary)) > 0),
            position INTEGER NOT NULL CHECK (position >= 0),
            estimated_minutes INTEGER NOT NULL CHECK (estimated_minutes > 0),
            FOREIGN KEY (plan_id) REFERENCES content_plans(plan_id) ON DELETE CASCADE,
            UNIQUE (plan_id, chapter_key),
            UNIQUE (plan_id, position)
        )
    """)
    connection.execute("""
        CREATE TABLE plan_chapter_claims (
            chapter_id TEXT NOT NULL,
            claim_id TEXT NOT NULL,
            PRIMARY KEY (chapter_id, claim_id),
            FOREIGN KEY (chapter_id) REFERENCES plan_chapters(chapter_id)
                ON DELETE CASCADE,
            FOREIGN KEY (claim_id) REFERENCES claims(claim_id)
                ON DELETE RESTRICT
        )
    """)
    connection.execute(
        """CREATE INDEX idx_plan_chapter_claims_claim
        ON plan_chapter_claims(claim_id, chapter_id)"""
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v11 migration: "
            f"{violations!r}"
        )


def _migrate_v11_to_v12(connection: sqlite3.Connection) -> None:
    """Add task orchestration, dependency, blocker, and workflow audit tables."""
    connection.execute(
        """
        CREATE TABLE workflow_tasks (
            task_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            stage_type TEXT NOT NULL CHECK (
                stage_type IN (
                    'research', 'writing', 'production', 'review', 'publication'
                )
            ),
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            description TEXT,
            status TEXT NOT NULL CHECK (
                status IN ('pending', 'in_progress', 'completed', 'cancelled')
            ),
            priority TEXT NOT NULL CHECK (
                priority IN ('low', 'normal', 'high', 'critical')
            ),
            due_date TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE,
            CHECK (
                (status = 'completed' AND completed_at IS NOT NULL)
                OR (status != 'completed' AND completed_at IS NULL)
            )
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_workflow_tasks_project_stage
        ON workflow_tasks(project_id, stage_type, created_at, task_id)"""
    )
    connection.execute(
        """CREATE INDEX idx_workflow_tasks_status
        ON workflow_tasks(project_id, status, stage_type)"""
    )
    connection.execute(
        """
        CREATE TABLE workflow_task_dependencies (
            task_id TEXT NOT NULL,
            depends_on_task_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (task_id, depends_on_task_id),
            CHECK (task_id != depends_on_task_id),
            FOREIGN KEY (task_id) REFERENCES workflow_tasks(task_id) ON DELETE CASCADE,
            FOREIGN KEY (depends_on_task_id)
                REFERENCES workflow_tasks(task_id) ON DELETE CASCADE
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_workflow_dependencies_reverse
        ON workflow_task_dependencies(depends_on_task_id, task_id)"""
    )
    connection.execute(
        """
        CREATE TABLE workflow_blockers (
            blocker_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            stage_type TEXT NOT NULL CHECK (
                stage_type IN (
                    'research', 'writing', 'production', 'review', 'publication'
                )
            ),
            task_id TEXT,
            description TEXT NOT NULL CHECK (length(trim(description)) > 0),
            created_at TEXT NOT NULL,
            resolved_at TEXT,
            resolution_note TEXT,
            FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE,
            FOREIGN KEY (task_id) REFERENCES workflow_tasks(task_id) ON DELETE CASCADE,
            CHECK (
                (resolved_at IS NULL AND resolution_note IS NULL)
                OR (
                    resolved_at IS NOT NULL
                    AND length(trim(resolution_note)) > 0
                )
            )
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_workflow_blockers_open
        ON workflow_blockers(project_id, stage_type, resolved_at, created_at)"""
    )
    connection.execute(
        """
        CREATE TABLE workflow_events (
            event_id INTEGER PRIMARY KEY,
            project_id TEXT NOT NULL,
            entity_type TEXT NOT NULL CHECK (
                entity_type IN ('stage', 'task', 'blocker')
            ),
            entity_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            from_state TEXT,
            to_state TEXT,
            note TEXT,
            occurred_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
        )
        """
    )
    connection.execute(
        """CREATE INDEX idx_workflow_events_history
        ON workflow_events(project_id, event_id DESC)"""
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v12 migration: "
            f"{violations!r}"
        )


def _migrate_v12_to_v13(connection: sqlite3.Connection) -> None:
    """Add script draft identity and append-only editorial history."""
    connection.execute(
        """
        CREATE TABLE script_drafts (
            script_id TEXT PRIMARY KEY,
            plan_id TEXT NOT NULL,
            document_id TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL CHECK (
                status IN ('draft', 'in_review', 'approved')
            ),
            template_version TEXT NOT NULL CHECK (
                length(trim(template_version)) > 0
            ),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (plan_id) REFERENCES content_plans(plan_id)
                ON DELETE RESTRICT,
            FOREIGN KEY (document_id) REFERENCES content_documents(document_id)
                ON DELETE CASCADE
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX idx_script_drafts_plan
        ON script_drafts(plan_id, created_at, script_id)
        """
    )
    connection.execute(
        """
        CREATE TABLE script_draft_events (
            event_id INTEGER PRIMARY KEY,
            script_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            from_status TEXT,
            to_status TEXT,
            note TEXT,
            occurred_at TEXT NOT NULL,
            FOREIGN KEY (script_id) REFERENCES script_drafts(script_id)
                ON DELETE CASCADE
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX idx_script_draft_events_history
        ON script_draft_events(script_id, event_id)
        """
    )
    connection.execute(
        """
        CREATE TRIGGER script_draft_events_no_update
        BEFORE UPDATE ON script_draft_events
        BEGIN
            SELECT RAISE(ABORT, 'script draft events are append-only');
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER script_draft_events_no_delete
        BEFORE DELETE ON script_draft_events
        BEGIN
            SELECT RAISE(ABORT, 'script draft events are append-only');
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER script_section_insert_resets_review
        AFTER INSERT ON document_sections
        BEGIN
            INSERT INTO script_draft_events (
                script_id, event_type, from_status, to_status, note, occurred_at
            )
            SELECT script_id, 'content_changed', status, 'draft',
                   'Script section added; editorial review reset.',
                   strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            FROM script_drafts
            WHERE document_id = NEW.document_id AND status != 'draft';
            UPDATE script_drafts
            SET status = 'draft',
                updated_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            WHERE document_id = NEW.document_id AND status != 'draft';
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER script_section_delete_resets_review
        AFTER DELETE ON document_sections
        BEGIN
            INSERT INTO script_draft_events (
                script_id, event_type, from_status, to_status, note, occurred_at
            )
            SELECT script_id, 'content_changed', status, 'draft',
                   'Script section removed; editorial review reset.',
                   strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            FROM script_drafts
            WHERE document_id = OLD.document_id AND status != 'draft';
            UPDATE script_drafts
            SET status = 'draft',
                updated_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            WHERE document_id = OLD.document_id AND status != 'draft';
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER script_document_update_resets_review
        AFTER UPDATE OF title, language, document_type ON content_documents
        BEGIN
            INSERT INTO script_draft_events (
                script_id, event_type, from_status, to_status, note, occurred_at
            )
            SELECT script_id, 'content_changed', status, 'draft',
                   'Script document metadata changed; editorial review reset.',
                   strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            FROM script_drafts
            WHERE document_id = NEW.document_id AND status != 'draft';
            UPDATE script_drafts
            SET status = 'draft',
                updated_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            WHERE document_id = NEW.document_id AND status != 'draft';
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER script_section_update_resets_review
        AFTER UPDATE OF title, body, position ON document_sections
        BEGIN
            INSERT INTO script_draft_events (
                script_id, event_type, from_status, to_status, note, occurred_at
            )
            SELECT script_id, 'content_changed', status, 'draft',
                   'Script section changed; editorial review reset.',
                   strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            FROM script_drafts
            WHERE document_id = NEW.document_id AND status != 'draft';
            UPDATE script_drafts
            SET status = 'draft',
                updated_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            WHERE document_id = NEW.document_id AND status != 'draft';
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER script_citation_insert_resets_review
        AFTER INSERT ON citations
        BEGIN
            INSERT INTO script_draft_events (
                script_id, event_type, from_status, to_status, note, occurred_at
            )
            SELECT sd.script_id, 'content_changed', sd.status, 'draft',
                   'Script citation changed; editorial review reset.',
                   strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            FROM script_drafts sd
            JOIN document_sections ds ON ds.document_id = sd.document_id
            WHERE ds.section_id = NEW.section_id AND sd.status != 'draft';
            UPDATE script_drafts
            SET status = 'draft',
                updated_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            WHERE document_id IN (
                SELECT document_id FROM document_sections
                WHERE section_id = NEW.section_id
            ) AND status != 'draft';
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER script_citation_update_resets_review
        AFTER UPDATE OF claim_id, locator, note, position ON citations
        BEGIN
            INSERT INTO script_draft_events (
                script_id, event_type, from_status, to_status, note, occurred_at
            )
            SELECT sd.script_id, 'content_changed', sd.status, 'draft',
                   'Script citation changed; editorial review reset.',
                   strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            FROM script_drafts sd
            JOIN document_sections ds ON ds.document_id = sd.document_id
            WHERE ds.section_id = NEW.section_id AND sd.status != 'draft';
            UPDATE script_drafts
            SET status = 'draft',
                updated_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            WHERE document_id IN (
                SELECT document_id FROM document_sections
                WHERE section_id = NEW.section_id
            ) AND status != 'draft';
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER script_citation_delete_resets_review
        AFTER DELETE ON citations
        BEGIN
            INSERT INTO script_draft_events (
                script_id, event_type, from_status, to_status, note, occurred_at
            )
            SELECT sd.script_id, 'content_changed', sd.status, 'draft',
                   'Script citation changed; editorial review reset.',
                   strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            FROM script_drafts sd
            JOIN document_sections ds ON ds.document_id = sd.document_id
            WHERE ds.section_id = OLD.section_id AND sd.status != 'draft';
            UPDATE script_drafts
            SET status = 'draft',
                updated_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            WHERE document_id IN (
                SELECT document_id FROM document_sections
                WHERE section_id = OLD.section_id
            ) AND status != 'draft';
        END
        """
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v13 migration: "
            f"{violations!r}"
        )


def _migrate_v13_to_v14(connection: sqlite3.Connection) -> None:
    """Add project-scoped visual assets and script-linked storyboard records."""
    visual_tables = {
        "visual_assets",
        "visual_storyboards",
        "visual_scenes",
        "visual_scene_assets",
        "visual_scene_claims",
        "visual_asset_rights_events",
    }
    existing_tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if visual_tables <= existing_tables:
        return
    if visual_tables & existing_tables:
        raise DatabaseMigrationError(
            "Schema v14 visual-planning tables are only partially present."
        )
    connection.execute("""
        CREATE TABLE visual_assets (
            asset_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            asset_type TEXT NOT NULL CHECK (
                asset_type IN (
                    'image', 'diagram', 'video', 'animation', 'audio', 'other'
                )
            ),
            source_uri TEXT,
            local_path TEXT,
            sha256 TEXT CHECK (
                sha256 IS NULL OR (
                    length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'
                )
            ),
            creator TEXT,
            rights_holder TEXT,
            license_name TEXT,
            license_url TEXT,
            attribution_text TEXT,
            rights_status TEXT NOT NULL CHECK (
                rights_status IN ('pending', 'cleared', 'restricted', 'unknown')
            ),
            notes TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK (source_uri IS NOT NULL OR local_path IS NOT NULL),
            FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
        )
    """)
    connection.execute(
        "CREATE INDEX idx_visual_assets_project "
        "ON visual_assets(project_id, title, asset_id)"
    )
    connection.execute("""
        CREATE TABLE visual_storyboards (
            storyboard_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            script_id TEXT NOT NULL UNIQUE,
            document_id TEXT NOT NULL,
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            language TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('draft','in_review','approved')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE,
            FOREIGN KEY (script_id)
                REFERENCES script_drafts(script_id) ON DELETE RESTRICT,
            FOREIGN KEY (document_id)
                REFERENCES content_documents(document_id) ON DELETE CASCADE
        )
    """)
    connection.execute("""
        CREATE TABLE visual_scenes (
            scene_id TEXT PRIMARY KEY,
            storyboard_id TEXT NOT NULL,
            section_id TEXT NOT NULL,
            scene_key TEXT NOT NULL CHECK (length(trim(scene_key)) > 0),
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            visual_brief TEXT NOT NULL CHECK (length(trim(visual_brief)) > 0),
            shot_type TEXT NOT NULL,
            animation_brief TEXT,
            narration_cue TEXT,
            position INTEGER NOT NULL CHECK (position >= 0),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (storyboard_id)
                REFERENCES visual_storyboards(storyboard_id) ON DELETE CASCADE,
            FOREIGN KEY (section_id)
                REFERENCES document_sections(section_id) ON DELETE RESTRICT,
            UNIQUE (storyboard_id, scene_key),
            UNIQUE (storyboard_id, position)
        )
    """)
    connection.execute(
        "CREATE INDEX idx_visual_scenes_order "
        "ON visual_scenes(storyboard_id, position, scene_id)"
    )
    connection.execute("""
        CREATE TABLE visual_scene_assets (
            scene_id TEXT NOT NULL,
            asset_id TEXT NOT NULL,
            role TEXT NOT NULL,
            notes TEXT,
            PRIMARY KEY (scene_id, asset_id, role),
            FOREIGN KEY (scene_id) REFERENCES visual_scenes(scene_id) ON DELETE CASCADE,
            FOREIGN KEY (asset_id) REFERENCES visual_assets(asset_id) ON DELETE RESTRICT
        )
    """)
    connection.execute("""
        CREATE TABLE visual_scene_claims (
            scene_id TEXT NOT NULL,
            claim_id TEXT NOT NULL,
            PRIMARY KEY (scene_id, claim_id),
            FOREIGN KEY (scene_id) REFERENCES visual_scenes(scene_id) ON DELETE CASCADE,
            FOREIGN KEY (claim_id) REFERENCES claims(claim_id) ON DELETE RESTRICT
        )
    """)
    connection.execute("""
        CREATE TABLE visual_asset_rights_events (
            event_id INTEGER PRIMARY KEY,
            asset_id TEXT NOT NULL,
            from_status TEXT NOT NULL,
            to_status TEXT NOT NULL,
            note TEXT NOT NULL,
            occurred_at TEXT NOT NULL,
            FOREIGN KEY (asset_id) REFERENCES visual_assets(asset_id) ON DELETE CASCADE
        )
    """)
    connection.execute(
        "CREATE INDEX idx_visual_asset_rights_history "
        "ON visual_asset_rights_events(asset_id, event_id)"
    )
    connection.execute("""
        CREATE TRIGGER visual_asset_rights_events_no_update
        BEFORE UPDATE ON visual_asset_rights_events
        BEGIN SELECT RAISE(ABORT, 'visual asset rights events are append-only'); END
    """)
    connection.execute("""
        CREATE TRIGGER visual_asset_rights_events_no_delete
        BEFORE DELETE ON visual_asset_rights_events
        BEGIN SELECT RAISE(ABORT, 'visual asset rights events are append-only'); END
    """)
    connection.execute("""
        CREATE TRIGGER visual_asset_rights_audit
        AFTER UPDATE OF rights_status ON visual_assets
        WHEN OLD.rights_status != NEW.rights_status
        BEGIN
            INSERT INTO visual_asset_rights_events(
                asset_id, from_status, to_status, note, occurred_at
            )
            VALUES (NEW.asset_id, OLD.rights_status, NEW.rights_status,
                    COALESCE(NEW.notes, 'Rights status changed without a note.'),
                    strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'));
        END
    """)
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v14 migration: "
            f"{violations!r}"
        )


def _migrate_v14_to_v15(connection: sqlite3.Connection) -> None:
    """Add revision-bound narration, pronunciation review, and subtitle timing."""
    narration_tables = {
        "narration_tracks",
        "narration_segments",
        "narration_pronunciation_entries",
        "narration_pronunciation_events",
        "narration_pronunciation_snapshots",
        "narration_events",
    }
    existing_tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if narration_tables <= existing_tables:
        return
    if narration_tables & existing_tables:
        raise DatabaseMigrationError(
            "Schema v15 narration tables are only partially present."
        )

    connection.execute("""
        CREATE TABLE narration_tracks (
            track_id TEXT PRIMARY KEY,
            revision_id TEXT NOT NULL UNIQUE,
            project_id TEXT NOT NULL,
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            language TEXT NOT NULL CHECK (language IN ('en', 'fa')),
            status TEXT NOT NULL CHECK (
                status IN ('draft', 'in_review', 'approved')
            ),
            words_per_minute INTEGER NOT NULL CHECK (
                words_per_minute BETWEEN 60 AND 300
            ),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (revision_id)
                REFERENCES document_revisions(revision_id) ON DELETE RESTRICT,
            FOREIGN KEY (project_id)
                REFERENCES projects(project_id) ON DELETE CASCADE
        )
    """)
    connection.execute("""
        CREATE INDEX idx_narration_tracks_project
        ON narration_tracks(project_id, created_at, track_id)
    """)
    connection.execute("""
        CREATE TABLE narration_segments (
            segment_id TEXT PRIMARY KEY,
            track_id TEXT NOT NULL,
            revision_section_id TEXT NOT NULL,
            section_key TEXT NOT NULL,
            title TEXT NOT NULL,
            text TEXT NOT NULL CHECK (length(trim(text)) > 0),
            position INTEGER NOT NULL CHECK (position >= 0),
            word_count INTEGER NOT NULL CHECK (word_count > 0),
            start_ms INTEGER NOT NULL CHECK (start_ms >= 0),
            end_ms INTEGER NOT NULL CHECK (end_ms > start_ms),
            timing_source TEXT NOT NULL CHECK (
                timing_source IN ('estimated', 'manual')
            ),
            FOREIGN KEY (track_id)
                REFERENCES narration_tracks(track_id) ON DELETE CASCADE,
            FOREIGN KEY (revision_section_id)
                REFERENCES document_revision_sections(revision_section_id)
                ON DELETE RESTRICT,
            UNIQUE (track_id, position)
        )
    """)
    connection.execute("""
        CREATE INDEX idx_narration_segments_order
        ON narration_segments(track_id, position, segment_id)
    """)
    connection.execute("""
        CREATE TABLE narration_pronunciation_entries (
            entry_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            language TEXT NOT NULL CHECK (language IN ('en', 'fa')),
            term TEXT NOT NULL CHECK (length(trim(term)) > 0),
            normalized_term TEXT NOT NULL CHECK (length(trim(normalized_term)) > 0),
            pronunciation TEXT NOT NULL CHECK (length(trim(pronunciation)) > 0),
            notation TEXT NOT NULL CHECK (
                notation IN ('ipa', 'respelling', 'other')
            ),
            notes TEXT,
            review_status TEXT NOT NULL CHECK (
                review_status IN ('pending', 'reviewed')
            ),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id)
                REFERENCES projects(project_id) ON DELETE CASCADE,
            UNIQUE (project_id, language, normalized_term)
        )
    """)
    connection.execute("""
        CREATE INDEX idx_narration_pronunciation_project
        ON narration_pronunciation_entries(
            project_id, language, normalized_term
        )
    """)
    connection.execute("""
        CREATE TABLE narration_pronunciation_events (
            event_id INTEGER PRIMARY KEY,
            entry_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            from_status TEXT,
            to_status TEXT,
            note TEXT NOT NULL,
            occurred_at TEXT NOT NULL,
            FOREIGN KEY (entry_id)
                REFERENCES narration_pronunciation_entries(entry_id)
                ON DELETE CASCADE
        )
    """)
    connection.execute("""
        CREATE INDEX idx_narration_pronunciation_history
        ON narration_pronunciation_events(entry_id, event_id)
    """)
    connection.execute("""
        CREATE TABLE narration_pronunciation_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            track_id TEXT NOT NULL,
            source_entry_id TEXT NOT NULL,
            term TEXT NOT NULL,
            normalized_term TEXT NOT NULL,
            pronunciation TEXT NOT NULL,
            notation TEXT NOT NULL CHECK (
                notation IN ('ipa', 'respelling', 'other')
            ),
            notes TEXT,
            review_status TEXT NOT NULL CHECK (
                review_status IN ('pending', 'reviewed')
            ),
            FOREIGN KEY (track_id)
                REFERENCES narration_tracks(track_id) ON DELETE CASCADE,
            FOREIGN KEY (source_entry_id)
                REFERENCES narration_pronunciation_entries(entry_id)
                ON DELETE RESTRICT,
            UNIQUE (track_id, normalized_term)
        )
    """)
    connection.execute("""
        CREATE TABLE narration_events (
            event_id INTEGER PRIMARY KEY,
            track_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            from_status TEXT,
            to_status TEXT,
            note TEXT,
            occurred_at TEXT NOT NULL,
            FOREIGN KEY (track_id)
                REFERENCES narration_tracks(track_id) ON DELETE CASCADE
        )
    """)
    connection.execute("""
        CREATE INDEX idx_narration_events_history
        ON narration_events(track_id, event_id)
    """)
    for table in ("narration_events", "narration_pronunciation_events"):
        connection.execute(f"""
            CREATE TRIGGER IF NOT EXISTS {table}_no_update
            BEFORE UPDATE ON {table}
            BEGIN
                SELECT RAISE(ABORT, '{table} are append-only');
            END
        """)
        connection.execute(f"""
            CREATE TRIGGER IF NOT EXISTS {table}_no_delete
            BEFORE DELETE ON {table}
            BEGIN
                SELECT RAISE(ABORT, '{table} are append-only');
            END
        """)
    connection.execute("""
        CREATE TRIGGER narration_track_identity_immutable
        BEFORE UPDATE OF revision_id, project_id, title, language,
                         words_per_minute ON narration_tracks
        BEGIN
            SELECT RAISE(ABORT, 'narration track identity is immutable');
        END
    """)
    connection.execute("""
        CREATE TRIGGER narration_segment_text_immutable
        BEFORE UPDATE OF track_id, revision_section_id, section_key, title,
                         text, position, word_count ON narration_segments
        BEGIN
            SELECT RAISE(ABORT, 'narration segment text is immutable');
        END
    """)
    connection.execute("""
        CREATE TRIGGER narration_pronunciation_snapshot_immutable
        BEFORE UPDATE OF track_id, source_entry_id, term, normalized_term,
                         pronunciation, notation, notes
        ON narration_pronunciation_snapshots
        BEGIN
            SELECT RAISE(
                ABORT, 'narration pronunciation snapshot content is immutable'
            );
        END
    """)
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v15 migration: "
            f"{violations!r}"
        )


def _migrate_v15_to_v16(connection: sqlite3.Connection) -> None:
    """Add persistent, provenance-linked smart-research run and review records."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS smart_research_runs (
            run_id TEXT PRIMARY KEY,
            query TEXT NOT NULL CHECK (length(trim(query)) > 0),
            query_variants_json TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            result_count INTEGER NOT NULL CHECK (result_count >= 0),
            provider_failures_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS smart_research_results (
            result_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            position INTEGER NOT NULL CHECK (position > 0),
            provider TEXT NOT NULL,
            title TEXT NOT NULL CHECK (length(trim(title)) > 0),
            doi TEXT,
            url TEXT,
            pdf_url TEXT,
            publisher TEXT,
            authors_json TEXT NOT NULL,
            publication_date TEXT,
            quality_score INTEGER NOT NULL CHECK (
                quality_score BETWEEN 0 AND 100
            ),
            quality_signals_json TEXT NOT NULL,
            quality_warnings_json TEXT NOT NULL,
            source_type TEXT NOT NULL,
            cited_by_count INTEGER CHECK (
                cited_by_count IS NULL OR cited_by_count >= 0
            ),
            source_id TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (run_id)
                REFERENCES smart_research_runs(run_id) ON DELETE CASCADE,
            FOREIGN KEY (source_id)
                REFERENCES research_sources(source_id) ON DELETE RESTRICT,
            UNIQUE (run_id, position)
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_smart_research_results_doi
        ON smart_research_results(doi)
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS smart_research_candidates (
            candidate_id TEXT PRIMARY KEY,
            intake_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            page_number INTEGER NOT NULL CHECK (page_number > 0),
            start_offset INTEGER NOT NULL CHECK (start_offset >= 0),
            end_offset INTEGER NOT NULL CHECK (end_offset > start_offset),
            statement TEXT NOT NULL CHECK (length(trim(statement)) > 0),
            extraction_method TEXT NOT NULL,
            confidence_rationale TEXT NOT NULL,
            review_status TEXT NOT NULL CHECK (
                review_status IN ('pending', 'accepted', 'rejected')
            ),
            created_at TEXT NOT NULL,
            reviewed_at TEXT,
            canonical_claim_id TEXT,
            promoted_at TEXT,
            FOREIGN KEY (intake_id)
                REFERENCES research_intakes(intake_id) ON DELETE CASCADE,
            FOREIGN KEY (source_id)
                REFERENCES research_sources(source_id) ON DELETE CASCADE,
            FOREIGN KEY (canonical_claim_id)
                REFERENCES claims(claim_id) ON DELETE SET NULL,
            UNIQUE (intake_id, page_number, start_offset, end_offset)
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_smart_research_candidates_source
        ON smart_research_candidates(source_id, page_number, candidate_id)
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS smart_research_conflicts (
            conflict_id TEXT PRIMARY KEY,
            first_candidate_id TEXT NOT NULL,
            second_candidate_id TEXT NOT NULL,
            reason TEXT NOT NULL,
            review_status TEXT NOT NULL CHECK (
                review_status IN ('pending', 'confirmed', 'dismissed')
            ),
            created_at TEXT NOT NULL,
            reviewed_at TEXT,
            FOREIGN KEY (first_candidate_id)
                REFERENCES smart_research_candidates(candidate_id)
                ON DELETE CASCADE,
            FOREIGN KEY (second_candidate_id)
                REFERENCES smart_research_candidates(candidate_id)
                ON DELETE CASCADE,
            CHECK (first_candidate_id <> second_candidate_id),
            UNIQUE (first_candidate_id, second_candidate_id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS smart_research_recommendations (
            recommendation_id TEXT PRIMARY KEY,
            analysis_id TEXT NOT NULL,
            query TEXT NOT NULL CHECK (length(trim(query)) > 0),
            term TEXT NOT NULL CHECK (length(trim(term)) > 0),
            rationale TEXT NOT NULL,
            evidence_sources_json TEXT NOT NULL,
            evidence_pages_json TEXT NOT NULL,
            suggested_sources_json TEXT NOT NULL,
            review_status TEXT NOT NULL CHECK (
                review_status IN ('pending', 'accepted', 'ignored')
            ),
            created_at TEXT NOT NULL,
            reviewed_at TEXT,
            UNIQUE (analysis_id, term)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS smart_research_review_events (
            event_id INTEGER PRIMARY KEY,
            entity_type TEXT NOT NULL CHECK (
                entity_type IN ('candidate', 'conflict', 'recommendation')
            ),
            entity_id TEXT NOT NULL,
            decision TEXT NOT NULL,
            note TEXT,
            occurred_at TEXT NOT NULL
        )
        """
    )
    for table in ("smart_research_runs", "smart_research_results"):
        connection.execute(
            f"""
            CREATE TRIGGER IF NOT EXISTS {table}_no_update
            BEFORE UPDATE ON {table}
            BEGIN
                SELECT RAISE(ABORT, '{table} are immutable snapshots');
            END
            """
        )
        connection.execute(
            f"""
            CREATE TRIGGER IF NOT EXISTS {table}_no_delete
            BEFORE DELETE ON {table}
            BEGIN
                SELECT RAISE(ABORT, '{table} are immutable snapshots');
            END
            """
        )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS smart_research_candidates_content_immutable
        BEFORE UPDATE OF intake_id, source_id, page_number, start_offset,
                         end_offset, statement, extraction_method,
                         confidence_rationale
        ON smart_research_candidates
        BEGIN
            SELECT RAISE(ABORT, 'smart research candidate evidence is immutable');
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS smart_research_conflicts_content_immutable
        BEFORE UPDATE OF first_candidate_id, second_candidate_id, reason
        ON smart_research_conflicts
        BEGIN
            SELECT RAISE(ABORT, 'smart research conflict content is immutable');
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS smart_research_recommendations_content_immutable
        BEFORE UPDATE OF query, term, rationale, evidence_sources_json,
                         evidence_pages_json, suggested_sources_json
        ON smart_research_recommendations
        BEGIN
            SELECT RAISE(ABORT, 'smart research recommendation content is immutable');
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS smart_research_review_events_no_update
        BEFORE UPDATE ON smart_research_review_events
        BEGIN
            SELECT RAISE(ABORT, 'smart research review events are append-only');
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS smart_research_review_events_no_delete
        BEFORE DELETE ON smart_research_review_events
        BEGIN
            SELECT RAISE(ABORT, 'smart research review events are append-only');
        END
        """
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v16 migration: "
            f"{violations!r}"
        )


def _migrate_v16_to_v17(connection: sqlite3.Connection) -> None:
    """Add immutable, provenance-linked YouTube analytics snapshots."""
    connection.execute("""
        CREATE TABLE IF NOT EXISTS youtube_analytics_snapshots (
            report_id TEXT PRIMARY KEY,
            project_id TEXT,
            channel_id TEXT NOT NULL,
            video_id TEXT,
            period_start TEXT NOT NULL,
            period_end TEXT NOT NULL,
            coverage_start TEXT NOT NULL,
            coverage_end TEXT NOT NULL,
            source TEXT NOT NULL CHECK (
                source IN ('csv_import', 'youtube_analytics_api')
            ),
            fetched_at TEXT NOT NULL,
            data_sha256 TEXT NOT NULL CHECK (
                length(data_sha256) = 64
            ),
            row_count INTEGER NOT NULL CHECK (row_count > 0),
            FOREIGN KEY (project_id)
                REFERENCES projects(project_id) ON DELETE RESTRICT,
            CHECK (
                period_start <= coverage_start
                AND coverage_start <= coverage_end
                AND coverage_end <= period_end
            )
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_youtube_analytics_project_period
        ON youtube_analytics_snapshots(project_id, period_start, period_end)
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_youtube_analytics_video_period
        ON youtube_analytics_snapshots(video_id, period_start, period_end)
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS youtube_analytics_daily_metrics (
            row_id TEXT PRIMARY KEY,
            report_id TEXT NOT NULL,
            day TEXT NOT NULL,
            video_id TEXT NOT NULL,
            video_title TEXT,
            metrics_json TEXT NOT NULL,
            FOREIGN KEY (report_id)
                REFERENCES youtube_analytics_snapshots(report_id)
                ON DELETE CASCADE,
            UNIQUE (report_id, day, video_id)
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_youtube_analytics_daily_video
        ON youtube_analytics_daily_metrics(video_id, day, report_id)
    """)
    for table in (
        "youtube_analytics_snapshots",
        "youtube_analytics_daily_metrics",
    ):
        connection.execute(f"""
            CREATE TRIGGER IF NOT EXISTS {table}_no_update
            BEFORE UPDATE ON {table}
            BEGIN
                SELECT RAISE(ABORT, '{table} are immutable snapshots');
            END
        """)
        connection.execute(f"""
            CREATE TRIGGER IF NOT EXISTS {table}_no_delete
            BEFORE DELETE ON {table}
            BEGIN
                SELECT RAISE(ABORT, '{table} are immutable snapshots');
            END
        """)
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v17 migration: "
            f"{violations!r}"
        )


def _migrate_v17_to_v18(connection: sqlite3.Connection) -> None:
    """Add immutable audience-retention and traffic-source snapshots."""
    connection.execute("""
        CREATE TABLE IF NOT EXISTS youtube_audience_snapshots (
            report_id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            video_id TEXT,
            kind TEXT NOT NULL CHECK (kind IN ('traffic_sources', 'retention')),
            period_start TEXT NOT NULL,
            period_end TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            row_count INTEGER NOT NULL CHECK (row_count > 0),
            data_sha256 TEXT NOT NULL CHECK (length(data_sha256) = 64),
            project_id TEXT,
            payload_json TEXT NOT NULL,
            FOREIGN KEY (project_id)
                REFERENCES projects(project_id) ON DELETE RESTRICT,
            CHECK (period_start <= period_end),
            CHECK (kind <> 'retention' OR video_id IS NOT NULL)
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_youtube_audience_project_period
        ON youtube_audience_snapshots(project_id, period_start, period_end)
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_youtube_audience_channel_kind
        ON youtube_audience_snapshots(channel_id, kind, fetched_at)
    """)
    connection.execute("""
        CREATE TRIGGER IF NOT EXISTS youtube_audience_snapshots_no_update
        BEFORE UPDATE ON youtube_audience_snapshots
        BEGIN
            SELECT RAISE(ABORT, 'youtube audience snapshots are immutable');
        END
    """)
    connection.execute("""
        CREATE TRIGGER IF NOT EXISTS youtube_audience_snapshots_no_delete
        BEFORE DELETE ON youtube_audience_snapshots
        BEGIN
            SELECT RAISE(ABORT, 'youtube audience snapshots are immutable');
        END
    """)
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v18 migration: "
            f"{violations!r}"
        )


def _migrate_v19_to_v20(connection: sqlite3.Connection) -> None:
    """Distinguish provider-generated narration timing from human-reviewed timing."""
    connection.execute(
        "ALTER TABLE narration_segments RENAME TO narration_segments_v19"
    )
    connection.execute(
        """
        CREATE TABLE narration_segments (
            segment_id TEXT PRIMARY KEY,
            track_id TEXT NOT NULL,
            revision_section_id TEXT NOT NULL,
            section_key TEXT NOT NULL,
            title TEXT NOT NULL,
            text TEXT NOT NULL CHECK (length(trim(text)) > 0),
            position INTEGER NOT NULL CHECK (position >= 0),
            word_count INTEGER NOT NULL CHECK (word_count > 0),
            start_ms INTEGER NOT NULL CHECK (start_ms >= 0),
            end_ms INTEGER NOT NULL CHECK (end_ms > start_ms),
            timing_source TEXT NOT NULL CHECK (
                timing_source IN ('estimated', 'manual', 'tts')
            ),
            FOREIGN KEY (track_id)
                REFERENCES narration_tracks(track_id) ON DELETE CASCADE,
            FOREIGN KEY (revision_section_id)
                REFERENCES document_revision_sections(revision_section_id)
                ON DELETE RESTRICT,
            UNIQUE (track_id, position)
        )
        """
    )
    connection.execute(
        """
        INSERT INTO narration_segments (
            segment_id, track_id, revision_section_id, section_key, title,
            text, position, word_count, start_ms, end_ms, timing_source
        )
        SELECT segment_id, track_id, revision_section_id, section_key, title,
               text, position, word_count, start_ms, end_ms, timing_source
        FROM narration_segments_v19
        """
    )
    connection.execute("DROP TABLE narration_segments_v19")
    connection.execute(
        """
        CREATE INDEX idx_narration_segments_order
        ON narration_segments(track_id, position, segment_id)
        """
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v20 migration: "
            f"{violations!r}"
        )


def _migrate_v18_to_v19(connection: sqlite3.Connection) -> None:
    """Add provider-neutral AI script generation and per-section review records."""
    connection.execute(
        """
        CREATE TABLE script_generations (
            generation_id TEXT PRIMARY KEY,
            script_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            plan_id TEXT NOT NULL,
            provider_id TEXT NOT NULL CHECK (length(trim(provider_id)) > 0),
            model_id TEXT NOT NULL CHECK (length(trim(model_id)) > 0),
            endpoint_url TEXT NOT NULL CHECK (length(trim(endpoint_url)) > 0),
            prompt_version TEXT NOT NULL CHECK (length(trim(prompt_version)) > 0),
            plan_snapshot_json TEXT NOT NULL,
            input_tokens INTEGER CHECK (input_tokens IS NULL OR input_tokens >= 0),
            output_tokens INTEGER CHECK (output_tokens IS NULL OR output_tokens >= 0),
            created_at TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            FOREIGN KEY (script_id) REFERENCES script_drafts(script_id)
                ON DELETE CASCADE,
            FOREIGN KEY (document_id) REFERENCES content_documents(document_id)
                ON DELETE CASCADE,
            FOREIGN KEY (plan_id) REFERENCES content_plans(plan_id)
                ON DELETE RESTRICT
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX idx_script_generations_script
        ON script_generations(script_id, created_at DESC, generation_id DESC)
        """
    )
    connection.execute(
        """
        CREATE TABLE script_generation_sections (
            generation_id TEXT NOT NULL,
            section_id TEXT NOT NULL,
            system_prompt TEXT NOT NULL,
            user_prompt TEXT NOT NULL,
            prompt_sha256 TEXT NOT NULL CHECK (
                length(prompt_sha256) = 64
                AND prompt_sha256 NOT GLOB '*[^0-9a-f]*'
            ),
            generated_text TEXT NOT NULL CHECK (length(trim(generated_text)) > 0),
            output_sha256 TEXT NOT NULL CHECK (
                length(output_sha256) = 64
                AND output_sha256 NOT GLOB '*[^0-9a-f]*'
            ),
            provider_request_id TEXT,
            input_tokens INTEGER CHECK (input_tokens IS NULL OR input_tokens >= 0),
            output_tokens INTEGER CHECK (output_tokens IS NULL OR output_tokens >= 0),
            review_status TEXT NOT NULL CHECK (
                review_status IN ('pending', 'accepted', 'rejected')
            ),
            reviewed_at TEXT,
            review_note TEXT,
            reviewed_content_sha256 TEXT CHECK (
                reviewed_content_sha256 IS NULL OR (
                    length(reviewed_content_sha256) = 64
                    AND reviewed_content_sha256 NOT GLOB '*[^0-9a-f]*'
                )
            ),
            PRIMARY KEY (generation_id, section_id),
            FOREIGN KEY (generation_id)
                REFERENCES script_generations(generation_id) ON DELETE CASCADE,
            FOREIGN KEY (section_id)
                REFERENCES document_sections(section_id) ON DELETE CASCADE,
            CHECK (
                (review_status = 'pending' AND reviewed_at IS NULL
                    AND reviewed_content_sha256 IS NULL)
                OR
                (review_status IN ('accepted', 'rejected')
                    AND reviewed_at IS NOT NULL
                    AND reviewed_content_sha256 IS NOT NULL)
            )
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX idx_script_generation_sections_latest
        ON script_generation_sections(section_id, generation_id)
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS script_generation_review_reset_on_section_edit
        AFTER UPDATE OF body ON document_sections
        WHEN NEW.body != OLD.body
        BEGIN
            UPDATE script_generation_sections
            SET review_status = 'pending', reviewed_at = NULL,
                review_note = NULL, reviewed_content_sha256 = NULL
            WHERE section_id = NEW.section_id;
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS script_generation_review_reset_on_citation_insert
        AFTER INSERT ON citations
        BEGIN
            UPDATE script_generation_sections
            SET review_status = 'pending', reviewed_at = NULL,
                review_note = NULL, reviewed_content_sha256 = NULL
            WHERE section_id = NEW.section_id;
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS script_generation_review_reset_on_citation_update
        AFTER UPDATE ON citations
        BEGIN
            UPDATE script_generation_sections
            SET review_status = 'pending', reviewed_at = NULL,
                review_note = NULL, reviewed_content_sha256 = NULL
            WHERE section_id IN (OLD.section_id, NEW.section_id);
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS script_generation_review_reset_on_citation_delete
        AFTER DELETE ON citations
        BEGIN
            UPDATE script_generation_sections
            SET review_status = 'pending', reviewed_at = NULL,
                review_note = NULL, reviewed_content_sha256 = NULL
            WHERE section_id = OLD.section_id;
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS script_generation_review_reset_on_evidence_insert
        AFTER INSERT ON claim_evidence_passages
        BEGIN
            UPDATE script_generation_sections
            SET review_status = 'pending', reviewed_at = NULL,
                review_note = NULL, reviewed_content_sha256 = NULL
            WHERE section_id IN (
                SELECT section_id FROM citations WHERE claim_id = NEW.claim_id
            );
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS script_generation_review_reset_on_evidence_update
        AFTER UPDATE ON claim_evidence_passages
        BEGIN
            UPDATE script_generation_sections
            SET review_status = 'pending', reviewed_at = NULL,
                review_note = NULL, reviewed_content_sha256 = NULL
            WHERE section_id IN (
                SELECT section_id FROM citations
                WHERE claim_id IN (OLD.claim_id, NEW.claim_id)
            );
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS script_generation_review_reset_on_evidence_delete
        AFTER DELETE ON claim_evidence_passages
        BEGIN
            UPDATE script_generation_sections
            SET review_status = 'pending', reviewed_at = NULL,
                review_note = NULL, reviewed_content_sha256 = NULL
            WHERE section_id IN (
                SELECT section_id FROM citations WHERE claim_id = OLD.claim_id
            );
        END
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS script_generation_review_reset_on_claim_update
        AFTER UPDATE OF statement, context ON claims
        BEGIN
            UPDATE script_generation_sections
            SET review_status = 'pending', reviewed_at = NULL,
                review_note = NULL, reviewed_content_sha256 = NULL
            WHERE section_id IN (
                SELECT section_id FROM citations WHERE claim_id = NEW.claim_id
            );
        END
        """
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v19 migration: "
            f"{violations!r}"
        )


def _migrate_v20_to_v21(connection: sqlite3.Connection) -> None:
    """Add isolated workspaces, team membership, collaboration, and audit history."""
    statements = (
        """
        CREATE TABLE IF NOT EXISTS workspaces (
            workspace_id TEXT PRIMARY KEY,
            name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 120),
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workspace_memberships (
            workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                ON DELETE CASCADE,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK(
                role IN ('owner','admin','editor','reviewer','viewer')
            ),
            joined_at TEXT NOT NULL,
            PRIMARY KEY(workspace_id,user_id)
        )
        """,
        """CREATE INDEX IF NOT EXISTS idx_team_members_user
        ON workspace_memberships(user_id,joined_at)""",
        """
        CREATE TABLE IF NOT EXISTS workspace_invitations (
            invitation_id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                ON DELETE CASCADE,
            email TEXT NOT NULL COLLATE NOCASE,
            role TEXT NOT NULL CHECK(
                role IN ('admin','editor','reviewer','viewer')
            ),
            token_hash TEXT NOT NULL UNIQUE,
            invited_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            accepted_at TEXT,
            revoked_at TEXT
        )
        """,
        """CREATE INDEX IF NOT EXISTS idx_team_invites_workspace
        ON workspace_invitations(workspace_id,created_at DESC)""",
        """
        CREATE TABLE IF NOT EXISTS project_workspaces (
            project_id TEXT PRIMARY KEY REFERENCES projects(project_id)
                ON DELETE CASCADE,
            workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                ON DELETE CASCADE,
            added_at TEXT NOT NULL
        )
        """,
        """CREATE INDEX IF NOT EXISTS idx_project_workspaces_workspace
        ON project_workspaces(workspace_id,added_at)""",
        """
        CREATE TABLE IF NOT EXISTS team_activity (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                ON DELETE CASCADE,
            actor_user_id TEXT,
            event_type TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT,
            details_json TEXT NOT NULL DEFAULT '{}',
            occurred_at TEXT NOT NULL
        )
        """,
        """CREATE INDEX IF NOT EXISTS idx_team_activity_workspace
        ON team_activity(workspace_id,occurred_at DESC,event_id DESC)""",
        """
        CREATE TABLE IF NOT EXISTS script_comments (
            comment_id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                ON DELETE CASCADE,
            project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
            script_id TEXT NOT NULL,
            section_id TEXT,
            author_user_id TEXT NOT NULL,
            body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 4000),
            resolved_at TEXT,
            resolved_by TEXT,
            created_at TEXT NOT NULL
        )
        """,
        """CREATE INDEX IF NOT EXISTS idx_script_comments
        ON script_comments(project_id,script_id,created_at)""",
        """
        CREATE TABLE IF NOT EXISTS stage_approvals (
            approval_id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                ON DELETE CASCADE,
            project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
            stage_type TEXT NOT NULL CHECK(stage_type IN
                ('research','writing','production','review','publication')),
            decision TEXT NOT NULL CHECK(decision IN ('approved','rejected')),
            note TEXT,
            reviewer_user_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """CREATE INDEX IF NOT EXISTS idx_stage_approvals
        ON stage_approvals(project_id,stage_type,created_at DESC)""",
        """
        CREATE TRIGGER IF NOT EXISTS team_activity_no_update
        BEFORE UPDATE ON team_activity
        BEGIN
            SELECT RAISE(ABORT, 'team activity is append-only');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS team_activity_no_delete
        BEFORE DELETE ON team_activity
        BEGIN
            SELECT RAISE(ABORT, 'team activity is append-only');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS stage_approvals_no_update
        BEFORE UPDATE ON stage_approvals
        BEGIN
            SELECT RAISE(ABORT, 'stage approvals are append-only');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS stage_approvals_no_delete
        BEFORE DELETE ON stage_approvals
        BEGIN
            SELECT RAISE(ABORT, 'stage approvals are append-only');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS script_comments_content_immutable
        BEFORE UPDATE OF workspace_id, project_id, script_id, section_id,
                         author_user_id, body, created_at
        ON script_comments
        BEGIN
            SELECT RAISE(ABORT, 'script comment content is immutable');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS script_comments_no_delete
        BEFORE DELETE ON script_comments
        BEGIN
            SELECT RAISE(ABORT, 'script comments are retained for audit');
        END
        """,
    )
    for statement in statements:
        connection.execute(statement)
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise DatabaseMigrationError(
            "Foreign-key integrity check failed during schema v21 migration: "
            f"{violations!r}"
        )


def _migrate_v21_to_v22(connection: sqlite3.Connection) -> None:
    """Add web production details without altering any existing table."""
    for statement in (
        """
        CREATE TABLE IF NOT EXISTS research_source_details (
            project_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            isbn TEXT,
            reliability TEXT NOT NULL DEFAULT 'unrated' CHECK (
                reliability IN ('unrated', 'high', 'medium', 'low')
            ),
            rationale TEXT,
            assessed_by TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (project_id, source_id),
            FOREIGN KEY (project_id, source_id)
                REFERENCES project_sources(project_id, source_id) ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS visual_asset_details (
            asset_id TEXT PRIMARY KEY,
            folder TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            rights_expires_on TEXT,
            mime_type TEXT,
            size_bytes INTEGER CHECK (size_bytes IS NULL OR size_bytes >= 0),
            duration_ms INTEGER CHECK (duration_ms IS NULL OR duration_ms >= 0),
            width INTEGER,
            height INTEGER,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (asset_id) REFERENCES visual_assets(asset_id) ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS content_plan_versions (
            plan_id TEXT PRIMARY KEY,
            parent_plan_id TEXT,
            version INTEGER NOT NULL CHECK (version >= 1),
            FOREIGN KEY (plan_id) REFERENCES content_plans(plan_id) ON DELETE CASCADE,
            FOREIGN KEY (parent_plan_id)
                REFERENCES content_plans(plan_id) ON DELETE SET NULL
        )
        """,
    ):
        connection.execute(statement)
