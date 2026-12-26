"""HTTP routes for research, planning, media, and storyboard studios."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from wanger_academy_engine.claim_models import EvidenceRelationship
from wanger_academy_engine.models import SourceRelevance, SourceType
from wanger_academy_engine.planning_models import ContentPlanStatus
from wanger_academy_engine.production_studio import (
    StudioError,
    StudioNotFoundError,
    normalize_isbn,
    probe_media,
    propose_scenes,
    sniff_media,
)
from wanger_academy_engine.visual_models import RightsStatus, VisualAssetType


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceInput(_Input):
    title: str = Field(min_length=1, max_length=500)
    type: SourceType
    authors: list[str] = Field(default_factory=list, max_length=50)
    publisher: str | None = Field(default=None, max_length=300)
    publication_date: date | None = None
    doi: str | None = Field(default=None, max_length=300)
    url: str | None = Field(default=None, max_length=2000)
    language: str | None = Field(default=None, pattern="^[a-z]{2}$")
    abstract: str | None = Field(default=None, max_length=10000)
    isbn: str | None = Field(default=None, max_length=30)
    relevance: SourceRelevance = SourceRelevance.SUPPORTING
    notes: str | None = Field(default=None, max_length=2000)
    reliability: str = Field(default="unrated", pattern="^(unrated|high|medium|low)$")
    rationale: str | None = Field(default=None, max_length=2000)


class DOIInput(_Input):
    doi: str = Field(min_length=3, max_length=300)


class CitationInput(_Input):
    claim_id: UUID
    locator: str = Field(default="", max_length=300)
    note: str | None = Field(default=None, max_length=1000)


class ClaimInput(_Input):
    statement: str = Field(min_length=1, max_length=4000)
    context: str | None = Field(default=None, max_length=4000)


class EvidenceInput(_Input):
    source_id: UUID
    relationship: EvidenceRelationship
    location: str = Field(default="", max_length=300)
    excerpt: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=2000)


class PlanInput(_Input):
    title: str = Field(min_length=1, max_length=300)
    audience_profile: str = Field(min_length=1, max_length=2000)
    prior_knowledge: str = Field(min_length=1, max_length=2000)
    scope_in: str = Field(min_length=1, max_length=4000)
    scope_out: str = Field(min_length=1, max_length=4000)
    language: str = Field(pattern="^(fa|en)$")
    target_duration_minutes: int | None = Field(default=None, ge=1, le=600)


class ObjectiveInput(_Input):
    statement: str = Field(min_length=1, max_length=1000)


class ChapterInput(_Input):
    title: str = Field(min_length=1, max_length=300)
    summary: str = Field(min_length=1, max_length=4000)
    minutes: int = Field(ge=1, le=600)


class ClaimLink(_Input):
    claim_id: UUID


class PlanStatusInput(_Input):
    status: ContentPlanStatus


class MediaUpdate(_Input):
    title: str | None = Field(default=None, max_length=300)
    creator: str | None = Field(default=None, max_length=300)
    rights_holder: str | None = Field(default=None, max_length=300)
    license_name: str | None = Field(default=None, max_length=300)
    license_url: str | None = Field(default=None, max_length=2000)
    attribution_text: str | None = Field(default=None, max_length=2000)
    folder: str | None = Field(default=None, max_length=120)
    tags: list[str] | None = Field(default=None, max_length=30)
    rights_expires_on: str | None = Field(default=None, max_length=10)
    rights_status: RightsStatus | None = None
    rights_note: str | None = Field(default=None, max_length=1000)


class SceneOrder(_Input):
    scene_ids: list[UUID] = Field(min_length=1, max_length=500)


class SceneMedia(_Input):
    asset_id: UUID | None


def register_studio_routes(app: FastAPI, ctx: SimpleNamespace) -> None:
    """Attach studio routes; the shared middleware enforces workspace scope."""
    studio = ctx.studio

    @app.exception_handler(StudioError)
    async def _studio_error(_request: Request, exc: StudioError):
        return Response(
            content=_detail(str(exc)), status_code=422, media_type="application/json"
        )

    @app.exception_handler(StudioNotFoundError)
    async def _studio_missing(_request: Request, exc: StudioNotFoundError):
        return Response(
            content=_detail(str(exc)), status_code=404, media_type="application/json"
        )

    def _workspace_ids(request: Request) -> set[str]:
        return set(ctx.team_store.list_project_ids(request.state.workspace_id))

    def _guard(action):
        """Translate domain validation errors to one HTTP contract."""
        try:
            return action()
        except (StudioError, StudioNotFoundError, HTTPException):
            raise
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                409, "This record duplicates or conflicts with another one."
            ) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc

    # Research -----------------------------------------------------------------

    @app.get("/api/projects/{project_id}/research")
    def research_workspace(project_id: UUID):
        ctx.project_or_404(project_id)
        return studio.research(project_id)

    @app.get("/api/projects/{project_id}/research/export")
    def research_export(project_id: UUID):
        project = ctx.project_or_404(project_id)
        return Response(
            studio.research_markdown(project_id, project.title),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="research.md"'},
        )

    @app.post("/api/projects/{project_id}/research/sources", status_code=201)
    def add_source(project_id: UUID, payload: SourceInput, request: Request):
        ctx.project_or_404(project_id)

        def action():
            source = ctx.research.create_source(
                payload.title,
                payload.type,
                authors=tuple(a.strip() for a in payload.authors if a.strip()),
                publisher=payload.publisher or None,
                publication_date=payload.publication_date,
                doi=payload.doi or None,
                url=payload.url or None,
                language=payload.language,
                abstract=payload.abstract or None,
            )
            ctx.research.attach_source(
                project_id,
                source.source_id,
                relevance=payload.relevance,
                notes=payload.notes,
            )
            studio.assess_source(
                project_id,
                source.source_id,
                isbn=payload.isbn,
                reliability=payload.reliability,
                rationale=payload.rationale,
                assessed_by=request.state.account["user_id"],
            )
            return {"id": str(source.source_id)}

        # Validate before writing so a bad ISBN never leaves a half-saved source.
        normalize_isbn(payload.isbn)
        if payload.reliability != "unrated" and not (payload.rationale or "").strip():
            raise StudioError("Explain why this source has that reliability rating.")
        return _guard(action)

    @app.post("/api/projects/{project_id}/research/doi", status_code=201)
    def import_doi(project_id: UUID, payload: DOIInput):
        """Fetch public metadata for a DOI and add it to this project."""
        ctx.project_or_404(project_id)
        try:
            intake = ctx.research_intake.import_doi(payload.doi)
        except (LookupError, TypeError, ValueError, RuntimeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        _guard(
            lambda: ctx.research.attach_source(
                project_id, intake.source_id, relevance=SourceRelevance.SUPPORTING
            )
        )
        return {"id": str(intake.source_id), "provider": intake.provider}

    @app.patch("/api/projects/{project_id}/research/sources/{source_id}")
    def edit_source(
        project_id: UUID, source_id: UUID, payload: SourceInput, request: Request
    ):
        studio.require_source(project_id, source_id)
        source = ctx.research.get_source(source_id)
        updated = replace(
            source,
            title=payload.title,
            source_type=payload.type,
            authors=tuple(a.strip() for a in payload.authors if a.strip()),
            publisher=payload.publisher or None,
            publication_date=payload.publication_date,
            doi=payload.doi or None,
            url=payload.url or None,
            language=payload.language,
            abstract=payload.abstract or None,
        )
        if updated != source:
            if studio.shared_outside(
                "project_sources", "source_id", source_id, _workspace_ids(request)
            ):
                raise HTTPException(
                    409, "This catalogue source is shared and cannot be edited here."
                )
            _guard(lambda: ctx.research.save_source(updated))
        _guard(
            lambda: ctx.research.attach_source(
                project_id,
                source_id,
                relevance=payload.relevance,
                notes=payload.notes,
            )
        )
        studio.assess_source(
            project_id,
            source_id,
            isbn=payload.isbn,
            reliability=payload.reliability,
            rationale=payload.rationale,
            assessed_by=request.state.account["user_id"],
        )
        return {"id": str(source_id)}

    @app.delete(
        "/api/projects/{project_id}/research/sources/{source_id}", status_code=204
    )
    def remove_source(project_id: UUID, source_id: UUID):
        studio.require_source(project_id, source_id)
        data = studio.research(project_id)
        if any(
            item["source_id"] == str(source_id)
            for claim in data["claims"]
            for item in claim["evidence"]
        ):
            raise HTTPException(
                409, "Remove the evidence that uses this source before detaching it."
            )
        ctx.research.detach_source(project_id, source_id)
        return Response(status_code=204)

    @app.post("/api/projects/{project_id}/research/claims", status_code=201)
    def add_claim(project_id: UUID, payload: ClaimInput):
        ctx.project_or_404(project_id)

        def action():
            claim = ctx.claims.create_claim(
                payload.statement, context=payload.context or None
            )
            ctx.claims.attach_to_project(project_id, claim.claim_id)
            return {"id": str(claim.claim_id)}

        return _guard(action)

    @app.patch("/api/projects/{project_id}/research/claims/{claim_id}")
    def edit_claim(
        project_id: UUID, claim_id: UUID, payload: ClaimInput, request: Request
    ):
        studio.require_claim(project_id, claim_id)
        if studio.shared_outside(
            "project_claims", "claim_id", claim_id, _workspace_ids(request)
        ):
            raise HTTPException(409, "This claim is shared with another workspace.")

        def action():
            claim = ctx.claims.get_claim(claim_id)
            ctx.claims.save_claim(
                replace(
                    claim,
                    statement=payload.statement,
                    context=payload.context or None,
                )
            )
            return {"id": str(claim_id)}

        return _guard(action)

    @app.delete(
        "/api/projects/{project_id}/research/claims/{claim_id}", status_code=204
    )
    def remove_claim(project_id: UUID, claim_id: UUID):
        studio.require_claim(project_id, claim_id)
        used = next(
            c for c in studio.research(project_id)["claims"] if c["id"] == str(claim_id)
        )
        planned = any(
            claim["id"] == str(claim_id)
            for plan in studio.plan_details(project_id)
            for chapter in plan["chapters"]
            for claim in chapter["claims"]
        )
        if used["citations"] or planned:
            raise HTTPException(
                409, "This claim is used by a plan or script and cannot be removed."
            )
        ctx.claims.detach_from_project(project_id, claim_id)
        return Response(status_code=204)

    @app.post(
        "/api/projects/{project_id}/research/claims/{claim_id}/evidence",
        status_code=201,
    )
    def add_evidence(
        project_id: UUID, claim_id: UUID, payload: EvidenceInput, request: Request
    ):
        studio.require_claim(project_id, claim_id)
        studio.require_source(project_id, payload.source_id)
        if studio.shared_outside(
            "project_claims", "claim_id", claim_id, _workspace_ids(request)
        ):
            raise HTTPException(409, "This claim is shared with another workspace.")
        item = _guard(
            lambda: ctx.claims.add_evidence_passage(
                claim_id,
                payload.source_id,
                relationship=payload.relationship,
                location=payload.location,
                excerpt_text=payload.excerpt or None,
                notes=payload.notes or None,
            )
        )
        return {"id": str(item.evidence_id)}

    @app.delete(
        "/api/projects/{project_id}/research/claims/{claim_id}/evidence/{evidence_id}",
        status_code=204,
    )
    def remove_evidence(project_id: UUID, claim_id: UUID, evidence_id: UUID):
        studio.require_claim(project_id, claim_id)
        item = ctx.claims.get_evidence_passage(evidence_id)
        if item is None or item.claim_id != claim_id:
            raise HTTPException(404, "Evidence not found")
        ctx.claims.detach_evidence_passage(evidence_id)
        return Response(status_code=204)

    # Plans --------------------------------------------------------------------

    def _plan_project(plan_id: UUID):
        plan = ctx.planning_repository.get_plan(plan_id)
        if plan is None:
            raise HTTPException(404, "Plan not found")
        return plan

    @app.get("/api/projects/{project_id}/plans")
    def list_plans(project_id: UUID):
        ctx.project_or_404(project_id)
        plans = studio.plan_details(project_id)
        for plan in plans:
            report = ctx.planning.report(UUID(plan["id"]))
            plan["findings"] = list(report["findings"])
            plan["duration_minutes"] = report["duration_minutes"]
        return {"plans": plans}

    @app.post("/api/projects/{project_id}/plans", status_code=201)
    def create_plan(project_id: UUID, payload: PlanInput):
        ctx.project_or_404(project_id)
        plan = _guard(
            lambda: ctx.planning.create_plan(project_id, **payload.model_dump())
        )
        return {"id": str(plan.plan_id)}

    @app.post("/api/plans/{plan_id}/versions", status_code=201)
    def version_plan(plan_id: UUID):
        return {"id": str(studio.new_plan_version(plan_id))}

    @app.patch("/api/plans/{plan_id}/status")
    def plan_status(plan_id: UUID, payload: PlanStatusInput):
        plan = _plan_project(plan_id)
        if (
            plan.status is ContentPlanStatus.APPROVED
            and payload.status is not ContentPlanStatus.APPROVED
            and any(
                script.plan_id == plan_id
                for script in ctx.scripts.list_for_project(plan.project_id)
            )
        ):
            raise HTTPException(
                409, "A script uses this approved plan. Create a new version instead."
            )
        updated = _guard(lambda: ctx.planning.set_status(plan_id, payload.status))
        return {"id": str(plan_id), "status": updated.status.value}

    @app.post("/api/plans/{plan_id}/objectives", status_code=201)
    def add_objective(plan_id: UUID, payload: ObjectiveInput):
        studio.require_editable_plan(plan_id)
        item = _guard(
            lambda: ctx.planning.add_objective(
                plan_id,
                payload.statement,
                position=studio.next_position("plan_learning_objectives", plan_id),
            )
        )
        return {"id": str(item.objective_id)}

    @app.delete("/api/plans/{plan_id}/objectives/{objective_id}", status_code=204)
    def remove_objective(plan_id: UUID, objective_id: UUID):
        studio.delete_objective(plan_id, objective_id)
        return Response(status_code=204)

    @app.post("/api/plans/{plan_id}/chapters", status_code=201)
    def add_chapter(plan_id: UUID, payload: ChapterInput):
        studio.require_editable_plan(plan_id)
        item = _guard(
            lambda: ctx.planning.add_chapter(
                plan_id,
                "chapter-" + uuid4().hex[:8],
                payload.title,
                payload.summary,
                position=studio.next_position("plan_chapters", plan_id),
                estimated_minutes=payload.minutes,
            )
        )
        return {"id": str(item.chapter_id)}

    @app.patch("/api/plans/{plan_id}/chapters/{chapter_id}")
    def edit_chapter(plan_id: UUID, chapter_id: UUID, payload: ChapterInput):
        studio.update_chapter(plan_id, chapter_id, **payload.model_dump())
        return {"id": str(chapter_id)}

    @app.delete("/api/plans/{plan_id}/chapters/{chapter_id}", status_code=204)
    def remove_chapter(plan_id: UUID, chapter_id: UUID):
        studio.delete_chapter(plan_id, chapter_id)
        return Response(status_code=204)

    @app.post("/api/plans/{plan_id}/chapters/{chapter_id}/claims", status_code=201)
    def link_claim(plan_id: UUID, chapter_id: UUID, payload: ClaimLink):
        studio.require_chapter(plan_id, chapter_id)
        studio.require_claim(_plan_project(plan_id).project_id, payload.claim_id)
        ctx.planning.link_claim(chapter_id, payload.claim_id)
        return {"id": str(chapter_id)}

    @app.delete(
        "/api/plans/{plan_id}/chapters/{chapter_id}/claims/{claim_id}", status_code=204
    )
    def unlink_claim(plan_id: UUID, chapter_id: UUID, claim_id: UUID):
        studio.unlink_claim(plan_id, chapter_id, claim_id)
        return Response(status_code=204)

    # Citations ----------------------------------------------------------------

    def _section_project(section_id: UUID) -> UUID:
        section = ctx.citation_repository.get_section(section_id)
        if section is None:
            raise HTTPException(404, "Section not found")
        return ctx.citations.get_document(section.document_id).project_id

    @app.post("/api/sections/{section_id}/citations", status_code=201)
    def cite_claim(section_id: UUID, payload: CitationInput):
        studio.require_claim(_section_project(section_id), payload.claim_id)
        used = ctx.citations.list_citations(section_id)
        item = _guard(
            lambda: ctx.citations.attach(
                section_id,
                payload.claim_id,
                locator=payload.locator,
                note=payload.note or None,
                position=max((c.position for c in used), default=-1) + 1,
            )
        )
        return {"id": str(item.citation_id)}

    @app.delete("/api/sections/{section_id}/citations/{citation_id}", status_code=204)
    def remove_citation(section_id: UUID, citation_id: UUID):
        used = {c.citation_id for c in ctx.citations.list_citations(section_id)}
        if citation_id not in used:
            raise HTTPException(404, "Citation not found")
        _guard(lambda: ctx.citations.detach(citation_id))
        return Response(status_code=204)

    @app.get("/api/documents/{document_id}/references")
    def document_references(document_id: UUID):
        """List cited sources and integrity findings for one script."""
        sources = ctx.citations.bibliography(document_id)
        if sources is None:
            raise HTTPException(404, "Document not found")
        return {
            "sources": [
                {
                    "id": str(item.source_id),
                    "title": item.title,
                    "authors": list(item.authors),
                    "publisher": item.publisher,
                    "doi": item.doi,
                    "url": item.url,
                }
                for item in sources
            ],
            "findings": [
                {"code": f.code, "severity": f.severity, "message": f.message}
                for f in ctx.citations.validate(document_id)
            ],
        }

    @app.get("/api/revisions/{revision_id}")
    def read_revision(revision_id: UUID):
        """Return one immutable script revision and what changed before it."""
        revision = ctx.citations.get_revision(revision_id)
        if revision is None:
            raise HTTPException(404, "Revision not found")
        previous = next(
            (
                item
                for item in ctx.citations.list_revisions(revision.document_id)
                if item.revision_number == revision.revision_number - 1
            ),
            None,
        )
        return {
            "id": str(revision_id),
            "number": revision.revision_number,
            "title": revision.title,
            "language": revision.language,
            "sections": [
                {"key": s.section_key, "title": s.title, "body": s.body}
                for s in revision.sections
            ],
            "changes": [
                {
                    "kind": change.entity,
                    "change": change.action,
                    "section": change.section_key,
                }
                for change in (
                    ctx.citations.compare_revisions(previous.revision_id, revision_id)
                    if previous
                    else ()
                )
            ],
        }

    # Media --------------------------------------------------------------------

    @app.get("/api/projects/{project_id}/media")
    def list_media(project_id: UUID, request: Request):
        ctx.project_or_404(project_id)
        items = studio.media(project_id)
        limit = ctx.economy.summary(request.state.workspace_id)["limits"]["storage_mb"]
        return {
            "assets": items,
            "folders": sorted({item["folder"] for item in items if item["folder"]}),
            "max_file_bytes": ctx.files.max_file_bytes,
            "storage": {
                "used_bytes": studio.storage_bytes(list(_workspace_ids(request))),
                "limit_bytes": limit * 1024 * 1024,
            },
        }

    @app.post("/api/projects/{project_id}/media", status_code=201)
    async def upload_media(
        project_id: UUID,
        request: Request,
        filename: str,
        title: str = "",
        folder: str = "",
        own_work: bool = False,
    ):
        ctx.project_or_404(project_id)
        if len(filename) > 255 or len(title) > 300 or len(folder) > 120:
            raise HTTPException(422, "File name, title, or folder is too long")
        limit = ctx.economy.summary(request.state.workspace_id)["limits"]["storage_mb"]
        used = studio.storage_bytes(list(_workspace_ids(request)))
        temporary = ctx.files.temporary_file()
        try:
            size = 0
            with temporary.open("wb") as stream:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > ctx.files.max_file_bytes:
                        raise HTTPException(
                            413, "File exceeds the configured size limit"
                        )
                    if used + size > limit * 1024 * 1024:
                        raise HTTPException(
                            429, "Workspace storage limit reached for this plan"
                        )
                    await run_in_threadpool(stream.write, chunk)
            if not size:
                raise HTTPException(422, "The uploaded file is empty")
            with temporary.open("rb") as stream:
                head = stream.read(16)
            extension, asset_type, mime = sniff_media(filename, head)
            await run_in_threadpool(ctx.scanner.check, temporary)
            relative = f"projects/{project_id}/media/{uuid4().hex}{extension}"
            stored = await run_in_threadpool(ctx.files.put_file, relative, temporary)
        finally:
            temporary.unlink(missing_ok=True)
        path = ctx.files.root / relative
        try:
            probe = {} if ctx.files.read_protected(path) else probe_media(path)
            if asset_type in {"video", "audio"} and probe.get("duration_ms") == 0:
                raise StudioError("The media file has no playable content.")
            asset = ctx.visuals.register_asset(
                project_id,
                title=(title.strip() or filename)[:300],
                asset_type=VisualAssetType(asset_type),
                source_uri=None,
                local_path=str(path),
                sha256=stored["sha256"],
                creator=None,
                rights_holder=(request.state.account["email"] if own_work else None),
                license_name=None,
                license_url=None,
                attribution_text=None,
                rights_status=(
                    RightsStatus.CLEARED if own_work else RightsStatus.PENDING
                ),
                notes=(
                    "Uploader declared this file as their own work."
                    if own_work
                    else None
                ),
            )
            studio.save_asset_details(
                asset.asset_id,
                folder=folder.strip(),
                mime_type=mime,
                size_bytes=size,
                duration_ms=probe.get("duration_ms"),
                width=probe.get("width"),
                height=probe.get("height"),
            )
        except Exception:
            ctx.files.delete(relative)
            raise
        return {
            "id": str(asset.asset_id),
            "type": asset_type,
            "rights_status": asset.rights_status.value,
        }

    @app.patch("/api/projects/{project_id}/media/{asset_id}")
    def edit_media(project_id: UUID, asset_id: UUID, payload: MediaUpdate):
        asset = ctx.visual_repository.get_asset(asset_id)
        if asset is None or asset.project_id != project_id:
            raise HTTPException(404, "Asset not found in this project")
        changes = payload.model_dump(exclude_unset=True)
        details = {
            key: changes.pop(key)
            for key in ("folder", "tags", "rights_expires_on")
            if key in changes
        }
        status = changes.pop("rights_status", None)
        note = changes.pop("rights_note", None)
        studio.update_asset_metadata(asset_id, changes)
        if details:
            if "folder" in details:
                details["folder"] = (details["folder"] or "").strip()
            if "tags" in details:
                details["tags"] = details["tags"] or []
            details["rights_expires_on"] = (
                details.get("rights_expires_on") or None
                if "rights_expires_on" in details
                else next(
                    item["rights_expires_on"]
                    for item in studio.media(project_id)
                    if item["id"] == str(asset_id)
                )
            )
            studio.save_asset_details(asset_id, **details)
        if status is not None and status is not asset.rights_status:
            _guard(
                lambda: ctx.visuals.set_rights(
                    asset_id, status, note=note or "Reviewed in the media library"
                )
            )
        return {"id": str(asset_id)}

    @app.delete("/api/projects/{project_id}/media/{asset_id}", status_code=204)
    def remove_media(project_id: UUID, asset_id: UUID):
        asset = ctx.visual_repository.get_asset(asset_id)
        if asset is None or asset.project_id != project_id:
            raise HTTPException(404, "Asset not found in this project")
        studio.delete_asset(asset_id)
        prefix = ctx.files.root / "projects" / str(project_id) / "media"
        if asset.local_path:
            try:
                relative = ctx.files.resolve_media_path(asset.local_path).relative_to(
                    ctx.files.root
                )
                if (ctx.files.root / relative).is_relative_to(prefix):
                    ctx.files.delete(relative.as_posix())
            except (OSError, ValueError):
                pass
        return Response(status_code=204)

    # Storyboards --------------------------------------------------------------

    def _board(storyboard_id: UUID):
        board = ctx.visuals.get_storyboard(storyboard_id)
        if board is None:
            raise HTTPException(404, "Storyboard not found")
        return board

    @app.get("/api/storyboards/{storyboard_id}/media")
    def storyboard_media(storyboard_id: UUID):
        _board(storyboard_id)
        return studio.scene_assets(storyboard_id)

    @app.post("/api/storyboards/{storyboard_id}/generate", status_code=201)
    def generate_scenes(storyboard_id: UUID):
        board = _board(storyboard_id)
        if ctx.visuals.list_scenes(storyboard_id):
            raise HTTPException(409, "Delete the existing scenes before generating.")
        proposals = propose_scenes(
            [
                {
                    "id": item.section_id,
                    "key": item.section_key,
                    "title": item.title,
                    "body": item.body,
                }
                for item in ctx.citations.list_sections(board.document_id)
            ]
        )
        if not proposals:
            raise HTTPException(409, "The script has no text to build scenes from.")
        for index, scene in enumerate(proposals):
            section_id = scene.pop("section_id")
            _guard(
                lambda scene=scene, section_id=section_id, index=index: (
                    ctx.visuals.add_scene(
                        storyboard_id,
                        section_id,
                        position=index,
                        shot_type="medium",
                        **scene,
                    )
                )
            )
        return {"created": len(proposals)}

    @app.post("/api/storyboards/{storyboard_id}/order")
    def order_scenes(storyboard_id: UUID, payload: SceneOrder):
        _board(storyboard_id)
        studio.reorder_scenes(storyboard_id, payload.scene_ids)
        return {"ordered": len(payload.scene_ids)}

    @app.delete("/api/storyboards/{storyboard_id}/scenes/{scene_id}", status_code=204)
    def remove_scene(storyboard_id: UUID, scene_id: UUID):
        _board(storyboard_id)
        studio.delete_scene(storyboard_id, scene_id)
        return Response(status_code=204)

    @app.put("/api/storyboards/{storyboard_id}/scenes/{scene_id}/media")
    def set_scene_media(storyboard_id: UUID, scene_id: UUID, payload: SceneMedia):
        board = _board(storyboard_id)
        if not any(
            scene.scene_id == scene_id
            for scene in ctx.visuals.list_scenes(storyboard_id)
        ):
            raise HTTPException(404, "Scene not found")
        if payload.asset_id is not None:
            asset = ctx.visual_repository.get_asset(payload.asset_id)
            if asset is None or asset.project_id != board.project_id:
                raise HTTPException(404, "Asset not found in this project")
            if asset.asset_type.value == "audio":
                raise HTTPException(422, "A scene needs an image, diagram, or video")
        studio.set_primary_asset(scene_id, payload.asset_id)
        return {"id": str(scene_id)}


def _detail(message: str) -> str:
    return json.dumps({"detail": message}, ensure_ascii=False)
