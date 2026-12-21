"""Immutable domain models for documents, sections, and claim citations."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4


def _now() -> datetime:
    return datetime.now(UTC)


def _text(name: str, value: str, *, required: bool = True) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    result = value.strip()
    if required and not result:
        raise ValueError(f"{name} must not be empty")
    return result


def _timestamp(name: str, value: datetime) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


class DocumentType(StrEnum):
    SCRIPT = "script"
    NOTES = "notes"


@dataclass(frozen=True, slots=True)
class ContentDocument:
    project_id: UUID
    title: str
    language: str
    document_type: DocumentType = DocumentType.SCRIPT
    document_id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        if not isinstance(self.project_id, UUID) or not isinstance(
            self.document_id, UUID
        ):
            raise TypeError("project_id and document_id must be UUID values")
        object.__setattr__(self, "title", _text("title", self.title))
        language = _text("language", self.language)
        if (
            len(language) != 2
            or not language.isascii()
            or not language.islower()
            or not language.isalpha()
        ):
            raise ValueError("language must be a two-letter lowercase code")
        object.__setattr__(self, "language", language)
        if not isinstance(self.document_type, DocumentType):
            raise TypeError("document_type must be a DocumentType")
        created = _timestamp("created_at", self.created_at)
        updated = _timestamp("updated_at", self.updated_at)
        if updated < created:
            raise ValueError("updated_at must not precede created_at")
        object.__setattr__(self, "created_at", created)
        object.__setattr__(self, "updated_at", updated)


@dataclass(frozen=True, slots=True)
class DocumentSection:
    document_id: UUID
    section_key: str
    title: str
    position: int
    body: str = ""
    section_id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        if not isinstance(self.document_id, UUID) or not isinstance(
            self.section_id, UUID
        ):
            raise TypeError("document_id and section_id must be UUID values")
        object.__setattr__(self, "section_key", _text("section_key", self.section_key))
        object.__setattr__(self, "title", _text("title", self.title))
        if not isinstance(self.body, str):
            raise TypeError("body must be a string")
        if type(self.position) is not int or self.position < 0:
            raise ValueError("position must be a non-negative integer")
        created = _timestamp("created_at", self.created_at)
        updated = _timestamp("updated_at", self.updated_at)
        if updated < created:
            raise ValueError("updated_at must not precede created_at")
        object.__setattr__(self, "created_at", created)
        object.__setattr__(self, "updated_at", updated)


@dataclass(frozen=True, slots=True)
class Citation:
    section_id: UUID
    claim_id: UUID
    locator: str = ""
    note: str | None = None
    position: int = 0
    citation_id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        if not all(
            isinstance(item, UUID)
            for item in (self.section_id, self.claim_id, self.citation_id)
        ):
            raise TypeError("citation identifiers must be UUID values")
        object.__setattr__(
            self, "locator", _text("locator", self.locator, required=False)
        )
        if self.note is not None:
            object.__setattr__(
                self, "note", _text("note", self.note, required=False) or None
            )
        if type(self.position) is not int or self.position < 0:
            raise ValueError("position must be a non-negative integer")
        object.__setattr__(
            self, "created_at", _timestamp("created_at", self.created_at)
        )


@dataclass(frozen=True, slots=True)
class IntegrityFinding:
    code: str
    severity: str
    message: str
    section_id: UUID | None = None
    citation_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class RevisionEvidence:
    revision_citation_evidence_id: UUID
    original_evidence_id: UUID
    source_id: UUID
    relationship: str
    location: str
    excerpt_text: str | None
    notes: str | None
    added_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class RevisionBibliographySource:
    source_id: UUID
    title: str
    source_type: str
    authors: tuple[str, ...]
    publisher: str | None
    publication_date: str | None
    doi: str | None
    url: str | None
    language: str | None
    abstract: str | None
    accessed_at: datetime | None
    source_created_at: datetime
    source_updated_at: datetime


@dataclass(frozen=True, slots=True)
class RevisionCitation:
    revision_citation_id: UUID
    original_citation_id: UUID
    original_claim_id: UUID
    claim_statement: str
    locator: str
    note: str | None
    position: int
    evidence: tuple[RevisionEvidence, ...] = ()


@dataclass(frozen=True, slots=True)
class RevisionSection:
    revision_section_id: UUID
    original_section_id: UUID
    section_key: str
    title: str
    body: str
    position: int
    citations: tuple[RevisionCitation, ...] = ()


@dataclass(frozen=True, slots=True)
class DocumentRevision:
    revision_id: UUID
    document_id: UUID
    revision_number: int
    title: str
    language: str
    document_type: DocumentType
    change_note: str | None
    created_at: datetime
    sections: tuple[RevisionSection, ...] = ()
    evidence_snapshot_version: int = 0
    bibliography_sources: tuple[RevisionBibliographySource, ...] = ()


@dataclass(frozen=True, slots=True)
class RevisionChange:
    """One deterministic structural change between two document revisions."""

    entity: str
    action: str
    section_key: str | None = None
    item_key: str | None = None
    fields: tuple[str, ...] = ()
