"""Tests for structured educational content planning."""

import sqlite3
from uuid import uuid4

import pytest

from wanger_academy_engine.claim_models import Claim
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.models import DocumentaryProject
from wanger_academy_engine.planning_models import ContentPlanStatus
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.planning_services import ContentPlanningService
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.storage import database_connection, initialize_database


def _service(path):
    projects = ProjectRepository(path)
    project = DocumentaryProject(title="Bridge documentary")
    projects.save(project)
    service = ContentPlanningService(ContentPlanningRepository(path), projects)
    return service, project


def test_plan_objectives_chapters_and_claim_traceability(tmp_path):
    path = tmp_path / "planning.sqlite3"
    service, project = _service(path)
    plan = service.create_plan(
        project.project_id,
        "Bridge foundations",
        audience_profile="General audience",
        prior_knowledge="Basic idea of loads and materials",
        scope_in="Foundation types and soil interaction",
        scope_out="Detailed geotechnical calculations",
        language="en",
        target_duration_minutes=12,
    )
    objective = service.add_objective(
        plan.plan_id, "Explain why foundations transfer loads."
    )
    chapter = service.add_chapter(
        plan.plan_id,
        "intro",
        "Why foundations matter",
        "Introduce load transfer and ground interaction.",
        position=0,
        estimated_minutes=12,
    )
    claim = Claim("Foundations transfer structural loads to the ground.")
    ClaimRepository(path).save(claim)
    service.link_claim(chapter.chapter_id, claim.claim_id)

    report = service.report(plan.plan_id)
    assert report["objectives"] == (objective,)
    assert report["chapters"] == (chapter,)
    assert report["duration_minutes"] == 12
    assert report["coverage"][0]["claim_count"] == 1
    assert "has claims without linked evidence" in " ".join(report["findings"])


def test_plan_approval_is_blocked_until_readiness_findings_are_resolved(tmp_path):
    service, project = _service(tmp_path / "approval.sqlite3")
    plan = service.create_plan(
        project.project_id,
        "Plan",
        audience_profile="Public",
        prior_knowledge="None",
        scope_in="Topic",
        scope_out="Adjacent topics",
        language="fa",
    )
    with pytest.raises(ValueError, match="readiness findings"):
        service.set_status(plan.plan_id, ContentPlanStatus.APPROVED)


def test_content_plan_requires_valid_language_and_positive_duration():
    from wanger_academy_engine.planning_models import ContentPlan

    with pytest.raises(ValueError, match="language"):
        ContentPlan(
            project_id=uuid4(),
            title="Plan",
            audience_profile="Public",
            prior_knowledge="None",
            scope_in="In",
            scope_out="Out",
            language="ENG",
        )
    with pytest.raises(ValueError, match="positive integer"):
        ContentPlan(
            project_id=uuid4(),
            title="Plan",
            audience_profile="Public",
            prior_knowledge="None",
            scope_in="In",
            scope_out="Out",
            language="en",
            target_duration_minutes=0,
        )


def test_duplicate_chapter_positions_are_rejected(tmp_path):
    service, project = _service(tmp_path / "positions.sqlite3")
    plan = service.create_plan(
        project.project_id,
        "Plan",
        audience_profile="Public",
        prior_knowledge="None",
        scope_in="In",
        scope_out="Out",
        language="en",
    )
    service.add_chapter(
        plan.plan_id,
        "one",
        "One",
        "First chapter",
        position=0,
        estimated_minutes=2,
    )
    with pytest.raises(sqlite3.IntegrityError):
        service.add_chapter(
            plan.plan_id,
            "two",
            "Two",
            "Second chapter",
            position=0,
            estimated_minutes=3,
        )


def test_v10_to_v12_migration_preserves_planning_data_and_adds_workflow(tmp_path):
    path = tmp_path / "migration.sqlite3"
    initialize_database(path)
    with database_connection(path) as connection:
        connection.execute("DROP TABLE plan_chapter_claims")
        connection.execute("DROP TABLE plan_chapters")
        connection.execute("DROP TABLE plan_learning_objectives")
        connection.execute("DROP TABLE content_plans")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
                for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")

        connection.execute("PRAGMA user_version = 10")
        connection.execute(
            "INSERT INTO projects (project_id, title, status, created_at, updated_at) "
            "VALUES ('legacy-project', 'Legacy project', 'active', 'now', 'now')"
        )
    initialize_database(path)
    with database_connection(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 19
        assert (
            connection.execute(
                "SELECT title FROM projects WHERE project_id = 'legacy-project'"
            ).fetchone()[0]
            == "Legacy project"
        )
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert {
        "content_plans",
        "plan_learning_objectives",
        "plan_chapters",
        "plan_chapter_claims",
    } <= tables


def test_missing_plan_is_reported(tmp_path):
    service, _ = _service(tmp_path / "missing.sqlite3")
    with pytest.raises(LookupError, match="not found"):
        service.report(uuid4())
