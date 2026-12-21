"""Use cases for educational content planning."""

from uuid import UUID

from wanger_academy_engine.planning_models import (
    ContentPlan,
    ContentPlanStatus,
    LearningObjective,
    PlanChapter,
)
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.repositories import ProjectRepository


class ContentPlanningService:
    """Coordinate project validation and content-planning operations."""

    def __init__(
        self, repository: ContentPlanningRepository, projects: ProjectRepository
    ) -> None:
        self._repository = repository
        self._projects = projects

    def create_plan(
        self,
        project_id: UUID,
        title: str,
        *,
        audience_profile: str,
        prior_knowledge: str,
        scope_in: str,
        scope_out: str,
        language: str,
        target_duration_minutes: int | None = None,
    ) -> ContentPlan:
        if self._projects.get_by_id(project_id) is None:
            raise LookupError(f"Project {project_id} was not found.")
        plan = ContentPlan(
            project_id=project_id,
            title=title,
            audience_profile=audience_profile,
            prior_knowledge=prior_knowledge,
            scope_in=scope_in,
            scope_out=scope_out,
            language=language,
            target_duration_minutes=target_duration_minutes,
        )
        return self._repository.create_plan(plan)

    def list_plans(self, project_id: UUID) -> tuple[ContentPlan, ...]:
        return self._repository.list_plans(project_id)

    def add_objective(
        self, plan_id: UUID, statement: str, *, position: int = 0
    ) -> LearningObjective:
        objective = LearningObjective(
            plan_id=plan_id, statement=statement, position=position
        )
        return self._repository.add_objective(objective)

    def add_chapter(
        self,
        plan_id: UUID,
        chapter_key: str,
        title: str,
        summary: str,
        *,
        position: int,
        estimated_minutes: int,
    ) -> PlanChapter:
        chapter = PlanChapter(
            plan_id=plan_id,
            chapter_key=chapter_key,
            title=title,
            summary=summary,
            position=position,
            estimated_minutes=estimated_minutes,
        )
        return self._repository.add_chapter(chapter)

    def set_status(
        self, plan_id: UUID, status: ContentPlanStatus
    ) -> ContentPlan:
        if status is ContentPlanStatus.APPROVED:
            report = self.report(plan_id)
            if report["findings"]:
                raise ValueError(
                    "plan cannot be approved while readiness findings remain"
                )
        return self._repository.update_status(plan_id, status)

    def link_claim(self, chapter_id: UUID, claim_id: UUID) -> None:
        self._repository.link_chapter_claim(chapter_id, claim_id)

    def report(self, plan_id: UUID) -> dict[str, object]:
        plan = self._repository.get_plan(plan_id)
        if plan is None:
            raise LookupError(f"Content plan {plan_id} was not found.")
        chapters = self._repository.list_chapters(plan_id)
        objectives = self._repository.list_objectives(plan_id)
        duration = self._repository.estimated_duration(plan_id)
        coverage = self._repository.chapter_coverage(plan_id)
        findings: list[str] = []
        if not objectives:
            findings.append("No learning objectives have been defined.")
        if not chapters:
            findings.append("No chapters have been defined.")
        if (
            plan.target_duration_minutes is not None
            and duration != plan.target_duration_minutes
        ):
            findings.append(
                f"Estimated duration is {duration} minutes; target is "
                f"{plan.target_duration_minutes} minutes."
            )
        for item in coverage:
            if item["claim_count"] == 0:
                findings.append(f"Chapter {item['chapter_key']} has no linked claims.")
            if item["disputed_claim_count"]:
                findings.append(
                    f"Chapter {item['chapter_key']} includes claims with "
                    "contradicting evidence."
                )
            if item["claim_count"] > item["evidenced_claim_count"]:
                findings.append(
                    f"Chapter {item['chapter_key']} has claims without linked evidence."
                )
        return {
            "plan": plan,
            "objectives": objectives,
            "chapters": chapters,
            "duration_minutes": duration,
            "coverage": coverage,
            "findings": tuple(findings),
        }
