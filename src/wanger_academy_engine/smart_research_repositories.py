"""SQLite persistence for smart-research discovery and human review."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from wanger_academy_engine.smart_research import (
    CandidateClaim,
    PotentialContradiction,
    ResearchRecommendation,
    SearchReport,
    assess_source_quality,
)
from wanger_academy_engine.storage import database_connection, initialize_database


class SmartResearchRepository:
    """Persist immutable discovery snapshots and reviewable evidence candidates."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def save_search_report(self, report: SearchReport) -> UUID:
        if not isinstance(report, SearchReport):
            raise TypeError("report must be a SearchReport")
        run_id = uuid4()
        now = datetime.now(UTC).isoformat()
        failures = [
            {"provider": item.provider, "message": item.message}
            for item in report.failures
        ]
        with database_connection(self._database_path, immediate=True) as connection:
            connection.execute(
                """
                INSERT INTO smart_research_runs (
                    run_id, query, query_variants_json, started_at, completed_at,
                    result_count, provider_failures_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(run_id),
                    report.query,
                    json.dumps(
                        report.query_variants or (report.query,),
                        ensure_ascii=False,
                    ),
                    now,
                    now,
                    len(report.results),
                    json.dumps(failures, ensure_ascii=False, sort_keys=True),
                    now,
                ),
            )
            for position, hit in enumerate(report.results, start=1):
                assessment = assess_source_quality(hit)
                connection.execute(
                    """
                    INSERT INTO smart_research_results (
                        result_id, run_id, position, provider, title, doi, url,
                        pdf_url, publisher, authors_json, publication_date,
                        quality_score, quality_signals_json,
                        quality_warnings_json, source_type, cited_by_count,
                        source_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                    """,
                    (
                        str(uuid4()),
                        str(run_id),
                        position,
                        hit.provider,
                        hit.title,
                        hit.doi,
                        hit.url,
                        hit.pdf_url,
                        hit.publisher,
                        json.dumps(hit.authors, ensure_ascii=False),
                        (
                            hit.publication_date.isoformat()
                            if hit.publication_date
                            else None
                        ),
                        assessment.score,
                        json.dumps(assessment.signals, ensure_ascii=False),
                        json.dumps(assessment.warnings, ensure_ascii=False),
                        hit.source_type.value,
                        hit.cited_by_count,
                        now,
                    ),
                )
        return run_id

    def list_search_runs(self, *, limit: int = 20) -> tuple[dict, ...]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT run_id, query, query_variants_json, started_at,
                       completed_at, result_count, provider_failures_json
                FROM smart_research_runs
                ORDER BY created_at DESC, run_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def save_candidate_claims(
        self, claims: tuple[CandidateClaim, ...] | list[CandidateClaim]
    ) -> dict[tuple[str, int, int, int], UUID]:
        now = datetime.now(UTC).isoformat()
        identifiers: dict[tuple[str, int, int, int], UUID] = {}
        with database_connection(self._database_path, immediate=True) as connection:
            for claim in claims:
                evidence = claim.evidence
                if evidence.intake_id is None or evidence.source_id is None:
                    raise ValueError(
                        "candidate evidence requires source_id and intake_id provenance"
                    )
                key = (
                    evidence.intake_id,
                    evidence.page,
                    evidence.start,
                    evidence.end,
                )
                candidate_id = uuid4()
                connection.execute(
                    """
                    INSERT INTO smart_research_candidates (
                        candidate_id, intake_id, source_id, page_number,
                        start_offset, end_offset, statement, extraction_method,
                        confidence_rationale, review_status, created_at, reviewed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, NULL)
                    ON CONFLICT(intake_id, page_number, start_offset, end_offset)
                    DO NOTHING
                    """,
                    (
                        str(candidate_id),
                        evidence.intake_id,
                        evidence.source_id,
                        evidence.page,
                        evidence.start,
                        evidence.end,
                        claim.text,
                        claim.method,
                        claim.confidence_rationale,
                        now,
                    ),
                )
                row = connection.execute(
                    """
                    SELECT candidate_id FROM smart_research_candidates
                    WHERE intake_id = ? AND page_number = ?
                      AND start_offset = ? AND end_offset = ?
                    """,
                    key,
                ).fetchone()
                if row is None:
                    raise RuntimeError("candidate evidence was not persisted")
                identifiers[key] = UUID(row[0])
        return identifiers

    def save_conflicts(
        self,
        conflicts: tuple[PotentialContradiction, ...] | list[PotentialContradiction],
        candidate_ids: dict[tuple[str, int, int, int], UUID],
    ) -> tuple[UUID, ...]:
        saved: list[UUID] = []
        now = datetime.now(UTC).isoformat()
        with database_connection(self._database_path, immediate=True) as connection:
            for conflict in conflicts:
                first_key = _evidence_key(conflict.first)
                second_key = _evidence_key(conflict.second)
                if first_key not in candidate_ids or second_key not in candidate_ids:
                    continue
                first_id, second_id = sorted(
                    (str(candidate_ids[first_key]), str(candidate_ids[second_key]))
                )
                conflict_id = uuid4()
                connection.execute(
                    """
                    INSERT INTO smart_research_conflicts (
                        conflict_id, first_candidate_id, second_candidate_id,
                        reason, review_status, created_at, reviewed_at
                    ) VALUES (?, ?, ?, ?, 'pending', ?, NULL)
                    ON CONFLICT(first_candidate_id, second_candidate_id) DO NOTHING
                    """,
                    (str(conflict_id), first_id, second_id, conflict.reason, now),
                )
                row = connection.execute(
                    """
                    SELECT conflict_id FROM smart_research_conflicts
                    WHERE first_candidate_id = ? AND second_candidate_id = ?
                    """,
                    (first_id, second_id),
                ).fetchone()
                if row is None:
                    raise RuntimeError("potential conflict was not persisted")
                saved.append(UUID(row[0]))
        return tuple(saved)

    def save_recommendations(
        self, query: str, recommendations: tuple[ResearchRecommendation, ...]
    ) -> tuple[UUID, ...]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be a non-empty string")
        saved: list[UUID] = []
        analysis_id = str(uuid4())
        now = datetime.now(UTC).isoformat()
        with database_connection(self._database_path, immediate=True) as connection:
            for item in recommendations:
                recommendation_id = uuid4()
                connection.execute(
                    """
                    INSERT INTO smart_research_recommendations (
                        recommendation_id, analysis_id, query, term, rationale,
                        evidence_sources_json, evidence_pages_json,
                        suggested_sources_json, review_status, created_at, reviewed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, NULL)
                    ON CONFLICT(analysis_id, term) DO NOTHING
                    """,
                    (
                        str(recommendation_id),
                        analysis_id,
                        query.strip(),
                        item.term,
                        item.reason,
                        json.dumps(item.evidence_sources, ensure_ascii=False),
                        json.dumps(item.evidence_pages),
                        json.dumps(
                            [
                                {
                                    "provider": hit.provider,
                                    "title": hit.title,
                                    "doi": hit.doi,
                                    "url": hit.url,
                                    "pdf_url": hit.pdf_url,
                                    "publisher": hit.publisher,
                                    "quality": {
                                        "score": assess_source_quality(hit).score,
                                        "signals": assess_source_quality(hit).signals,
                                        "warnings": assess_source_quality(hit).warnings,
                                    },
                                    "authors": hit.authors,
                                    "publication_date": (
                                        hit.publication_date.isoformat()
                                        if hit.publication_date
                                        else None
                                    ),
                                    "source_type": hit.source_type.value,
                                    "cited_by_count": hit.cited_by_count,
                                }
                                for hit in item.suggested_sources
                            ],
                            ensure_ascii=False,
                            sort_keys=True,
                        ),
                        now,
                    ),
                )
                row = connection.execute(
                    """
                    SELECT recommendation_id
                    FROM smart_research_recommendations
                    WHERE analysis_id = ? AND term = ?
                    """,
                    (analysis_id, item.term),
                ).fetchone()
                if row is None:
                    raise RuntimeError("research recommendation was not persisted")
                saved.append(UUID(row[0]))
        return tuple(saved)

    def get_candidate(self, candidate_id: UUID) -> dict | None:
        if not isinstance(candidate_id, UUID):
            raise TypeError("candidate_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT candidate.*, source.title AS source_title,
                       intake.review_status AS intake_review_status
                FROM smart_research_candidates AS candidate
                JOIN research_sources AS source
                  ON source.source_id = candidate.source_id
                JOIN research_intakes AS intake
                  ON intake.intake_id = candidate.intake_id
                WHERE candidate.candidate_id = ?
                """,
                (str(candidate_id),),
            ).fetchone()
        return dict(row) if row is not None else None

    def list_candidates(
        self, *, limit: int = 50, review_status: str | None = None
    ) -> tuple[dict, ...]:
        _validate_list_filters(
            limit, review_status, {"pending", "accepted", "rejected"}
        )
        query = """
            SELECT candidate.*, source.title AS source_title,
                   intake.review_status AS intake_review_status
            FROM smart_research_candidates AS candidate
            JOIN research_sources AS source
              ON source.source_id = candidate.source_id
            JOIN research_intakes AS intake
              ON intake.intake_id = candidate.intake_id
        """
        parameters: list[object] = []
        if review_status is not None:
            query += " WHERE candidate.review_status = ?"
            parameters.append(review_status)
        query += (
            " ORDER BY candidate.created_at DESC, candidate.candidate_id DESC LIMIT ?"
        )
        parameters.append(limit)
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(query, parameters).fetchall()
        return tuple(dict(row) for row in rows)

    def list_conflicts(
        self, *, limit: int = 50, review_status: str | None = None
    ) -> tuple[dict, ...]:
        _validate_list_filters(
            limit, review_status, {"pending", "confirmed", "dismissed"}
        )
        query = """
            SELECT conflict.*,
                   first_candidate.statement AS first_statement,
                   first_candidate.page_number AS first_page,
                   first_candidate.start_offset AS first_start,
                   first_candidate.end_offset AS first_end,
                   first_source.title AS first_source_title,
                   second_candidate.statement AS second_statement,
                   second_candidate.page_number AS second_page,
                   second_candidate.start_offset AS second_start,
                   second_candidate.end_offset AS second_end,
                   second_source.title AS second_source_title
            FROM smart_research_conflicts AS conflict
            JOIN smart_research_candidates AS first_candidate
              ON first_candidate.candidate_id = conflict.first_candidate_id
            JOIN research_sources AS first_source
              ON first_source.source_id = first_candidate.source_id
            JOIN smart_research_candidates AS second_candidate
              ON second_candidate.candidate_id = conflict.second_candidate_id
            JOIN research_sources AS second_source
              ON second_source.source_id = second_candidate.source_id
        """
        parameters: list[object] = []
        if review_status is not None:
            query += " WHERE conflict.review_status = ?"
            parameters.append(review_status)
        query += " ORDER BY conflict.created_at DESC, conflict.conflict_id DESC LIMIT ?"
        parameters.append(limit)
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(query, parameters).fetchall()
        return tuple(dict(row) for row in rows)

    def get_conflict(self, conflict_id: UUID) -> dict | None:
        if not isinstance(conflict_id, UUID):
            raise TypeError("conflict_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT conflict.*,
                       first_candidate.statement AS first_statement,
                       first_candidate.page_number AS first_page,
                       first_source.title AS first_source_title,
                       second_candidate.statement AS second_statement,
                       second_candidate.page_number AS second_page,
                       second_source.title AS second_source_title
                FROM smart_research_conflicts AS conflict
                JOIN smart_research_candidates AS first_candidate
                  ON first_candidate.candidate_id = conflict.first_candidate_id
                JOIN research_sources AS first_source
                  ON first_source.source_id = first_candidate.source_id
                JOIN smart_research_candidates AS second_candidate
                  ON second_candidate.candidate_id = conflict.second_candidate_id
                JOIN research_sources AS second_source
                  ON second_source.source_id = second_candidate.source_id
                WHERE conflict.conflict_id = ?
                """,
                (str(conflict_id),),
            ).fetchone()
        return dict(row) if row is not None else None

    def list_recommendations(
        self, *, limit: int = 50, review_status: str | None = None
    ) -> tuple[dict, ...]:
        _validate_list_filters(limit, review_status, {"pending", "accepted", "ignored"})
        query = """
            SELECT recommendation_id, query, term, rationale,
                   review_status, created_at, suggested_sources_json
            FROM smart_research_recommendations
        """
        parameters: list[object] = []
        if review_status is not None:
            query += " WHERE review_status = ?"
            parameters.append(review_status)
        query += " ORDER BY created_at DESC, recommendation_id DESC LIMIT ?"
        parameters.append(limit)
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(query, parameters).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            item["suggested_source_count"] = len(
                json.loads(item.pop("suggested_sources_json"))
            )
            results.append(item)
        return tuple(results)

    def get_recommendation(self, recommendation_id: UUID) -> dict | None:
        if not isinstance(recommendation_id, UUID):
            raise TypeError("recommendation_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT * FROM smart_research_recommendations
                WHERE recommendation_id = ?
                """,
                (str(recommendation_id),),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        for field in (
            "evidence_sources_json",
            "evidence_pages_json",
            "suggested_sources_json",
        ):
            item[field.removesuffix("_json")] = json.loads(item.pop(field))
        return item

    def mark_candidate_promoted(self, candidate_id: UUID, claim_id: UUID) -> UUID:
        if not isinstance(candidate_id, UUID) or not isinstance(claim_id, UUID):
            raise TypeError("candidate_id and claim_id must be UUID values")
        now = datetime.now(UTC).isoformat()
        with database_connection(self._database_path, immediate=True) as connection:
            row = connection.execute(
                """
                SELECT candidate.review_status, candidate.canonical_claim_id,
                       intake.review_status
                FROM smart_research_candidates AS candidate
                JOIN research_intakes AS intake
                  ON intake.intake_id = candidate.intake_id
                WHERE candidate.candidate_id = ?
                """,
                (str(candidate_id),),
            ).fetchone()
            if row is None:
                raise LookupError(f"Candidate {candidate_id} was not found")
            if row[0] != "accepted":
                raise ValueError("candidate must be accepted before promotion")
            if row[2] != "accepted":
                raise ValueError(
                    "source intake must remain accepted before candidate promotion"
                )
            if row[1] is not None:
                return UUID(row[1])
            connection.execute(
                """
                UPDATE smart_research_candidates
                SET canonical_claim_id = ?, promoted_at = ?
                WHERE candidate_id = ?
                """,
                (str(claim_id), now, str(candidate_id)),
            )
            connection.execute(
                """
                INSERT INTO smart_research_review_events (
                    entity_type, entity_id, decision, note, occurred_at
                ) VALUES ('candidate', ?, 'promote', ?, ?)
                """,
                (str(candidate_id), f"canonical claim {claim_id}", now),
            )
        return claim_id

    def review_candidate(
        self, candidate_id: UUID, decision: str, *, note: str | None = None
    ) -> bool:
        if decision == "accept":
            with database_connection(self._database_path) as connection:
                row = connection.execute(
                    """
                    SELECT intake.review_status
                    FROM smart_research_candidates AS candidate
                    JOIN research_intakes AS intake
                      ON intake.intake_id = candidate.intake_id
                    WHERE candidate.candidate_id = ?
                    """,
                    (str(candidate_id),),
                ).fetchone()
            if row is None:
                return False
            if row[0] != "accepted":
                raise ValueError(
                    "source intake must be accepted before accepting its "
                    "claim candidate"
                )
        return self._review(
            "smart_research_candidates",
            "candidate",
            "candidate_id",
            candidate_id,
            decision,
            {"accept": "accepted", "reject": "rejected"},
            note,
        )

    def review_conflict(
        self, conflict_id: UUID, decision: str, *, note: str | None = None
    ) -> bool:
        if decision == "confirm":
            with database_connection(self._database_path) as connection:
                row = connection.execute(
                    """
                    SELECT first_candidate.review_status,
                           second_candidate.review_status,
                           first_intake.review_status,
                           second_intake.review_status
                    FROM smart_research_conflicts AS conflict
                    JOIN smart_research_candidates AS first_candidate
                      ON first_candidate.candidate_id = conflict.first_candidate_id
                    JOIN smart_research_candidates AS second_candidate
                      ON second_candidate.candidate_id = conflict.second_candidate_id
                    JOIN research_intakes AS first_intake
                      ON first_intake.intake_id = first_candidate.intake_id
                    JOIN research_intakes AS second_intake
                      ON second_intake.intake_id = second_candidate.intake_id
                    WHERE conflict.conflict_id = ?
                    """,
                    (str(conflict_id),),
                ).fetchone()
            if row is None:
                return False
            if any(status != "accepted" for status in row):
                raise ValueError(
                    "both source intakes and claim candidates must be accepted "
                    "before confirming a contradiction"
                )
        return self._review(
            "smart_research_conflicts",
            "conflict",
            "conflict_id",
            conflict_id,
            decision,
            {"confirm": "confirmed", "dismiss": "dismissed"},
            note,
        )

    def review_recommendation(
        self, recommendation_id: UUID, decision: str, *, note: str | None = None
    ) -> bool:
        return self._review(
            "smart_research_recommendations",
            "recommendation",
            "recommendation_id",
            recommendation_id,
            decision,
            {"accept": "accepted", "ignore": "ignored"},
            note,
        )

    def _review(
        self,
        table: str,
        entity_type: str,
        id_column: str,
        entity_id: UUID,
        decision: str,
        decisions: dict[str, str],
        note: str | None,
    ) -> bool:
        if not isinstance(entity_id, UUID):
            raise TypeError("entity_id must be a UUID")
        if decision not in decisions:
            raise ValueError(f"decision must be one of: {', '.join(decisions)}")
        if note is not None and not note.strip():
            raise ValueError("review note cannot be empty")
        now = datetime.now(UTC).isoformat()
        with database_connection(self._database_path, immediate=True) as connection:
            cursor = connection.execute(
                f"""
                UPDATE {table}
                SET review_status = ?, reviewed_at = ?
                WHERE {id_column} = ?
                """,
                (decisions[decision], now, str(entity_id)),
            )
            if cursor.rowcount == 0:
                return False
            connection.execute(
                """
                INSERT INTO smart_research_review_events (
                    entity_type, entity_id, decision, note, occurred_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (entity_type, str(entity_id), decision, note, now),
            )
        return True


def _validate_list_filters(
    limit: int, review_status: str | None, allowed_statuses: set[str]
) -> None:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if review_status is not None and review_status not in allowed_statuses:
        raise ValueError(
            f"review_status must be one of: {', '.join(sorted(allowed_statuses))}"
        )


def _evidence_key(claim: CandidateClaim) -> tuple[str, int, int, int]:
    evidence = claim.evidence
    if evidence.intake_id is None:
        raise ValueError("candidate evidence is missing its intake_id")
    return (
        evidence.intake_id,
        evidence.page,
        evidence.start,
        evidence.end,
    )
