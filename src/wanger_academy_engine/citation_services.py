"""Application services for documentary documents and citation integrity."""

from datetime import UTC, datetime
from uuid import UUID

from wanger_academy_engine.citation_models import (
    Citation,
    ContentDocument,
    DocumentRevision,
    DocumentSection,
    DocumentType,
    IntegrityFinding,
    RevisionChange,
)
from wanger_academy_engine.citation_repositories import (
    CitationRepository,
    MissingDocumentError,
    MissingSectionError,
)
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.repositories import ResearchSourceRepository


class CitationService:
    def __init__(
        self,
        repository: CitationRepository,
        claims: ClaimRepository,
        sources: ResearchSourceRepository,
    ) -> None:
        self._repository = repository
        self._claims = claims
        self._sources = sources

    def create_document(
        self,
        project_id: UUID,
        title: str,
        *,
        language: str,
        document_type: DocumentType = DocumentType.SCRIPT,
    ) -> ContentDocument:
        document = ContentDocument(
            project_id=project_id,
            title=title,
            language=language,
            document_type=document_type,
        )
        return self._repository.create_document(document)

    def list_documents(self, project_id: UUID) -> tuple[ContentDocument, ...]:
        return self._repository.list_documents(project_id)

    def get_document(self, document_id: UUID) -> ContentDocument | None:
        return self._repository.get_document(document_id)

    def update_document(
        self,
        document_id: UUID,
        *,
        title: str | None = None,
        language: str | None = None,
        document_type: DocumentType | None = None,
    ) -> ContentDocument:
        existing = self._repository.get_document(document_id)
        if existing is None:
            raise MissingDocumentError(f"Document {document_id} was not found.")
        return self._repository.update_document(
            ContentDocument(
                document_id=existing.document_id,
                project_id=existing.project_id,
                title=existing.title if title is None else title,
                language=existing.language if language is None else language,
                document_type=(
                    existing.document_type if document_type is None else document_type
                ),
                created_at=existing.created_at,
                updated_at=datetime.now(UTC),
            )
        )

    def add_section(
        self,
        document_id: UUID,
        section_key: str,
        title: str,
        *,
        position: int,
        body: str = "",
    ) -> DocumentSection:
        return self._repository.add_section(
            DocumentSection(
                document_id=document_id,
                section_key=section_key,
                title=title,
                position=position,
                body=body,
            )
        )

    def update_section(
        self,
        section_id: UUID,
        *,
        title: str | None = None,
        body: str | None = None,
        position: int | None = None,
    ) -> DocumentSection:
        existing = self._repository.get_section(section_id)
        if existing is None:
            raise MissingSectionError(f"Section {section_id} was not found.")
        return self._repository.update_section(
            DocumentSection(
                section_id=existing.section_id,
                document_id=existing.document_id,
                section_key=existing.section_key,
                title=existing.title if title is None else title,
                body=existing.body if body is None else body,
                position=existing.position if position is None else position,
                created_at=existing.created_at,
                updated_at=datetime.now(UTC),
            ),
            reorder=position is not None,
        )

    def list_sections(self, document_id: UUID) -> tuple[DocumentSection, ...]:
        return self._repository.list_sections(document_id)

    def attach(
        self,
        section_id: UUID,
        claim_id: UUID,
        *,
        locator: str = "",
        note: str | None = None,
        position: int = 0,
    ) -> Citation:
        return self._repository.attach_citation(
            Citation(
                section_id=section_id,
                claim_id=claim_id,
                locator=locator,
                note=note,
                position=position,
            )
        )

    def list_citations(self, section_id: UUID) -> tuple[Citation, ...]:
        return self._repository.list_citations(section_id)

    def detach(self, citation_id: UUID) -> bool:
        return self._repository.detach_citation(citation_id)

    def create_revision(
        self, document_id: UUID, *, change_note: str | None = None
    ) -> DocumentRevision:
        return self._repository.create_revision(document_id, change_note=change_note)

    def get_revision(self, revision_id: UUID) -> DocumentRevision | None:
        return self._repository.get_revision(revision_id)

    def list_revisions(self, document_id: UUID) -> tuple[DocumentRevision, ...]:
        if self._repository.get_document(document_id) is None:
            raise MissingDocumentError(f"Document {document_id} was not found.")
        return self._repository.list_revisions(document_id)

    def compare_revisions(
        self, revision_a_id: UUID, revision_b_id: UUID
    ) -> tuple[RevisionChange, ...]:
        """Return a deterministic structural diff using immutable snapshots only."""
        revision_a = self._repository.get_revision(revision_a_id)
        revision_b = self._repository.get_revision(revision_b_id)
        if revision_a is None:
            raise LookupError(f"Revision {revision_a_id} was not found.")
        if revision_b is None:
            raise LookupError(f"Revision {revision_b_id} was not found.")
        if revision_a.document_id != revision_b.document_id:
            raise ValueError("revisions must belong to the same document")

        changes: list[RevisionChange] = []
        document_fields = tuple(
            name
            for name in ("title", "language", "document_type")
            if getattr(revision_a, name) != getattr(revision_b, name)
        )
        if document_fields:
            changes.append(
                RevisionChange("document", "changed", fields=document_fields)
            )

        sections_a = {item.section_key: item for item in revision_a.sections}
        sections_b = {item.section_key: item for item in revision_b.sections}
        for section_key in sorted(sections_a.keys() | sections_b.keys()):
            before = sections_a.get(section_key)
            after = sections_b.get(section_key)
            if before is None:
                changes.append(RevisionChange("section", "added", section_key))
                continue
            if after is None:
                changes.append(RevisionChange("section", "removed", section_key))
                continue
            section_fields = tuple(
                name
                for name in ("title", "body", "position")
                if getattr(before, name) != getattr(after, name)
            )
            if section_fields:
                changes.append(
                    RevisionChange(
                        "section", "changed", section_key, fields=section_fields
                    )
                )

            citations_a = {
                str(item.original_citation_id): item for item in before.citations
            }
            citations_b = {
                str(item.original_citation_id): item for item in after.citations
            }
            for citation_key in sorted(citations_a.keys() | citations_b.keys()):
                citation_before = citations_a.get(citation_key)
                citation_after = citations_b.get(citation_key)
                if citation_before is None:
                    changes.append(
                        RevisionChange("citation", "added", section_key, citation_key)
                    )
                elif citation_after is None:
                    changes.append(
                        RevisionChange("citation", "removed", section_key, citation_key)
                    )
                else:
                    citation_fields = tuple(
                        name
                        for name in ("claim_statement", "locator", "note", "position")
                        if getattr(citation_before, name)
                        != getattr(citation_after, name)
                    )
                    if citation_fields:
                        changes.append(
                            RevisionChange(
                                "citation",
                                "changed",
                                section_key,
                                citation_key,
                                citation_fields,
                            )
                        )
        return tuple(changes)

    def bibliography(self, document_id: UUID):
        if self._repository.get_document(document_id) is None:
            return None
        source_ids = set()
        for citation in self._repository.list_document_citations(document_id):
            offset = 0
            while True:
                passages = self._claims.list_evidence_passages(
                    citation.claim_id, limit=500, offset=offset
                )
                source_ids.update(item.source_id for item in passages)
                if len(passages) < 500:
                    break
                offset += len(passages)
        sources = [self._sources.get_source(source_id) for source_id in source_ids]
        return tuple(
            sorted(
                (source for source in sources if source is not None),
                key=lambda source: (source.title.casefold(), str(source.source_id)),
            )
        )

    def validate(self, document_id: UUID) -> tuple[IntegrityFinding, ...] | None:
        document = self._repository.get_document(document_id)
        if document is None:
            return None
        sections = self._repository.list_sections(document_id)
        findings: list[IntegrityFinding] = []
        if not sections:
            findings.append(
                IntegrityFinding(
                    "empty_document", "warning", "Document has no sections."
                )
            )
        for section in sections:
            items = self._repository.list_citations(section.section_id)
            if not items:
                findings.append(
                    IntegrityFinding(
                        "empty_section",
                        "info",
                        f"Section '{section.title}' has no citations.",
                        section.section_id,
                    )
                )
            for citation in items:
                evidence = self._claims.list_evidence(citation.claim_id)
                if not evidence:
                    findings.append(
                        IntegrityFinding(
                            "cited_claim_without_evidence",
                            "warning",
                            "Cited claim has no linked evidence.",
                            section.section_id,
                            citation.citation_id,
                        )
                    )
        return tuple(findings)
