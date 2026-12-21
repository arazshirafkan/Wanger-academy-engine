"""Domain contracts for storyboard planning and visual asset rights."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class VisualAssetType(StrEnum):
    IMAGE = "image"
    DIAGRAM = "diagram"
    VIDEO = "video"
    ANIMATION = "animation"
    AUDIO = "audio"
    OTHER = "other"


class RightsStatus(StrEnum):
    PENDING = "pending"
    CLEARED = "cleared"
    RESTRICTED = "restricted"
    UNKNOWN = "unknown"


class StoryboardStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"


@dataclass(frozen=True, slots=True)
class VisualAsset:
    asset_id: UUID
    project_id: UUID
    title: str
    asset_type: VisualAssetType
    source_uri: str | None
    local_path: str | None
    sha256: str | None
    creator: str | None
    rights_holder: str | None
    license_name: str | None
    license_url: str | None
    attribution_text: str | None
    rights_status: RightsStatus
    notes: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Storyboard:
    storyboard_id: UUID
    project_id: UUID
    script_id: UUID
    document_id: UUID
    title: str
    language: str
    status: StoryboardStatus
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class VisualScene:
    scene_id: UUID
    storyboard_id: UUID
    section_id: UUID
    scene_key: str
    title: str
    visual_brief: str
    shot_type: str
    animation_brief: str | None
    narration_cue: str | None
    position: int
