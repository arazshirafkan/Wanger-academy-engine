"""Persistence for AI script-generation provenance and editorial review."""

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from wanger_academy_engine.repositories import _datetime_to_text
from wanger_academy_engine.storage import database_connection, initialize_database


@dataclass(frozen=True, slots=True)
class GeneratedSectionRecord:
    section_id: UUID
    system_prompt: str
    user_prompt: str
    generated_text: str
    expected_body_sha256: str
    provider_request_id: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


class ScriptGenerationRepository:
    """Persist provider metadata, exact prompts, outputs, and review decisions."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def save_generation(
        self,
        *,
        script_id: UUID,
        document_id: UUID,
        plan_id: UUID,
        provider_id: str,
        model_id: str,
        endpoint_url: str,
        prompt_version: str,
        plan_snapshot: dict[str, object],
        outputs: tuple[GeneratedSectionRecord, ...],
    ) -> UUID:
        if not outputs:
            raise ValueError("a generation must contain at least one section")
        for name, value in (
            ("provider_id", provider_id),
            ("model_id", model_id),
            ("endpoint_url", endpoint_url),
            ("prompt_version", prompt_version),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must not be empty")
        if not all(isinstance(item, GeneratedSectionRecord) for item in outputs):
            raise TypeError("outputs must contain GeneratedSectionRecord values")

        generation_id = uuid4()
        now = datetime.now(UTC)
        timestamp = _datetime_to_text(now)
        snapshot_json = json.dumps(
            plan_snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        input_values = [item.input_tokens for item in outputs]
        output_values = [item.output_tokens for item in outputs]
        total_input = (
            sum(input_values)
            if all(value is not None for value in input_values)
            else None
        )
        total_output = (
            sum(output_values)
            if all(value is not None for value in output_values)
            else None
        )

        with database_connection(self._database_path, immediate=True) as connection:
            connection.row_factory = sqlite3.Row
            script = connection.execute(
                """
                SELECT sd.status, sd.plan_id, sd.document_id,
                       document.document_type, document.project_id,
                       document.language, plan.project_id AS plan_project_id,
                       plan.language AS plan_language, plan.status AS plan_status
                FROM script_drafts AS sd
                JOIN content_documents AS document
                  ON document.document_id = sd.document_id
                JOIN content_plans AS plan ON plan.plan_id = sd.plan_id
                WHERE sd.script_id = ?
                """,
                (str(script_id),),
            ).fetchone()
            if script is None:
                raise LookupError(f"Script draft {script_id} was not found.")
            if script["status"] != "draft":
                raise ValueError(
                    "AI generation is allowed only while the script is a draft"
                )
            if script["document_id"] != str(document_id):
                raise ValueError(
                    "document does not belong to the supplied script draft"
                )
            if script["plan_id"] != str(plan_id) or script["plan_status"] != "approved":
                raise ValueError("source content plan must remain approved")
            if script["document_type"] != "script":
                raise ValueError("AI generation is allowed only for script documents")
            if (
                script["project_id"] != script["plan_project_id"]
                or script["language"] != script["plan_language"]
            ):
                raise ValueError(
                    "script project and language must match its source plan"
                )

            section_rows = connection.execute(
                """
                SELECT section_id, body FROM document_sections
                WHERE document_id = ?
                """,
                (str(document_id),),
            ).fetchall()
            current_bodies = {row["section_id"]: row["body"] for row in section_rows}
            expected_ids = set(current_bodies)
            output_ids = {str(item.section_id) for item in outputs}
            if output_ids != expected_ids or len(outputs) != len(output_ids):
                raise ValueError(
                    "generation outputs must cover every script section exactly once"
                )
            for item in outputs:
                current_hash = hashlib.sha256(
                    current_bodies[str(item.section_id)].encode("utf-8")
                ).hexdigest()
                if current_hash != item.expected_body_sha256:
                    raise ValueError(
                        f"section {item.section_id} changed during generation"
                    )
                if not item.generated_text.strip():
                    raise ValueError("generated text must not be empty")

            connection.execute(
                """
                INSERT INTO script_generations (
                    generation_id, script_id, document_id, plan_id, provider_id,
                    model_id, endpoint_url, prompt_version, plan_snapshot_json,
                    input_tokens, output_tokens, created_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(generation_id),
                    str(script_id),
                    str(document_id),
                    str(plan_id),
                    provider_id.strip(),
                    model_id.strip(),
                    endpoint_url,
                    prompt_version,
                    snapshot_json,
                    total_input,
                    total_output,
                    timestamp,
                    timestamp,
                ),
            )
            for item in outputs:
                prompt_hash = hashlib.sha256(
                    (item.system_prompt + "\0" + item.user_prompt).encode("utf-8")
                ).hexdigest()
                output_hash = hashlib.sha256(
                    item.generated_text.encode("utf-8")
                ).hexdigest()
                connection.execute(
                    """
                    INSERT INTO script_generation_sections (
                        generation_id, section_id, system_prompt, user_prompt,
                        prompt_sha256, generated_text, output_sha256,
                        provider_request_id, input_tokens, output_tokens,
                        review_status, reviewed_at, review_note,
                        reviewed_content_sha256
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, NULL)
                    """,
                    (
                        str(generation_id),
                        str(item.section_id),
                        item.system_prompt,
                        item.user_prompt,
                        prompt_hash,
                        item.generated_text,
                        output_hash,
                        item.provider_request_id,
                        item.input_tokens,
                        item.output_tokens,
                    ),
                )
                connection.execute(
                    """
                    UPDATE document_sections
                    SET body = ?, updated_at = ?
                    WHERE section_id = ? AND document_id = ?
                    """,
                    (
                        item.generated_text,
                        timestamp,
                        str(item.section_id),
                        str(document_id),
                    ),
                )
            connection.execute(
                """
                INSERT INTO script_draft_events (
                    script_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, 'ai_generation_completed', 'draft', 'draft', ?, ?)
                """,
                (
                    str(script_id),
                    (
                        f"AI generation {generation_id} created "
                        f"{len(outputs)} section drafts."
                    ),
                    timestamp,
                ),
            )
        return generation_id

    def review_section(
        self, section_id: UUID, *, decision: str, note: str | None = None
    ) -> str:
        if decision not in {"accepted", "rejected"}:
            raise ValueError("decision must be 'accepted' or 'rejected'")
        if note is not None:
            if not isinstance(note, str):
                raise TypeError("note must be a string or None")
            note = note.strip() or None
        timestamp = _datetime_to_text(datetime.now(UTC))
        with database_connection(self._database_path, immediate=True) as connection:
            row = connection.execute(
                """
                SELECT section.body, script.script_id, script.status
                FROM document_sections AS section
                JOIN script_drafts AS script
                  ON script.document_id = section.document_id
                WHERE section.section_id = ?
                """,
                (str(section_id),),
            ).fetchone()
            if row is None:
                raise LookupError(f"Section {section_id} was not found.")
            if row[2] != "in_review":
                raise ValueError(
                    "AI section decisions can be recorded only while the script "
                    "is in review"
                )
            latest = connection.execute(
                """
                SELECT generated.generation_id
                FROM script_generation_sections AS generated
                JOIN script_generations AS generation
                  ON generation.generation_id = generated.generation_id
                WHERE generated.section_id = ?
                ORDER BY generation.created_at DESC, generation.generation_id DESC
                LIMIT 1
                """,
                (str(section_id),),
            ).fetchone()
            if latest is None:
                raise LookupError(
                    f"Section {section_id} has no AI-generated draft to review."
                )
            body_hash = hashlib.sha256(row[0].encode("utf-8")).hexdigest()
            connection.execute(
                """
                UPDATE script_generation_sections
                SET review_status = ?, reviewed_at = ?, review_note = ?,
                    reviewed_content_sha256 = ?
                WHERE generation_id = ? AND section_id = ?
                """,
                (
                    decision,
                    timestamp,
                    note,
                    body_hash,
                    latest[0],
                    str(section_id),
                ),
            )
            connection.execute(
                """
                INSERT INTO script_draft_events (
                    script_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, 'ai_section_reviewed', 'in_review', 'in_review', ?, ?)
                """,
                (
                    row[1],
                    f"Section {section_id}: {decision}. "
                    + (note or "No review note supplied."),
                    timestamp,
                ),
            )
        return decision

    def latest_review_states(
        self, script_id: UUID
    ) -> dict[UUID, tuple[str, str | None]]:
        with database_connection(self._database_path) as connection:
            rows = connection.execute(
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
                      ON candidate_generation.generation_id = candidate.generation_id
                    WHERE candidate.section_id = latest.section_id
                    ORDER BY candidate_generation.created_at DESC,
                             candidate_generation.generation_id DESC
                    LIMIT 1
                  )
                """,
                (str(script_id),),
            ).fetchall()
        return {
            UUID(row[0]): (row[1], row[2])
            for row in rows
        }

    def list_for_script(self, script_id: UUID) -> tuple[dict[str, object], ...]:
        with database_connection(self._database_path) as connection:
            rows = connection.execute(
                """
                SELECT generation.generation_id, generation.provider_id,
                       generation.model_id, generation.endpoint_url,
                       generation.prompt_version, generation.input_tokens,
                       generation.output_tokens, generation.created_at,
                       COUNT(generated.section_id) AS section_count,
                       SUM(CASE WHEN generated.review_status = 'accepted'
                           THEN 1 ELSE 0 END) AS accepted_sections,
                       SUM(CASE WHEN generated.review_status = 'pending'
                           THEN 1 ELSE 0 END) AS pending_sections,
                       SUM(CASE WHEN generated.review_status = 'rejected'
                           THEN 1 ELSE 0 END) AS rejected_sections
                FROM script_generations AS generation
                LEFT JOIN script_generation_sections AS generated
                  ON generated.generation_id = generation.generation_id
                WHERE generation.script_id = ?
                GROUP BY generation.generation_id
                ORDER BY generation.created_at DESC, generation.generation_id DESC
                """,
                (str(script_id),),
            ).fetchall()
        return tuple(
            {
                "generation_id": UUID(row[0]),
                "provider_id": row[1],
                "model_id": row[2],
                "endpoint_url": row[3],
                "prompt_version": row[4],
                "input_tokens": row[5],
                "output_tokens": row[6],
                "created_at": datetime.fromisoformat(row[7]),
                "section_count": row[8],
                "accepted_sections": row[9],
                "pending_sections": row[10],
                "rejected_sections": row[11],
            }
            for row in rows
        )
