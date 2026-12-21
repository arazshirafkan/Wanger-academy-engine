"""Immutable domain models for documentary projects and their workflow."""

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from urllib.parse import urlparse
from uuid import UUID, uuid4


class ProjectStatus(StrEnum):
    """Lifecycle state of a documentary project."""

    ACTIVE = "active"
    ON_HOLD = "on_hold"
    COMPLETED = "completed"


class StageType(StrEnum):
    """The standard ordered stages of a documentary workflow."""

    RESEARCH = "research"
    WRITING = "writing"
    PRODUCTION = "production"
    REVIEW = "review"
    PUBLICATION = "publication"


class StageStatus(StrEnum):
    """Lifecycle state for a documentary workflow stage."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"


@dataclass(frozen=True, slots=True)
class PipelineStage:
    """A standard workflow stage and its current status."""

    stage_type: StageType
    status: StageStatus = StageStatus.PENDING
    notes: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.stage_type, StageType):
            raise TypeError("stage_type must be a StageType")
        if not isinstance(self.status, StageStatus):
            raise TypeError("status must be a StageStatus")
        if self.notes is not None:
            if not isinstance(self.notes, str):
                raise TypeError("notes must be a string or None")
            normalized_notes = self.notes.strip()
            object.__setattr__(self, "notes", normalized_notes or None)


def _utc_now() -> datetime:
    """Return the current timezone-aware UTC time."""
    return datetime.now(UTC)


def _default_stages() -> tuple[PipelineStage, ...]:
    """Create the standard stages in their defined order."""
    return tuple(PipelineStage(stage_type=stage) for stage in StageType)


@dataclass(frozen=True, slots=True)
class DocumentaryProject:
    """A documentary project and its ordered workflow stages."""

    title: str
    project_id: UUID = field(default_factory=uuid4)
    summary: str | None = None
    topic: str | None = None
    languages: frozenset[str] = field(default_factory=frozenset)
    audience: str | None = None
    status: ProjectStatus = ProjectStatus.ACTIVE
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)
    target_release_date: date | None = None
    stages: tuple[PipelineStage, ...] = field(default_factory=_default_stages)
    archived_at: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.title, str):
            raise TypeError("title must be a string")
        self._normalize_optional_text("title", allow_none=False)
        for field_name in ("summary", "topic", "audience"):
            self._normalize_optional_text(field_name, allow_none=True)

        if not isinstance(self.project_id, UUID):
            raise TypeError("project_id must be a UUID")
        if not isinstance(self.status, ProjectStatus):
            raise TypeError("status must be a ProjectStatus")

        if not isinstance(self.languages, (set, frozenset)):
            raise TypeError("languages must be a set or frozenset of language codes")
        normalized_languages = frozenset(self.languages)
        for language in normalized_languages:
            if (
                not isinstance(language, str)
                or re.fullmatch(r"[a-z]{2}", language) is None
            ):
                raise ValueError(
                    "each language code must contain exactly two lowercase letters"
                )
        object.__setattr__(self, "languages", normalized_languages)

        object.__setattr__(
            self,
            "created_at",
            self._as_utc("created_at", self.created_at),
        )
        object.__setattr__(
            self,
            "updated_at",
            self._as_utc("updated_at", self.updated_at),
        )
        if self.updated_at < self.created_at:
            raise ValueError("updated_at must not be earlier than created_at")

        if self.archived_at is not None:
            object.__setattr__(
                self,
                "archived_at",
                self._as_utc("archived_at", self.archived_at),
            )

        if self.target_release_date is not None and (
            not isinstance(self.target_release_date, date)
            or isinstance(self.target_release_date, datetime)
        ):
            raise TypeError("target_release_date must be a date or None")

        if not isinstance(self.stages, (tuple, list)):
            raise TypeError("stages must be a tuple or list of PipelineStage values")
        normalized_stages = tuple(self.stages)
        if any(not isinstance(stage, PipelineStage) for stage in normalized_stages):
            raise TypeError("each stage must be a PipelineStage")
        expected_order = tuple(StageType)
        actual_order = tuple(stage.stage_type for stage in normalized_stages)
        if len(normalized_stages) != len(expected_order):
            raise ValueError("stages must contain exactly five standard stages")
        if len(set(actual_order)) != len(actual_order):
            raise ValueError("stages must not contain duplicate stage types")
        if actual_order != expected_order:
            raise ValueError("stages must be in the standard workflow order")
        object.__setattr__(self, "stages", normalized_stages)

    def _normalize_optional_text(self, field_name: str, *, allow_none: bool) -> None:
        value = getattr(self, field_name)
        if value is None and allow_none:
            return
        if not isinstance(value, str):
            expected = "a string or None" if allow_none else "a string"
            raise TypeError(f"{field_name} must be {expected}")
        normalized = value.strip()
        if not normalized:
            if allow_none:
                object.__setattr__(self, field_name, None)
                return
            raise ValueError(f"{field_name} must not be empty")
        object.__setattr__(self, field_name, normalized)

    @staticmethod
    def _as_utc(field_name: str, value: datetime) -> datetime:
        if not isinstance(value, datetime):
            raise TypeError(f"{field_name} must be a datetime")
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{field_name} must be timezone-aware")
        return value.astimezone(UTC)


class SourceType(StrEnum):
    """Supported bibliographic source categories."""

    JOURNAL_ARTICLE = "journal_article"
    BOOK = "book"
    BOOK_CHAPTER = "book_chapter"
    CONFERENCE_PAPER = "conference_paper"
    TECHNICAL_REPORT = "technical_report"
    STANDARD = "standard"
    THESIS = "thesis"
    DATASET = "dataset"
    WEBSITE = "website"
    OTHER = "other"


class SourceRelevance(StrEnum):
    """How a source contributes to a documentary project."""

    PRIMARY = "primary"
    SUPPORTING = "supporting"
    BACKGROUND = "background"
    DISPUTED = "disputed"


def normalize_doi(value: str) -> str:
    """Normalize a bare DOI or DOI URL into a comparison key."""
    if not isinstance(value, str):
        raise TypeError("doi must be a string")
    normalized = value.strip()
    normalized = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", normalized, flags=re.I)
    normalized = re.sub(r"^doi:\s*", "", normalized, flags=re.I)
    normalized = normalized.strip().lower()
    if re.fullmatch(r"10\.\d{4,9}/[^\s]+", normalized) is None:
        raise ValueError("doi must be a valid DOI or DOI URL")
    return normalized


@dataclass(frozen=True, slots=True)
class ResearchSource:
    """Reusable bibliographic record; it is not proof of source validity."""

    title: str
    source_type: SourceType
    source_id: UUID = field(default_factory=uuid4)
    authors: tuple[str, ...] = ()
    publisher: str | None = None
    publication_date: date | None = None
    doi: str | None = None
    url: str | None = None
    language: str | None = None
    abstract: str | None = None
    accessed_at: datetime | None = None
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not isinstance(self.title, str):
            raise TypeError("title must be a string")
        title = self.title.strip()
        if not title:
            raise ValueError("title must not be empty")
        object.__setattr__(self, "title", title)
        if not isinstance(self.source_type, SourceType):
            raise TypeError("source_type must be a SourceType")
        if not isinstance(self.source_id, UUID):
            raise TypeError("source_id must be a UUID")
        if not isinstance(self.authors, (tuple, list)):
            raise TypeError("authors must be a tuple or list of strings")
        authors = tuple(
            author.strip() if isinstance(author, str) else author
            for author in self.authors
        )
        if any(not isinstance(author, str) or not author for author in authors):
            raise ValueError("authors must contain non-empty strings")
        object.__setattr__(self, "authors", authors)
        for name in ("publisher", "abstract"):
            value = getattr(self, name)
            if value is not None:
                if not isinstance(value, str):
                    raise TypeError(f"{name} must be a string or None")
                object.__setattr__(self, name, value.strip() or None)
        if self.publication_date is not None and (
            not isinstance(self.publication_date, date)
            or isinstance(self.publication_date, datetime)
        ):
            raise TypeError("publication_date must be a date or None")
        if self.doi is not None:
            if not isinstance(self.doi, str):
                raise TypeError("doi must be a string or None")
            display_doi = self.doi.strip()
            if display_doi:
                normalize_doi(display_doi)
            object.__setattr__(self, "doi", display_doi or None)
        if self.url is not None:
            if not isinstance(self.url, str):
                raise TypeError("url must be a string or None")
            normalized_url = self.url.strip()
            if normalized_url:
                parsed = urlparse(normalized_url)
                if (
                    parsed.scheme not in ("http", "https")
                    or not parsed.hostname
                ):
                    raise ValueError("url must be an absolute HTTP(S) URL")
            object.__setattr__(self, "url", normalized_url or None)
        if self.language is not None:
            if not isinstance(self.language, str):
                raise TypeError("language must be a string or None")
            normalized_language = self.language.strip()
            if normalized_language and re.fullmatch(
                r"[a-z]{2}", normalized_language
            ) is None:
                raise ValueError("language must be a two-letter lowercase code")
            object.__setattr__(self, "language", normalized_language or None)
        for name in ("created_at", "updated_at"):
            value = getattr(self, name)
            if not isinstance(value, datetime):
                raise TypeError(f"{name} must be a datetime")
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
            object.__setattr__(self, name, value.astimezone(UTC))
        if self.updated_at < self.created_at:
            raise ValueError("updated_at must not be earlier than created_at")
        if self.accessed_at is not None:
            if not isinstance(self.accessed_at, datetime):
                raise TypeError("accessed_at must be a datetime or None")
            if self.accessed_at.tzinfo is None or self.accessed_at.utcoffset() is None:
                raise ValueError("accessed_at must be timezone-aware")
            object.__setattr__(self, "accessed_at", self.accessed_at.astimezone(UTC))


@dataclass(frozen=True, slots=True)
class ProjectSource:
    """Project-specific association metadata for a reusable research source."""

    project_id: UUID
    source_id: UUID
    relevance: SourceRelevance = SourceRelevance.SUPPORTING
    notes: str | None = None
    added_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not isinstance(self.project_id, UUID) or not isinstance(
            self.source_id, UUID
        ):
            raise TypeError("project_id and source_id must be UUID values")
        if not isinstance(self.relevance, SourceRelevance):
            raise TypeError("relevance must be a SourceRelevance")
        if self.notes is not None:
            if not isinstance(self.notes, str):
                raise TypeError("notes must be a string or None")
            object.__setattr__(self, "notes", self.notes.strip() or None)
        if not isinstance(self.added_at, datetime):
            raise TypeError("added_at must be a datetime")
        if self.added_at.tzinfo is None or self.added_at.utcoffset() is None:
            raise ValueError("added_at must be timezone-aware")
        object.__setattr__(self, "added_at", self.added_at.astimezone(UTC))
