"""SQLite persistence for research-intake provenance and review state."""

import sqlite3
from datetime import datetime
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.research_intake_models import (
    ExtractionStatus,
    ResearchIntake,
    ResearchIntakeKind,
    ResearchReviewStatus,
)
from wanger_academy_engine.storage import database_connection, initialize_database


class ResearchIntakeRepository:
    """Persist intake provenance independently from source catalogue metadata."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def get_by_input(
        self, kind: ResearchIntakeKind, input_key: str
    ) -> ResearchIntake | None:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM research_intakes WHERE intake_kind = ? "
                "AND input_key = ?",
                (kind.value, input_key),
            ).fetchone()
        return _intake_from_row(row) if row is not None else None

    def get(self, intake_id: UUID) -> ResearchIntake | None:
        if not isinstance(intake_id, UUID):
            raise TypeError("intake_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM research_intakes WHERE intake_id = ?",
                (str(intake_id),),
            ).fetchone()
        return _intake_from_row(row) if row is not None else None

    def save(self, intake: ResearchIntake) -> ResearchIntake:
        if not isinstance(intake, ResearchIntake):
            raise TypeError("intake must be a ResearchIntake")
        with database_connection(self._database_path, immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO research_intakes (
                    intake_id, source_id, intake_kind, input_key, submitted_value,
                    provider, retrieved_at, review_status, reviewed_at,
                    original_filename, sha256, file_path, extracted_text_path,
                    page_count, extraction_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(intake_kind, input_key) DO NOTHING
                """,
                (
                    str(intake.intake_id),
                    str(intake.source_id),
                    intake.kind.value,
                    intake.input_key,
                    intake.submitted_value,
                    intake.provider,
                    intake.retrieved_at.isoformat(),
                    intake.review_status.value,
                    intake.reviewed_at.isoformat() if intake.reviewed_at else None,
                    intake.original_filename,
                    intake.sha256,
                    intake.file_path,
                    intake.extracted_text_path,
                    intake.page_count,
                    intake.extraction_status.value,
                    intake.created_at.isoformat(),
                ),
            )
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM research_intakes WHERE intake_kind = ? "
                "AND input_key = ?",
                (intake.kind.value, intake.input_key),
            ).fetchone()
        if row is None:
            raise RuntimeError("research intake was not persisted")
        return _intake_from_row(row)

    def review(
        self, intake_id: UUID, decision: ResearchReviewStatus, reviewed_at: datetime
    ) -> ResearchIntake | None:
        if not isinstance(intake_id, UUID):
            raise TypeError("intake_id must be a UUID")
        if decision is ResearchReviewStatus.PENDING:
            raise ValueError("review decision must be accepted or rejected")
        if not isinstance(decision, ResearchReviewStatus):
            raise TypeError("decision must be a ResearchReviewStatus")
        if not isinstance(reviewed_at, datetime) or reviewed_at.tzinfo is None:
            raise ValueError("reviewed_at must be timezone-aware")
        with database_connection(self._database_path, immediate=True) as connection:
            connection.execute(
                """
                UPDATE research_intakes
                SET review_status = ?, reviewed_at = ?
                WHERE intake_id = ?
                """,
                (decision.value, reviewed_at.isoformat(), str(intake_id)),
            )
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM research_intakes WHERE intake_id = ?",
                (str(intake_id),),
            ).fetchone()
        return _intake_from_row(row) if row is not None else None

    def list_intakes(
        self,
        *,
        review_status: ResearchReviewStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[ResearchIntake, ...]:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        if type(offset) is not int or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        where = ""
        parameters: list[object] = []
        if review_status is not None:
            where = " WHERE review_status = ?"
            parameters.append(review_status.value)
        parameters.extend((limit, offset))
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"SELECT * FROM research_intakes{where} "
                "ORDER BY retrieved_at DESC, intake_id ASC LIMIT ? OFFSET ?",
                parameters,
            ).fetchall()
        return tuple(_intake_from_row(row) for row in rows)


def _intake_from_row(row: sqlite3.Row) -> ResearchIntake:
    try:
        return ResearchIntake(
            intake_id=UUID(row["intake_id"]),
            source_id=UUID(row["source_id"]),
            kind=ResearchIntakeKind(row["intake_kind"]),
            input_key=row["input_key"],
            submitted_value=row["submitted_value"],
            provider=row["provider"],
            retrieved_at=datetime.fromisoformat(row["retrieved_at"]),
            review_status=ResearchReviewStatus(row["review_status"]),
            reviewed_at=(
                datetime.fromisoformat(row["reviewed_at"])
                if row["reviewed_at"]
                else None
            ),
            original_filename=row["original_filename"],
            sha256=row["sha256"],
            file_path=row["file_path"],
            extracted_text_path=row["extracted_text_path"],
            page_count=row["page_count"],
            extraction_status=ExtractionStatus(row["extraction_status"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid stored research intake: {exc}") from exc
