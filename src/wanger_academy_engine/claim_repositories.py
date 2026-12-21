"""SQLite persistence for claims, evidence, and project-claim associations."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.claim_models import (
    Claim,
    ClaimEvidence,
    EvidenceRelationship,
    ProjectClaim,
)
from wanger_academy_engine.repositories import _datetime_to_text
from wanger_academy_engine.storage import database_connection, initialize_database


class InvalidStoredClaimError(ValueError):
    """Raised when persisted claim data cannot be reconstructed safely."""


class MissingClaimError(LookupError):
    """Raised when a requested claim does not exist."""


class MissingClaimSourceError(LookupError):
    """Raised when a requested evidence source does not exist."""


class MissingClaimProjectError(LookupError):
    """Raised when a requested project does not exist."""


class ClaimRepository:
    """Persist reusable claims and their source/project relationships."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def save(self, claim: Claim) -> None:
        if not isinstance(claim, Claim):
            raise TypeError("claim must be a Claim")
        values = (
            str(claim.claim_id),
            claim.statement,
            claim.context,
            _datetime_to_text(claim.created_at),
            _datetime_to_text(claim.updated_at),
        )
        with database_connection(self._database_path) as connection:
            connection.execute(
                """
                INSERT INTO claims (
                    claim_id, statement, context, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(claim_id) DO UPDATE SET
                    statement = excluded.statement,
                    context = excluded.context,
                    updated_at = excluded.updated_at
                """,
                values,
            )

    def get(self, claim_id: UUID) -> Claim | None:
        if not isinstance(claim_id, UUID):
            raise TypeError("claim_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM claims WHERE claim_id = ?",
                (str(claim_id),),
            ).fetchone()
        return _claim_from_row(row) if row is not None else None

    def search(
        self, query: str = "", *, limit: int = 50, offset: int = 0
    ) -> tuple[Claim, ...]:
        if not isinstance(query, str):
            raise TypeError("query must be a string")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        if type(offset) is not int or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        where = ""
        parameters: list[object] = []
        if query.strip():
            where = (
                "WHERE statement LIKE ? COLLATE NOCASE "
                "OR COALESCE(context, '') LIKE ? COLLATE NOCASE"
            )
            pattern = f"%{query.strip()}%"
            parameters.extend((pattern, pattern))
        parameters.extend((limit, offset))
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"""
                SELECT * FROM claims {where}
                ORDER BY statement COLLATE NOCASE, claim_id
                LIMIT ? OFFSET ?
                """,
                parameters,
            ).fetchall()
        return tuple(_claim_from_row(row) for row in rows)

    def attach_evidence(
        self,
        claim_id: UUID,
        source_id: UUID,
        *,
        relationship: EvidenceRelationship,
        location: str | None = None,
        notes: str | None = None,
        added_at: datetime | None = None,
    ) -> ClaimEvidence:
        evidence = ClaimEvidence(
            claim_id=claim_id,
            source_id=source_id,
            relationship=relationship,
            location=location,
            notes=notes,
            added_at=added_at or datetime.now(UTC),
        )
        with database_connection(self._database_path) as connection:
            claim_exists = connection.execute(
                "SELECT 1 FROM claims WHERE claim_id = ?",
                (str(claim_id),),
            ).fetchone()
            if claim_exists is None:
                raise MissingClaimError(f"Claim {claim_id} was not found.")
            source_exists = connection.execute(
                "SELECT 1 FROM research_sources WHERE source_id = ?",
                (str(source_id),),
            ).fetchone()
            if source_exists is None:
                raise MissingClaimSourceError(
                    f"Research source {source_id} was not found."
                )
            connection.execute(
                """
                INSERT INTO claim_evidence (
                    claim_id, source_id, relationship, location, notes, added_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(claim_id, source_id) DO UPDATE SET
                    relationship = excluded.relationship,
                    location = excluded.location,
                    notes = excluded.notes
                """,
                (
                    str(claim_id),
                    str(source_id),
                    relationship.value,
                    evidence.location,
                    evidence.notes,
                    _datetime_to_text(evidence.added_at),
                ),
            )
            row = connection.execute(
                """
                SELECT added_at FROM claim_evidence
                WHERE claim_id = ? AND source_id = ?
                """,
                (str(claim_id), str(source_id)),
            ).fetchone()
        return ClaimEvidence(
            claim_id=claim_id,
            source_id=source_id,
            relationship=relationship,
            location=evidence.location,
            notes=evidence.notes,
            added_at=datetime.fromisoformat(row[0]),
        )

    def detach_evidence(self, claim_id: UUID, source_id: UUID) -> bool:
        if not isinstance(claim_id, UUID) or not isinstance(source_id, UUID):
            raise TypeError("claim_id and source_id must be UUID values")
        with database_connection(self._database_path) as connection:
            cursor = connection.execute(
                """
                DELETE FROM claim_evidence
                WHERE claim_id = ? AND source_id = ?
                """,
                (str(claim_id), str(source_id)),
            )
        return cursor.rowcount > 0

    def list_evidence(self, claim_id: UUID) -> tuple[ClaimEvidence, ...]:
        if not isinstance(claim_id, UUID):
            raise TypeError("claim_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT claim_id, source_id, relationship, location, notes, added_at
                FROM claim_evidence
                WHERE claim_id = ?
                ORDER BY added_at ASC, source_id ASC
                """,
                (str(claim_id),),
            ).fetchall()
        return tuple(_evidence_from_row(row) for row in rows)

    def attach_to_project(
        self,
        project_id: UUID,
        claim_id: UUID,
        *,
        notes: str | None = None,
        added_at: datetime | None = None,
    ) -> ProjectClaim:
        association = ProjectClaim(
            project_id=project_id,
            claim_id=claim_id,
            notes=notes,
            added_at=added_at or datetime.now(UTC),
        )
        with database_connection(self._database_path) as connection:
            project_exists = connection.execute(
                "SELECT 1 FROM projects WHERE project_id = ?",
                (str(project_id),),
            ).fetchone()
            if project_exists is None:
                raise MissingClaimProjectError(
                    f"Project {project_id} was not found."
                )
            claim_exists = connection.execute(
                "SELECT 1 FROM claims WHERE claim_id = ?",
                (str(claim_id),),
            ).fetchone()
            if claim_exists is None:
                raise MissingClaimError(f"Claim {claim_id} was not found.")
            connection.execute(
                """
                INSERT INTO project_claims (
                    project_id, claim_id, notes, added_at
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(project_id, claim_id) DO UPDATE SET
                    notes = excluded.notes
                """,
                (
                    str(project_id),
                    str(claim_id),
                    association.notes,
                    _datetime_to_text(association.added_at),
                ),
            )
            row = connection.execute(
                """
                SELECT added_at FROM project_claims
                WHERE project_id = ? AND claim_id = ?
                """,
                (str(project_id), str(claim_id)),
            ).fetchone()
        return ProjectClaim(
            project_id,
            claim_id,
            association.notes,
            datetime.fromisoformat(row[0]),
        )

    def detach_from_project(self, project_id: UUID, claim_id: UUID) -> bool:
        if not isinstance(project_id, UUID) or not isinstance(claim_id, UUID):
            raise TypeError("project_id and claim_id must be UUID values")
        with database_connection(self._database_path) as connection:
            cursor = connection.execute(
                """
                DELETE FROM project_claims
                WHERE project_id = ? AND claim_id = ?
                """,
                (str(project_id), str(claim_id)),
            )
        return cursor.rowcount > 0

    def list_for_project(self, project_id: UUID) -> tuple[ProjectClaim, ...]:
        if not isinstance(project_id, UUID):
            raise TypeError("project_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT project_id, claim_id, notes, added_at
                FROM project_claims
                WHERE project_id = ?
                ORDER BY added_at ASC, claim_id ASC
                """,
                (str(project_id),),
            ).fetchall()
        return tuple(_project_claim_from_row(row) for row in rows)


def _claim_from_row(row: sqlite3.Row) -> Claim:
    try:
        return Claim(
            claim_id=UUID(row["claim_id"]),
            statement=row["statement"],
            context=row["context"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise InvalidStoredClaimError(f"Invalid stored claim: {exc}") from exc


def _evidence_from_row(row: sqlite3.Row) -> ClaimEvidence:
    try:
        return ClaimEvidence(
            claim_id=UUID(row["claim_id"]),
            source_id=UUID(row["source_id"]),
            relationship=EvidenceRelationship(row["relationship"]),
            location=row["location"],
            notes=row["notes"],
            added_at=datetime.fromisoformat(row["added_at"]),
        )
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise InvalidStoredClaimError(
            f"Invalid stored claim evidence: {exc}"
        ) from exc


def _project_claim_from_row(row: sqlite3.Row) -> ProjectClaim:
    try:
        return ProjectClaim(
            project_id=UUID(row["project_id"]),
            claim_id=UUID(row["claim_id"]),
            notes=row["notes"],
            added_at=datetime.fromisoformat(row["added_at"]),
        )
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise InvalidStoredClaimError(
            f"Invalid stored project-claim association: {exc}"
        ) from exc
