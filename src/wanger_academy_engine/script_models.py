"""Domain models for plan-backed script drafts."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class ScriptDraftStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"


@dataclass(frozen=True, slots=True)
class ScriptDraft:
    script_id: UUID
    plan_id: UUID
    document_id: UUID
    status: ScriptDraftStatus
    template_version: str
    created_at: datetime
    updated_at: datetime
