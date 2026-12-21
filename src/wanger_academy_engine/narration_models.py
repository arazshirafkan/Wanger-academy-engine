"""Domain models for narration tracks and pronunciation review."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class NarrationStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"


class PronunciationNotation(StrEnum):
    IPA = "ipa"
    RESPELLING = "respelling"
    OTHER = "other"


class PronunciationReviewStatus(StrEnum):
    PENDING = "pending"
    REVIEWED = "reviewed"


@dataclass(frozen=True, slots=True)
class NarrationTrack:
    track_id: UUID
    revision_id: UUID
    project_id: UUID
    title: str
    language: str
    status: NarrationStatus
    words_per_minute: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class NarrationSegment:
    segment_id: UUID
    track_id: UUID
    revision_section_id: UUID
    section_key: str
    title: str
    text: str
    position: int
    word_count: int
    start_ms: int
    end_ms: int
    timing_source: str


@dataclass(frozen=True, slots=True)
class PronunciationEntry:
    entry_id: UUID
    project_id: UUID
    language: str
    term: str
    pronunciation: str
    notation: PronunciationNotation
    notes: str | None
    review_status: PronunciationReviewStatus
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class NarrationFinding:
    code: str
    severity: str
    message: str
    segment_id: UUID | None = None
    entry_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class PronunciationSnapshot:
    snapshot_id: UUID
    track_id: UUID
    source_entry_id: UUID
    term: str
    pronunciation: str
    notation: PronunciationNotation
    notes: str | None
    review_status: PronunciationReviewStatus
