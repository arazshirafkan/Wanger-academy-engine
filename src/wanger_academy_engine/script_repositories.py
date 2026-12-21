"""SQLite persistence for plan-backed script drafts and audit events."""

import hashlib
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from wanger_academy_engine.repositories import _datetime_to_text
from wanger_academy_engine.script_models import ScriptDraft, ScriptDraftStatus
from wanger_academy_engine.storage import database_connection, initialize_database


class MissingScriptDraftError(LookupError):
    """A requested script draft does not exist."""


class ScriptDevelopmentRepository:
    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def create_from_approved_plan(self, plan_id: UUID) -> ScriptDraft:
        now = datetime.now(UTC)
        script_id, document_id = uuid4(), uuid4()
        with database_connection(self._database_path, immediate=True) as connection:
            connection.row_factory = sqlite3.Row
            plan = connection.execute(
                "SELECT * FROM content_plans WHERE plan_id = ?",
                (str(plan_id),),
            ).fetchone()
            if plan is None:
                raise LookupError(f"Content plan {plan_id} was not found.")
            if plan["status"] != "approved":
                raise ValueError(
                    "script drafts can only be created from approved plans"
                )
            if plan["language"] not in ("en", "fa"):
                raise ValueError("script development currently supports en and fa")
            chapters = connection.execute(
                """
                SELECT chapter_id, chapter_key, title, summary, position
                FROM plan_chapters
                WHERE plan_id = ?
                ORDER BY position, chapter_id
                """,
                (str(plan_id),),
            ).fetchall()
            if not chapters:
                raise ValueError("an approved plan must contain at least one chapter")

            timestamp = _datetime_to_text(now)
            connection.execute(
                """
                INSERT INTO content_documents (
                    document_id, project_id, title, language, document_type,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'script', ?, ?)
                """,
                (
                    str(document_id),
                    plan["project_id"],
                    plan["title"] + " - Script",
                    plan["language"],
                    timestamp,
                    timestamp,
                ),
            )
            connection.execute(
                """
                INSERT INTO script_drafts (
                    script_id, plan_id, document_id, status, template_version,
                    created_at, updated_at
                ) VALUES (?, ?, ?, 'draft', 'outline-v1', ?, ?)
                """,
                (
                    str(script_id),
                    str(plan_id),
                    str(document_id),
                    timestamp,
                    timestamp,
                ),
            )
            for chapter in chapters:
                section_id = uuid4()
                connection.execute(
                    """
                    INSERT INTO document_sections (
                        section_id, document_id, section_key, title, body,
                        position, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(section_id),
                        str(document_id),
                        chapter["chapter_key"],
                        chapter["title"],
                        "",
                        chapter["position"],
                        timestamp,
                        timestamp,
                    ),
                )
                claims = connection.execute(
                    """
                    SELECT c.claim_id
                    FROM plan_chapter_claims pc
                    JOIN claims c ON c.claim_id = pc.claim_id
                    WHERE pc.chapter_id = ?
                    ORDER BY c.claim_id
                    """,
                    (chapter["chapter_id"],),
                ).fetchall()
                for position, claim in enumerate(claims):
                    connection.execute(
                        """
                        INSERT INTO citations (
                            citation_id, section_id, claim_id, locator, note,
                            position, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(uuid4()),
                            str(section_id),
                            claim["claim_id"],
                            "plan-chapter:" + chapter["chapter_key"],
                            "Claim carried forward from the approved content plan.",
                            position,
                            timestamp,
                        ),
                    )
            connection.execute(
                """
                INSERT INTO script_draft_events (
                    script_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, 'created_from_plan', NULL, 'draft', ?, ?)
                """,
                (
                    str(script_id),
                    "Created from approved plan " + str(plan_id),
                    timestamp,
                ),
            )
        result = self.get(script_id)
        if result is None:
            raise RuntimeError("created script draft could not be reloaded")
        return result

    def get(self, script_id: UUID) -> ScriptDraft | None:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM script_drafts WHERE script_id = ?",
                (str(script_id),),
            ).fetchone()
        return _draft(row) if row else None

    def list_for_project(self, project_id: UUID) -> tuple[ScriptDraft, ...]:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT sd.*
                FROM script_drafts sd
                JOIN content_plans cp ON cp.plan_id = sd.plan_id
                WHERE cp.project_id = ?
                ORDER BY sd.created_at, sd.script_id
                """,
                (str(project_id),),
            ).fetchall()
        return tuple(_draft(row) for row in rows)

    def set_status(
        self,
        script_id: UUID,
        status: ScriptDraftStatus,
        *,
        note: str | None = None,
    ) -> ScriptDraft:
        timestamp = _datetime_to_text(datetime.now(UTC))
        with database_connection(self._database_path, immediate=True) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM script_drafts WHERE script_id = ?",
                (str(script_id),),
            ).fetchone()
            if row is None:
                raise MissingScriptDraftError(
                    f"Script draft {script_id} was not found."
                )
            current = ScriptDraftStatus(row["status"])
            allowed = {
                ScriptDraftStatus.DRAFT: {ScriptDraftStatus.IN_REVIEW},
                ScriptDraftStatus.IN_REVIEW: {
                    ScriptDraftStatus.DRAFT,
                    ScriptDraftStatus.APPROVED,
                },
                ScriptDraftStatus.APPROVED: set(),
            }
            if status not in allowed[current]:
                raise ValueError(
                    "invalid script status transition: "
                    f"{current.value} -> {status.value}"
                )
            if status is ScriptDraftStatus.APPROVED:
                document_id = row["document_id"]
                section_count = connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM document_sections
                    WHERE document_id = ?
                    """,
                    (document_id,),
                ).fetchone()[0]
                empty_sections = connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM document_sections
                    WHERE document_id = ? AND length(trim(body)) = 0
                    """,
                    (document_id,),
                ).fetchone()[0]
                uncited_sections = connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM document_sections ds
                    WHERE ds.document_id = ?
                      AND NOT EXISTS (
                          SELECT 1
                          FROM citations c
                          WHERE c.section_id = ds.section_id
                      )
                    """,
                    (document_id,),
                ).fetchone()[0]
                unsupported = connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM citations c
                    JOIN document_sections s ON s.section_id = c.section_id
                    WHERE s.document_id = ?
                      AND NOT EXISTS (
                          SELECT 1
                          FROM claim_evidence_passages ep
                          WHERE ep.claim_id = c.claim_id
                      )
                    """,
                    (document_id,),
                ).fetchone()[0]
                if not section_count or empty_sections:
                    raise ValueError("all script sections must contain draft text")
                if uncited_sections:
                    raise ValueError(
                        "every script section must retain at least one "
                        "linked claim citation"
                    )
                if unsupported:
                    raise ValueError(
                        "every cited claim must have at least one "
                        "linked evidence passage"
                    )
                generated_reviews = connection.execute(
                    """
                    SELECT latest.section_id, latest.review_status,
                           latest.reviewed_content_sha256
                    FROM script_generation_sections AS latest
                    JOIN script_generations AS generation
                      ON generation.generation_id = latest.generation_id
                    WHERE generation.script_id = ?
                      AND latest.generation_id = (
                        SELECT candidate.generation_id
                        FROM script_generation_sections AS candidate
                        JOIN script_generations AS candidate_generation
                          ON candidate_generation.generation_id = (
                              candidate.generation_id
                          )
                        WHERE candidate.section_id = latest.section_id
                        ORDER BY candidate_generation.created_at DESC,
                                 candidate_generation.generation_id DESC
                        LIMIT 1
                      )
                    """,
                    (str(script_id),),
                ).fetchall()
                section_bodies = {
                    item["section_id"]: item["body"]
                    for item in connection.execute(
                        """
                        SELECT section_id, body FROM document_sections
                        WHERE document_id = ?
                        """,
                        (document_id,),
                    ).fetchall()
                }
                for generated in generated_reviews:
                    body = section_bodies.get(generated["section_id"], "")
                    body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
                    if (
                        generated["review_status"] != "accepted"
                        or generated["reviewed_content_sha256"] != body_hash
                    ):
                        raise ValueError(
                            "every AI-generated section must be accepted in human "
                            "review after its final text is fixed"
                        )
            connection.execute(
                """
                UPDATE script_drafts
                SET status = ?, updated_at = ?
                WHERE script_id = ?
                """,
                (status.value, timestamp, str(script_id)),
            )
            connection.execute(
                """
                INSERT INTO script_draft_events (
                    script_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, 'status_changed', ?, ?, ?, ?)
                """,
                (
                    str(script_id),
                    current.value,
                    status.value,
                    note.strip() if note and note.strip() else None,
                    timestamp,
                ),
            )
        result = self.get(script_id)
        if result is None:
            raise MissingScriptDraftError(f"Script draft {script_id} was not found.")
        return result

    def history(self, script_id: UUID) -> tuple[dict[str, object], ...]:
        with database_connection(self._database_path) as connection:
            rows = connection.execute(
                """
                SELECT event_type, from_status, to_status, note, occurred_at
                FROM script_draft_events
                WHERE script_id = ?
                ORDER BY event_id
                """,
                (str(script_id),),
            ).fetchall()
        return tuple(
            {
                "event_type": row[0],
                "from_status": row[1],
                "to_status": row[2],
                "note": row[3],
                "occurred_at": row[4],
            }
            for row in rows
        )


def _draft(row: sqlite3.Row) -> ScriptDraft:
    return ScriptDraft(
        script_id=UUID(row["script_id"]),
        plan_id=UUID(row["plan_id"]),
        document_id=UUID(row["document_id"]),
        status=ScriptDraftStatus(row["status"]),
        template_version=row["template_version"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )
