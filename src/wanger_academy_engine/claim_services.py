"""Application service for claim and evidence workflows."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from wanger_academy_engine.claim_models import (
    Claim,
    ClaimEvidence,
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

    def attach_evidence(
        self,
        claim_id: UUID,
        source_id: UUID,
        *,
        relationship: EvidenceRelationship,
        location: str | None = None,
        notes: str | None = None,
    ) -> ClaimEvidence:
        try:
            return self._repository.attach_evidence(
                claim_id,
                source_id,
                relationship=relationship,
                location=location,
                notes=notes,
            )
        except MissingClaimError as exc:
            raise ClaimNotFoundError(str(exc)) from exc
        except MissingClaimSourceError as exc:
            raise ClaimSourceNotFoundError(str(exc)) from exc

    def detach_evidence(self, claim_id: UUID, source_id: UUID) -> bool:
        return self._repository.detach_evidence(claim_id, source_id)

    def list_evidence(self, claim_id: UUID) -> tuple[ClaimEvidence, ...]:
        if self._repository.get(claim_id) is None:
            raise ClaimNotFoundError(f"Claim {claim_id} was not found.")
        return self._repository.list_evidence(claim_id)

    def evidence_summary(self, claim_id: UUID) -> EvidenceSummary:
        if self._repository.get(claim_id) is None:
            raise ClaimNotFoundError(f"Claim {claim_id} was not found.")
        return summarize_evidence(self._repository.list_evidence(claim_id))

    def attach_to_project(
        self, project_id: UUID, claim_id: UUID, *, notes: str | None = None
    ) -> ProjectClaim:
        try:
            return self._repository.attach_to_project(
                project_id, claim_id, notes=notes
            )
        except MissingClaimError as exc:
            raise ClaimNotFoundError(str(exc)) from exc
        except MissingClaimProjectError as exc:
            raise ClaimProjectNotFoundError(str(exc)) from exc

    def detach_from_project(self, project_id: UUID, claim_id: UUID) -> bool:
        return self._repository.detach_from_project(project_id, claim_id)

    def list_for_project(self, project_id: UUID) -> tuple[ProjectClaim, ...]:
        return self._repository.list_for_project(project_id)
