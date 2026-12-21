"""Application services for documentary project use cases."""

from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import UUID

from wanger_academy_engine.models import (
    DocumentaryProject,
    ResearchSource,
    SourceRelevance,
    SourceType,
)
from wanger_academy_engine.repositories import (
    MissingResearchProjectError,
    MissingResearchSourceError,
    ProjectRepository,
    ResearchSourceRepository,
)


class ProjectNotFoundError(LookupError):
    """Raised when an update targets a project that does not exist."""


class ProjectService:
    """Coordinate documentary project use cases and persistence."""

    def __init__(self, repository: ProjectRepository) -> None:
        self._repository = repository

    def create_project(
        self,
        title: str,
        *,
        summary: str | None = None,
        topic: str | None = None,
        languages: frozenset[str] = frozenset(),
        audience: str | None = None,
        target_release_date: date | None = None,
    ) -> DocumentaryProject:
        """Create a domain project, persist it, and return the created model."""
        project = DocumentaryProject(
            title=title,
            summary=summary,
            topic=topic,
            languages=languages,
            audience=audience,
            target_release_date=target_release_date,
        )
        self._repository.save(project)
        return project

    def get_project(self, project_id: UUID) -> DocumentaryProject | None:
        """Return the repository result for the supplied project UUID."""
        return self._repository.get_by_id(project_id)

    def list_projects(
        self,
        archived: bool | None = None,
    ) -> tuple[DocumentaryProject, ...]:
        """Return projects matching the optional archive-state filter."""
        return self._repository.list_all(archived=archived)

    def update_project(self, project: DocumentaryProject) -> DocumentaryProject:
        """Update an existing project while preserving its creation timestamp."""
        if not isinstance(project, DocumentaryProject):
            raise TypeError("project must be a DocumentaryProject")

        stored_project = self._repository.get_by_id(project.project_id)
        if stored_project is None:
            raise ProjectNotFoundError(f"Project {project.project_id} was not found.")

        updated_project = replace(
            project,
            created_at=stored_project.created_at,
            updated_at=datetime.now(UTC),
            archived_at=stored_project.archived_at,
        )
        self._repository.save(updated_project)
        return updated_project

    def archive_project(self, project_id: UUID) -> DocumentaryProject:
        """Archive an existing project and return its persisted state."""
        return self._set_archive_state(project_id, archived=True)

    def unarchive_project(self, project_id: UUID) -> DocumentaryProject:
        """Restore an archived project and return its persisted state."""
        return self._set_archive_state(project_id, archived=False)

    def _set_archive_state(
        self,
        project_id: UUID,
        *,
        archived: bool,
    ) -> DocumentaryProject:
        if not isinstance(project_id, UUID):
            raise TypeError("project_id must be a UUID")

        project = self._repository.set_archive_state(
            project_id,
            archived=archived,
            occurred_at=datetime.now(UTC),
        )
        if project is None:
            raise ProjectNotFoundError(f"Project {project_id} was not found.")
        return project


class ResearchProjectNotFoundError(LookupError):
    """Raised when a research association references a missing project."""


class ResearchSourceNotFoundError(LookupError):
    """Raised when a requested research source does not exist."""


class ResearchService:
    """Coordinate research-source catalog and project association use cases."""

    def __init__(self, repository: ResearchSourceRepository) -> None:
        self._repository = repository

    def create_source(
        self,
        title: str,
        source_type: SourceType,
        **metadata: object,
    ) -> ResearchSource:
        source = ResearchSource(title=title, source_type=source_type, **metadata)
        return self.save_source(source)

    def save_source(self, source: ResearchSource) -> ResearchSource:
        existing = self._repository.get_source(source.source_id)
        if existing is not None:
            source = replace(
                source,
                created_at=existing.created_at,
                updated_at=datetime.now(UTC),
            )
        self._repository.save_source(source)
        return source

    def get_source(self, source_id: UUID) -> ResearchSource | None:
        return self._repository.get_source(source_id)

    def search_sources(
        self,
        query: str = "",
        *,
        source_type: SourceType | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[ResearchSource, ...]:
        return self._repository.search_sources(
            query, source_type=source_type, limit=limit, offset=offset
        )

    def attach_source(
        self,
        project_id: UUID,
        source_id: UUID,
        *,
        relevance: SourceRelevance = SourceRelevance.SUPPORTING,
        notes: str | None = None,
    ):
        try:
            return self._repository.attach_to_project(
                project_id, source_id, relevance=relevance, notes=notes
            )
        except MissingResearchProjectError as exc:
            raise ResearchProjectNotFoundError(str(exc)) from exc
        except MissingResearchSourceError as exc:
            raise ResearchSourceNotFoundError(str(exc)) from exc

    def detach_source(self, project_id: UUID, source_id: UUID) -> bool:
        return self._repository.detach_from_project(project_id, source_id)

    def list_project_sources(self, project_id: UUID):
        return self._repository.list_for_project(project_id)
