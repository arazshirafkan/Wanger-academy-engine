"""SQLite persistence for claims, evidence, and project-claim associations."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.claim_models import (
    Claim,
    EvidencePassage,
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


_UNSET = object()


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
        with database_connection(self._database_path, immediate=True) as connection:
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

    def add_evidence_passage(
        self,
        claim_id: UUID,
        source_id: UUID,
        *,
        relationship: EvidenceRelationship,
        location: str = "",
        excerpt_text: str | None = None,
        notes: str | None = None,
        added_at: datetime | None = None,
    ) -> EvidencePassage:
        timestamp = added_at or datetime.now(UTC)
        passage = EvidencePassage(
            claim_id=claim_id,
            source_id=source_id,
            relationship=relationship,
            location=location,
            excerpt_text=excerpt_text,
            notes=notes,
            added_at=timestamp,
            updated_at=timestamp,
        )
        with database_connection(self._database_path, immediate=True) as connection:
            if (
                connection.execute(
                    "SELECT 1 FROM claims WHERE claim_id = ?", (str(claim_id),)
                ).fetchone()
                is None
            ):
                raise MissingClaimError(f"Claim {claim_id} was not found.")
            if (
                connection.execute(
                    "SELECT 1 FROM research_sources WHERE source_id = ?",
                    (str(source_id),),
                ).fetchone()
                is None
            ):
                raise MissingClaimSourceError(
                    f"Research source {source_id} was not found."
                )
            connection.execute(
                """
                INSERT INTO claim_evidence_passages (
                    evidence_id, claim_id, source_id, relationship, location,
                    excerpt_text, notes, added_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(passage.evidence_id),
                    str(claim_id),
                    str(source_id),
                    relationship.value,
                    passage.location,
                    passage.excerpt_text,
                    passage.notes,
                    _datetime_to_text(passage.added_at),
                    _datetime_to_text(passage.updated_at),
                ),
            )
        return passage

    def get_evidence_passage(self, evidence_id: UUID) -> EvidencePassage | None:
        if not isinstance(evidence_id, UUID):
            raise TypeError("evidence_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM claim_evidence_passages WHERE evidence_id = ?",
                (str(evidence_id),),
            ).fetchone()
        return _evidence_from_row(row) if row is not None else None

    def update_evidence_passage(
        self,
        evidence_id: UUID,
        *,
        relationship: EvidenceRelationship | object = _UNSET,
        location: str | None | object = _UNSET,
        excerpt_text: str | None | object = _UNSET,
        notes: str | None | object = _UNSET,
    ) -> EvidencePassage:
        existing = self.get_evidence_passage(evidence_id)
        if existing is None:
            raise LookupError(f"Evidence passage {evidence_id} was not found.")
        next_relationship = (
            existing.relationship if relationship is _UNSET else relationship
        )
        if not isinstance(next_relationship, EvidenceRelationship):
            raise TypeError("relationship must be an EvidenceRelationship")
        next_location = existing.location if location is _UNSET else location
        if next_location is None:
            next_location = ""
        if not isinstance(next_location, str):
            raise TypeError("location must be a string or None")
        next_excerpt = existing.excerpt_text if excerpt_text is _UNSET else excerpt_text
        next_notes = existing.notes if notes is _UNSET else notes
        updated_at = max(
            datetime.now(UTC),
            existing.updated_at + timedelta(microseconds=1),
        )
        updated = EvidencePassage(
            evidence_id=existing.evidence_id,
            claim_id=existing.claim_id,
            source_id=existing.source_id,
            relationship=next_relationship,
            location=next_location,
            excerpt_text=next_excerpt,
            notes=next_notes,
            added_at=existing.added_at,
            updated_at=updated_at,
        )
        with database_connection(self._database_path, immediate=True) as connection:
            cursor = connection.execute(
                """
                UPDATE claim_evidence_passages
                SET relationship = ?, location = ?, excerpt_text = ?, notes = ?,
                    updated_at = ?
                WHERE evidence_id = ?
                """,
                (
                    updated.relationship.value,
                    updated.location,
                    updated.excerpt_text,
                    updated.notes,
                    _datetime_to_text(updated.updated_at),
                    str(evidence_id),
                ),
            )
            if cursor.rowcount != 1:
                raise LookupError(f"Evidence passage {evidence_id} was not found.")
        return updated

    def detach_evidence_passage(self, evidence_id: UUID) -> bool:
        if not isinstance(evidence_id, UUID):
            raise TypeError("evidence_id must be a UUID")
        with database_connection(self._database_path, immediate=True) as connection:
            cursor = connection.execute(
                "DELETE FROM claim_evidence_passages WHERE evidence_id = ?",
                (str(evidence_id),),
            )
        return cursor.rowcount > 0

    def list_evidence_passages(
        self,
        claim_id: UUID,
        *,
        relationship: EvidenceRelationship | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[EvidencePassage, ...]:
        if not isinstance(claim_id, UUID):
            raise TypeError("claim_id must be a UUID")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        if type(offset) is not int or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if relationship is not None and not isinstance(
            relationship, EvidenceRelationship
        ):
            raise TypeError("relationship must be an EvidenceRelationship or None")
        where = "claim_id = ?"
        parameters: list[object] = [str(claim_id)]
        if relationship is not None:
            where += " AND relationship = ?"
            parameters.append(relationship.value)
        parameters.extend((limit, offset))
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"""
                SELECT * FROM claim_evidence_passages
                WHERE {where}
                ORDER BY added_at ASC, evidence_id ASC
                LIMIT ? OFFSET ?
                """,
                parameters,
            ).fetchall()
        return tuple(_evidence_from_row(row) for row in rows)

    def list_evidence_passages_for_source(
        self, source_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> tuple[EvidencePassage, ...]:
        if not isinstance(source_id, UUID):
            raise TypeError("source_id must be a UUID")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        if type(offset) is not int or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT * FROM claim_evidence_passages
                WHERE source_id = ?
                ORDER BY added_at ASC, evidence_id ASC
                LIMIT ? OFFSET ?
                """,
                (str(source_id), limit, offset),
            ).fetchall()
        return tuple(_evidence_from_row(row) for row in rows)

    # Compatibility wrappers. New callers should use passage-specific methods.
    def attach_evidence(
        self, claim_id: UUID, source_id: UUID, **kwargs
    ) -> EvidencePassage:
        return self.add_evidence_passage(claim_id, source_id, **kwargs)

    def detach_evidence(self, claim_id: UUID, source_id: UUID) -> bool:
        raise ValueError(
            "Pair-based evidence deletion is ambiguous; "
            "use detach_evidence_passage(evidence_id)."
        )

    def list_evidence(self, claim_id: UUID) -> tuple[EvidencePassage, ...]:
        passages = []
        offset = 0
        while True:
            batch = self.list_evidence_passages(claim_id, limit=500, offset=offset)
            passages.extend(batch)
            if len(batch) < 500:
                break
            offset += len(batch)
        return tuple(passages)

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
        with database_connection(self._database_path, immediate=True) as connection:
            project_exists = connection.execute(
                "SELECT 1 FROM projects WHERE project_id = ?",
                (str(project_id),),
            ).fetchone()
            if project_exists is None:
                raise MissingClaimProjectError(f"Project {project_id} was not found.")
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
        with database_connection(self._database_path, immediate=True) as connection:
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


def _evidence_from_row(row: sqlite3.Row) -> EvidencePassage:
    try:
        return EvidencePassage(
            evidence_id=UUID(row["evidence_id"]),
            claim_id=UUID(row["claim_id"]),
            source_id=UUID(row["source_id"]),
            relationship=EvidenceRelationship(row["relationship"]),
            location=row["location"],
            excerpt_text=row["excerpt_text"],
            notes=row["notes"],
            added_at=datetime.fromisoformat(row["added_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise InvalidStoredClaimError(f"Invalid stored claim evidence: {exc}") from exc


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
