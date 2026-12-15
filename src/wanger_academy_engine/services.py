"""Application services for documentary project use cases."""

from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import UUID

from wanger_academy_engine.models import DocumentaryProject
from wanger_academy_engine.repositories import ProjectRepository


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
