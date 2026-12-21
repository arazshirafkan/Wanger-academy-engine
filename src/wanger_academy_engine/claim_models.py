"""Immutable domain models for claims and their evidence passages."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

MAX_EVIDENCE_EXCERPT_LENGTH = 500


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _normalize_text(
    name: str, value: str | None, *, required: bool = False
) -> str | None:
    if value is None:
        if required:
            raise TypeError(f"{name} must be a string")
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string or None")
    normalized = value.strip()
    if not normalized:
        if required:
            raise ValueError(f"{name} must not be empty")
        return None
    return normalized


def _as_utc(name: str, value: datetime) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


class EvidenceRelationship(StrEnum):
    """How a particular source passage relates to a claim."""

    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    CONTEXTUALIZES = "contextualizes"


class EvidenceSummary(StrEnum):
    """Derived summary of linked evidence, never a truth verdict."""

    INSUFFICIENT = "insufficient"
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    MIXED = "mixed"


@dataclass(frozen=True, slots=True)
class Claim:
    """One independently assessable factual or technical proposition."""

    statement: str
    claim_id: UUID = field(default_factory=uuid4)
    context: str | None = None
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "statement",
            _normalize_text("statement", self.statement, required=True),
        )
        object.__setattr__(self, "context", _normalize_text("context", self.context))
        if not isinstance(self.claim_id, UUID):
            raise TypeError("claim_id must be a UUID")
        created = _as_utc("created_at", self.created_at)
        updated = _as_utc("updated_at", self.updated_at)
        if updated < created:
            raise ValueError("updated_at must not be earlier than created_at")
        object.__setattr__(self, "created_at", created)
        object.__setattr__(self, "updated_at", updated)


@dataclass(frozen=True, slots=True)
class EvidencePassage:
    """One individually identified research passage linking a claim and source."""

    claim_id: UUID
    source_id: UUID
    relationship: EvidenceRelationship
    location: str = ""
    notes: str | None = None
    added_at: datetime = field(default_factory=_utc_now)
    evidence_id: UUID = field(default_factory=uuid4)
    excerpt_text: str | None = None
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not all(
            isinstance(value, UUID)
            for value in (self.evidence_id, self.claim_id, self.source_id)
        ):
            raise TypeError("evidence_id, claim_id, and source_id must be UUID values")
        if not isinstance(self.relationship, EvidenceRelationship):
            raise TypeError("relationship must be an EvidenceRelationship")
        if self.location is None:
            object.__setattr__(self, "location", "")
        elif not isinstance(self.location, str):
            raise TypeError("location must be a string")
        else:
            object.__setattr__(self, "location", self.location.strip())
        excerpt = _normalize_text("excerpt_text", self.excerpt_text)
        if excerpt is not None and len(excerpt) > MAX_EVIDENCE_EXCERPT_LENGTH:
            raise ValueError(
                f"excerpt_text must not exceed {MAX_EVIDENCE_EXCERPT_LENGTH} characters"
            )
        object.__setattr__(self, "excerpt_text", excerpt)
        object.__setattr__(self, "notes", _normalize_text("notes", self.notes))
        added = _as_utc("added_at", self.added_at)
        updated = _as_utc("updated_at", self.updated_at)
        if updated < added:
            raise ValueError("updated_at must not be earlier than added_at")
        object.__setattr__(self, "added_at", added)
        object.__setattr__(self, "updated_at", updated)


# Transitional import alias. New code should use EvidencePassage.
ClaimEvidence = EvidencePassage


@dataclass(frozen=True, slots=True)
class ProjectClaim:
    """Project-specific association for a reusable claim."""

    project_id: UUID
    claim_id: UUID
    notes: str | None = None
    added_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not isinstance(self.project_id, UUID) or not isinstance(self.claim_id, UUID):
            raise TypeError("project_id and claim_id must be UUID values")
        object.__setattr__(self, "notes", _normalize_text("notes", self.notes))
        object.__setattr__(self, "added_at", _as_utc("added_at", self.added_at))


def summarize_evidence(
    evidence: tuple[EvidencePassage, ...] | list[EvidencePassage],
) -> EvidenceSummary:
    """Derive a descriptive summary from passage polarity, not source truth."""
    if any(not isinstance(item, EvidencePassage) for item in evidence):
        raise TypeError("evidence must contain EvidencePassage values")
    supports = any(
        item.relationship is EvidenceRelationship.SUPPORTS for item in evidence
    )
    contradicts = any(
        item.relationship is EvidenceRelationship.CONTRADICTS for item in evidence
    )
    if supports and contradicts:
        return EvidenceSummary.MIXED
    if supports:
        return EvidenceSummary.SUPPORTED
    if contradicts:
        return EvidenceSummary.CONTRADICTED
    return EvidenceSummary.INSUFFICIENT
