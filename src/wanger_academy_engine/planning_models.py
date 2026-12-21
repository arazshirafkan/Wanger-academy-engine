"""Immutable domain models for educational content planning."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4


def _now() -> datetime:
    return datetime.now(UTC)


def _text(name: str, value: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{name} must not be empty")
    return normalized


def _utc(name: str, value: datetime) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


class ContentPlanStatus(StrEnum):
    """Editorial lifecycle state of a content plan."""

    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"


@dataclass(frozen=True, slots=True)
class ContentPlan:
    """An educational plan that precedes script drafting."""

    project_id: UUID
    title: str
    audience_profile: str
    prior_knowledge: str
    scope_in: str
    scope_out: str
    language: str
    target_duration_minutes: int | None = None
    status: ContentPlanStatus = ContentPlanStatus.DRAFT
    plan_id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        if not isinstance(self.project_id, UUID) or not isinstance(self.plan_id, UUID):
            raise TypeError("project_id and plan_id must be UUID values")
        for name in (
            "title",
            "audience_profile",
            "prior_knowledge",
            "scope_in",
            "scope_out",
        ):
            object.__setattr__(self, name, _text(name, getattr(self, name)))
        language = _text("language", self.language)
        valid_language = (
            len(language) == 2
            and language.isascii()
            and language.isalpha()
            and language.islower()
        )
        if not valid_language:
            raise ValueError("language must be a two-letter lowercase code")
        object.__setattr__(self, "language", language)
        if self.target_duration_minutes is not None and (
            type(self.target_duration_minutes) is not int
            or self.target_duration_minutes <= 0
        ):
            raise ValueError(
                "target_duration_minutes must be a positive integer or None"
            )
        if not isinstance(self.status, ContentPlanStatus):
            raise TypeError("status must be a ContentPlanStatus")
        created = _utc("created_at", self.created_at)
        updated = _utc("updated_at", self.updated_at)
        if updated < created:
            raise ValueError("updated_at must not precede created_at")
        object.__setattr__(self, "created_at", created)
        object.__setattr__(self, "updated_at", updated)


@dataclass(frozen=True, slots=True)
class LearningObjective:
    """A measurable learning outcome belonging to a content plan."""

    plan_id: UUID
    statement: str
    objective_id: UUID = field(default_factory=uuid4)
    position: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.plan_id, UUID) or not isinstance(
            self.objective_id, UUID
        ):
            raise TypeError("plan_id and objective_id must be UUID values")
        object.__setattr__(self, "statement", _text("statement", self.statement))
        if type(self.position) is not int or self.position < 0:
            raise ValueError("position must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class PlanChapter:
    """An ordered chapter in an educational narrative."""

    plan_id: UUID
    chapter_key: str
    title: str
    summary: str
    position: int
    estimated_minutes: int
    chapter_id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if not isinstance(self.plan_id, UUID) or not isinstance(self.chapter_id, UUID):
            raise TypeError("plan_id and chapter_id must be UUID values")
        for name in ("chapter_key", "title", "summary"):
            object.__setattr__(self, name, _text(name, getattr(self, name)))
        if type(self.position) is not int or self.position < 0:
            raise ValueError("position must be a non-negative integer")
        if type(self.estimated_minutes) is not int or self.estimated_minutes <= 0:
            raise ValueError("estimated_minutes must be a positive integer")
