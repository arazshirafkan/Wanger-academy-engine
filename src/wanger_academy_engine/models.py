"""Small typed domain models used by the initial pipeline contract."""

from dataclasses import dataclass
from enum import StrEnum


class StageStatus(StrEnum):
    """Lifecycle state for a documentary workflow stage."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"


@dataclass(frozen=True, slots=True)
class DocumentaryProject:
    """Identity and working title for a documentary project."""

    project_id: str
    title: str


@dataclass(frozen=True, slots=True)
class PipelineStage:
    """A named workflow stage and its current status."""

    name: str
    status: StageStatus = StageStatus.PENDING
