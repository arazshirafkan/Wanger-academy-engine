"""Application service for claim and evidence workflows."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from wanger_academy_engine.claim_models import (
    Claim,
    EvidencePassage,
    EvidenceRelationship,
    EvidenceSummary,
    ProjectClaim,
    summarize_evidence,
)
from wanger_academy_engine.claim_repositories import (
    ClaimRepository,
    MissingClaimError,
    MissingClaimProjectError,
    MissingClaimSourceError,
)


class ClaimNotFoundError(LookupError):
    """Raised when a requested claim does not exist."""


class ClaimSourceNotFoundError(LookupError):
    """Raised when a requested evidence source does not exist."""


class ClaimProjectNotFoundError(LookupError):
    """Raised when a requested project does not exist."""


_UNSET = object()


class ClaimService:
    """Coordinate claim lifecycle, evidence, and project associations."""

    def __init__(self, repository: ClaimRepository) -> None:
        self._repository = repository

    def create_claim(self, statement: str, *, context: str | None = None) -> Claim:
        claim = Claim(statement=statement, context=context)
        self._repository.save(claim)
        return claim

    def save_claim(self, claim: Claim) -> Claim:
        existing = self._repository.get(claim.claim_id)
        if existing is not None:
            claim = replace(
                claim,
                created_at=existing.created_at,
                updated_at=datetime.now(UTC),
            )
        self._repository.save(claim)
        return claim

    def get_claim(self, claim_id: UUID) -> Claim | None:
        return self._repository.get(claim_id)

    def search_claims(
        self, query: str = "", *, limit: int = 50, offset: int = 0
    ) -> tuple[Claim, ...]:
        return self._repository.search(query, limit=limit, offset=offset)

    def add_evidence_passage(
        self,
        claim_id: UUID,
        source_id: UUID,
        *,
        relationship: EvidenceRelationship,
        location: str = "",
        excerpt_text: str | None = None,
        notes: str | None = None,
    ) -> EvidencePassage:
        try:
            return self._repository.add_evidence_passage(
                claim_id,
                source_id,
                relationship=relationship,
                location=location,
                excerpt_text=excerpt_text,
                notes=notes,
            )
        except MissingClaimError as exc:
            raise ClaimNotFoundError(str(exc)) from exc
        except MissingClaimSourceError as exc:
            raise ClaimSourceNotFoundError(str(exc)) from exc

    def get_evidence_passage(self, evidence_id: UUID) -> EvidencePassage | None:
        return self._repository.get_evidence_passage(evidence_id)

    def update_evidence_passage(
        self,
        evidence_id: UUID,
        *,
        relationship: EvidenceRelationship | object = _UNSET,
        location: str | None | object = _UNSET,
        excerpt_text: str | None | object = _UNSET,
        notes: str | None | object = _UNSET,
    ) -> EvidencePassage:
        changes = {}
        for name, value in (
            ("relationship", relationship),
            ("location", location),
            ("excerpt_text", excerpt_text),
            ("notes", notes),
        ):
            if value is not _UNSET:
                changes[name] = value
        return self._repository.update_evidence_passage(evidence_id, **changes)

    def detach_evidence_passage(self, evidence_id: UUID) -> bool:
        return self._repository.detach_evidence_passage(evidence_id)

    def list_evidence_passages(
        self,
        claim_id: UUID,
        *,
        relationship: EvidenceRelationship | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[EvidencePassage, ...]:
        if self._repository.get(claim_id) is None:
            raise ClaimNotFoundError(f"Claim {claim_id} was not found.")
        return self._repository.list_evidence_passages(
            claim_id, relationship=relationship, limit=limit, offset=offset
        )

    def list_evidence_passages_for_source(
        self, source_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> tuple[EvidencePassage, ...]:
        return self._repository.list_evidence_passages_for_source(
            source_id, limit=limit, offset=offset
        )

    # Transitional wrappers retained for callers using the previous service API.
    def attach_evidence(
        self,
        claim_id: UUID,
        source_id: UUID,
        *,
        relationship: EvidenceRelationship,
        location: str | None = None,
        notes: str | None = None,
    ) -> EvidencePassage:
        return self.add_evidence_passage(
            claim_id,
            source_id,
            relationship=relationship,
            location=location or "",
            notes=notes,
        )

    def detach_evidence(self, claim_id: UUID, source_id: UUID) -> bool:
        return self._repository.detach_evidence(claim_id, source_id)

    def list_evidence(self, claim_id: UUID) -> tuple[EvidencePassage, ...]:
        passages = []
        offset = 0
        while True:
            batch = self.list_evidence_passages(
                claim_id, limit=500, offset=offset
            )
            passages.extend(batch)
            if len(batch) < 500:
                break
            offset += len(batch)
        return tuple(passages)

    def evidence_summary(self, claim_id: UUID) -> EvidenceSummary:
        if self._repository.get(claim_id) is None:
            raise ClaimNotFoundError(f"Claim {claim_id} was not found.")
        passages = []
        offset = 0
        while True:
            batch = self._repository.list_evidence_passages(
                claim_id, limit=500, offset=offset
            )
            passages.extend(batch)
            if len(batch) < 500:
                break
            offset += len(batch)
        return summarize_evidence(passages)

    def attach_to_project(
        self, project_id: UUID, claim_id: UUID, *, notes: str | None = None
    ) -> ProjectClaim:
        try:
            return self._repository.attach_to_project(project_id, claim_id, notes=notes)
        except MissingClaimError as exc:
            raise ClaimNotFoundError(str(exc)) from exc
        except MissingClaimProjectError as exc:
            raise ClaimProjectNotFoundError(str(exc)) from exc

    def detach_from_project(self, project_id: UUID, claim_id: UUID) -> bool:
        return self._repository.detach_from_project(project_id, claim_id)

    def list_for_project(self, project_id: UUID) -> tuple[ProjectClaim, ...]:
        return self._repository.list_for_project(project_id)
