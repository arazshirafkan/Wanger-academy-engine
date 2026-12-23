"""Use cases and validation for visual planning."""

from uuid import UUID

from wanger_academy_engine.visual_models import RightsStatus
from wanger_academy_engine.visual_repositories import VisualRepository


class VisualPlanningService:
    def __init__(self, repository: VisualRepository) -> None:
        self._repository = repository

    def register_asset(self, project_id: UUID, **values):
        return self._repository.create_asset(project_id, **values)

    def list_assets(self, project_id: UUID):
        return self._repository.list_assets(project_id)

    def set_rights(
        self, asset_id: UUID, status: RightsStatus, *, note: str | None = None
    ):
        return self._repository.set_rights(asset_id, status, notes=note)

    def create_storyboard(self, script_id: UUID, title: str):
        return self._repository.create_storyboard(script_id, title)

    def get_storyboard(self, storyboard_id: UUID):
        return self._repository.get_storyboard(storyboard_id)

    def add_scene(self, storyboard_id: UUID, section_id: UUID, **values):
        return self._repository.add_scene(storyboard_id, section_id, **values)

    def update_scene(self, scene_id: UUID, **changes):
        return self._repository.update_scene(scene_id, **changes)

    def list_scenes(self, storyboard_id: UUID):
        return self._repository.list_scenes(storyboard_id)

    def attach_asset(
        self,
        scene_id: UUID,
        asset_id: UUID,
        *,
        role: str = "primary",
        notes: str | None = None,
    ):
        return self._repository.attach_asset(scene_id, asset_id, role=role, notes=notes)

    def link_claim(self, scene_id: UUID, claim_id: UUID):
        return self._repository.link_claim(scene_id, claim_id)

    def readiness(self, storyboard_id: UUID):
        return self._repository.readiness(storyboard_id)
