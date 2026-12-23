"""SQLite persistence for narration snapshots, pronunciation, and subtitle timing."""

import math
import re
import sqlite3
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from wanger_academy_engine.narration_models import (
    NarrationFinding,
    NarrationSegment,
    NarrationStatus,
    NarrationTrack,
    PronunciationEntry,
    PronunciationNotation,
    PronunciationReviewStatus,
    PronunciationSnapshot,
)
from wanger_academy_engine.repositories import _datetime_to_text
from wanger_academy_engine.storage import database_connection, initialize_database


class MissingNarrationRecordError(LookupError):
    """A requested narration record does not exist."""


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _required(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must not be empty")
    return value.strip()


def _language(value: str) -> str:
    if value not in ("en", "fa"):
        raise ValueError("narration language must be en or fa")
    return value


def _normalized_term(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split()).casefold()


def _word_count(value: str) -> int:
    return len(re.findall(r"\S+", value))


def _track(row: sqlite3.Row) -> NarrationTrack:
    return NarrationTrack(
        track_id=UUID(row["track_id"]),
        revision_id=UUID(row["revision_id"]),
        project_id=UUID(row["project_id"]),
        title=row["title"],
        language=row["language"],
        status=NarrationStatus(row["status"]),
        words_per_minute=row["words_per_minute"],
        created_at=_parse_datetime(row["created_at"]),
        updated_at=_parse_datetime(row["updated_at"]),
    )


def _segment(row: sqlite3.Row) -> NarrationSegment:
    return NarrationSegment(
        segment_id=UUID(row["segment_id"]),
        track_id=UUID(row["track_id"]),
        revision_section_id=UUID(row["revision_section_id"]),
        section_key=row["section_key"],
        title=row["title"],
        text=row["text"],
        position=row["position"],
        word_count=row["word_count"],
        start_ms=row["start_ms"],
        end_ms=row["end_ms"],
        timing_source=row["timing_source"],
    )


def _entry(row: sqlite3.Row) -> PronunciationEntry:
    return PronunciationEntry(
        entry_id=UUID(row["entry_id"]),
        project_id=UUID(row["project_id"]),
        language=row["language"],
        term=row["term"],
        pronunciation=row["pronunciation"],
        notation=PronunciationNotation(row["notation"]),
        notes=row["notes"],
        review_status=PronunciationReviewStatus(row["review_status"]),
        created_at=_parse_datetime(row["created_at"]),
        updated_at=_parse_datetime(row["updated_at"]),
    )


class NarrationRepository:
    """Persist narration tracks derived only from immutable script revisions."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def create_track(
        self, revision_id: UUID, *, words_per_minute: int = 130
    ) -> NarrationTrack:
        if not isinstance(revision_id, UUID):
            raise TypeError("revision_id must be a UUID")
        if type(words_per_minute) is not int or not 60 <= words_per_minute <= 300:
            raise ValueError("words_per_minute must be an integer from 60 to 300")

        now = datetime.now(UTC)
        timestamp = _datetime_to_text(now)
        track_id = uuid4()
        try:
            with database_connection(self._database_path, immediate=True) as db:
                db.row_factory = sqlite3.Row
                revision = db.execute(
                    """
                    SELECT dr.document_id, dr.title, dr.language, dr.document_type,
                           cd.project_id, sd.status AS script_status
                    FROM document_revisions dr
                    JOIN content_documents cd ON cd.document_id = dr.document_id
                    LEFT JOIN script_drafts sd ON sd.document_id = dr.document_id
                    WHERE dr.revision_id = ?
                    """,
                    (str(revision_id),),
                ).fetchone()
                if revision is None:
                    raise MissingNarrationRecordError(
                        f"Document revision {revision_id} was not found."
                    )
                if revision["document_type"] != "script":
                    raise ValueError("narration tracks require a script revision")
                if revision["script_status"] != "approved":
                    raise ValueError(
                        "narration tracks can only be created from an approved script"
                    )
                language = _language(revision["language"])
                sections = db.execute(
                    """
                    SELECT revision_section_id, section_key, title, body, position
                    FROM document_revision_sections
                    WHERE revision_id = ?
                    ORDER BY position, revision_section_id
                    """,
                    (str(revision_id),),
                ).fetchall()
                if not sections:
                    raise ValueError("the script revision must contain sections")

                db.execute(
                    """
                    INSERT INTO narration_tracks (
                        track_id, revision_id, project_id, title, language,
                        status, words_per_minute, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'draft', ?, ?, ?)
                    """,
                    (
                        str(track_id),
                        str(revision_id),
                        revision["project_id"],
                        revision["title"],
                        language,
                        words_per_minute,
                        timestamp,
                        timestamp,
                    ),
                )

                position = 0
                cursor_ms = 0
                for section in sections:
                    body = section["body"].strip()
                    if not body:
                        raise ValueError(
                            f"script section {section['section_key']!r} is empty"
                        )
                    paragraphs = [
                        re.sub(r"\s+", " ", item).strip()
                        for item in re.split(r"\n\s*\n", body)
                        if item.strip()
                    ]
                    for paragraph in paragraphs:
                        words = _word_count(paragraph)
                        if not words:
                            continue
                        duration_ms = max(
                            1000, math.ceil(words * 60_000 / words_per_minute)
                        )
                        db.execute(
                            """
                            INSERT INTO narration_segments (
                                segment_id, track_id, revision_section_id,
                                section_key, title, text, position, word_count,
                                start_ms, end_ms, timing_source
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'estimated')
                            """,
                            (
                                str(uuid4()),
                                str(track_id),
                                section["revision_section_id"],
                                section["section_key"],
                                section["title"],
                                paragraph,
                                position,
                                words,
                                cursor_ms,
                                cursor_ms + duration_ms,
                            ),
                        )
                        cursor_ms += duration_ms
                        position += 1
                if position == 0:
                    raise ValueError("the script revision contains no narration text")

                entries = db.execute(
                    """
                    SELECT * FROM narration_pronunciation_entries
                    WHERE project_id = ? AND language = ?
                    ORDER BY normalized_term, entry_id
                    """,
                    (revision["project_id"], language),
                ).fetchall()
                for entry in entries:
                    db.execute(
                        """
                        INSERT INTO narration_pronunciation_snapshots (
                            snapshot_id, track_id, source_entry_id, term,
                            normalized_term, pronunciation, notation, notes,
                            review_status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(uuid4()),
                            str(track_id),
                            entry["entry_id"],
                            entry["term"],
                            entry["normalized_term"],
                            entry["pronunciation"],
                            entry["notation"],
                            entry["notes"],
                            entry["review_status"],
                        ),
                    )
                db.execute(
                    """
                    INSERT INTO narration_events (
                        track_id, event_type, from_status, to_status, note, occurred_at
                    ) VALUES (?, 'created_from_revision', NULL, 'draft', ?, ?)
                    """,
                    (
                        str(track_id),
                        f"Created from immutable script revision {revision_id}.",
                        timestamp,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            if "narration_tracks.revision_id" in str(exc):
                raise ValueError(
                    "a narration track already exists for this script revision"
                ) from exc
            raise
        result = self.get_track(track_id)
        if result is None:
            raise RuntimeError("created narration track could not be reloaded")
        return result

    def get_track(self, track_id: UUID) -> NarrationTrack | None:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM narration_tracks WHERE track_id = ?",
                (str(track_id),),
            ).fetchone()
        return _track(row) if row else None

    def list_tracks(self, project_id: UUID) -> tuple[NarrationTrack, ...]:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                """
                SELECT * FROM narration_tracks
                WHERE project_id = ?
                ORDER BY created_at, track_id
                """,
                (str(project_id),),
            ).fetchall()
        return tuple(_track(row) for row in rows)

    def list_segments(self, track_id: UUID) -> tuple[NarrationSegment, ...]:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            exists = db.execute(
                "SELECT 1 FROM narration_tracks WHERE track_id = ?",
                (str(track_id),),
            ).fetchone()
            if exists is None:
                raise MissingNarrationRecordError(
                    f"Narration track {track_id} was not found."
                )
            rows = db.execute(
                """
                SELECT * FROM narration_segments
                WHERE track_id = ?
                ORDER BY position, segment_id
                """,
                (str(track_id),),
            ).fetchall()
        return tuple(_segment(row) for row in rows)

    def add_pronunciation(
        self,
        project_id: UUID,
        language: str,
        term: str,
        pronunciation: str,
        *,
        notation: PronunciationNotation = PronunciationNotation.IPA,
        notes: str | None = None,
    ) -> PronunciationEntry:
        language = _language(language)
        normalized_display_term = unicodedata.normalize("NFKC", _required(term, "term"))
        term = " ".join(normalized_display_term.split())
        pronunciation = _required(pronunciation, "pronunciation")
        if not isinstance(notation, PronunciationNotation):
            raise TypeError("notation must be a PronunciationNotation")
        normalized = _normalized_term(term)
        if not normalized:
            raise ValueError("term must contain a searchable character")
        now = _datetime_to_text(datetime.now(UTC))
        entry_id = uuid4()
        with database_connection(self._database_path, immediate=True) as db:
            if (
                db.execute(
                    "SELECT 1 FROM projects WHERE project_id = ?", (str(project_id),)
                ).fetchone()
                is None
            ):
                raise MissingNarrationRecordError(
                    f"Project {project_id} was not found."
                )
            db.execute(
                """
                INSERT INTO narration_pronunciation_entries (
                    entry_id, project_id, language, term, normalized_term,
                    pronunciation, notation, notes, review_status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    str(entry_id),
                    str(project_id),
                    language,
                    term,
                    normalized,
                    pronunciation,
                    notation.value,
                    notes.strip() if notes and notes.strip() else None,
                    now,
                    now,
                ),
            )
            db.execute(
                """
                INSERT INTO narration_pronunciation_events (
                    entry_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, 'created', NULL, 'pending', ?, ?)
                """,
                (str(entry_id), "Pronunciation entry created.", now),
            )
        return self._get_entry(entry_id)

    def update_pronunciation(
        self,
        entry_id: UUID,
        pronunciation: str,
        *,
        notation: PronunciationNotation | None = None,
        notes: str | None = None,
    ) -> PronunciationEntry:
        pronunciation = _required(pronunciation, "pronunciation")
        if notation is not None and not isinstance(notation, PronunciationNotation):
            raise TypeError("notation must be a PronunciationNotation or None")
        now = _datetime_to_text(datetime.now(UTC))
        with database_connection(self._database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM narration_pronunciation_entries WHERE entry_id = ?",
                (str(entry_id),),
            ).fetchone()
            if row is None:
                raise MissingNarrationRecordError(
                    f"Pronunciation entry {entry_id} was not found."
                )
            new_notation = notation.value if notation else row["notation"]
            new_notes = notes.strip() or None if notes is not None else row["notes"]
            old_status = row["review_status"]
            db.execute(
                """
                UPDATE narration_pronunciation_entries
                SET pronunciation = ?, notation = ?, notes = ?,
                    review_status = 'pending', updated_at = ?
                WHERE entry_id = ?
                """,
                (pronunciation, new_notation, new_notes, now, str(entry_id)),
            )
            db.execute(
                """
                INSERT INTO narration_pronunciation_events (
                    entry_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, 'updated', ?, 'pending', ?, ?)
                """,
                (
                    str(entry_id),
                    old_status,
                    "Pronunciation changed; human review is required again.",
                    now,
                ),
            )
        return self._get_entry(entry_id)

    def review_pronunciation(self, entry_id: UUID, *, note: str) -> PronunciationEntry:
        note = _required(note, "review note")
        now = _datetime_to_text(datetime.now(UTC))
        with database_connection(self._database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT review_status FROM narration_pronunciation_entries "
                "WHERE entry_id = ?",
                (str(entry_id),),
            ).fetchone()
            if row is None:
                raise MissingNarrationRecordError(
                    f"Pronunciation entry {entry_id} was not found."
                )
            db.execute(
                """
                UPDATE narration_pronunciation_entries
                SET review_status = 'reviewed', updated_at = ?
                WHERE entry_id = ?
                """,
                (now, str(entry_id)),
            )
            db.execute(
                """
                INSERT INTO narration_pronunciation_events (
                    entry_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, 'reviewed', ?, 'reviewed', ?, ?)
                """,
                (str(entry_id), row["review_status"], note, now),
            )
        return self._get_entry(entry_id)

    def list_track_pronunciations(
        self, track_id: UUID
    ) -> tuple[PronunciationSnapshot, ...]:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            if (
                db.execute(
                    "SELECT 1 FROM narration_tracks WHERE track_id = ?",
                    (str(track_id),),
                ).fetchone()
                is None
            ):
                raise MissingNarrationRecordError(
                    f"Narration track {track_id} was not found."
                )
            rows = db.execute(
                """
                SELECT * FROM narration_pronunciation_snapshots
                WHERE track_id = ?
                ORDER BY normalized_term, snapshot_id
                """,
                (str(track_id),),
            ).fetchall()
        return tuple(
            PronunciationSnapshot(
                snapshot_id=UUID(row["snapshot_id"]),
                track_id=UUID(row["track_id"]),
                source_entry_id=UUID(row["source_entry_id"]),
                term=row["term"],
                pronunciation=row["pronunciation"],
                notation=PronunciationNotation(row["notation"]),
                notes=row["notes"],
                review_status=PronunciationReviewStatus(row["review_status"]),
            )
            for row in rows
        )

    def review_track_pronunciation(
        self, track_id: UUID, entry_id: UUID, *, note: str
    ) -> None:
        note = _required(note, "review note")
        now = _datetime_to_text(datetime.now(UTC))
        with database_connection(self._database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            track = db.execute(
                "SELECT status FROM narration_tracks WHERE track_id = ?",
                (str(track_id),),
            ).fetchone()
            if track is None:
                raise MissingNarrationRecordError(
                    f"Narration track {track_id} was not found."
                )
            if track["status"] == NarrationStatus.APPROVED.value:
                raise ValueError(
                    "approved narration pronunciation snapshots are immutable"
                )
            snapshot = db.execute(
                """
                SELECT snapshot_id, review_status
                FROM narration_pronunciation_snapshots
                WHERE track_id = ? AND source_entry_id = ?
                """,
                (str(track_id), str(entry_id)),
            ).fetchone()
            if snapshot is None:
                raise MissingNarrationRecordError(
                    "The pronunciation entry is not part of this narration snapshot."
                )
            db.execute(
                """
                UPDATE narration_pronunciation_snapshots
                SET review_status = 'reviewed'
                WHERE snapshot_id = ?
                """,
                (snapshot["snapshot_id"],),
            )
            db.execute(
                "UPDATE narration_tracks SET updated_at = ? WHERE track_id = ?",
                (now, str(track_id)),
            )
            if track["status"] == NarrationStatus.IN_REVIEW.value:
                db.execute(
                    """
                    UPDATE narration_tracks
                    SET status = 'draft', updated_at = ?
                    WHERE track_id = ?
                    """,
                    (now, str(track_id)),
                )
                db.execute(
                    """
                    INSERT INTO narration_events (
                        track_id, event_type, from_status, to_status, note, occurred_at
                    ) VALUES (?, 'content_changed', 'in_review', 'draft', ?, ?)
                    """,
                    (
                        str(track_id),
                        "Pronunciation review changed; review reset.",
                        now,
                    ),
                )
            db.execute(
                """
                INSERT INTO narration_events (
                    track_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, 'pronunciation_reviewed', NULL, NULL, ?, ?)
                """,
                (str(track_id), note, now),
            )

    def list_pronunciations(
        self, project_id: UUID, *, language: str | None = None
    ) -> tuple[PronunciationEntry, ...]:
        if language is not None:
            language = _language(language)
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            if language is None:
                rows = db.execute(
                    """
                    SELECT * FROM narration_pronunciation_entries
                    WHERE project_id = ?
                    ORDER BY language, normalized_term, entry_id
                    """,
                    (str(project_id),),
                ).fetchall()
            else:
                rows = db.execute(
                    """
                    SELECT * FROM narration_pronunciation_entries
                    WHERE project_id = ? AND language = ?
                    ORDER BY normalized_term, entry_id
                    """,
                    (str(project_id), language),
                ).fetchall()
        return tuple(_entry(row) for row in rows)

    def _get_entry(self, entry_id: UUID) -> PronunciationEntry:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM narration_pronunciation_entries WHERE entry_id = ?",
                (str(entry_id),),
            ).fetchone()
        if row is None:
            raise MissingNarrationRecordError(
                f"Pronunciation entry {entry_id} was not found."
            )
        return _entry(row)

    def set_timing(
        self,
        segment_id: UUID,
        start_ms: int,
        end_ms: int,
        *,
        note: str | None = None,
        timing_source: str = "manual",
    ) -> NarrationSegment:
        if timing_source not in {"manual", "tts"}:
            raise ValueError("timing_source must be manual or tts")
        if type(start_ms) is not int or type(end_ms) is not int:
            raise TypeError("subtitle timing values must be integers in milliseconds")
        if start_ms < 0 or end_ms <= start_ms:
            raise ValueError("timing requires start_ms >= 0 and end_ms > start_ms")
        now = _datetime_to_text(datetime.now(UTC))
        with database_connection(self._database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                """
                SELECT s.track_id, t.status
                FROM narration_segments s
                JOIN narration_tracks t ON t.track_id = s.track_id
                WHERE s.segment_id = ?
                """,
                (str(segment_id),),
            ).fetchone()
            if row is None:
                raise MissingNarrationRecordError(
                    f"Narration segment {segment_id} was not found."
                )
            if row["status"] == NarrationStatus.APPROVED.value:
                raise ValueError("approved narration timing is immutable")
            db.execute(
                """
                UPDATE narration_segments
                SET start_ms = ?, end_ms = ?, timing_source = ?
                WHERE segment_id = ?
                """,
                (start_ms, end_ms, timing_source, str(segment_id)),
            )
            db.execute(
                "UPDATE narration_tracks SET updated_at = ? WHERE track_id = ?",
                (now, row["track_id"]),
            )
            if row["status"] == NarrationStatus.IN_REVIEW.value:
                db.execute(
                    """
                    UPDATE narration_tracks
                    SET status = 'draft', updated_at = ?
                    WHERE track_id = ?
                    """,
                    (now, row["track_id"]),
                )
                db.execute(
                    """
                    INSERT INTO narration_events (
                        track_id, event_type, from_status, to_status, note, occurred_at
                    ) VALUES (?, 'content_changed', 'in_review', 'draft', ?, ?)
                    """,
                    (
                        row["track_id"],
                        "Subtitle timing changed; review reset.",
                        now,
                    ),
                )
            db.execute(
                """
                INSERT INTO narration_events (
                    track_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, 'timing_updated', NULL, NULL, ?, ?)
                """,
                (
                    row["track_id"],
                    note.strip()
                    if note and note.strip()
                    else f"Timing updated for segment {segment_id}.",
                    now,
                ),
            )
            updated = db.execute(
                "SELECT * FROM narration_segments WHERE segment_id = ?",
                (str(segment_id),),
            ).fetchone()
        return _segment(updated)

    def readiness(self, track_id: UUID) -> tuple[NarrationFinding, ...]:
        track = self.get_track(track_id)
        if track is None:
            raise MissingNarrationRecordError(
                f"Narration track {track_id} was not found."
            )
        segments = self.list_segments(track_id)
        findings: list[NarrationFinding] = []
        if not segments:
            findings.append(
                NarrationFinding("empty_track", "blocker", "Narration has no segments.")
            )
        previous_end = -1
        for segment in segments:
            if not segment.text.strip():
                findings.append(
                    NarrationFinding(
                        "empty_segment",
                        "blocker",
                        f"Segment {segment.position} has no narration text.",
                        segment.segment_id,
                    )
                )
            if segment.start_ms < 0 or segment.end_ms <= segment.start_ms:
                findings.append(
                    NarrationFinding(
                        "invalid_timing",
                        "blocker",
                        f"Segment {segment.position} has an invalid time range.",
                        segment.segment_id,
                    )
                )
            if segment.start_ms < previous_end:
                findings.append(
                    NarrationFinding(
                        "overlapping_timing",
                        "blocker",
                        f"Segment {segment.position} overlaps the previous segment.",
                        segment.segment_id,
                    )
                )
            previous_end = max(previous_end, segment.end_ms)

        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            snapshots = db.execute(
                """
                SELECT snapshot_id, source_entry_id AS entry_id, term,
                       pronunciation, review_status
                FROM narration_pronunciation_snapshots
                WHERE track_id = ?
                ORDER BY normalized_term, snapshot_id
                """,
                (str(track_id),),
            ).fetchall()
        full_text = "\n".join(segment.text for segment in segments)
        for entry in snapshots:
            pattern = re.compile(
                rf"(?<!\w){re.escape(entry['term'])}(?!\w)", re.IGNORECASE
            )
            if pattern.search(full_text) and entry["review_status"] != "reviewed":
                findings.append(
                    NarrationFinding(
                        "pronunciation_pending",
                        "blocker",
                        f"Pronunciation for {entry['term']!r} needs human review.",
                        entry_id=UUID(entry["entry_id"]),
                    )
                )
        if any(segment.timing_source == "tts" for segment in segments):
            findings.append(
                NarrationFinding(
                    "tts_timing_review",
                    "blocker",
                    "TTS subtitle timing must be reviewed and confirmed manually.",
                )
            )
        if any(segment.timing_source == "estimated" for segment in segments):
            findings.append(
                NarrationFinding(
                    "estimated_timing",
                    "warning",
                    "One or more subtitle timings are estimates, not audio-"
                    "synchronized timings.",
                )
            )
        return tuple(findings)

    def set_status(
        self,
        track_id: UUID,
        status: NarrationStatus,
        *,
        note: str | None = None,
    ) -> NarrationTrack:
        if not isinstance(status, NarrationStatus):
            raise TypeError("status must be a NarrationStatus")
        now = _datetime_to_text(datetime.now(UTC))
        with database_connection(self._database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT status FROM narration_tracks WHERE track_id = ?",
                (str(track_id),),
            ).fetchone()
            if row is None:
                raise MissingNarrationRecordError(
                    f"Narration track {track_id} was not found."
                )
            current = NarrationStatus(row["status"])
            allowed = {
                NarrationStatus.DRAFT: {NarrationStatus.IN_REVIEW},
                NarrationStatus.IN_REVIEW: {
                    NarrationStatus.DRAFT,
                    NarrationStatus.APPROVED,
                },
                NarrationStatus.APPROVED: set(),
            }
            if status not in allowed[current]:
                raise ValueError(
                    "invalid narration status transition: "
                    f"{current.value} -> {status.value}"
                )
            if status is NarrationStatus.APPROVED:
                findings = self.readiness(track_id)
                blockers = [item for item in findings if item.severity == "blocker"]
                if blockers:
                    raise ValueError(
                        "narration cannot be approved while readiness blockers remain"
                    )
            db.execute(
                """
                UPDATE narration_tracks SET status = ?, updated_at = ?
                WHERE track_id = ?
                """,
                (status.value, now, str(track_id)),
            )
            db.execute(
                """
                INSERT INTO narration_events (
                    track_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, 'status_changed', ?, ?, ?, ?)
                """,
                (
                    str(track_id),
                    current.value,
                    status.value,
                    note.strip() if note and note.strip() else None,
                    now,
                ),
            )
        result = self.get_track(track_id)
        if result is None:
            raise MissingNarrationRecordError(
                f"Narration track {track_id} was not found."
            )
        return result

    def pronunciation_hints(self, track_id: UUID) -> tuple[tuple[str, str, str], ...]:
        if self.get_track(track_id) is None:
            raise MissingNarrationRecordError(
                f"Narration track {track_id} was not found."
            )
        with database_connection(self._database_path) as db:
            rows = db.execute(
                """
                SELECT term, pronunciation, notation
                FROM narration_pronunciation_snapshots
                WHERE track_id = ? AND review_status = 'reviewed'
                ORDER BY normalized_term, snapshot_id
                """,
                (str(track_id),),
            ).fetchall()
        return tuple((row[0], row[1], row[2]) for row in rows)

    def export_subtitles(self, track_id: UUID, *, subtitle_format: str) -> str:
        if subtitle_format not in ("srt", "vtt"):
            raise ValueError("subtitle format must be srt or vtt")
        track = self.get_track(track_id)
        if track is None:
            raise MissingNarrationRecordError(
                f"Narration track {track_id} was not found."
            )
        if track.status is not NarrationStatus.APPROVED:
            raise ValueError("subtitle export requires an approved narration track")
        blockers = [
            item for item in self.readiness(track_id) if item.severity == "blocker"
        ]
        if blockers:
            raise ValueError(
                "subtitle export is blocked by narration readiness findings"
            )
        segments = self.list_segments(track_id)
        lines = ["WEBVTT", ""] if subtitle_format == "vtt" else []
        for index, segment in enumerate(segments, start=1):
            start = _format_timestamp(segment.start_ms, subtitle_format)
            end = _format_timestamp(segment.end_ms, subtitle_format)
            if subtitle_format == "srt":
                lines.extend((str(index), f"{start} --> {end}", segment.text, ""))
            else:
                lines.extend((f"{start} --> {end}", segment.text, ""))
        return "\n".join(lines).rstrip() + "\n"

    def record_audio_event(
        self, track_id: UUID, *, event_type: str, note: str
    ) -> None:
        if event_type not in {"audio_segment_generated", "audio_track_generated"}:
            raise ValueError("unsupported narration audio event")
        note = _required(note, "audio event metadata")
        now = _datetime_to_text(datetime.now(UTC))
        with database_connection(self._database_path, immediate=True) as db:
            row = db.execute(
                "SELECT status FROM narration_tracks WHERE track_id = ?",
                (str(track_id),),
            ).fetchone()
            if row is None:
                raise MissingNarrationRecordError(
                    f"Narration track {track_id} was not found."
                )
            if row[0] == NarrationStatus.APPROVED.value:
                raise ValueError("approved narration audio is immutable")
            db.execute(
                """
                INSERT INTO narration_events (
                    track_id, event_type, from_status, to_status, note, occurred_at
                ) VALUES (?, ?, NULL, NULL, ?, ?)
                """,
                (str(track_id), event_type, note, now),
            )

    def history(self, track_id: UUID) -> tuple[dict[str, object], ...]:
        if self.get_track(track_id) is None:
            raise MissingNarrationRecordError(
                f"Narration track {track_id} was not found."
            )
        with database_connection(self._database_path) as db:
            rows = db.execute(
                """
                SELECT event_type, from_status, to_status, note, occurred_at
                FROM narration_events
                WHERE track_id = ?
                ORDER BY event_id
                """,
                (str(track_id),),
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


def _format_timestamp(milliseconds: int, subtitle_format: str) -> str:
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    separator = "," if subtitle_format == "srt" else "."
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{millis:03d}"
