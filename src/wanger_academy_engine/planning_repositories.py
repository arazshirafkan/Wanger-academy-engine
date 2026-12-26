"""SQLite persistence for content plans, objectives, chapters, and traceability."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.planning_models import (
    ContentPlan,
    ContentPlanStatus,
    LearningObjective,
    PlanChapter,
)
from wanger_academy_engine.repositories import _datetime_to_text
from wanger_academy_engine.storage import database_connection, initialize_database


class MissingContentPlanError(LookupError):
    """Raised when a content plan does not exist."""


class ContentPlanningRepository:
    """Persist plans and their educational structure."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def create_plan(self, plan: ContentPlan) -> ContentPlan:
        with database_connection(self._database_path, immediate=True) as connection:
            if (
                connection.execute(
                    "SELECT 1 FROM projects WHERE project_id = ?",
                    (str(plan.project_id),),
                ).fetchone()
                is None
            ):
                raise LookupError(f"Project {plan.project_id} was not found.")
            connection.execute(
                """INSERT INTO content_plans (
                    plan_id, project_id, title, audience_profile, prior_knowledge,
                    scope_in, scope_out, language, target_duration_minutes, status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(plan.plan_id),
                    str(plan.project_id),
                    plan.title,
                    plan.audience_profile,
                    plan.prior_knowledge,
                    plan.scope_in,
                    plan.scope_out,
                    plan.language,
                    plan.target_duration_minutes,
                    plan.status.value,
                    _datetime_to_text(plan.created_at),
                    _datetime_to_text(plan.updated_at),
                ),
            )
        return plan

    def get_plan(self, plan_id: UUID) -> ContentPlan | None:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM content_plans WHERE plan_id = ?",
                (str(plan_id),),
            ).fetchone()
        return _plan_from_row(row) if row else None

    def list_plans(self, project_id: UUID) -> tuple[ContentPlan, ...]:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """SELECT * FROM content_plans WHERE project_id = ?
                ORDER BY created_at, plan_id""",
                (str(project_id),),
            ).fetchall()
        return tuple(_plan_from_row(row) for row in rows)

    def update_status(self, plan_id: UUID, status: ContentPlanStatus) -> ContentPlan:
        existing = self.get_plan(plan_id)
        if existing is None:
            raise MissingContentPlanError(f"Content plan {plan_id} was not found.")
        updated_at = max(datetime.now(UTC), existing.updated_at)
        with database_connection(self._database_path, immediate=True) as connection:
            connection.execute(
                """UPDATE content_plans SET status = ?, updated_at = ?
                WHERE plan_id = ?""",
                (status.value, _datetime_to_text(updated_at), str(plan_id)),
            )
        updated = self.get_plan(plan_id)
        if updated is None:
            raise MissingContentPlanError(f"Content plan {plan_id} was not found.")
        return updated

    def add_objective(self, objective: LearningObjective) -> LearningObjective:
        with database_connection(self._database_path, immediate=True) as connection:
            _require_plan(connection, objective.plan_id)
            connection.execute(
                """INSERT INTO plan_learning_objectives
                (objective_id, plan_id, statement, position) VALUES (?, ?, ?, ?)""",
                (
                    str(objective.objective_id),
                    str(objective.plan_id),
                    objective.statement,
                    objective.position,
                ),
            )
        return objective

    def list_objectives(self, plan_id: UUID) -> tuple[LearningObjective, ...]:
        with database_connection(self._database_path) as connection:
            rows = connection.execute(
                """SELECT objective_id, plan_id, statement, position
                FROM plan_learning_objectives WHERE plan_id = ?
                ORDER BY position, objective_id""",
                (str(plan_id),),
            ).fetchall()
        return tuple(
            LearningObjective(
                plan_id=UUID(row[1]),
                statement=row[2],
                objective_id=UUID(row[0]),
                position=row[3],
            )
            for row in rows
        )

    def add_chapter(self, chapter: PlanChapter) -> PlanChapter:
        with database_connection(self._database_path, immediate=True) as connection:
            _require_plan(connection, chapter.plan_id)
            connection.execute(
                """INSERT INTO plan_chapters
                (chapter_id, plan_id, chapter_key, title, summary, position,
                 estimated_minutes) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(chapter.chapter_id),
                    str(chapter.plan_id),
                    chapter.chapter_key,
                    chapter.title,
                    chapter.summary,
                    chapter.position,
                    chapter.estimated_minutes,
                ),
            )
        return chapter

    def list_chapters(self, plan_id: UUID) -> tuple[PlanChapter, ...]:
        with database_connection(self._database_path) as connection:
            rows = connection.execute(
                """SELECT chapter_id, plan_id, chapter_key, title, summary,
                position, estimated_minutes FROM plan_chapters WHERE plan_id = ?
                ORDER BY position, chapter_id""",
                (str(plan_id),),
            ).fetchall()
        return tuple(
            PlanChapter(
                plan_id=UUID(row[1]),
                chapter_key=row[2],
                title=row[3],
                summary=row[4],
                position=row[5],
                estimated_minutes=row[6],
                chapter_id=UUID(row[0]),
            )
            for row in rows
        )

    def link_chapter_claim(self, chapter_id: UUID, claim_id: UUID) -> None:
        with database_connection(self._database_path, immediate=True) as connection:
            if (
                connection.execute(
                    "SELECT 1 FROM plan_chapters WHERE chapter_id = ?",
                    (str(chapter_id),),
                ).fetchone()
                is None
            ):
                raise LookupError(f"Chapter {chapter_id} was not found.")
            if (
                connection.execute(
                    "SELECT 1 FROM claims WHERE claim_id = ?", (str(claim_id),)
                ).fetchone()
                is None
            ):
                raise LookupError(f"Claim {claim_id} was not found.")
            connection.execute(
                """INSERT INTO plan_chapter_claims (chapter_id, claim_id)
                VALUES (?, ?) ON CONFLICT(chapter_id, claim_id) DO NOTHING""",
                (str(chapter_id), str(claim_id)),
            )

    def chapter_coverage(self, plan_id: UUID) -> tuple[dict[str, object], ...]:
        """Return evidence counts as review signals, never truth scores."""
        with database_connection(self._database_path) as connection:
            rows = connection.execute(
                """SELECT ch.chapter_id, ch.chapter_key, ch.title,
                COUNT(DISTINCT cc.claim_id) AS claim_count,
                COUNT(DISTINCT CASE WHEN ep.evidence_id IS NOT NULL
                    THEN cc.claim_id END) AS evidenced_claim_count,
                COUNT(DISTINCT CASE WHEN ep.relationship = 'contradicts'
                    THEN cc.claim_id END) AS disputed_claim_count
                FROM plan_chapters ch
                LEFT JOIN plan_chapter_claims cc ON cc.chapter_id = ch.chapter_id
                LEFT JOIN claim_evidence_passages ep ON ep.claim_id = cc.claim_id
                WHERE ch.plan_id = ?
                GROUP BY ch.chapter_id, ch.chapter_key, ch.title
                ORDER BY ch.position, ch.chapter_id""",
                (str(plan_id),),
            ).fetchall()
        return tuple(
            {
                "chapter_id": UUID(row[0]),
                "chapter_key": row[1],
                "title": row[2],
                "claim_count": row[3],
                "evidenced_claim_count": row[4],
                "disputed_claim_count": row[5],
            }
            for row in rows
        )

    def estimated_duration(self, plan_id: UUID) -> int:
        with database_connection(self._database_path) as connection:
            row = connection.execute(
                """SELECT COALESCE(SUM(estimated_minutes), 0)
                FROM plan_chapters WHERE plan_id = ?""",
                (str(plan_id),),
            ).fetchone()
        return int(row[0])


def _require_plan(connection: sqlite3.Connection, plan_id: UUID) -> None:
    if (
        connection.execute(
            "SELECT 1 FROM content_plans WHERE plan_id = ?", (str(plan_id),)
        ).fetchone()
        is None
    ):
        raise MissingContentPlanError(f"Content plan {plan_id} was not found.")


def _plan_from_row(row: sqlite3.Row) -> ContentPlan:
    return ContentPlan(
        plan_id=UUID(row["plan_id"]),
        project_id=UUID(row["project_id"]),
        title=row["title"],
        audience_profile=row["audience_profile"],
        prior_knowledge=row["prior_knowledge"],
        scope_in=row["scope_in"],
        scope_out=row["scope_out"],
        language=row["language"],
        target_duration_minutes=row["target_duration_minutes"],
        status=ContentPlanStatus(row["status"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )
