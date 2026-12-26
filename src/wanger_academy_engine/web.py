"""Optional local web application for Wanger Academy Engine."""

import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlparse
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from wanger_academy_engine.ai_assistant import AIAssistant, AIAssistantError
from wanger_academy_engine.backup import (
    BackupManager,
    finish_restore,
    relocate_media,
)
from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.citation_services import CitationService
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import ClaimService
from wanger_academy_engine.distribution import DistributionError, DistributionStore
from wanger_academy_engine.document_management import DocumentError, DocumentStore
from wanger_academy_engine.economy import EconomyError, EconomyStore
from wanger_academy_engine.email_delivery import (
    Mailer,
    event_message,
    invitation_message,
)
from wanger_academy_engine.infrastructure import (
    APIKeyStore,
    AuthenticationError,
    BudgetExceededError,
    EncryptedFileStore,
    IdentityStore,
    InfrastructureError,
    JobQueue,
    PermissionDeniedError,
    RateLimiter,
    ResourceGovernor,
    ResourceLimits,
    UnsafePathError,
    UsageLedger,
    configure_logging,
    open_file_store,
)
from wanger_academy_engine.job_runtime import EmbeddedWorkers, sidecar
from wanger_academy_engine.models import DocumentaryProject, ProjectStatus, StageType
from wanger_academy_engine.motion_graphics import (
    MotionTimelineError,
    build_motion_timeline,
    load_motion_timeline,
    save_motion_timeline,
)
from wanger_academy_engine.narration_audio import (
    latest_segment_audio,
    latest_track_audio,
    synthesize_narration_track,
)
from wanger_academy_engine.narration_models import NarrationStatus
from wanger_academy_engine.narration_providers import (
    EspeakNGProvider,
    TTSSynthesisError,
    TTSUnavailableError,
)
from wanger_academy_engine.narration_repositories import NarrationRepository
from wanger_academy_engine.narration_services import NarrationService
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.planning_services import ContentPlanningService
from wanger_academy_engine.production_studio import ProductionStudio
from wanger_academy_engine.publishing_center import PublishingCenter
from wanger_academy_engine.quality_services import EditorialQualityService
from wanger_academy_engine.release_workspace import ReleaseWorkspace
from wanger_academy_engine.rendering import (
    RenderPlanningError,
    build_render_manifest,
    save_render_manifest,
)
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.repurposing import DraftStore
from wanger_academy_engine.research_intake_repositories import ResearchIntakeRepository
from wanger_academy_engine.research_intake_services import ResearchIntakeService
from wanger_academy_engine.script_generation_repositories import (
    ScriptGenerationRepository,
)
from wanger_academy_engine.script_models import ScriptDraftStatus
from wanger_academy_engine.script_repositories import ScriptDevelopmentRepository
from wanger_academy_engine.script_services import ScriptDevelopmentService
from wanger_academy_engine.secret_vault import SecretVault, VaultKeyStore
from wanger_academy_engine.services import (
    ProjectNotFoundError,
    ProjectService,
    ResearchService,
)
from wanger_academy_engine.speech_providers import (
    CompatibleSpeechProvider,
    PiperProvider,
    SpeechRouter,
)
from wanger_academy_engine.storage import default_database_path
from wanger_academy_engine.team_management import TeamError, TeamStore
from wanger_academy_engine.templates import TemplateError, TemplateStore
from wanger_academy_engine.timeline_editor import TimelineStore
from wanger_academy_engine.upload_scanner import (
    MalwareDetectedError,
    ScannerUnavailableError,
    UploadScanner,
)
from wanger_academy_engine.visual_generation import (
    ComfyUIProvider,
    VisualGenerationError,
    build_visual_prompt,
    generate_and_register_image,
    register_generated_svg,
    render_infographic,
    render_technical_diagram,
)
from wanger_academy_engine.visual_models import RightsStatus, VisualAssetType
from wanger_academy_engine.visual_repositories import VisualRepository
from wanger_academy_engine.visual_services import VisualPlanningService
from wanger_academy_engine.web_platform_routes import register_platform_routes
from wanger_academy_engine.web_studio_routes import register_studio_routes
from wanger_academy_engine.workflow import (
    TaskPriority,
    TaskStatus,
    WorkflowNotFoundError,
    WorkflowRepository,
    WorkflowService,
)
from wanger_academy_engine.youtube_analytics import (
    AnalyticsError,
    AnalyticsReport,
    compare_reports,
    get_report,
    import_csv_report,
    list_reports,
    summarize_report,
)
from wanger_academy_engine.youtube_audience import (
    AudienceAnalyticsError,
    get_audience_report,
    list_audience_reports,
)
from wanger_academy_engine.youtube_packaging import ReleasePackageError
from wanger_academy_engine.youtube_publishing import upload_state_database_path


class AuthCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=1024)


class OwnerSetup(AuthCredentials):
    setup_code: str = Field(default="", max_length=200)


class APIKeyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_key: str = Field(min_length=1, max_length=4096)


class PlanRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(pattern="^(student|professional|studio|enterprise)$")


class ProcessingRecordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=80)
    seconds: int = Field(ge=0, le=604800)
    cost_usd: float = Field(default=0, ge=0, le=1000000)


class UsageBudgetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monthly_requests: int = Field(default=100, ge=1)
    monthly_input_tokens: int = Field(default=200000, ge=1)
    monthly_output_tokens: int = Field(default=100000, ge=1)
    monthly_cost_usd: float | None = Field(default=None, ge=0)
    input_price_per_million: float | None = Field(default=None, ge=0)
    output_price_per_million: float | None = Field(default=None, ge=0)


class AccountRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(pattern="^(admin|editor|viewer)$")


class AccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=1024)


class WorkspaceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)


class TeamInvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    role: str = Field(pattern="^(admin|editor|reviewer|viewer)$")


class InvitationAccept(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=256)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=1024)


class TeamRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(pattern="^(admin|editor|reviewer|viewer)$")


class ScriptCommentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=4000)
    section_id: UUID | None = None


class StageApprovalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_type: StageType
    decision: str = Field(pattern="^(approved|rejected)$")
    note: str | None = Field(default=None, max_length=1000)


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=2000)
    topic: str | None = Field(default=None, max_length=500)
    audience: str | None = Field(default=None, max_length=500)
    languages: list[str] = Field(default_factory=list, max_length=2)
    target_release_date: date | None = None


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_type: StageType
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    priority: TaskPriority = TaskPriority.NORMAL
    due_date: date | None = None


class TaskStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: TaskStatus
    note: str | None = Field(default=None, max_length=1000)


class BlockerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_type: StageType
    description: str = Field(min_length=1, max_length=1000)


class BlockerResolve(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution_note: str = Field(min_length=1, max_length=1000)


class AssetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    asset_type: VisualAssetType
    storage_path: str | None = Field(default=None, max_length=500)
    source_uri: str | None = Field(default=None, max_length=2000)
    creator: str | None = Field(default=None, max_length=300)
    rights_holder: str | None = Field(default=None, max_length=300)
    license_name: str | None = Field(default=None, max_length=300)
    license_url: str | None = Field(default=None, max_length=2000)
    attribution_text: str | None = Field(default=None, max_length=2000)
    rights_status: RightsStatus = RightsStatus.PENDING
    notes: str | None = Field(default=None, max_length=2000)


class SceneAssetAttach(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: UUID
    role: str = Field(default="primary", min_length=1, max_length=50)
    notes: str | None = Field(default=None, max_length=1000)


class AssetRightsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: RightsStatus
    note: str | None = Field(default=None, max_length=1000)


class VisualImageGenerate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    category: str = Field(pattern="^(architecture|documentary)$")
    subject: str = Field(min_length=1, max_length=500)
    context: str = Field(min_length=1, max_length=2000)
    style_id: str = Field(
        default="documentary", pattern="^(documentary|architectural|technical|minimal)$"
    )
    language: str = Field(default="en", pattern="^(fa|en)$")
    aspect_ratio: str = Field(default="16:9", pattern="^(16:9|4:3|1:1|9:16|3:2)$")
    creator: str | None = Field(default=None, max_length=300)
    source_uri: str | None = Field(default=None, max_length=2000)
    rights_holder: str | None = Field(default=None, max_length=300)
    license_name: str | None = Field(default=None, max_length=300)
    license_url: str | None = Field(default=None, max_length=2000)
    attribution_text: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=2000)


class VisualGraphicGenerate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graphic_type: str = Field(pattern="^(diagram|infographic)$")
    title: str = Field(min_length=1, max_length=160)
    nodes: list[str] = Field(default_factory=list, max_length=12)
    connections: list[tuple[int, int]] = Field(default_factory=list, max_length=24)
    facts: list[tuple[str, str]] = Field(default_factory=list, max_length=8)
    style_id: str = Field(
        default="technical", pattern="^(documentary|architectural|technical|minimal)$"
    )
    creator: str | None = Field(default=None, max_length=300)
    source_uri: str | None = Field(default=None, max_length=2000)
    rights_holder: str | None = Field(default=None, max_length=300)
    license_name: str | None = Field(
        default="Original generated graphic", max_length=300
    )
    license_url: str | None = Field(default=None, max_length=2000)
    attribution_text: str | None = Field(
        default="Generated by Wanger Academy Engine", max_length=2000
    )
    notes: str | None = Field(default=None, max_length=2000)


class DOIImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doi: str = Field(min_length=3, max_length=300)


class MotionTimelineCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    storyboard_id: UUID
    camera_motion: str = Field(
        default="slow",
        pattern="^(slow|static|zoom_in|zoom_out|pan_left|pan_right|pan_up|pan_down)$",
    )
    transition: str = Field(
        default="fade",
        pattern="^(cut|fade|wipeleft|slideright|smoothleft|circleopen|pixelize)$",
    )
    transition_ms: int = Field(default=500, ge=100, le=2000)
    effect: str = Field(
        default="none",
        pattern="^(none|grayscale|sepia|contrast|vignette)$",
    )
    scene_settings: dict[str, dict[str, object]] = Field(default_factory=dict)
    background_music_asset_id: UUID | None = None


class RenderManifestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    storyboard_id: UUID
    narration_track_id: UUID
    audio_asset_id: UUID
    motion_timeline_id: UUID | None = None
    output_path: str = Field(min_length=1, max_length=500)
    width: int = Field(default=1920, ge=640, le=3840)
    height: int = Field(default=1080, ge=360, le=3840)
    fps: int = Field(default=30, ge=1, le=60)


class RenderEnqueue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manifest_path: str = Field(min_length=1, max_length=500)
    idempotency_key: str | None = Field(default=None, max_length=200)
    priority: int = Field(default=0, ge=-100, le=100)


class ReleaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manifest_id: UUID
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=5000)
    language: str = Field(pattern="^(fa|en)$")
    category_id: str = Field(default="27", pattern=r"^\d{1,2}$")
    tags: list[str] = Field(default_factory=list, max_length=30)
    thumbnail_asset_id: UUID | None = None


class AnalyticsImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_id: str = Field(min_length=1, max_length=128)
    start_date: date
    end_date: date
    csv_text: str = Field(min_length=1, max_length=20 * 1024 * 1024)


class SectionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=300)
    body: str | None = Field(default=None, max_length=200000)
    position: int | None = Field(default=None, ge=0, le=10000)


class ScriptCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: UUID


class ScriptStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ScriptDraftStatus
    note: str | None = Field(default=None, max_length=1000)


class RevisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_note: str | None = Field(default=None, max_length=1000)


class StoryboardCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    script_id: UUID
    title: str = Field(min_length=1, max_length=300)


class SceneCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_id: UUID
    scene_key: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=300)
    visual_brief: str = Field(min_length=1, max_length=4000)
    shot_type: str = Field(default="medium", min_length=1, max_length=100)
    animation_brief: str | None = Field(default=None, max_length=4000)
    narration_cue: str | None = Field(default=None, max_length=2000)
    position: int = Field(default=0, ge=0, le=10000)


class SceneUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_key: str | None = Field(default=None, min_length=1, max_length=100)
    title: str | None = Field(default=None, min_length=1, max_length=300)
    visual_brief: str | None = Field(default=None, min_length=1, max_length=4000)
    shot_type: str | None = Field(default=None, min_length=1, max_length=100)
    animation_brief: str | None = Field(default=None, max_length=4000)
    narration_cue: str | None = Field(default=None, max_length=2000)
    position: int | None = Field(default=None, ge=0, le=10000)


class NarrationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision_id: UUID
    words_per_minute: int = Field(default=130, ge=60, le=300)


class NarrationAudioGenerate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voice: str = Field(min_length=1, max_length=150)
    speed: float = Field(default=1.0, ge=0.75, le=1.25)
    tone: str = Field(default="neutral", pattern="^(neutral|warm|energetic)$")
    pitch: int = Field(default=0, ge=-30, le=30)
    pause_ms: int = Field(default=0, ge=0, le=3000)
    segment_id: UUID | None = None


class NarrationTimingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=1000)


class NarrationStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: NarrationStatus
    note: str | None = Field(default=None, max_length=1000)


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=2000)
    topic: str | None = Field(default=None, max_length=500)
    audience: str | None = Field(default=None, max_length=500)
    languages: list[str] | None = Field(default=None, max_length=2)
    target_release_date: date | None = None
    status: ProjectStatus | None = None


class TemplateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    category: str = Field(pattern="^(architecture|civil|education|general)$")
    description: str = Field(default="", max_length=2000)
    document_sections: list[str] = Field(min_length=1, max_length=30)
    workflow_stages: list[dict[str, str]] = Field(min_length=2, max_length=20)
    channel_defaults: dict[str, str | int] = Field(default_factory=dict)


class TemplateDocumentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    language: str = Field(default="en", pattern="^(fa|en)$")


class TemplateApply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str = Field(min_length=1, max_length=100)


class ChannelSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: dict[str, str | int]


class WorkflowStageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(pattern="^(pending|in_progress|complete|blocked)$")


class AIProviderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: str = Field(
        pattern="^(local_rules|gemini|openai|local|openai_compatible)$"
    )
    model_id: str = Field(min_length=1, max_length=128)
    base_url: str | None = Field(default=None, max_length=500)


class AIKeyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: str = Field(min_length=1, max_length=4096)
    provider_id: str = Field(
        default="openai_compatible", pattern="^(gemini|openai|openai_compatible)$"
    )


class AIAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str = Field(pattern="^(research|document|image|quality|improvements)$")
    text: str = Field(default="", max_length=80000)
    include_memory: bool = False
    image_base64: str | None = Field(default=None, max_length=7000000)
    image_mime_type: str = Field(default="image/png", max_length=40)
    max_output_tokens: int = Field(default=1200, ge=64, le=4096)


class AIMemoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=4000)
    category: str = Field(pattern="^(decision|fact|preference|constraint|note)$")


class AIBudgetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    monthly_requests: int = Field(ge=1, le=100000)
    monthly_input_tokens: int = Field(ge=1, le=100000000)
    monthly_output_tokens: int = Field(ge=1, le=100000000)
    monthly_cost_usd: float | None = Field(default=None, ge=0)
    input_price_per_million: float | None = Field(default=None, ge=0)
    output_price_per_million: float | None = Field(default=None, ge=0)


class DistributionChannelCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: str = Field(
        pattern="^(youtube|website|instagram|tiktok|linkedin|x|facebook)$"
    )
    name: str = Field(min_length=1, max_length=120)
    external_id: str | None = Field(default=None, max_length=200)
    settings: dict = Field(default_factory=dict)


class DistributionVersionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel_id: str = Field(min_length=1, max_length=64)
    content_key: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=2000000)
    description: str = Field(default="", max_length=100000)
    metadata: dict = Field(default_factory=dict)


class DistributionScheduleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel_id: str = Field(min_length=1, max_length=64)
    version_id: str = Field(min_length=1, max_length=64)
    local_datetime: str = Field(min_length=16, max_length=40)
    timezone: str = Field(min_length=1, max_length=100)


class DistributionPublished(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_url: str = Field(min_length=9, max_length=2000)


def _project_json(
    project: DocumentaryProject, progress_percent: int = 0
) -> dict[str, object]:
    completed = sum(stage.status.value == "complete" for stage in project.stages)
    return {
        "id": str(project.project_id),
        "title": project.title,
        "summary": project.summary,
        "topic": project.topic,
        "audience": project.audience,
        "languages": sorted(project.languages),
        "status": project.status.value,
        "target_release_date": (
            project.target_release_date.isoformat()
            if project.target_release_date
            else None
        ),
        "archived": project.archived_at is not None,
        "created_at": project.created_at.isoformat(),
        "updated_at": project.updated_at.isoformat(),
        "stage_completion_percent": (
            round(completed / len(project.stages) * 100) if project.stages else 0
        ),
        "progress": progress_percent,
        "stages": [
            {
                "type": stage.stage_type.value,
                "status": stage.status.value,
                "notes": stage.notes,
            }
            for stage in project.stages
        ],
    }


def _manifest_asset_ids(value) -> set[str]:
    """Collect every media asset that a render manifest refers to."""
    if isinstance(value, dict):
        found = {
            str(item)
            for key, item in value.items()
            if key.endswith("asset_id") and item
        }
        return found.union(*map(_manifest_asset_ids, value.values()))
    if isinstance(value, (list, tuple)):
        return set().union(*map(_manifest_asset_ids, value))
    return set()


_PROJECT_FILE = re.compile(
    r"projects/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/(.+)"
)


def _canonical_path(value: str) -> bool:
    """Accept one spelling per file, so a scope check cannot be sidestepped."""
    return not re.search(r"[\\:\x00-\x1f]", value) and all(
        part not in {"", ".", ".."} and part == part.rstrip(" .")
        for part in value.split("/")
    )


def create_app(database_path: str | Path | None = None) -> FastAPI:
    """Create an app instance; isolated database paths make tests deterministic."""
    app = FastAPI(title="Wanger Academy", docs_url=None, redoc_url=None)
    public_origin = os.environ.get("WANGER_PUBLIC_ORIGIN", "").rstrip("/")
    if public_origin:
        parsed_origin = urlparse(public_origin)
        if (
            parsed_origin.scheme != "https"
            or not parsed_origin.hostname
            or parsed_origin.path
        ):
            raise ValueError(
                "WANGER_PUBLIC_ORIGIN must be an HTTPS origin without a path"
            )
        app.add_middleware(
            TrustedHostMiddleware, allowed_hosts=[parsed_origin.hostname]
        )
    projects = ProjectService(ProjectRepository(database_path))
    source_repository = ResearchSourceRepository(database_path)
    research = ResearchService(source_repository)
    research_intake = ResearchIntakeService(
        source_repository, ResearchIntakeRepository(database_path), database_path
    )
    workflow = WorkflowService(WorkflowRepository(database_path))
    planning_repository = ContentPlanningRepository(database_path)
    citation_repository = CitationRepository(database_path)
    claim_repository = ClaimRepository(database_path)
    citation_service = CitationService(
        citation_repository,
        claim_repository,
        ResearchSourceRepository(database_path),
    )
    script_service = ScriptDevelopmentService(
        ScriptDevelopmentRepository(database_path), planning_repository
    )
    studio = ProductionStudio(database_path)
    visual_repository = VisualRepository(database_path)
    visual_service = VisualPlanningService(visual_repository)
    narration_service = NarrationService(NarrationRepository(database_path))
    tts_provider_factory = EspeakNGProvider
    quality_service = EditorialQualityService(citation_repository)
    domain_database = (
        Path(database_path) if database_path is not None else default_database_path()
    )
    identity = IdentityStore(
        domain_database.with_name(domain_database.name + ".identity.sqlite3")
    )
    # On a public address a stranger could otherwise claim the owner account first.
    app.state.setup_code = (
        os.environ.get("WANGER_SETUP_CODE", "").strip() or secrets.token_urlsafe(12)
        if public_origin and identity.account_count() == 0
        else None
    )
    team_store = TeamStore(domain_database)
    template_store = TemplateStore(
        domain_database.with_name(domain_database.name + ".templates.sqlite3")
    )
    distribution_store = DistributionStore(
        domain_database.with_name(domain_database.name + ".distribution.sqlite3")
    )
    app.state.distribution_store = distribution_store
    economy_store = EconomyStore(
        domain_database.with_name(domain_database.name + ".economy.sqlite3")
    )
    app.state.economy_store = economy_store
    legacy_projects = [
        str(item.project_id)
        for archived in (False, True)
        for item in projects.list_projects(archived=archived)
    ]
    team_store.ensure_personal_workspaces(identity.list_accounts(), legacy_projects)
    app.state.team_store = team_store
    vault = SecretVault(sidecar(domain_database, "secrets"))
    api_keys = VaultKeyStore(vault, APIKeyStore())
    limiter = RateLimiter()
    runtime_database = domain_database.with_name(
        domain_database.name + ".runtime.sqlite3"
    )
    usage_ledger = UsageLedger(runtime_database)
    ai_assistant = AIAssistant(
        domain_database.with_name(domain_database.name + ".ai.sqlite3"),
        api_keys,
        usage_ledger,
    )
    app.state.ai_assistant = ai_assistant
    job_queue = JobQueue(runtime_database)
    audio_governor = ResourceGovernor(
        ResourceLimits(
            max_parallel_jobs=1,
            max_input_bytes=50 * 1024 * 1024,
            max_output_bytes=100 * 1024 * 1024,
            max_job_seconds=180,
        )
    )
    files = open_file_store(domain_database)
    scanner = UploadScanner.from_environment()
    app.state.scanner = scanner

    @app.exception_handler(MalwareDetectedError)
    async def refuse_malware(_request: Request, exc: Exception):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(ScannerUnavailableError)
    async def scanner_down(_request: Request, _exc: Exception):
        return JSONResponse(
            {"detail": "The security scanner is not available. Try again later."},
            status_code=503,
        )

    # The installation folder may have been moved since the last start.
    relocate_media(domain_database, files.root)
    release_workspace = ReleaseWorkspace(
        files, upload_state_database_path(domain_database)
    )
    document_store = DocumentStore(
        domain_database.with_name(domain_database.name + ".documents.sqlite3"), files
    )
    publishing_center = PublishingCenter(
        sidecar(domain_database, "publishing"), vault, files
    )
    mailer = Mailer.from_environment(
        domain_database.with_name(domain_database.name + ".outbox")
    )
    app.state.mailer = mailer

    def _email_event(workspace: str, kind: str, detail: str) -> None:
        """Email members who asked for it; owners always hear of failed backups."""
        if not mailer.enabled:
            return
        members = {item["user_id"] for item in team_store.list_members(workspace)}
        link = public_origin or "http://127.0.0.1:8765"
        for account in identity.list_accounts():
            if (
                account["user_id"] in members
                and account["active"] == "true"
                and (
                    kind == "backup_failed" or identity.wants_email(account["user_id"])
                )
            ):
                mailer.send(account["email"], *event_message(kind, detail, link))

    publishing_center.on_notify = _email_event
    timeline_store = TimelineStore(sidecar(domain_database, "editor"))

    def _render_finished(payload: dict, succeeded: bool) -> None:
        if payload.get("workspace_id"):
            publishing_center.notify(
                payload["workspace_id"],
                "render_ready" if succeeded else "render_failed",
                "Your video is ready." if succeeded else "A video export stopped.",
                "render",
            )

    app.state.vault = vault
    app.state.publishing_center = publishing_center
    backups = BackupManager(domain_database, vault)

    def _backup_failed(message: str) -> None:
        for account in identity.list_accounts():
            if account["role"] == "owner" and account["active"] == "true":
                publishing_center.notify(
                    team_store.default_workspace(account["user_id"]),
                    "backup_failed",
                    message,
                    "settings",
                )

    app.state.backups = backups
    app.state.workers = EmbeddedWorkers(
        domain_database,
        publisher=publishing_center,
        notifier=_render_finished,
        backups=backups,
        backup_failed=_backup_failed,
        cleanup=files.remove_leftovers,
    )
    app.state.identity_store = identity
    app.state.file_store = files
    app.state.document_store = document_store
    app.state.tts_provider_factory = tts_provider_factory
    # Workers, backups, email, and the scanner share the application log.
    log_folder = domain_database.with_name(domain_database.name + ".logs")
    configure_logging(log_folder / "application.log")
    logger = configure_logging(
        domain_database.with_name(domain_database.name + ".logs") / "web.log",
        logger_name="wanger_academy.web." + str(domain_database.resolve()),
    )

    @app.middleware("http")
    async def protect_mutations_and_sessions(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            expected = public_origin or (
                f"{request.url.scheme}://{request.headers.get('host', '')}"
            )
            if origin != expected:
                return Response(status_code=403, content="Cross-origin mutation denied")
        # The router matches this decoded path, so access checks must use it too.
        path = request.scope["path"]
        public_paths = {
            "/api/health",
            "/api/auth/bootstrap",
            "/api/auth/bootstrap/status",
            "/api/auth/login",
            "/api/auth/options",
            "/api/auth/signup",
            "/api/auth/reset",
            "/api/auth/forgot",
            "/api/auth/verify",
            "/api/health/ready",
            # Closed unless the operator set a token, which it checks itself.
            "/api/metrics",
            # Verified by its single-use state and a browser-bound cookie.
            "/api/publishing/oauth/callback",
        }
        if (
            request.method == "POST"
            and path.startswith(("/api/auth/", "/api/team/invitations/"))
            and path != "/api/auth/logout"
        ):
            client = request.client.host if request.client else "unknown"
            if not limiter.allow(f"auth:{client}", limit=60, window_seconds=60):
                return Response(status_code=429, content="Too many attempts")
        invitation_accept = path.startswith("/api/team/invitations/") and path.endswith(
            "/accept"
        )
        if (
            path.startswith("/api/")
            and path not in public_paths
            and not invitation_accept
        ):
            account = identity.resolve_session(request.cookies.get("wanger_session"))
            if account is None:
                return Response(status_code=401, content="Authentication required")
            is_read = request.method in {"GET", "HEAD", "OPTIONS"}
            # Every member may manage their own session, password, and inbox.
            is_personal = path in {
                "/api/auth/logout",
                "/api/auth/password",
                "/api/notifications/read",
                "/api/settings/email",
            }
            permission = "read" if is_read or is_personal else "write"
            try:
                identity.authorize(account, permission)
            except PermissionDeniedError:
                return Response(status_code=403, content="Permission denied")
            try:
                workspace_id = request.headers.get(
                    "x-wanger-workspace"
                ) or team_store.default_workspace(account["user_id"])
                membership = team_store.membership(workspace_id, account["user_id"])
            except TeamError:
                membership = None
                workspace_id = ""
            if membership is None:
                return Response(status_code=403, content="Workspace access denied")
            workspace_role = membership["role"]
            if not is_read and not is_personal:
                is_approval = path.endswith("/approvals")
                is_comment = "/comments" in path or path.endswith("/resolve")
                is_team_admin = path.startswith("/api/team/")
                if workspace_role in {"viewer"}:
                    return Response(
                        status_code=403, content="Workspace role is read-only"
                    )
                if workspace_role == "reviewer" and not (is_approval or is_comment):
                    return Response(
                        status_code=403,
                        content="Reviewer role cannot edit production content",
                    )
                if workspace_role == "editor" and is_team_admin and not is_comment:
                    return Response(
                        status_code=403,
                        content="Workspace administration permission required",
                    )
                if workspace_role in {"owner", "admin"}:
                    pass
                elif workspace_role == "reviewer" and not (is_approval or is_comment):
                    return Response(status_code=403, content="Permission denied")
            request.state.account = account
            request.state.workspace_id = workspace_id
            request.state.workspace_role = workspace_role

            parts = path.strip("/").split("/")
            project_id = None
            if len(parts) >= 3 and parts[0] == "api" and parts[1] == "projects":
                project_id = parts[2]
            elif parts[:2] == ["api", "files"]:
                relative = path.removeprefix("/api/files/")
                match = _PROJECT_FILE.fullmatch(relative)
                if match and _canonical_path(relative):
                    project_id = match[1]
                elif (
                    account["role"] not in {"owner", "admin"}
                    or not _canonical_path(relative)
                    or relative.startswith((".", "projects"))
                ):
                    return Response(status_code=404, content="File not found")
                if not is_read and match and match[2].startswith("renders/"):
                    # Finished videos count as cleared media, so only the
                    # renderer may create them.
                    return Response(
                        status_code=403, content="Finished videos are read-only"
                    )
            elif len(parts) >= 4 and parts[:3] == ["api", "documents", "files"]:
                project_id = team_store.managed_document_project(parts[3])
                if project_id is None:
                    return Response(status_code=404, content="Document not found")
            elif (
                len(parts) >= 6
                and parts[:3]
                in (
                    ["api", "render", "preview"],
                    ["api", "render", "quality"],
                )
                and parts[3] == "projects"
            ):
                project_id = parts[4]
            elif len(parts) >= 3 and parts[:3] in (
                ["api", "render", "preview"],
                ["api", "render", "quality"],
            ):
                return Response(status_code=404, content="Rendered video not found")
            elif len(parts) >= 3 and parts[0] == "api":
                resource_kinds = {
                    "documents": "document",
                    "sections": "section",
                    "revisions": "revision",
                    "scripts": "script",
                    "storyboards": "storyboard",
                    "scenes": "scene",
                    "assets": "asset",
                    "narration": "track",
                    "plans": "plan",
                    "tasks": "task",
                    "blockers": "blocker",
                }
                kind = resource_kinds.get(parts[1])
                if kind:
                    project_id = team_store.project_for_resource(kind, parts[2])
                    if project_id is None:
                        return Response(status_code=404, content="Resource not found")
            if project_id is not None:
                assigned_workspace = team_store.project_workspace(project_id)
                if assigned_workspace != workspace_id:
                    return Response(status_code=404, content="Project not found")
                request.state.project_id = project_id
        try:
            result = await call_next(request)
            if (
                result.status_code < 400
                and request.method in {"POST", "PUT", "PATCH", "DELETE"}
                and getattr(request.state, "project_id", None)
            ):
                team_store.record_activity(
                    request.state.workspace_id,
                    request.state.account["user_id"],
                    "project_content_changed",
                    "project",
                    request.state.project_id,
                    {"method": request.method, "path": path},
                )
            return result
        except Exception as exc:
            logger.error(
                "Unhandled request failure method=%s path=%s error_type=%s",
                request.method,
                path,
                type(exc).__name__,
            )
            raise

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        result = await call_next(request)
        headers = result.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        headers.setdefault("Referrer-Policy", "same-origin")
        headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; media-src 'self' blob:; "
            "frame-src 'self' blob:; object-src 'none'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'self'",
        )
        if public_origin:
            headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return result

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": "local"}

    def _issue_session(
        response: Response, account: dict[str, str], request: Request
    ) -> dict[str, str]:
        token, expires = identity.create_session(account["user_id"])
        response.set_cookie(
            "wanger_session",
            token,
            httponly=True,
            secure=(
                request.url.scheme == "https" or public_origin.startswith("https://")
            ),
            samesite="strict",
            path="/",
            expires=expires,
        )
        return {
            "user_id": account["user_id"],
            "email": account["email"],
            "role": account["role"],
        }

    @app.get("/api/auth/bootstrap/status")
    def bootstrap_status():
        return {
            "required": identity.account_count() == 0,
            "code_required": app.state.setup_code is not None,
            "instance": _instance_id(domain_database),
        }

    @app.post("/api/auth/bootstrap", status_code=201)
    def bootstrap(payload: OwnerSetup, request: Request, response: Response):
        if identity.account_count() != 0:
            raise HTTPException(
                status_code=409, detail="Initial owner account already exists"
            )
        expected_code = app.state.setup_code
        if expected_code is not None and not secrets.compare_digest(
            payload.setup_code.strip().encode(), expected_code.encode()
        ):
            raise HTTPException(status_code=403, detail="The setup code is not correct")
        try:
            account = identity.create_account(payload.email, payload.password)
            team_store.ensure_personal_workspaces(
                identity.list_accounts(), legacy_projects
            )
            return _issue_session(response, account, request)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/auth/login")
    def login(payload: AuthCredentials, request: Request, response: Response):
        try:
            account = identity.authenticate(payload.email, payload.password)
            return _issue_session(response, account, request)
        except AuthenticationError as exc:
            raise HTTPException(
                status_code=401, detail="Invalid credentials or temporarily locked"
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        identity.revoke_session(request.cookies.get("wanger_session"))
        response.delete_cookie(
            "wanger_session", path="/", httponly=True, samesite="strict"
        )
        return {"status": "signed_out"}

    @app.get("/api/auth/me")
    def current_account(request: Request):
        return {
            **request.state.account,
            "workspace_id": request.state.workspace_id,
            "workspace_role": request.state.workspace_role,
        }

    def _team_require(request: Request, capability: str) -> None:
        if not team_store.can(
            request.state.workspace_id, request.state.account["user_id"], capability
        ):
            raise HTTPException(status_code=403, detail="Workspace permission denied")

    @app.get("/api/templates")
    def list_project_templates(request: Request):
        return {"templates": template_store.list_templates(request.state.workspace_id)}

    @app.post("/api/templates", status_code=201)
    def create_project_template(payload: TemplateCreate, request: Request):
        _team_require(request, "manage_team")
        try:
            return template_store.create_template(
                request.state.workspace_id, payload.model_dump()
            )
        except TemplateError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/projects/{project_id}/template")
    def get_project_template(project_id: UUID, request: Request):
        try:
            return template_store.project_config(
                request.state.workspace_id, str(project_id)
            )
        except TemplateError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/template/document", status_code=201)
    def create_document_from_template(
        project_id: UUID, payload: TemplateDocumentCreate, request: Request
    ):
        try:
            config = template_store.project_config(
                request.state.workspace_id, str(project_id)
            )
        except TemplateError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        document = citation_service.create_document(
            project_id, payload.title, language=payload.language
        )
        used_keys = set()
        sections = []
        for index, title in enumerate(config["template"]["document_sections"]):
            key = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:70]
            key = key or f"section-{index + 1}"
            if key in used_keys:
                key = f"{key}-{index + 1}"
            used_keys.add(key)
            section = citation_service.add_section(
                document.document_id, key, title, position=index
            )
            sections.append(
                {
                    "id": str(section.section_id),
                    "key": section.section_key,
                    "title": section.title,
                    "position": section.position,
                }
            )
        return {
            "document_id": str(document.document_id),
            "project_id": str(project_id),
            "title": document.title,
            "language": document.language,
            "sections": sections,
        }

    @app.post("/api/projects/{project_id}/template", status_code=200)
    def apply_project_template(
        project_id: UUID, payload: TemplateApply, request: Request
    ):
        try:
            return template_store.apply_template(
                request.state.workspace_id, str(project_id), payload.template_id
            )
        except TemplateError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.patch("/api/projects/{project_id}/channel-settings")
    def update_project_channel_settings(
        project_id: UUID, payload: ChannelSettingsUpdate, request: Request
    ):
        try:
            return template_store.update_channel(
                request.state.workspace_id, str(project_id), payload.settings
            )
        except TemplateError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.patch("/api/projects/{project_id}/workflow/{stage_key}")
    def update_project_workflow_stage(
        project_id: UUID,
        stage_key: str,
        payload: WorkflowStageUpdate,
        request: Request,
    ):
        try:
            return template_store.transition_stage(
                request.state.workspace_id, str(project_id), stage_key, payload.status
            )
        except TemplateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/team/workspaces")
    def list_team_workspaces(request: Request):
        return {
            "workspaces": team_store.list_workspaces(request.state.account["user_id"]),
            "active_workspace_id": request.state.workspace_id,
        }

    @app.post("/api/team/workspaces", status_code=201)
    def create_team_workspace(payload: WorkspaceCreate, request: Request):
        try:
            result = team_store.create_workspace(
                request.state.account["user_id"], payload.name
            )
        except TeamError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return result

    @app.get("/api/team/members")
    def list_team_members(request: Request):
        members = team_store.list_members(request.state.workspace_id)
        accounts = {item["user_id"]: item["email"] for item in identity.list_accounts()}
        return {
            "members": [
                {**member, "email": accounts.get(member["user_id"], "Unavailable")}
                for member in members
            ]
        }

    @app.post("/api/team/invitations", status_code=201)
    def create_team_invitation(payload: TeamInvitationCreate, request: Request):
        _team_require(request, "manage_team")
        member_ids = {
            member["user_id"]
            for member in team_store.list_members(request.state.workspace_id)
        }
        member_ids.add(request.state.account["user_id"])
        plan = economy_store.summary(request.state.workspace_id)
        reserved_seats = len(member_ids) + team_store.count_pending_invitations(
            request.state.workspace_id
        )
        if reserved_seats >= plan["limits"]["max_members"]:
            raise HTTPException(
                status_code=429, detail="Workspace member limit reached for this plan"
            )
        invited_email = identity._normalize_email(payload.email)
        if any(
            item["user_id"] in member_ids and item["email"] == invited_email
            for item in identity.list_accounts()
        ):
            raise HTTPException(
                status_code=409, detail="This user is already a workspace member"
            )
        try:
            result = team_store.create_invitation(
                request.state.workspace_id,
                request.state.account["user_id"],
                invited_email,
                payload.role,
            )
        except TeamError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        origin = public_origin or str(request.base_url).rstrip("/")
        name = team_store.membership(
            request.state.workspace_id, request.state.account["user_id"]
        )["name"]
        link = f"{origin}/?invite={result['token']}"
        emailed = mailer.enabled and mailer.send(
            invited_email, *invitation_message(name, link)
        )
        return {**result, "emailed": bool(emailed and mailer.backend.delivers)}

    @app.post("/api/team/invitations/{token}/accept", status_code=200)
    def accept_team_invitation(
        token: str, payload: InvitationAccept, request: Request, response: Response
    ):
        account = None
        try:
            email = identity._normalize_email(payload.email)
            if not team_store.invitation_is_open(token, email):
                # Without this check any made-up link would create an account.
                raise TeamError("Invitation is invalid, expired, or already used")
            try:
                account = identity.authenticate(email, payload.password)
            except AuthenticationError:
                account = identity.create_account(
                    email, payload.password, role="editor"
                )
            invitation = team_store.accept_invitation(token, email, account["user_id"])
            if account["role"] == "viewer" and invitation["role"] != "viewer":
                identity.set_account_role(
                    account["user_id"], account["user_id"], "editor"
                )
                account["role"] = "editor"
            session = _issue_session(response, account, request)
            return {**session, **invitation}
        except (AuthenticationError, ValueError, TeamError) as exc:
            if account is not None:
                team_store.ensure_personal_workspaces([account], [])
            raise HTTPException(
                status_code=422, detail="Invitation could not be accepted"
            ) from exc
        except LookupError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.patch("/api/team/members/{user_id}/role")
    def change_team_member_role(
        user_id: str, payload: TeamRoleUpdate, request: Request
    ):
        _team_require(request, "manage_team")
        try:
            team_store.change_role(
                request.state.workspace_id,
                request.state.account["user_id"],
                user_id,
                payload.role,
            )
            target = next(
                (
                    item
                    for item in identity.list_accounts()
                    if item["user_id"] == user_id
                ),
                None,
            )
            if target and target["role"] == "viewer" and payload.role != "viewer":
                identity.set_account_role(
                    request.state.account["user_id"], user_id, "editor"
                )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except TeamError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"user_id": user_id, "role": payload.role}

    @app.delete("/api/team/members/{user_id}", status_code=204)
    def remove_team_member(user_id: str, request: Request):
        _team_require(request, "manage_team")
        if user_id == request.state.account["user_id"]:
            raise HTTPException(
                status_code=409,
                detail="Leave workspace through a separate owner handoff",
            )
        try:
            team_store.remove_member(
                request.state.workspace_id, request.state.account["user_id"], user_id
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except TeamError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return Response(status_code=204)

    @app.get("/api/team/activity")
    def team_activity(request: Request, limit: int = 100):
        accounts = {item["user_id"]: item["email"] for item in identity.list_accounts()}
        events = team_store.activity(request.state.workspace_id, limit)
        return {
            "events": [
                {**event, "actor_email": accounts.get(event["actor_user_id"])}
                for event in events
            ]
        }

    @app.get("/api/projects/{project_id}/approvals")
    def list_project_approvals(project_id: UUID, request: Request):
        _project_or_404(project_id)
        return {
            "approvals": team_store.list_stage_approvals(
                request.state.workspace_id, str(project_id)
            )
        }

    @app.post("/api/projects/{project_id}/approvals", status_code=201)
    def create_project_approval(
        project_id: UUID, payload: StageApprovalCreate, request: Request
    ):
        _project_or_404(project_id)
        _team_require(request, "approve")
        try:
            return team_store.add_stage_approval(
                request.state.workspace_id,
                str(project_id),
                payload.stage_type.value,
                payload.decision,
                request.state.account["user_id"],
                payload.note,
            )
        except TeamError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/projects/{project_id}/scripts/{script_id}/comments")
    def list_script_comments(project_id: UUID, script_id: UUID, request: Request):
        _project_or_404(project_id)
        if team_store.project_for_resource("script", str(script_id)) != str(project_id):
            raise HTTPException(status_code=404, detail="Script not found")
        return {
            "comments": team_store.list_script_comments(
                request.state.workspace_id, str(project_id), str(script_id)
            )
        }

    @app.post(
        "/api/projects/{project_id}/scripts/{script_id}/comments", status_code=201
    )
    def create_script_comment(
        project_id: UUID,
        script_id: UUID,
        payload: ScriptCommentCreate,
        request: Request,
    ):
        _project_or_404(project_id)
        _team_require(request, "comment")
        if team_store.project_for_resource("script", str(script_id)) != str(project_id):
            raise HTTPException(status_code=404, detail="Script not found")
        if payload.section_id and (
            team_store.project_for_resource("section", str(payload.section_id))
            != str(project_id)
            or team_store.section_document_id(str(payload.section_id))
            != team_store.script_document_id(str(script_id))
        ):
            raise HTTPException(
                status_code=404, detail="Section not found in this script"
            )
        try:
            return team_store.add_script_comment(
                request.state.workspace_id,
                str(project_id),
                str(script_id),
                str(payload.section_id) if payload.section_id else None,
                request.state.account["user_id"],
                payload.body,
            )
        except TeamError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/team/comments/{comment_id}/resolve", status_code=204)
    def resolve_script_comment(comment_id: UUID, request: Request):
        _team_require(request, "comment")
        try:
            team_store.resolve_script_comment(
                request.state.workspace_id,
                request.state.account["user_id"],
                str(comment_id),
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except TeamError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return Response(status_code=204)

    @app.patch("/api/admin/users/{user_id}/role")
    def update_account_role(user_id: str, payload: AccountRoleUpdate, request: Request):
        actor = request.state.account
        try:
            identity.authorize(actor, "manage_users")
            if payload.role == "admin" and actor["role"] != "owner":
                raise PermissionDeniedError("only the owner can grant admin access")
            identity.set_account_role(actor["user_id"], user_id, payload.role)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"user_id": user_id, "role": payload.role}

    @app.post("/api/admin/users/{user_id}/disable")
    def disable_account(user_id: str, request: Request):
        actor = request.state.account
        try:
            identity.authorize(actor, "manage_users")
            if actor["user_id"] == user_id:
                raise HTTPException(
                    status_code=409, detail="You cannot disable your own account"
                )
            identity.set_account_active(user_id, False)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"user_id": user_id, "active": False}

    @app.get("/api/admin/usage/{provider}")
    def get_usage_budget(provider: str, request: Request):
        try:
            identity.authorize(request.state.account, "operate")
            return usage_ledger.summary(provider)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.put("/api/admin/usage/{provider}")
    def set_usage_budget(provider: str, payload: UsageBudgetInput, request: Request):
        try:
            identity.authorize(request.state.account, "operate")
            usage_ledger.set_limits(
                provider,
                monthly_requests=payload.monthly_requests,
                monthly_input_tokens=payload.monthly_input_tokens,
                monthly_output_tokens=payload.monthly_output_tokens,
                monthly_cost_usd=payload.monthly_cost_usd,
                input_price_per_million=payload.input_price_per_million,
                output_price_per_million=payload.output_price_per_million,
            )
            return usage_ledger.summary(provider)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/admin/api-keys/{provider}")
    def api_key_status(provider: str, request: Request):
        try:
            identity.authorize(request.state.account, "manage_secrets")
            configured = api_keys.get(provider) is not None
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc
        except InfrastructureError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"provider": provider, "configured": configured}

    @app.put("/api/admin/api-keys/{provider}")
    def set_api_key(provider: str, payload: APIKeyInput, request: Request):
        try:
            identity.authorize(request.state.account, "manage_secrets")
            api_keys.set(provider, payload.api_key)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc
        except InfrastructureError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"provider": provider, "configured": True}

    @app.delete("/api/admin/api-keys/{provider}")
    def delete_api_key(provider: str, request: Request):
        try:
            identity.authorize(request.state.account, "manage_secrets")
            api_keys.delete(provider)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc
        except InfrastructureError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"provider": provider, "configured": False}

    @app.put("/api/files/{relative_path:path}")
    async def upload_managed_file(relative_path: str, request: Request):
        raw_length = request.headers.get("content-length")
        if raw_length is not None:
            try:
                content_length = int(raw_length)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400, detail="Invalid Content-Length"
                ) from exc
            if content_length < 0 or content_length > files.max_file_bytes:
                raise HTTPException(
                    status_code=413, detail="File exceeds configured size limit"
                )
        else:
            content_length = None
        try:
            files.plain_file(relative_path)  # Refuse an unsafe path before reading.
        except UnsafePathError as exc:
            raise HTTPException(status_code=400, detail="Unsafe file path") from exc
        temporary = files.temporary_file()
        try:
            size = 0
            with temporary.open("wb") as stream:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > files.max_file_bytes:
                        raise HTTPException(
                            status_code=413, detail="File exceeds configured size limit"
                        )
                    await run_in_threadpool(stream.write, chunk)
            if content_length is not None and size != content_length:
                raise HTTPException(
                    status_code=400, detail="File size does not match Content-Length"
                )
            await run_in_threadpool(scanner.check, temporary)
            return await run_in_threadpool(files.put_file, relative_path, temporary)
        except UnsafePathError as exc:
            raise HTTPException(status_code=400, detail="Unsafe file path") from exc
        except ValueError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        finally:
            temporary.unlink(missing_ok=True)

    @app.get("/api/files/{relative_path:path}")
    def download_managed_file(relative_path: str):
        try:
            if plain := files.plain_file(relative_path):
                return FileResponse(plain, media_type="application/octet-stream")
            data = files.read(relative_path)
        except UnsafePathError as exc:
            raise HTTPException(status_code=400, detail="Unsafe file path") from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="File not found") from exc
        return Response(content=data, media_type="application/octet-stream")

    @app.delete("/api/files/{relative_path:path}")
    def delete_managed_file(relative_path: str):
        try:
            deleted = files.delete(relative_path)
        except UnsafePathError as exc:
            raise HTTPException(status_code=400, detail="Unsafe file path") from exc
        if not deleted:
            raise HTTPException(status_code=404, detail="File not found")
        return {"deleted": True}

    # Project-scoped document library. File bytes stay in managed storage; the
    # sidecar catalogue keeps immutable version metadata and extracted text.

    def _managed_document_or_404(document_id: UUID):
        try:
            return document_store.get(document_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Document not found") from exc

    async def _read_document_upload(request: Request) -> bytes:
        raw_length = request.headers.get("content-length")
        if raw_length is not None:
            try:
                length = int(raw_length)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400, detail="Invalid Content-Length"
                ) from exc
            if length < 0 or length > files.max_file_bytes:
                raise HTTPException(
                    status_code=413, detail="File exceeds configured size limit"
                )
        chunks = bytearray()
        async for chunk in request.stream():
            chunks.extend(chunk)
            if len(chunks) > files.max_file_bytes:
                raise HTTPException(
                    status_code=413, detail="File exceeds configured size limit"
                )
        if raw_length is not None and len(chunks) != int(raw_length):
            raise HTTPException(
                status_code=400, detail="File size does not match Content-Length"
            )
        _scan_bytes(bytes(chunks))
        return bytes(chunks)

    def _scan_bytes(data: bytes) -> None:
        if not scanner.configured:
            return
        temporary = files.temporary_file()
        try:
            temporary.write_bytes(data)
            scanner.check(temporary)
        finally:
            temporary.unlink(missing_ok=True)

    @app.get("/api/projects/{project_id}/documents/files")
    def list_managed_documents(project_id: UUID):
        _project_or_404(project_id)
        return document_store.list_project(project_id)

    @app.get("/api/projects/{project_id}/documents/search")
    def search_managed_documents(project_id: UUID, q: str = "", limit: int = 30):
        _project_or_404(project_id)
        if len(q) > 200:
            raise HTTPException(status_code=422, detail="Search query is too long")
        return document_store.search(project_id, q, limit)

    @app.post("/api/projects/{project_id}/documents/files", status_code=201)
    async def upload_managed_document(
        project_id: UUID, request: Request, filename: str, title: str | None = None
    ):
        _project_or_404(project_id)
        data = await _read_document_upload(request)
        try:
            return document_store.upload(
                project_id,
                filename,
                request.headers.get("content-type", ""),
                data,
                title=title,
            )
        except DocumentError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/documents/files/{document_id}")
    def managed_document_detail(document_id: UUID):
        return _managed_document_or_404(document_id)

    @app.get("/api/documents/files/{document_id}/preview")
    def preview_managed_document(document_id: UUID, version: int | None = None):
        _managed_document_or_404(document_id)
        try:
            data = document_store.read_version(document_id, version)
            metadata = document_store.preview_info(document_id, version)
        except LookupError as exc:
            raise HTTPException(
                status_code=404, detail="Document version not found"
            ) from exc
        return Response(
            content=data,
            media_type=str(
                metadata["version_content_type"]
                if "version_content_type" in metadata.keys()
                else metadata["content_type"]
            ),
            headers={
                "Content-Disposition": "inline; filename*=UTF-8''"
                + quote(
                    str(
                        metadata["version_filename"]
                        if "version_filename" in metadata.keys()
                        else metadata["filename"]
                    ),
                    safe="",
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/documents/files/{document_id}/versions", status_code=201)
    async def upload_document_version(
        document_id: UUID, request: Request, filename: str
    ):
        _managed_document_or_404(document_id)
        data = await _read_document_upload(request)
        try:
            return document_store.create_version(
                document_id, filename, request.headers.get("content-type", ""), data
            )
        except DocumentError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/documents/files/{document_id}/versions")
    def list_document_versions(document_id: UUID):
        _managed_document_or_404(document_id)
        return document_store.versions(document_id)

    @app.post("/api/documents/files/{document_id}/extract")
    def extract_managed_document(document_id: UUID, version: int | None = None):
        _managed_document_or_404(document_id)
        try:
            return document_store.extract(document_id, version)
        except LookupError as exc:
            raise HTTPException(
                status_code=404, detail="Document version not found"
            ) from exc
        except DocumentError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/documents/files/{document_id}/ocr")
    def ocr_managed_document(
        document_id: UUID, version: int | None = None, language: str = "eng"
    ):
        _managed_document_or_404(document_id)
        if not re.fullmatch(r"[a-z]{3}(?:\+[a-z]{3})*", language):
            raise HTTPException(status_code=422, detail="Invalid OCR language code")
        try:
            return document_store.ocr(document_id, version, language)
        except LookupError as exc:
            raise HTTPException(
                status_code=404, detail="Document version not found"
            ) from exc
        except DocumentError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.post("/api/documents/files/{document_id}/analyze")
    def analyze_technical_document(document_id: UUID, version: int | None = None):
        _managed_document_or_404(document_id)
        try:
            return document_store.analyze_technical(document_id, version)
        except LookupError as exc:
            raise HTTPException(
                status_code=404, detail="Document version not found"
            ) from exc
        except DocumentError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.delete("/api/documents/files/{document_id}")
    def delete_managed_document(document_id: UUID):
        _managed_document_or_404(document_id)
        document_store.delete(document_id)
        return {"deleted": True}

    @app.get("/api/admin/users")
    def list_accounts(request: Request):
        try:
            identity.authorize(request.state.account, "manage_users")
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc
        return identity.list_accounts()

    @app.post("/api/admin/users", status_code=201)
    def create_account(payload: AccountCreate, request: Request):
        try:
            identity.authorize(request.state.account, "manage_users")
            account = identity.create_account(
                payload.email, payload.password, role="editor"
            )
            team_store.ensure_personal_workspaces([account], [])
            return account
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/dashboard")
    def dashboard(request: Request):
        allowed_ids = set(team_store.list_project_ids(request.state.workspace_id))
        active = [
            item
            for item in projects.list_projects(archived=False)
            if str(item.project_id) in allowed_ids
        ]
        archived = [
            item
            for item in projects.list_projects(archived=True)
            if str(item.project_id) in allowed_ids
        ]
        progress_values = [
            workflow.progress(item.project_id)["progress_percent"] for item in active
        ]
        return {
            "active_projects": len(active),
            "archived_projects": len(archived),
            "completed_projects": sum(
                item.status is ProjectStatus.COMPLETED for item in active
            ),
            "average_progress": (
                round(sum(progress_values) / len(progress_values))
                if progress_values
                else 0
            ),
            "recent_projects": [
                _project_json(
                    item,
                    workflow.progress(item.project_id)["progress_percent"],
                )
                for item in active[:5]
            ],
        }

    @app.get("/api/projects")
    def list_projects(request: Request, archived: bool = False):
        workspace_id = request.state.workspace_id
        allowed_ids = set(team_store.list_project_ids(workspace_id))
        return [
            _project_json(
                item,
                workflow.progress(item.project_id)["progress_percent"],
            )
            for item in projects.list_projects(archived=archived)
            if str(item.project_id) in allowed_ids
        ]

    @app.post("/api/projects", status_code=201)
    def create_project(payload: ProjectCreate, request: Request):
        plan = economy_store.summary(request.state.workspace_id)
        if (
            len(team_store.list_project_ids(request.state.workspace_id))
            >= plan["limits"]["max_projects"]
        ):
            raise HTTPException(
                status_code=429,
                detail="Workspace project limit reached for this plan",
            )
        try:
            item = projects.create_project(
                payload.title.strip(),
                summary=payload.summary,
                topic=payload.topic,
                audience=payload.audience,
                languages=frozenset(payload.languages),
                target_release_date=payload.target_release_date,
            )
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        team_store.assign_project(
            request.state.workspace_id,
            str(item.project_id),
            request.state.account["user_id"],
        )
        return _project_json(item)

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: UUID):
        item = projects.get_project(project_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Project not found")
        progress = workflow.progress(project_id)["progress_percent"]
        return _project_json(item, progress)

    @app.patch("/api/projects/{project_id}")
    def update_project(project_id: UUID, payload: ProjectUpdate):
        from dataclasses import replace

        item = projects.get_project(project_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Project not found")
        changes = payload.model_dump(exclude_unset=True)
        if "languages" in changes and changes["languages"] is not None:
            changes["languages"] = frozenset(changes["languages"])
        try:
            updated = projects.update_project(replace(item, **changes))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ProjectNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Project not found") from exc
        progress = workflow.progress(project_id)["progress_percent"]
        return _project_json(updated, progress)

    @app.post("/api/projects/{project_id}/archive")
    def archive_project(project_id: UUID):
        try:
            item = projects.archive_project(project_id)
        except ProjectNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Project not found") from exc
        progress = workflow.progress(project_id)["progress_percent"]
        return _project_json(item, progress)

    @app.post("/api/projects/{project_id}/restore")
    def restore_project(project_id: UUID):
        try:
            item = projects.unarchive_project(project_id)
        except ProjectNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Project not found") from exc
        progress = workflow.progress(project_id)["progress_percent"]
        return _project_json(item, progress)

    @app.get("/api/projects/{project_id}/workflow")
    def get_workflow(project_id: UUID):
        if projects.get_project(project_id) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        progress = workflow.progress(project_id)
        tasks = workflow.list_tasks(project_id)
        blockers = workflow.list_blockers(project_id)
        events = workflow.events(project_id)
        return {
            "progress": progress,
            "tasks": [
                {
                    "id": str(task.task_id),
                    "stage_type": task.stage_type.value,
                    "title": task.title,
                    "description": task.description,
                    "status": task.status.value,
                    "priority": task.priority.value,
                    "due_date": (task.due_date.isoformat() if task.due_date else None),
                    "dependencies": [str(item) for item in task.dependencies],
                    "unresolved_blockers": task.unresolved_blockers,
                }
                for task in tasks
            ],
            "blockers": [
                {
                    "id": str(blocker.blocker_id),
                    "stage_type": blocker.stage_type.value,
                    "description": blocker.description,
                    "task_id": (str(blocker.task_id) if blocker.task_id else None),
                    "resolved": blocker.resolved_at is not None,
                    "resolution_note": blocker.resolution_note,
                }
                for blocker in blockers
            ],
            "events": [
                {
                    "id": event.event_id,
                    "entity_type": event.entity_type,
                    "event_type": event.event_type,
                    "from_state": event.from_state,
                    "to_state": event.to_state,
                    "note": event.note,
                    "occurred_at": event.occurred_at.isoformat(),
                }
                for event in events
            ],
        }

    @app.post("/api/projects/{project_id}/tasks", status_code=201)
    def create_task(project_id: UUID, payload: TaskCreate):
        try:
            task = workflow.create_task(
                project_id,
                payload.stage_type,
                payload.title,
                description=payload.description,
                priority=payload.priority,
                due_date=payload.due_date,
            )
        except WorkflowNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (RuntimeError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "id": str(task.task_id),
            "title": task.title,
            "stage_type": task.stage_type.value,
            "status": task.status.value,
        }

    @app.patch("/api/tasks/{task_id}")
    def update_task(task_id: UUID, payload: TaskStatusUpdate):
        try:
            task = workflow.set_task_status(
                task_id,
                payload.status,
                payload.note,
            )
        except WorkflowNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (RuntimeError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"id": str(task.task_id), "status": task.status.value}

    @app.post("/api/projects/{project_id}/blockers", status_code=201)
    def create_blocker(project_id: UUID, payload: BlockerCreate):
        try:
            blocker = workflow.add_blocker(
                project_id,
                payload.stage_type,
                payload.description,
            )
        except WorkflowNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (RuntimeError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "id": str(blocker.blocker_id),
            "description": blocker.description,
        }

    @app.post("/api/blockers/{blocker_id}/resolve")
    def resolve_blocker(blocker_id: UUID, payload: BlockerResolve):
        try:
            blocker = workflow.resolve_blocker(
                blocker_id,
                payload.resolution_note,
            )
        except WorkflowNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (RuntimeError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "id": str(blocker.blocker_id),
            "resolved": blocker.resolved_at is not None,
        }

    @app.get("/api/research/sources")
    def list_research_sources(
        request: Request, query: str = "", limit: int = 50, offset: int = 0
    ):
        if not 1 <= limit <= 100 or offset < 0:
            raise HTTPException(status_code=422, detail="Invalid pagination")
        visible = studio.visible_sources(
            team_store.list_project_ids(request.state.workspace_id),
            # Sources imported before projects existed belong to the operator.
            include_unlinked=request.state.account["role"] in {"owner", "admin"},
        )
        found, position = [], 0
        while len(found) < offset + limit:
            page = research.search_sources(query, limit=100, offset=position)
            found += [item for item in page if str(item.source_id) in visible]
            position += 100
            if len(page) < 100:
                break
        return [
            {
                "id": str(item.source_id),
                "title": item.title,
                "type": item.source_type.value,
                "authors": list(item.authors),
                "publisher": item.publisher,
                "doi": item.doi,
                "url": item.url,
                "language": item.language,
            }
            for item in found[offset : offset + limit]
        ]

    # Product workspace APIs. These deliberately delegate all domain rules to
    # the existing services; HTTP handlers only validate ownership and shape.
    def _project_or_404(project_id: UUID):
        project = projects.get_project(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return project

    def _document_or_404(document_id: UUID):
        document = citation_service.get_document(document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Document not found")
        return document

    @app.get("/api/projects/{project_id}/workspace")
    def project_workspace(project_id: UUID):
        project = _project_or_404(project_id)
        documents = citation_service.list_documents(project_id)
        scripts = script_service.list_for_project(project_id)
        assets = visual_service.list_assets(project_id)
        tracks = narration_service.list_tracks(project_id)
        plans = planning_repository.list_plans(project_id)
        return {
            "project": _project_json(
                project, workflow.progress(project_id)["progress_percent"]
            ),
            "plans": [
                {
                    "id": str(item.plan_id),
                    "title": item.title,
                    "language": item.language,
                    "status": item.status.value,
                }
                for item in plans
            ],
            "documents": [
                {
                    "id": str(item.document_id),
                    "title": item.title,
                    "language": item.language,
                    "type": item.document_type.value,
                    "updated_at": item.updated_at.isoformat(),
                    "sections": len(citation_service.list_sections(item.document_id)),
                }
                for item in documents
            ],
            "managed_documents": document_store.list_project(project_id),
            "scripts": [
                {
                    "id": str(item.script_id),
                    "plan_id": str(item.plan_id),
                    "document_id": str(item.document_id),
                    "status": item.status.value,
                    "updated_at": item.updated_at.isoformat(),
                }
                for item in scripts
            ],
            "storyboards": [
                {
                    "id": str(item.storyboard_id),
                    "script_id": str(item.script_id),
                    "title": item.title,
                    "language": item.language,
                    "status": item.status.value,
                }
                for item in visual_repository.list_storyboards(project_id)
            ],
            "assets": [
                {
                    "id": str(item.asset_id),
                    "title": item.title,
                    "type": item.asset_type.value,
                    "rights_status": item.rights_status.value,
                    "sha256": item.sha256,
                    "creator": item.creator,
                    "source_uri": item.source_uri,
                    "rights_holder": item.rights_holder,
                    "license_name": item.license_name,
                    "license_url": item.license_url,
                    "attribution_text": item.attribution_text,
                    "notes": item.notes,
                }
                for item in assets
            ],
            "narration_tracks": [
                {
                    "id": str(item.track_id),
                    "revision_id": str(item.revision_id),
                    "title": item.title,
                    "language": item.language,
                    "status": item.status.value,
                }
                for item in tracks
            ],
        }

    @app.post("/api/projects/{project_id}/visuals/generate-image", status_code=201)
    def generate_project_visual_image(project_id: UUID, payload: VisualImageGenerate):
        _project_or_404(project_id)
        try:
            prompt = build_visual_prompt(
                category=payload.category,
                subject=payload.subject,
                context=payload.context,
                style_id=payload.style_id,
                language=payload.language,
                aspect_ratio=payload.aspect_ratio,
            )
            provider = ComfyUIProvider()
            asset = generate_and_register_image(
                provider=provider,
                files=files,
                visual_service=visual_service,
                project_id=project_id,
                title=payload.title,
                prompt=prompt,
                creator=payload.creator or "ComfyUI local workflow",
                source_uri=payload.source_uri,
                rights_holder=payload.rights_holder,
                license_name=payload.license_name,
                license_url=payload.license_url,
                attribution_text=payload.attribution_text,
                notes=payload.notes
                or (
                    f"Generated locally; style={payload.style_id}; "
                    "rights pending human review."
                ),
            )
        except VisualGenerationError as exc:
            status = (
                503
                if "WANGER_COMFYUI" in str(exc) or "ComfyUI request failed" in str(exc)
                else 422
            )
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "id": str(asset.asset_id),
            "title": asset.title,
            "type": asset.asset_type.value,
            "sha256": asset.sha256,
            "rights_status": asset.rights_status.value,
        }

    @app.post("/api/projects/{project_id}/visuals/generate-graphic", status_code=201)
    def generate_project_visual_graphic(
        project_id: UUID, payload: VisualGraphicGenerate
    ):
        _project_or_404(project_id)
        try:
            if payload.graphic_type == "diagram":
                svg = render_technical_diagram(
                    title=payload.title,
                    nodes=payload.nodes,
                    connections=payload.connections,
                    style_id=payload.style_id,
                )
            else:
                svg = render_infographic(
                    title=payload.title,
                    facts=payload.facts,
                    style_id=payload.style_id,
                )
            asset = register_generated_svg(
                files=files,
                visual_service=visual_service,
                project_id=project_id,
                title=payload.title,
                svg=svg,
                creator=payload.creator or "Wanger Academy Engine SVG generator",
                rights_holder=payload.rights_holder,
                license_name=payload.license_name,
                license_url=payload.license_url,
                attribution_text=payload.attribution_text,
                notes=payload.notes
                or (
                    f"Original editable SVG; {payload.graphic_type}; "
                    "factual content requires editorial review."
                ),
            )
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "id": str(asset.asset_id),
            "title": asset.title,
            "type": asset.asset_type.value,
            "sha256": asset.sha256,
            "rights_status": asset.rights_status.value,
        }

    @app.post("/api/projects/{project_id}/assets", status_code=201)
    def register_project_asset(project_id: UUID, payload: AssetCreate):
        _project_or_404(project_id)
        local_path = None
        digest = None
        if payload.storage_path:
            if not _canonical_path(
                payload.storage_path
            ) or not payload.storage_path.startswith(f"projects/{project_id}/"):
                raise HTTPException(
                    status_code=400, detail="Invalid managed asset path"
                )
            try:
                content = files.read(payload.storage_path)
                path = (files.root / payload.storage_path).resolve(strict=True)
                path.relative_to(files.root.resolve(strict=True))
            except (OSError, ValueError, UnsafePathError) as exc:
                raise HTTPException(
                    status_code=400, detail="Invalid managed asset path"
                ) from exc
            local_path = str(path)
            digest = hashlib.sha256(content).hexdigest()
        if not payload.source_uri and not local_path:
            raise HTTPException(
                status_code=422,
                detail="Provide a managed storage_path or a source_uri",
            )
        try:
            asset = visual_service.register_asset(
                project_id,
                title=payload.title,
                asset_type=payload.asset_type,
                source_uri=payload.source_uri,
                local_path=local_path,
                sha256=digest,
                creator=payload.creator,
                rights_holder=payload.rights_holder,
                license_name=payload.license_name,
                license_url=payload.license_url,
                attribution_text=payload.attribution_text,
                rights_status=payload.rights_status,
                notes=payload.notes,
            )
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "id": str(asset.asset_id),
            "title": asset.title,
            "sha256": asset.sha256,
            "rights_status": asset.rights_status.value,
        }

    @app.get("/api/assets/{asset_id}/content")
    def get_visual_asset_content(asset_id: UUID):
        asset = visual_repository.get_asset(asset_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="Asset not found")
        _project_or_404(asset.project_id)
        if not asset.local_path:
            raise HTTPException(
                status_code=404, detail="Asset has no managed local file"
            )
        candidate = Path(asset.local_path)
        if not candidate.is_absolute():
            candidate = files.root / candidate
        try:
            resolved = candidate.resolve(strict=True)
            relative = resolved.relative_to(files.root.resolve(strict=True))
            content = files.read(relative.as_posix())
        except (OSError, ValueError, UnsafePathError) as exc:
            raise HTTPException(
                status_code=404, detail="Managed asset file not found"
            ) from exc
        media_type = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".svg": "image/svg+xml",
        }.get(resolved.suffix.lower(), "application/octet-stream")
        return Response(
            content=content,
            media_type=media_type,
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @app.patch("/api/assets/{asset_id}/rights")
    def update_asset_rights(asset_id: UUID, payload: AssetRightsUpdate):
        asset = visual_repository.get_asset(asset_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="Asset not found")
        _project_or_404(asset.project_id)
        try:
            updated = visual_service.set_rights(
                asset_id, payload.status, note=payload.note
            )
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "id": str(updated.asset_id),
            "rights_status": updated.rights_status.value,
        }

    @app.get("/api/projects/{project_id}/documents")
    def project_documents(project_id: UUID):
        _project_or_404(project_id)
        return [
            {
                "id": str(item.document_id),
                "title": item.title,
                "language": item.language,
                "type": item.document_type.value,
                "updated_at": item.updated_at.isoformat(),
            }
            for item in citation_service.list_documents(project_id)
        ]

    @app.get("/api/documents/{document_id}")
    def get_document_workspace(document_id: UUID):
        document = _document_or_404(document_id)
        sections = citation_service.list_sections(document_id)
        return {
            "document": {
                "id": str(document.document_id),
                "project_id": str(document.project_id),
                "title": document.title,
                "language": document.language,
                "type": document.document_type.value,
            },
            "sections": [
                {
                    "id": str(section.section_id),
                    "key": section.section_key,
                    "title": section.title,
                    "body": section.body,
                    "position": section.position,
                    "citations": [
                        {
                            "id": str(citation.citation_id),
                            "claim_id": str(citation.claim_id),
                            "locator": citation.locator,
                            "note": citation.note,
                        }
                        for citation in citation_service.list_citations(
                            section.section_id
                        )
                    ],
                }
                for section in sections
            ],
            "revisions": [
                {
                    "id": str(item.revision_id),
                    "number": item.revision_number,
                    "created_at": item.created_at.isoformat(),
                    "change_note": item.change_note,
                }
                for item in citation_service.list_revisions(document_id)
            ],
        }

    @app.patch("/api/sections/{section_id}")
    def update_document_section(section_id: UUID, payload: SectionUpdate):
        section = citation_repository.get_section(section_id)
        if section is None:
            raise HTTPException(status_code=404, detail="Section not found")
        _document_or_404(section.document_id)
        try:
            updated = citation_service.update_section(
                section_id,
                title=payload.title,
                body=payload.body,
                position=payload.position,
            )
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "id": str(updated.section_id),
            "title": updated.title,
            "body": updated.body,
            "position": updated.position,
        }

    @app.post("/api/documents/{document_id}/revisions", status_code=201)
    def create_document_revision(document_id: UUID, payload: RevisionCreate):
        _document_or_404(document_id)
        try:
            revision = citation_service.create_revision(
                document_id, change_note=payload.change_note
            )
        except (TypeError, ValueError, LookupError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "id": str(revision.revision_id),
            "number": revision.revision_number,
            "created_at": revision.created_at.isoformat(),
        }

    @app.get("/api/revisions/{revision_id}/quality")
    def revision_quality(revision_id: UUID):
        revision = citation_service.get_revision(revision_id)
        if revision is None:
            raise HTTPException(status_code=404, detail="Revision not found")
        try:
            report = quality_service.review(revision_id)
        except (ValueError, LookupError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "revision_id": str(report.revision_id),
            "word_count": report.word_count,
            "estimated_minutes": report.estimated_minutes,
            "findings": [
                {
                    "code": item.code,
                    "severity": item.severity,
                    "message": item.message,
                    "section_key": item.section_key,
                }
                for item in report.findings
            ],
        }

    @app.get("/api/projects/{project_id}/scripts")
    def project_scripts(project_id: UUID):
        _project_or_404(project_id)
        return [
            {
                "id": str(item.script_id),
                "plan_id": str(item.plan_id),
                "document_id": str(item.document_id),
                "status": item.status.value,
                "history": list(script_service.history(item.script_id)),
            }
            for item in script_service.list_for_project(project_id)
        ]

    @app.post("/api/projects/{project_id}/scripts", status_code=201)
    def create_project_script(project_id: UUID, payload: ScriptCreate):
        _project_or_404(project_id)
        plan = next(
            (
                item
                for item in planning_repository.list_plans(project_id)
                if item.plan_id == payload.plan_id
            ),
            None,
        )
        if plan is None:
            raise HTTPException(status_code=404, detail="Content plan not found")
        try:
            script = script_service.create_from_plan(payload.plan_id)
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "id": str(script.script_id),
            "document_id": str(script.document_id),
            "status": script.status.value,
        }

    @app.patch("/api/projects/{project_id}/scripts/{script_id}")
    def change_project_script_status(
        project_id: UUID, script_id: UUID, payload: ScriptStatusChange
    ):
        _project_or_404(project_id)
        script = script_service.get(script_id)
        if script is None or script not in script_service.list_for_project(project_id):
            raise HTTPException(status_code=404, detail="Script not found")
        try:
            updated = script_service.set_status(
                script_id, payload.status, note=payload.note
            )
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"id": str(updated.script_id), "status": updated.status.value}

    @app.get("/api/projects/{project_id}/storyboards")
    def project_storyboards(project_id: UUID):
        _project_or_404(project_id)
        return [
            {
                "id": str(board.storyboard_id),
                "script_id": str(board.script_id),
                "title": board.title,
                "language": board.language,
                "status": board.status.value,
            }
            for board in visual_repository.list_storyboards(project_id)
        ]

    @app.post("/api/projects/{project_id}/storyboards", status_code=201)
    def create_project_storyboard(project_id: UUID, payload: StoryboardCreate):
        _project_or_404(project_id)
        script = script_service.get(payload.script_id)
        if script is None or script not in script_service.list_for_project(project_id):
            raise HTTPException(status_code=404, detail="Script not found")
        try:
            board = visual_service.create_storyboard(payload.script_id, payload.title)
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"id": str(board.storyboard_id), "title": board.title}

    @app.get("/api/storyboards/{storyboard_id}")
    def get_storyboard_workspace(storyboard_id: UUID):
        board = visual_service.get_storyboard(storyboard_id)
        if board is None:
            raise HTTPException(status_code=404, detail="Storyboard not found")
        _project_or_404(board.project_id)
        return {
            "id": str(board.storyboard_id),
            "project_id": str(board.project_id),
            "title": board.title,
            "status": board.status.value,
            "assets": [
                {
                    "id": str(asset.asset_id),
                    "title": asset.title,
                    "type": asset.asset_type.value,
                    "rights_status": asset.rights_status.value,
                }
                for asset in visual_service.list_assets(board.project_id)
            ],
            "sections": [
                {
                    "id": str(section.section_id),
                    "key": section.section_key,
                    "title": section.title,
                }
                for section in citation_service.list_sections(board.document_id)
            ],
            "scenes": [
                {
                    "id": str(scene.scene_id),
                    "section_id": str(scene.section_id),
                    "key": scene.scene_key,
                    "title": scene.title,
                    "visual_brief": scene.visual_brief,
                    "shot_type": scene.shot_type,
                    "animation_brief": scene.animation_brief,
                    "narration_cue": scene.narration_cue,
                    "position": scene.position,
                }
                for scene in visual_service.list_scenes(storyboard_id)
            ],
            "readiness": list(visual_service.readiness(storyboard_id)),
        }

    @app.post("/api/storyboards/{storyboard_id}/scenes", status_code=201)
    def create_storyboard_scene(storyboard_id: UUID, payload: SceneCreate):
        board = visual_service.get_storyboard(storyboard_id)
        if board is None:
            raise HTTPException(status_code=404, detail="Storyboard not found")
        _project_or_404(board.project_id)
        try:
            scene = visual_service.add_scene(
                storyboard_id,
                payload.section_id,
                scene_key=payload.scene_key,
                title=payload.title,
                visual_brief=payload.visual_brief,
                shot_type=payload.shot_type,
                animation_brief=payload.animation_brief,
                narration_cue=payload.narration_cue,
                position=payload.position,
            )
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"id": str(scene.scene_id), "key": scene.scene_key}

    @app.patch("/api/storyboards/{storyboard_id}/scenes/{scene_id}")
    def update_storyboard_scene(
        storyboard_id: UUID, scene_id: UUID, payload: SceneUpdate
    ):
        board = visual_service.get_storyboard(storyboard_id)
        if board is None:
            raise HTTPException(status_code=404, detail="Storyboard not found")
        _project_or_404(board.project_id)
        scene = next(
            (
                item
                for item in visual_service.list_scenes(storyboard_id)
                if item.scene_id == scene_id
            ),
            None,
        )
        if scene is None:
            raise HTTPException(status_code=404, detail="Scene not found")
        changes = payload.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(status_code=422, detail="No scene changes supplied")
        try:
            updated = visual_service.update_scene(scene_id, **changes)
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "id": str(updated.scene_id),
            "key": updated.scene_key,
            "title": updated.title,
            "position": updated.position,
        }

    @app.post("/api/projects/{project_id}/scenes/{scene_id}/assets", status_code=201)
    def attach_project_asset_to_scene(
        project_id: UUID, scene_id: UUID, payload: SceneAssetAttach
    ):
        _project_or_404(project_id)
        asset = visual_repository.get_asset(payload.asset_id)
        if asset is None or asset.project_id != project_id:
            raise HTTPException(
                status_code=404, detail="Asset not found in this project"
            )
        scene = next(
            (
                scene
                for board in visual_repository.list_storyboards(project_id)
                for scene in visual_service.list_scenes(board.storyboard_id)
                if scene.scene_id == scene_id
            ),
            None,
        )
        if scene is None:
            raise HTTPException(
                status_code=404, detail="Scene not found in this project"
            )
        try:
            visual_service.attach_asset(
                scene_id, payload.asset_id, role=payload.role, notes=payload.notes
            )
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"scene_id": str(scene_id), "asset_id": str(payload.asset_id)}

    @app.get("/api/projects/{project_id}/narration")
    def project_narration(project_id: UUID):
        _project_or_404(project_id)
        return [
            {
                "id": str(track.track_id),
                "revision_id": str(track.revision_id),
                "title": track.title,
                "language": track.language,
                "status": track.status.value,
                "segments": len(narration_service.list_segments(track.track_id)),
                "readiness": [
                    {
                        "code": item.code,
                        "severity": item.severity,
                        "message": item.message,
                    }
                    for item in narration_service.readiness(track.track_id)
                ],
            }
            for track in narration_service.list_tracks(project_id)
        ]

    @app.post("/api/projects/{project_id}/narration", status_code=201)
    def create_project_narration(project_id: UUID, payload: NarrationCreate):
        _project_or_404(project_id)
        revision = citation_service.get_revision(payload.revision_id)
        if revision is None:
            raise HTTPException(status_code=404, detail="Revision not found")
        document = _document_or_404(revision.document_id)
        if document.project_id != project_id:
            raise HTTPException(status_code=404, detail="Revision not found")
        try:
            track = narration_service.create_track(
                payload.revision_id, words_per_minute=payload.words_per_minute
            )
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"id": str(track.track_id), "status": track.status.value}

    @app.get("/api/narration/{track_id}")
    def get_narration_workspace(track_id: UUID):
        track = narration_service.get_track(track_id)
        if track is None:
            raise HTTPException(status_code=404, detail="Narration track not found")
        _project_or_404(track.project_id)
        segment_audio = latest_segment_audio(narration_service, track_id)
        audio = latest_track_audio(narration_service, visual_service, track)
        return {
            "id": str(track.track_id),
            "title": track.title,
            "language": track.language,
            "status": track.status.value,
            "audio": audio,
            "segments": [
                {
                    "id": str(item.segment_id),
                    "audio_url": (
                        f"/api/narration/{track_id}/segments/{item.segment_id}/audio"
                        if str(item.segment_id) in segment_audio
                        else None
                    ),
                    "section_key": item.section_key,
                    "title": item.title,
                    "text": item.text,
                    "position": item.position,
                    "start_ms": item.start_ms,
                    "end_ms": item.end_ms,
                    "timing_source": item.timing_source,
                }
                for item in narration_service.list_segments(track_id)
            ],
            "readiness": [
                {
                    "code": item.code,
                    "severity": item.severity,
                    "message": item.message,
                }
                for item in narration_service.readiness(track_id)
            ],
        }

    def _speech(request: Request, project_id: UUID | None) -> SpeechRouter:
        others = {}
        if os.environ.get("WANGER_PIPER_VOICES"):
            others["piper"] = PiperProvider()
        if project_id is not None:
            try:
                details = ai_assistant.credentials(
                    request.state.workspace_id, str(project_id)
                )
                if details["provider_id"] in {"openai", "openai_compatible"}:
                    others["cloud"] = CompatibleSpeechProvider(
                        "cloud", details["base_url"], details["api_key"]
                    )
            except (AIAssistantError, InfrastructureError):
                pass
        return SpeechRouter(app.state.tts_provider_factory(), others)

    @app.get("/api/narration/{track_id}/voices")
    def list_narration_voices(track_id: UUID, request: Request):
        track = narration_service.get_track(track_id)
        if track is None:
            raise HTTPException(status_code=404, detail="Narration track not found")
        _project_or_404(track.project_id)
        try:
            provider = _speech(request, track.project_id)
            voices = provider.list_voices(track.language)
        except TTSUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except TTSSynthesisError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "language": track.language,
            "provider": provider.provider_id,
            "voices": voices,
        }

    @app.post("/api/narration/{track_id}/synthesize")
    def synthesize_narration(
        track_id: UUID, payload: NarrationAudioGenerate, request: Request
    ):
        track = narration_service.get_track(track_id)
        if track is None:
            raise HTTPException(status_code=404, detail="Narration track not found")
        _project_or_404(track.project_id)
        reservation = None
        if payload.voice.startswith("cloud:"):
            characters = sum(
                len(item.text)
                for item in narration_service.list_segments(track_id)
                if payload.segment_id in {None, item.segment_id}
            )
            try:
                reservation = economy_store.reserve_ai_credits(
                    request.state.workspace_id, max(1, characters)
                )
            except EconomyError as exc:
                raise HTTPException(status_code=429, detail=str(exc)) from exc
        if not audio_governor.acquire():
            if reservation:
                economy_store.release_ai_credits(reservation)
            raise HTTPException(
                status_code=429,
                detail="Another narration synthesis is already running.",
            )
        completed = False
        try:
            result = synthesize_narration_track(
                narration=narration_service,
                provider=_speech(request, track.project_id),
                files=files,
                visual_service=visual_service,
                track_id=track_id,
                voice=payload.voice,
                speed=payload.speed,
                tone=payload.tone,
                segment_id=payload.segment_id,
                pitch=payload.pitch,
                pause_ms=payload.pause_ms,
            )
            completed = True
            studio.save_asset_details(
                UUID(result["asset_id"]),
                mime_type="audio/wav",
                duration_ms=result["duration_ms"],
            )
        except TTSUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except TTSSynthesisError as exc:
            logger.warning("Narration synthesis failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (OSError, subprocess.SubprocessError) as exc:
            logger.exception("Narration synthesis infrastructure failed")
            raise HTTPException(
                status_code=503, detail="Narration audio storage or assembly failed"
            ) from exc
        finally:
            audio_governor.release()
            if reservation and completed:
                economy_store.settle_ai_credits(
                    reservation, actual_tokens=max(1, characters)
                )
            elif reservation:
                economy_store.release_ai_credits(reservation)
        return result

    @app.get("/api/narration/{track_id}/audio/{asset_id}")
    def stream_narration_audio(track_id: UUID, asset_id: UUID):
        track = narration_service.get_track(track_id)
        if track is None:
            raise HTTPException(status_code=404, detail="Narration track not found")
        _project_or_404(track.project_id)
        asset = next(
            (
                item
                for item in visual_service.list_assets(track.project_id)
                if item.asset_id == asset_id
            ),
            None,
        )
        if asset is None or asset.asset_type is not VisualAssetType.AUDIO:
            raise HTTPException(status_code=404, detail="Narration audio not found")
        try:
            belongs_to_track = False
            for event in narration_service.history(track_id):
                if event["event_type"] != "audio_track_generated":
                    continue
                try:
                    metadata = json.loads(str(event["note"]))
                except (TypeError, json.JSONDecodeError):
                    continue
                if metadata.get("track_id") == str(track_id) and metadata.get(
                    "asset_id"
                ) == str(asset_id):
                    belongs_to_track = True
                    break
            if not belongs_to_track:
                raise HTTPException(status_code=404, detail="Narration audio not found")
            relative = (
                Path(asset.local_path).resolve().relative_to(files.root.resolve())
            )
            content = files.read(relative.as_posix())
            if hashlib.sha256(content).hexdigest() != asset.sha256:
                raise ValueError("Narration audio checksum verification failed")
        except HTTPException:
            raise
        except (
            OSError,
            ValueError,
            TypeError,
            json.JSONDecodeError,
            UnsafePathError,
        ) as exc:
            raise HTTPException(
                status_code=404, detail="Narration audio file not found"
            ) from exc
        return Response(
            content=content,
            media_type="audio/wav",
            headers={
                "Content-Disposition": 'inline; filename="narration.wav"',
                "Cache-Control": "no-store",
            },
        )

    @app.get("/api/narration/{track_id}/segments/{segment_id}/audio")
    def stream_narration_segment_audio(track_id: UUID, segment_id: UUID):
        track = narration_service.get_track(track_id)
        if track is None:
            raise HTTPException(status_code=404, detail="Narration track not found")
        _project_or_404(track.project_id)
        metadata = latest_segment_audio(narration_service, track_id).get(
            str(segment_id)
        )
        if metadata is None:
            raise HTTPException(
                status_code=404, detail="Narration segment audio not found"
            )
        try:
            content = files.read(metadata["path"])
            if hashlib.sha256(content).hexdigest() != metadata.get("sha256"):
                raise ValueError("Narration segment checksum verification failed")
        except (OSError, ValueError, UnsafePathError) as exc:
            raise HTTPException(
                status_code=404, detail="Narration segment audio file not found"
            ) from exc
        return Response(
            content=content,
            media_type="audio/wav",
            headers={
                "Content-Disposition": 'inline; filename="narration-segment.wav"',
                "Cache-Control": "no-store",
            },
        )

    @app.patch("/api/narration/{track_id}/segments/{segment_id}/timing")
    def update_narration_timing(
        track_id: UUID, segment_id: UUID, payload: NarrationTimingUpdate
    ):
        track = narration_service.get_track(track_id)
        if track is None:
            raise HTTPException(status_code=404, detail="Narration track not found")
        _project_or_404(track.project_id)
        segment = next(
            (
                item
                for item in narration_service.list_segments(track_id)
                if item.segment_id == segment_id
            ),
            None,
        )
        if segment is None:
            raise HTTPException(status_code=404, detail="Narration segment not found")
        try:
            updated = narration_service.set_timing(
                segment_id, payload.start_ms, payload.end_ms, note=payload.note
            )
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "id": str(updated.segment_id),
            "start_ms": updated.start_ms,
            "end_ms": updated.end_ms,
        }

    @app.patch("/api/narration/{track_id}/status")
    def update_narration_status(track_id: UUID, payload: NarrationStatusChange):
        track = narration_service.get_track(track_id)
        if track is None:
            raise HTTPException(status_code=404, detail="Narration track not found")
        _project_or_404(track.project_id)
        try:
            updated = narration_service.set_status(
                track_id, payload.status, note=payload.note
            )
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"id": str(updated.track_id), "status": updated.status.value}

    @app.get("/api/narration/{track_id}/subtitles")
    def export_narration_subtitles(track_id: UUID, format: str = "srt"):
        track = narration_service.get_track(track_id)
        if track is None:
            raise HTTPException(status_code=404, detail="Narration track not found")
        _project_or_404(track.project_id)
        if format not in {"srt", "vtt"}:
            raise HTTPException(status_code=422, detail="format must be srt or vtt")
        try:
            content = narration_service.export_subtitles(
                track_id, subtitle_format=format
            )
        except (LookupError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"format": format, "content": content}

    @app.post("/api/research/intake/doi", status_code=201)
    def import_research_doi(payload: DOIImport):
        try:
            intake = research_intake.import_doi(payload.doi)
        except (LookupError, TypeError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "id": str(intake.intake_id),
            "source_id": str(intake.source_id),
            "kind": intake.kind.value,
            "provider": intake.provider,
            "review_status": intake.review_status.value,
        }

    @app.get("/api/settings")
    def workspace_settings(request: Request):
        account = request.state.account
        return {
            "account": {
                "email": account["email"],
                "role": account["role"],
                "workspace_role": request.state.workspace_role,
                "workspace_id": request.state.workspace_id,
                "wants_email": identity.wants_email(account["user_id"]),
            },
            "email": mailer.enabled,
            "web": {
                "mode": "local" if not public_origin else "remote_https",
                "remote_binding_enabled": os.environ.get("WANGER_ALLOW_REMOTE") == "1",
            },
            "files": {
                "max_file_bytes": files.max_file_bytes,
                "encrypted_at_rest": isinstance(files, EncryptedFileStore),
            },
            "jobs": job_queue.counts(),
        }

    @app.post("/api/projects/{project_id}/motion-timelines", status_code=201)
    def create_project_motion_timeline(project_id: UUID, payload: MotionTimelineCreate):
        _project_or_404(project_id)
        board = visual_service.get_storyboard(payload.storyboard_id)
        if board is None or board.project_id != project_id:
            raise HTTPException(
                status_code=404, detail="Storyboard was not found in this project"
            )
        try:
            timeline = build_motion_timeline(
                domain_database,
                payload.storyboard_id,
                camera_motion=payload.camera_motion,
                transition=payload.transition,
                transition_ms=payload.transition_ms,
                effect=payload.effect,
                scene_settings=payload.scene_settings,
                background_music_asset_id=payload.background_music_asset_id,
            )
            root = files.root.resolve(strict=True)
            directory = root / ".motion-timelines"
            if directory.is_symlink():
                raise ValueError("motion timeline directory cannot be a symbolic link")
            directory.mkdir(exist_ok=True)
            directory = directory.resolve(strict=True)
            directory.relative_to(root)
            path = directory / (timeline["timeline_id"] + ".json")
            save_motion_timeline(timeline, path)
            if os.name == "posix":
                os.chmod(path, 0o600)
        except (OSError, ValueError, MotionTimelineError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return timeline

    @app.get("/api/projects/{project_id}/motion-timelines")
    def list_project_motion_timelines(project_id: UUID):
        _project_or_404(project_id)
        root = files.root.resolve(strict=True)
        directory = root / ".motion-timelines"
        if not directory.exists():
            return {"timelines": []}
        if directory.is_symlink():
            raise HTTPException(status_code=400, detail="Invalid timeline directory")
        try:
            directory = directory.resolve(strict=True)
            directory.relative_to(root)
            items = []
            candidates = sorted(directory.glob("*.json"), key=lambda item: item.name)
            for candidate in candidates:
                if candidate.is_symlink() or not candidate.is_file():
                    continue
                try:
                    timeline = load_motion_timeline(candidate)
                    board_id = UUID(timeline["storyboard_id"])
                    board = visual_service.get_storyboard(board_id)
                except (OSError, ValueError, MotionTimelineError):
                    continue
                if (
                    board is not None
                    and board.project_id == project_id
                    and candidate.stem == timeline["timeline_id"]
                ):
                    items.append(
                        {
                            "id": timeline["timeline_id"],
                            "storyboard_id": timeline["storyboard_id"],
                            "schema_version": timeline["schema_version"],
                            "scene_count": len(timeline["scenes"]),
                        }
                    )
            return {"timelines": items}
        except (OSError, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail="Invalid timeline storage"
            ) from exc

    @app.get("/api/projects/{project_id}/motion-timelines/{timeline_id}")
    def get_project_motion_timeline(project_id: UUID, timeline_id: UUID):
        _project_or_404(project_id)
        root = files.root.resolve(strict=True)
        path = root / ".motion-timelines" / (str(timeline_id) + ".json")
        try:
            path = path.resolve(strict=True)
            path.relative_to(root)
            timeline = load_motion_timeline(path)
        except (OSError, ValueError, MotionTimelineError) as exc:
            raise HTTPException(
                status_code=404, detail="Motion timeline not found"
            ) from exc
        board = visual_service.get_storyboard(UUID(timeline["storyboard_id"]))
        if (
            timeline["timeline_id"] != str(timeline_id)
            or board is None
            or board.project_id != project_id
        ):
            raise HTTPException(status_code=404, detail="Motion timeline not found")
        return timeline

    @app.post("/api/projects/{project_id}/render-manifests", status_code=201)
    def create_project_render_manifest(project_id: UUID, payload: RenderManifestCreate):
        _project_or_404(project_id)
        board = visual_service.get_storyboard(payload.storyboard_id)
        track = narration_service.get_track(payload.narration_track_id)
        audio_asset = visual_repository.get_asset(payload.audio_asset_id)
        if (
            board is None
            or track is None
            or audio_asset is None
            or board.project_id != project_id
            or track.project_id != project_id
            or audio_asset.project_id != project_id
        ):
            raise HTTPException(
                status_code=404, detail="A render input was not found in this project"
            )
        relative_output = Path(payload.output_path)
        required_output_prefix = Path("projects") / str(project_id) / "renders"
        if relative_output.parts[:3] != required_output_prefix.parts:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Render output must be stored under this project's "
                    "managed renders directory"
                ),
            )
        if (
            relative_output.is_absolute()
            or relative_output.suffix.lower() != ".mp4"
            or "\\" in payload.output_path
            or ":" in payload.output_path
            or any(part in {"", ".", ".."} for part in relative_output.parts)
        ):
            raise HTTPException(
                status_code=400, detail="Invalid managed MP4 output path"
            )
        root = files.root.resolve(strict=True)
        parent = root
        try:
            for part in relative_output.parts[:-1]:
                parent = parent / part
                if parent.is_symlink():
                    raise ValueError("symbolic links are not allowed")
                parent.mkdir(exist_ok=True)
            parent = parent.resolve(strict=True)
            parent.relative_to(root)
            output_path = parent / relative_output.name
            if output_path.exists():
                raise FileExistsError("render output already exists")
            manifest_directory = root / ".render-manifests"
            if manifest_directory.is_symlink():
                raise ValueError("manifest directory cannot be a symbolic link")
            manifest_directory.mkdir(exist_ok=True)
            manifest_path = manifest_directory / (str(uuid4()) + ".json")
            motion_timeline = None
            if payload.motion_timeline_id is not None:
                timeline_path = (
                    root
                    / ".motion-timelines"
                    / (str(payload.motion_timeline_id) + ".json")
                )
                timeline_path = timeline_path.resolve(strict=True)
                timeline_path.relative_to(root)
                motion_timeline = load_motion_timeline(timeline_path)
                if motion_timeline["storyboard_id"] != str(payload.storyboard_id):
                    raise ValueError(
                        "motion timeline belongs to a different storyboard"
                    )
            manifest = build_render_manifest(
                domain_database,
                payload.storyboard_id,
                payload.narration_track_id,
                payload.audio_asset_id,
                output_path,
                width=payload.width,
                height=payload.height,
                fps=payload.fps,
                motion_timeline=motion_timeline,
                media_store=files,
            )
            expired = studio.expired_assets(sorted(_manifest_asset_ids(manifest)))
            if expired:
                raise HTTPException(
                    status_code=409,
                    detail="Usage rights expired for: " + ", ".join(expired[:5]),
                )
            save_render_manifest(manifest, manifest_path)
            if os.name == "posix":
                os.chmod(manifest_path, 0o600)
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (OSError, ValueError, RenderPlanningError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "manifest_path": manifest_path.relative_to(root).as_posix(),
            "manifest_sha256": manifest["manifest_sha256"],
            "output_path": str(output_path),
            "duration_ms": manifest["duration_ms"],
        }

    @app.get("/api/render/jobs")
    def render_job_status(request: Request, limit: int = 50):
        try:
            visible_ids = team_store.render_job_ids(request.state.workspace_id)
            jobs = [
                item
                for item in job_queue.recent(limit)
                if item["queue_name"] == "render" and item["job_id"] in visible_ids
            ]
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        counts = {"total": len(jobs)}
        for item in jobs:
            counts[item["status"]] = counts.get(item["status"], 0) + 1
        return {"counts": counts, "queue": "render", "jobs": jobs}

    @app.get("/api/render/preview/{relative_path:path}")
    def preview_rendered_video(relative_path: str):
        try:
            path = files._safe_path(relative_path)
        except UnsafePathError as exc:
            raise HTTPException(status_code=400, detail="Unsafe preview path") from exc
        if not path.is_file() or path.suffix.lower() != ".mp4":
            raise HTTPException(status_code=404, detail="Rendered video not found")
        return FileResponse(
            path,
            media_type="video/mp4",
            headers={"Content-Disposition": "inline"},
        )

    @app.get("/api/render/quality/{relative_path:path}")
    def inspect_render_quality(
        relative_path: str, expected_duration_ms: int | None = None
    ):
        try:
            path = files._safe_path(relative_path)
        except UnsafePathError as exc:
            raise HTTPException(
                status_code=400, detail="Unsafe quality-check path"
            ) from exc
        if not path.is_file() or path.suffix.lower() != ".mp4":
            raise HTTPException(status_code=404, detail="Rendered MP4 not found")
        size = path.stat().st_size
        with path.open("rb") as stream:
            header = stream.read(16)
        checks = [
            {
                "code": "non_empty",
                "passed": size > 0,
                "detail": f"{size} bytes",
            },
            {
                "code": "mp4_signature",
                "passed": b"ftyp" in header,
                "detail": "ISO BMFF ftyp signature",
            },
        ]
        if (
            expected_duration_ms is not None
            and not 1 <= expected_duration_ms <= 7_200_000
        ):
            raise HTTPException(status_code=422, detail="Invalid expected duration")
        executable = shutil.which("ffprobe")
        probe = None
        if executable:
            try:
                result = subprocess.run(
                    [
                        executable,
                        "-v",
                        "error",
                        "-show_entries",
                        (
                            "format=duration:stream=codec_type,codec_name,"
                            "width,height,avg_frame_rate"
                        ),
                        "-of",
                        "json",
                        str(path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                    shell=False,
                )
                if result.returncode == 0:
                    probe = json.loads(result.stdout)
                else:
                    checks.append(
                        {
                            "code": "ffprobe",
                            "passed": False,
                            "detail": (
                                result.stderr or "ffprobe could not inspect the file"
                            )[-1000:],
                        }
                    )
            except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
                checks.append(
                    {
                        "code": "ffprobe",
                        "passed": False,
                        "detail": "Probe failed",
                    }
                )
        else:
            checks.append(
                {
                    "code": "ffprobe",
                    "passed": False,
                    "detail": (
                        "ffprobe is not installed; metadata checks were skipped"
                    ),
                }
            )
        if probe is not None:
            streams = probe.get("streams", [])
            video = next(
                (item for item in streams if item.get("codec_type") == "video"),
                None,
            )
            audio = next(
                (item for item in streams if item.get("codec_type") == "audio"),
                None,
            )
            duration = float(probe.get("format", {}).get("duration") or 0)
            checks.extend(
                [
                    {
                        "code": "video_stream",
                        "passed": video is not None,
                        "detail": (
                            video.get("codec_name") if video else "Missing video stream"
                        ),
                    },
                    {
                        "code": "audio_stream",
                        "passed": audio is not None,
                        "detail": (
                            audio.get("codec_name") if audio else "Missing audio stream"
                        ),
                    },
                    {
                        "code": "duration",
                        "passed": duration > 0,
                        "detail": round(duration, 3),
                    },
                ]
            )
            if video is not None:
                width, height = video.get("width"), video.get("height")
                checks.append(
                    {
                        "code": "video_dimensions",
                        "passed": (
                            type(width) is int
                            and type(height) is int
                            and 640 <= width <= 3840
                            and 360 <= height <= 3840
                        ),
                        "detail": f"{width}x{height}",
                    }
                )
                frame_rate = video.get("avg_frame_rate", "0/0")
                try:
                    numerator, denominator = (
                        int(value) for value in frame_rate.split("/", 1)
                    )
                    fps = numerator / denominator if denominator else 0
                except (TypeError, ValueError, ZeroDivisionError):
                    fps = 0
                checks.append(
                    {
                        "code": "frame_rate",
                        "passed": 1 <= fps <= 60,
                        "detail": round(fps, 3),
                    }
                )
            if audio is not None:
                checks.append(
                    {
                        "code": "audio_codec",
                        "passed": audio.get("codec_name") == "aac",
                        "detail": audio.get("codec_name", "unknown"),
                    }
                )
            if expected_duration_ms is not None:
                delta_ms = abs(duration * 1000 - expected_duration_ms)
                checks.append(
                    {
                        "code": "duration_alignment",
                        "passed": delta_ms <= 1500,
                        "detail": f"{round(delta_ms)} ms difference",
                    }
                )
        failures = [item for item in checks if not item["passed"]]
        limitations = (
            []
            if probe is not None
            else [
                "Install FFprobe to inspect codecs, streams, frame rate, and duration."
            ]
        )
        return {
            "path": relative_path,
            "size_bytes": size,
            "probe_available": probe is not None,
            "passed": not failures,
            "checks": checks,
            "limitations": limitations,
        }

    @app.post("/api/render/jobs", status_code=202)
    def enqueue_render(payload: RenderEnqueue, request: Request):
        candidate = Path(payload.manifest_path)
        if candidate.is_absolute() or any(
            part in {"", ".", ".."} for part in candidate.parts
        ):
            raise HTTPException(status_code=400, detail="Invalid managed manifest path")
        if candidate.parts[0] != ".render-manifests":
            # Only plans written by this server may name inputs and an output.
            raise HTTPException(status_code=404, detail="Render manifest not found")
        try:
            manifest_path = (files.root / candidate).resolve(strict=True)
            manifest_path.relative_to(files.root.resolve(strict=True))
        except (OSError, ValueError) as exc:
            raise HTTPException(
                status_code=404, detail="Render manifest not found"
            ) from exc
        if not manifest_path.is_file() or manifest_path.suffix.lower() != ".json":
            raise HTTPException(
                status_code=422,
                detail="A managed JSON render manifest is required",
            )
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            project_id = str(manifest.get("project_id", ""))
        except (OSError, ValueError, AttributeError) as exc:
            raise HTTPException(
                status_code=422, detail="Invalid render manifest"
            ) from exc
        if team_store.project_workspace(project_id) != request.state.workspace_id:
            raise HTTPException(status_code=404, detail="Render manifest not found")
        duration_ms = manifest.get("duration_ms")
        if type(duration_ms) is not int or duration_ms < 1:
            raise HTTPException(
                status_code=422, detail="Render manifest duration is invalid"
            )
        try:
            render_reservation = economy_store.reserve_render_minutes(
                request.state.workspace_id, (duration_ms + 999) // 1000
            )
        except EconomyError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        try:
            job_id = job_queue.enqueue(
                "render",
                {
                    "manifest_path": str(manifest_path),
                    "timeout_seconds": 3600,
                    "threads": 2,
                    "economy_reservation_id": render_reservation,
                    "workspace_id": request.state.workspace_id,
                    "project_id": project_id,
                },
                priority=payload.priority,
                idempotency_key=payload.idempotency_key,
            )
        except (TypeError, ValueError) as exc:
            economy_store.release_render_minutes(render_reservation)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            stored_payload = job_queue.get_payload(job_id)
        except Exception:
            economy_store.release_render_minutes(render_reservation)
            raise
        if stored_payload.get("economy_reservation_id") != render_reservation:
            economy_store.release_render_minutes(render_reservation)
        team_store.record_activity(
            request.state.workspace_id,
            request.state.account["user_id"],
            "render_job_queued",
            "render_job",
            job_id,
            {"project_id": project_id},
        )
        return {"job_id": job_id, "status": "queued"}

    @app.post("/api/render/jobs/{job_id}/cancel")
    def cancel_render(job_id: UUID, request: Request):
        identifier = str(job_id)
        if identifier not in team_store.render_job_ids(request.state.workspace_id):
            raise HTTPException(status_code=404, detail="Render job not found")
        reservation = job_queue.get_payload(identifier).get("economy_reservation_id")
        outcome = job_queue.request_cancel(identifier, queue_name="render")
        if outcome is None:
            raise HTTPException(
                status_code=409,
                detail="Only waiting or running jobs can be cancelled",
            )
        # The worker releases the reservation itself when it stops a running job.
        if reservation and outcome == "cancelled":
            economy_store.release_render_minutes(reservation)
        return {"job_id": identifier, "status": outcome}

    @app.get("/api/projects/{project_id}/releases")
    def list_releases(project_id: UUID):
        _project_or_404(project_id)
        return {
            "renders": release_workspace.candidates(project_id),
            "releases": release_workspace.list(project_id),
        }

    @app.post("/api/projects/{project_id}/releases", status_code=201)
    def create_release(project_id: UUID, payload: ReleaseCreate):
        _project_or_404(project_id)
        thumbnail = None
        if payload.thumbnail_asset_id is not None:
            thumbnail = visual_repository.get_asset(payload.thumbnail_asset_id)
            if thumbnail is None:
                raise HTTPException(status_code=404, detail="Thumbnail not found")
        try:
            return release_workspace.create(
                project_id,
                payload.manifest_id,
                payload.model_dump(exclude={"manifest_id", "thumbnail_asset_id"}),
                thumbnail=thumbnail,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ReleasePackageError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, InfrastructureError) as exc:
            logger.warning("Release packaging failed: %s", type(exc).__name__)
            raise HTTPException(
                status_code=409, detail="Release files could not be read or written"
            ) from exc

    @app.get("/api/projects/{project_id}/releases/{release_id}")
    def inspect_release(project_id: UUID, release_id: UUID):
        _project_or_404(project_id)
        try:
            return release_workspace.get(project_id, release_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def _analytics_report_or_404(project_id: UUID, report_id: UUID) -> AnalyticsReport:
        report = get_report(domain_database, str(report_id))
        if report is None or report.project_id != str(project_id):
            raise HTTPException(status_code=404, detail="Analytics report not found")
        return report

    @app.get("/api/projects/{project_id}/analytics")
    def list_analytics(project_id: UUID):
        _project_or_404(project_id)
        identifier = str(project_id)
        return {
            "reports": list_reports(domain_database, project_id=identifier, limit=100),
            "audience_reports": list_audience_reports(
                domain_database, project_id=identifier
            ),
        }

    @app.post("/api/projects/{project_id}/analytics/import", status_code=201)
    def import_analytics(project_id: UUID, payload: AnalyticsImport):
        _project_or_404(project_id)
        try:
            with tempfile.TemporaryDirectory(prefix="wanger-analytics-") as directory:
                csv_path = Path(directory) / "import.csv"
                csv_path.write_text(payload.csv_text, encoding="utf-8", newline="")
                return import_csv_report(
                    csv_path,
                    domain_database,
                    channel_id=payload.channel_id,
                    start_date=payload.start_date,
                    end_date=payload.end_date,
                    project_id=str(project_id),
                )
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/projects/{project_id}/analytics/compare")
    def compare_analytics(project_id: UUID, earlier: UUID, later: UUID):
        _project_or_404(project_id)
        _analytics_report_or_404(project_id, earlier)
        _analytics_report_or_404(project_id, later)
        try:
            return compare_reports(domain_database, str(earlier), str(later))
        except AnalyticsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/projects/{project_id}/analytics/audience/{report_id}")
    def audience_analytics(project_id: UUID, report_id: UUID):
        _project_or_404(project_id)
        try:
            report = get_audience_report(domain_database, str(report_id))
        except AudienceAnalyticsError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if report["project_id"] != str(project_id):
            raise HTTPException(status_code=404, detail="Audience report not found")
        return report

    @app.get("/api/projects/{project_id}/analytics/{report_id}")
    def analytics_report(project_id: UUID, report_id: UUID):
        _project_or_404(project_id)
        report = _analytics_report_or_404(project_id, report_id)
        try:
            summary = summarize_report(domain_database, str(report_id))
        except AnalyticsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"report": report, "summary": summary}

    @app.get("/api/projects/{project_id}/distribution")
    def distribution_status(project_id: str, request: Request):
        store = request.app.state.distribution_store
        workspace_id = request.state.workspace_id
        return {
            "channels": store.channels(workspace_id, project_id),
            "versions": store.versions(workspace_id, project_id),
            "schedules": store.schedules(workspace_id, project_id),
            "platforms": [
                "youtube",
                "website",
                "instagram",
                "tiktok",
                "linkedin",
                "x",
                "facebook",
            ],
        }

    @app.post("/api/projects/{project_id}/distribution/channels", status_code=201)
    def distribution_add_channel(
        project_id: str, payload: DistributionChannelCreate, request: Request
    ):
        try:
            return request.app.state.distribution_store.add_channel(
                request.state.workspace_id,
                project_id,
                platform=payload.platform,
                name=payload.name,
                external_id=payload.external_id,
                settings=payload.settings,
            )
        except DistributionError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/distribution/versions", status_code=201)
    def distribution_create_version(
        project_id: str, payload: DistributionVersionCreate, request: Request
    ):
        try:
            return request.app.state.distribution_store.create_version(
                request.state.workspace_id,
                project_id,
                payload.channel_id,
                content_key=payload.content_key,
                title=payload.title,
                body=payload.body,
                description=payload.description,
                metadata=payload.metadata,
                created_by=request.state.account["user_id"],
            )
        except DistributionError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/distribution/schedules", status_code=201)
    def distribution_schedule(
        project_id: str, payload: DistributionScheduleCreate, request: Request
    ):
        try:
            return request.app.state.distribution_store.schedule(
                request.state.workspace_id,
                project_id,
                payload.channel_id,
                payload.version_id,
                local_datetime=payload.local_datetime,
                timezone=payload.timezone,
                approved_by=request.state.account["user_id"],
            )
        except DistributionError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/distribution/schedules/{schedule_id}/cancel")
    def distribution_cancel_schedule(
        project_id: str, schedule_id: str, request: Request
    ):
        try:
            return request.app.state.distribution_store.cancel(
                request.state.workspace_id, project_id, schedule_id
            )
        except DistributionError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post(
        "/api/projects/{project_id}/distribution/schedules/{schedule_id}/published"
    )
    def distribution_record_published(
        project_id: str,
        schedule_id: str,
        payload: DistributionPublished,
        request: Request,
    ):
        try:
            return request.app.state.distribution_store.record_published(
                request.state.workspace_id,
                project_id,
                schedule_id,
                external_url=payload.external_url,
            )
        except DistributionError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/projects/{project_id}/distribution/versions/{version_id}/export")
    def distribution_export(project_id: str, version_id: str, request: Request):
        try:
            content = request.app.state.distribution_store.export_bundle(
                request.state.workspace_id, project_id, version_id
            )
        except DistributionError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return Response(
            content=content,
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="wanger-distribution.zip"'
            },
        )

    @app.get("/api/economy/plans")
    def economy_plans(request: Request):
        return {"plans": request.app.state.economy_store.catalog()}

    @app.get("/api/economy")
    def economy_status(request: Request):
        return request.app.state.economy_store.summary(request.state.workspace_id)

    @app.post("/api/economy/plan-requests", status_code=201)
    def economy_request_plan(payload: PlanRequestInput, request: Request):
        _team_require(request, "manage_workspace")
        try:
            return request.app.state.economy_store.request_plan(
                request.state.workspace_id,
                payload.plan_id,
                request.state.account["user_id"],
            )
        except EconomyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/economy/financial-report")
    def economy_financial_report(request: Request, month: str | None = None):
        try:
            return request.app.state.economy_store.financial_report(
                request.state.workspace_id, month
            )
        except EconomyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/economy/processing", status_code=201)
    def economy_record_processing(payload: ProcessingRecordInput, request: Request):
        _team_require(request, "manage_workspace")
        try:
            return request.app.state.economy_store.record_processing(
                request.state.workspace_id,
                category=payload.category,
                seconds=payload.seconds,
                cost_usd=payload.cost_usd,
            )
        except EconomyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/projects/{project_id}/ai")
    def ai_status(project_id: str, request: Request):
        assistant = request.app.state.ai_assistant
        workspace_id = request.state.workspace_id
        return {
            "settings": assistant.settings(workspace_id, project_id),
            "usage": assistant.usage_summary(workspace_id),
            "memory": assistant.memories(workspace_id, project_id),
            "models": [
                {
                    "provider_id": "local_rules",
                    "model_id": "deterministic-v1",
                    "offline": True,
                },
                {
                    "provider_id": "openai_compatible",
                    "model_id": "operator-configured",
                    "offline": False,
                },
            ],
        }

    @app.put("/api/projects/{project_id}/ai/provider")
    def ai_provider(project_id: str, payload: AIProviderUpdate, request: Request):
        try:
            return request.app.state.ai_assistant.configure(
                request.state.workspace_id,
                project_id,
                provider_id=payload.provider_id,
                model_id=payload.model_id,
                base_url=payload.base_url,
            )
        except AIAssistantError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.put("/api/projects/{project_id}/ai/key", status_code=204)
    def ai_key(project_id: str, payload: AIKeyUpdate, request: Request):
        try:
            request.app.state.ai_assistant.set_api_key(
                request.state.workspace_id, payload.api_key, payload.provider_id
            )
        except (AIAssistantError, InfrastructureError, ValueError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return Response(status_code=204)

    @app.put("/api/projects/{project_id}/ai/budget")
    def ai_budget(project_id: str, payload: AIBudgetUpdate, request: Request):
        try:
            request.app.state.ai_assistant.set_budget(
                request.state.workspace_id,
                monthly_requests=payload.monthly_requests,
                monthly_input_tokens=payload.monthly_input_tokens,
                monthly_output_tokens=payload.monthly_output_tokens,
                monthly_cost_usd=payload.monthly_cost_usd,
                input_price_per_million=payload.input_price_per_million,
                output_price_per_million=payload.output_price_per_million,
            )
            return request.app.state.ai_assistant.usage_summary(
                request.state.workspace_id
            )
        except (ValueError, InfrastructureError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/ai/analyze")
    def ai_analyze(project_id: str, payload: AIAnalysisRequest, request: Request):
        workspace_id = request.state.workspace_id
        assistant = request.app.state.ai_assistant
        reservation = None
        try:
            settings = assistant.settings(workspace_id, project_id)
            if settings["provider_id"] != "local_rules":
                estimated_tokens = max(
                    1,
                    len(payload.text) // 4
                    + (1000 if payload.image_base64 else 0)
                    + payload.max_output_tokens,
                )
                reservation = request.app.state.economy_store.reserve_ai_credits(
                    workspace_id, estimated_tokens
                )
            result = assistant.analyze(
                workspace_id,
                project_id,
                mode=payload.mode,
                text=payload.text,
                include_memory=payload.include_memory,
                image_base64=payload.image_base64,
                image_mime_type=payload.image_mime_type,
                max_output_tokens=payload.max_output_tokens,
            )
            if reservation:
                usage = result.get("usage") or {}
                actual_tokens = int(usage.get("input_tokens", 0)) + int(
                    usage.get("output_tokens", 0)
                )
                budget = assistant.usage_summary(workspace_id)["limits"]
                input_price = budget.get("input_price_per_million")
                output_price = budget.get("output_price_per_million")
                estimated_cost = (
                    (
                        int(usage.get("input_tokens", 0)) * input_price
                        + int(usage.get("output_tokens", 0)) * output_price
                    )
                    / 1_000_000
                    if input_price is not None and output_price is not None
                    else None
                )
                result["economy"] = request.app.state.economy_store.settle_ai_credits(
                    reservation,
                    actual_tokens=actual_tokens,
                    estimated_cost_usd=estimated_cost,
                )
            return result
        except EconomyError as exc:
            if reservation:
                request.app.state.economy_store.release_ai_credits(reservation)
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except BudgetExceededError as exc:
            if reservation:
                request.app.state.economy_store.release_ai_credits(reservation)
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except AIAssistantError as exc:
            if reservation:
                request.app.state.economy_store.release_ai_credits(reservation)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except InfrastructureError as exc:
            if reservation:
                request.app.state.economy_store.release_ai_credits(reservation)
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/ai/memory", status_code=201)
    def ai_memory_create(project_id: str, payload: AIMemoryCreate, request: Request):
        try:
            return request.app.state.ai_assistant.remember(
                request.state.workspace_id,
                project_id,
                content=payload.content,
                category=payload.category,
                created_by=request.state.account["user_id"],
            )
        except AIAssistantError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.delete("/api/projects/{project_id}/ai/memory/{memory_id}")
    def ai_memory_delete(project_id: str, memory_id: str, request: Request):
        deleted = request.app.state.ai_assistant.forget(
            request.state.workspace_id, project_id, memory_id
        )
        if not deleted:
            raise HTTPException(status_code=404, detail="Project memory not found")
        return {"deleted": True}

    ctx = SimpleNamespace(
        database=domain_database,
        public_origin=public_origin,
        project_or_404=_project_or_404,
        team_require=_team_require,
        issue_session=_issue_session,
        speech=_speech,
        worker_running=lambda: app.state.workers.running,
        workers_healthy=lambda: app.state.workers.healthy,
        studio=studio,
        research=research,
        research_intake=research_intake,
        claims=ClaimService(claim_repository),
        claim_repository=claim_repository,
        planning=ContentPlanningService(
            planning_repository, ProjectRepository(database_path)
        ),
        planning_repository=planning_repository,
        scripts=script_service,
        generations=ScriptGenerationRepository(database_path),
        citations=citation_service,
        citation_repository=citation_repository,
        visuals=visual_service,
        visual_repository=visual_repository,
        narration=narration_service,
        files=files,
        scanner=scanner,
        backups=backups,
        mailer=mailer,
        log_folder=log_folder,
        economy=economy_store,
        team_store=team_store,
        identity=identity,
        ai=ai_assistant,
        usage=usage_ledger,
        jobs=job_queue,
        limiter=limiter,
        vault=vault,
        publishing=publishing_center,
        timelines=timeline_store,
        drafts=DraftStore(timeline_store),
    )
    register_studio_routes(app, ctx)
    register_platform_routes(app, ctx)

    static_dir = Path(__file__).with_name("web_static")
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/")
    def index():
        return FileResponse(static_dir / "index.html")

    return app


def _instance_id(database: Path) -> str:
    """Identify an installation without revealing where it is stored."""
    return hashlib.sha256(str(database.resolve()).encode()).hexdigest()[:12]


def _choose_port(host: str, port: int | None, instance: str) -> tuple[int, bool]:
    """Return a usable port and whether this installation already runs there."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    candidates = [port] if port is not None else list(range(8765, 8776))
    for candidate in candidates:
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            if os.name == "posix":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            else:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind((host, candidate))
                return candidate, False
            except OSError:
                pass
        if _same_instance(host, candidate, instance):
            return candidate, True
    raise ValueError(
        f"Port {candidates[0]} is used by another program. "
        "Close it, or choose another port with --port."
    )


def _same_instance(host: str, port: int, instance: str) -> bool:
    connection = http.client.HTTPConnection(host, port, timeout=3)
    try:
        connection.request("GET", "/api/auth/bootstrap/status")
        response = connection.getresponse()
        return json.loads(response.read(4096))["instance"] == instance
    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def run_web_server(
    *,
    host: str,
    port: int | None = None,
    database_path: str | Path | None = None,
    worker: bool = True,
    open_browser: bool = False,
) -> int:
    """Start the optional local web server; remote binding is blocked."""
    if host not in {"127.0.0.1", "localhost", "::1"}:
        public_origin = os.environ.get("WANGER_PUBLIC_ORIGIN", "")
        if os.environ.get("WANGER_ALLOW_REMOTE") != "1" or not public_origin.startswith(
            "https://"
        ):
            raise ValueError(
                "Remote binding requires WANGER_ALLOW_REMOTE=1 and an HTTPS "
                "WANGER_PUBLIC_ORIGIN behind a TLS-terminating reverse proxy."
            )
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("port must be between 1 and 65535")
    import uvicorn

    if not os.environ.get("WANGER_PUBLIC_ORIGIN"):
        # Someone running their own private copy should not meet hosted-tier limits.
        os.environ.setdefault("WANGER_DEFAULT_PLAN", "studio")
    database = Path(
        database_path if database_path is not None else default_database_path()
    ).expanduser()
    port, running = _choose_port(host, port, _instance_id(database))
    if running:
        print(f"Wanger Academy is already running at http://{host}:{port}/", flush=True)
        if open_browser:
            import webbrowser

            webbrowser.open(f"http://{host}:{port}/")
        return 0
    print(f"Wanger Academy: http://{host}:{port}/", flush=True)
    restored = finish_restore(database)
    if restored:
        print(f"Backup restored. Earlier data: {restored['previous_data']}", flush=True)
        if not restored["saved_keys_usable"]:
            print("Saved API keys and accounts must be connected again.", flush=True)
    app = create_app(database_path)
    if not os.environ.get("WANGER_PUBLIC_ORIGIN") and host != "::1":
        # Refuse foreign host names that resolve to this computer (DNS rebinding).
        app.add_middleware(
            TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"]
        )
    if app.state.setup_code is not None and not os.environ.get("WANGER_SETUP_CODE"):
        print(f"Setup code for the owner account: {app.state.setup_code}", flush=True)
    if worker:
        app.state.workers.start()
    if open_browser:
        import threading
        import webbrowser

        timer = threading.Timer(1.5, webbrowser.open, [f"http://{host}:{port}/"])
        timer.daemon = True
        timer.start()
    try:
        uvicorn.run(app, host=host, port=port, log_level="info")
    finally:
        app.state.workers.stop()
    return 0
