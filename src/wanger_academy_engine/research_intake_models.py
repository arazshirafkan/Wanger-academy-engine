"""Immutable domain types for traceable research intake."""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4


class ResearchIntakeKind(StrEnum):
    DOI = "doi"
    URL = "url"
    PDF = "pdf"


class ResearchReviewStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class ExtractionStatus(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    COMPLETE = "complete"
    EMPTY = "empty"


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class ResearchIntake:
    """A provenance record linking one intake event to a catalogue source."""

    source_id: UUID
    kind: ResearchIntakeKind
    input_key: str
    submitted_value: str
    provider: str
    intake_id: UUID = field(default_factory=uuid4)
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    review_status: ResearchReviewStatus = ResearchReviewStatus.PENDING
    reviewed_at: datetime | None = None
    original_filename: str | None = None
    sha256: str | None = None
    file_path: str | None = None
    extracted_text_path: str | None = None
    page_count: int | None = None
    extraction_status: ExtractionStatus = ExtractionStatus.NOT_APPLICABLE

    def __post_init__(self) -> None:
        for name in ("source_id", "intake_id"):
            if not isinstance(getattr(self, name), UUID):
                raise TypeError(f"{name} must be a UUID")
        if not isinstance(self.kind, ResearchIntakeKind):
            raise TypeError("kind must be a ResearchIntakeKind")
        if not isinstance(self.review_status, ResearchReviewStatus):
            raise TypeError("review_status must be a ResearchReviewStatus")
        if not isinstance(self.extraction_status, ExtractionStatus):
            raise TypeError("extraction_status must be an ExtractionStatus")
        for name in ("input_key", "submitted_value", "provider"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
            object.__setattr__(self, name, value.strip())
        if re.fullmatch(r"[0-9a-f]{64}", self.input_key) is None:
            raise ValueError("input_key must be a lowercase SHA-256 digest")
        object.__setattr__(
            self, "retrieved_at", _utc(self.retrieved_at, "retrieved_at")
        )
        object.__setattr__(self, "created_at", _utc(self.created_at, "created_at"))
        if self.reviewed_at is not None:
            object.__setattr__(
                self, "reviewed_at", _utc(self.reviewed_at, "reviewed_at")
            )
        for name in ("original_filename", "file_path", "extracted_text_path"):
            value = getattr(self, name)
            if value is not None:
                if not isinstance(value, str):
                    raise TypeError(f"{name} must be a string or None")
                object.__setattr__(self, name, value.strip() or None)
        if self.sha256 is not None:
            if (
                not isinstance(self.sha256, str)
                or re.fullmatch(r"[0-9a-f]{64}", self.sha256) is None
            ):
                raise ValueError("sha256 must be a lowercase SHA-256 digest")
        if self.page_count is not None and (
            type(self.page_count) is not int or self.page_count < 1
        ):
            raise ValueError("page_count must be a positive integer or None")
        if self.kind is ResearchIntakeKind.PDF:
            if self.extraction_status is ExtractionStatus.NOT_APPLICABLE:
                raise ValueError("PDF intake requires a text extraction status")
            if (
                self.sha256 is None
                or self.file_path is None
                or self.page_count is None
                or self.original_filename is None
            ):
                raise ValueError(
                    "PDF intake requires a stored file, filename, SHA-256, "
                    "and page count"
                )
            if (
                self.extraction_status is ExtractionStatus.COMPLETE
                and self.extracted_text_path is None
            ):
                raise ValueError(
                    "completed PDF extraction requires an extracted-text path"
                )
            if (
                self.extraction_status is ExtractionStatus.EMPTY
                and self.extracted_text_path is not None
            ):
                raise ValueError(
                    "empty PDF extraction cannot have an extracted-text path"
                )
        elif any(
            value is not None
            for value in (
                self.original_filename,
                self.sha256,
                self.file_path,
                self.extracted_text_path,
                self.page_count,
            )
        ):
            raise ValueError("file metadata is only valid for PDF intake")
        if self.extraction_status is not ExtractionStatus.NOT_APPLICABLE:
            if self.kind is not ResearchIntakeKind.PDF:
                raise ValueError("text extraction status is only valid for PDF intake")
        if self.review_status is ResearchReviewStatus.PENDING and self.reviewed_at:
            raise ValueError("pending intake cannot have reviewed_at")
        if (
            self.review_status is not ResearchReviewStatus.PENDING
            and not self.reviewed_at
        ):
            raise ValueError("reviewed intake requires reviewed_at")
