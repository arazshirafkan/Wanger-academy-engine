"""Use cases for bilingual, traceable script development."""

from uuid import UUID

from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.script_models import ScriptDraft, ScriptDraftStatus
from wanger_academy_engine.script_repositories import ScriptDevelopmentRepository


class ScriptDevelopmentService:
    def __init__(
        self,
        repository: ScriptDevelopmentRepository,
        plans: ContentPlanningRepository,
    ) -> None:
        self._repository = repository
        self._plans = plans

    def create_from_plan(self, plan_id: UUID) -> ScriptDraft:
        plan = self._plans.get_plan(plan_id)
        if plan is None:
            raise LookupError(f"Content plan {plan_id} was not found.")
        if plan.status.value != "approved":
            raise ValueError("script drafts can only be created from approved plans")
        if plan.language not in ("en", "fa"):
            raise ValueError("script development currently supports en and fa")
        if not self._plans.list_chapters(plan_id):
            raise ValueError("an approved plan must contain at least one chapter")
        return self._repository.create_from_approved_plan(plan_id)

    def get(self, script_id: UUID) -> ScriptDraft | None:
        return self._repository.get(script_id)

    def list_for_project(self, project_id: UUID) -> tuple[ScriptDraft, ...]:
        return self._repository.list_for_project(project_id)

    def set_status(
        self,
        script_id: UUID,
        status: ScriptDraftStatus,
        *,
        note: str | None = None,
    ) -> ScriptDraft:
        return self._repository.set_status(script_id, status, note=note)

    def history(self, script_id: UUID) -> tuple[dict[str, object], ...]:
        if self._repository.get(script_id) is None:
            raise LookupError(f"Script draft {script_id} was not found.")
        return self._repository.history(script_id)
