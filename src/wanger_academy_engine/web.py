"""Optional local web application for Wanger Academy Engine."""
from datetime import date
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from wanger_academy_engine.models import DocumentaryProject, ProjectStatus
from wanger_academy_engine.repositories import ProjectRepository, ResearchSourceRepository
from wanger_academy_engine.services import ProjectNotFoundError, ProjectService, ResearchService


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=2000)
    topic: str | None = Field(default=None, max_length=500)
    audience: str | None = Field(default=None, max_length=500)
    languages: list[str] = Field(default_factory=list, max_length=2)
    target_release_date: date | None = None


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=2000)
    topic: str | None = Field(default=None, max_length=500)
    audience: str | None = Field(default=None, max_length=500)
    languages: list[str] | None = Field(default=None, max_length=2)
    target_release_date: date | None = None
    status: ProjectStatus | None = None


def _project_json(project: DocumentaryProject) -> dict[str, object]:
    completed = sum(stage.status.value == "completed" for stage in project.stages)
    return {
        "id": str(project.project_id), "title": project.title,
        "summary": project.summary, "topic": project.topic, "audience": project.audience,
        "languages": sorted(project.languages), "status": project.status.value,
        "target_release_date": project.target_release_date.isoformat() if project.target_release_date else None,
        "archived": project.archived_at is not None,
        "created_at": project.created_at.isoformat(), "updated_at": project.updated_at.isoformat(),
        "progress": round(completed / len(project.stages) * 100) if project.stages else 0,
        "stages": [{"type": s.stage_type.value, "status": s.status.value, "notes": s.notes} for s in project.stages],
    }


def create_app(database_path: str | Path | None = None) -> FastAPI:
    app = FastAPI(title="Wanger Academy", docs_url=None, redoc_url=None)
    projects = ProjectService(ProjectRepository(database_path))
    research = ResearchService(ResearchSourceRepository(database_path))

    @app.middleware("http")
    async def protect_mutations(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            expected = f"{request.url.scheme}://{request.headers.get('host', '')}"
            if origin != expected:
                return Response(status_code=403, content="Cross-origin mutation denied")
        return await call_next(request)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": "local"}

    @app.get("/api/dashboard")
    def dashboard():
        active = projects.list_projects(archived=False)
        archived = projects.list_projects(archived=True)
        return {
            "active_projects": len(active), "archived_projects": len(archived),
            "completed_projects": sum(item.status is ProjectStatus.COMPLETED for item in active),
            "average_progress": round(sum(_project_json(item)["progress"] for item in active) / len(active)) if active else 0,
            "recent_projects": [_project_json(item) for item in active[:5]],
        }

    @app.get("/api/projects")
    def list_projects(archived: bool = False):
        return [_project_json(item) for item in projects.list_projects(archived=archived)]

    @app.post("/api/projects", status_code=201)
    def create_project(payload: ProjectCreate):
        try:
            item = projects.create_project(
                payload.title.strip(), summary=payload.summary, topic=payload.topic,
                audience=payload.audience, languages=frozenset(payload.languages),
                target_release_date=payload.target_release_date,
            )
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _project_json(item)

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: UUID):
        item = projects.get_project(project_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return _project_json(item)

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
        return _project_json(updated)

    @app.post("/api/projects/{project_id}/archive")
    def archive_project(project_id: UUID):
        try:
            return _project_json(projects.archive_project(project_id))
        except ProjectNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Project not found") from exc

    @app.post("/api/projects/{project_id}/restore")
    def restore_project(project_id: UUID):
        try:
            return _project_json(projects.unarchive_project(project_id))
        except ProjectNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Project not found") from exc

    @app.get("/api/research/sources")
    def list_research_sources(query: str = "", limit: int = 50, offset: int = 0):
        if not 1 <= limit <= 100 or offset < 0:
            raise HTTPException(status_code=422, detail="Invalid pagination")
        return [{
            "id": str(item.source_id), "title": item.title, "type": item.source_type.value,
            "authors": list(item.authors), "publisher": item.publisher, "doi": item.doi,
            "url": item.url, "language": item.language,
        } for item in research.search_sources(query, limit=limit, offset=offset)]

    static_dir = Path(__file__).with_name("web_static")
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/")
    def index():
        return FileResponse(static_dir / "index.html")

    return app


def run_web_server(*, host: str, port: int, database_path: str | Path | None = None) -> int:
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("The web interface only binds to loopback addresses in this release.")
    if not 1 <= port <= 65535:
        raise ValueError("port must be between 1 and 65535")
    import uvicorn
    uvicorn.run(create_app(database_path), host=host, port=port, log_level="info")
    return 0
