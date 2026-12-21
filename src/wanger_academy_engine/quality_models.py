"""Immutable editorial quality review result models."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class QualityFinding:
    code: str
    severity: str
    message: str
    section_key: str | None = None
    citation_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class QualityReport:
    revision_id: UUID
    document_id: UUID
    language: str
    section_count: int
    word_count: int
    estimated_minutes: float
    words_per_minute: int
    findings: tuple[QualityFinding, ...]
    compared_revision_id: UUID | None = None
