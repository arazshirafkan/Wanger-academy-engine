"""Workflow engine domain, persistence, transition, migration, and CLI tests."""

import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from wanger_academy_engine.cli import main
from wanger_academy_engine.models import ProjectStatus, StageStatus, StageType
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.planning_services import ContentPlanningService
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.services import ProjectService
from wanger_academy_engine.storage import SCHEMA_VERSION, initialize_database
from wanger_academy_engine.workflow import (
    TaskPriority,
    TaskStatus,
    WorkflowConflictError,
    WorkflowNotFoundError,
    WorkflowRepository,
    WorkflowService,
)


def setup_workflow(path):
    project = ProjectService(ProjectRepository(path)).create_project(
        "Workflow documentary", topic="Bridge engineering"
    )
    repository = WorkflowRepository(path)
    return project, repository, WorkflowService(repository)


def test_fresh_schema_is_v19_and_creates_workflow_tables(tmp_path):
    path = tmp_path / "fresh.sqlite3"
    initialize_database(path)
    with sqlite3.connect(path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert version == SCHEMA_VERSION == 19
    assert {
        "workflow_tasks",
        "workflow_task_dependencies",
        "workflow_blockers",
        "workflow_events",
    } <= tables


def test_v11_migration_preserves_project_and_adds_workflow_tables(tmp_path):
    path = tmp_path / "legacy-v11.sqlite3"
    project = ProjectService(ProjectRepository(path)).create_project("Legacy project")
    planning = ContentPlanningService(
        ContentPlanningRepository(path), ProjectRepository(path)
    )
    plan = planning.create_plan(
        project.project_id,
        "Existing content plan",
        audience_profile="General audience",
        prior_knowledge="Basic physics",
        scope_in="Bridge types",
        scope_out="Detailed calculations",
        language="en",
        target_duration_minutes=10,
    )
    with sqlite3.connect(path) as connection:
        for table in (
            "workflow_events",
            "workflow_blockers",
            "workflow_task_dependencies",
            "workflow_tasks",
        ):
            connection.execute(f"DROP TABLE {table}")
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

        connection.execute("PRAGMA user_version = 11")

    initialize_database(path)
    stored = ProjectRepository(path).get_by_id(project.project_id)
    stored_plan = ContentPlanningRepository(path).get_plan(plan.plan_id)
    with sqlite3.connect(path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    assert version == 19
    assert stored == project
    assert stored_plan == plan
    assert violations == []


def test_v11_migration_rolls_back_all_workflow_ddl_on_failure(tmp_path, monkeypatch):
    import wanger_academy_engine.storage as storage

    path = tmp_path / "rollback-v11.sqlite3"
    initialize_database(path)
    with sqlite3.connect(path) as connection:
        for table in (
            "workflow_events",
            "workflow_blockers",
            "workflow_task_dependencies",
            "workflow_tasks",
        ):
            connection.execute(f"DROP TABLE {table}")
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

        connection.execute("PRAGMA user_version = 11")

    original = storage._migrate_v11_to_v12

    def fail_after_ddl(connection):
        original(connection)
        raise RuntimeError("forced workflow migration failure")

    monkeypatch.setattr(storage, "_migrate_v11_to_v12", fail_after_ddl)
    with pytest.raises(RuntimeError, match="workflow migration failure"):
        initialize_database(path)

    with sqlite3.connect(path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='workflow_tasks'"
        ).fetchone()
    assert version == 11
    assert table is None


def test_task_round_trip_and_project_stage_filter(tmp_path):
    project, repository, service = setup_workflow(tmp_path / "tasks.sqlite3")
    task = service.create_task(
        project.project_id,
        StageType.RESEARCH,
        "Collect bridge standards",
        description="Find primary standards",
        priority=TaskPriority.HIGH,
        due_date=date(2027, 2, 1),
    )
    stored = repository.get_task(task.task_id)
    assert stored == task
    assert stored.priority is TaskPriority.HIGH
    assert stored.due_date == date(2027, 2, 1)
    assert service.list_tasks(project.project_id, StageType.RESEARCH) == (task,)
    assert service.list_tasks(project.project_id, StageType.WRITING) == ()


def test_task_rejects_empty_title_and_invalid_due_date(tmp_path):
    project, _, service = setup_workflow(tmp_path / "invalid.sqlite3")
    with pytest.raises(ValueError, match="title"):
        service.create_task(project.project_id, StageType.RESEARCH, " ")
    with pytest.raises(TypeError, match="due_date"):
        service.create_task(
            project.project_id,
            StageType.RESEARCH,
            "Bad date",
            due_date=datetime(2027, 1, 1, tzinfo=UTC),
        )


def test_task_status_transition_and_completion_timestamp(tmp_path):
    project, repository, service = setup_workflow(tmp_path / "status.sqlite3")
    task = service.create_task(project.project_id, StageType.RESEARCH, "Read standards")
    started = service.set_task_status(task.task_id, TaskStatus.IN_PROGRESS)
    completed = service.set_task_status(task.task_id, TaskStatus.COMPLETED)
    assert started.status is TaskStatus.IN_PROGRESS
    assert completed.status is TaskStatus.COMPLETED
    assert completed.completed_at is not None
    reopened = service.set_task_status(
        task.task_id, TaskStatus.IN_PROGRESS, "Evidence needs rechecking"
    )
    assert reopened.status is TaskStatus.IN_PROGRESS
    assert reopened.completed_at is None


def test_terminal_task_reopen_requires_reason(tmp_path):
    project, _, service = setup_workflow(tmp_path / "terminal.sqlite3")
    task = service.create_task(project.project_id, StageType.RESEARCH, "Review source")
    service.set_task_status(task.task_id, TaskStatus.IN_PROGRESS)
    service.set_task_status(task.task_id, TaskStatus.COMPLETED)
    with pytest.raises(WorkflowConflictError, match="requires a reason"):
        service.set_task_status(task.task_id, TaskStatus.IN_PROGRESS)


def test_task_cannot_complete_with_unresolved_blocker(tmp_path):
    project, _, service = setup_workflow(tmp_path / "task-blocker.sqlite3")
    task = service.create_task(
        project.project_id, StageType.RESEARCH, "Validate source"
    )
    blocker = service.add_blocker(
        project.project_id, StageType.RESEARCH, "Missing primary document", task.task_id
    )
    service.set_task_status(task.task_id, TaskStatus.IN_PROGRESS)
    with pytest.raises(WorkflowConflictError, match="unresolved blockers"):
        service.set_task_status(task.task_id, TaskStatus.COMPLETED)
    service.resolve_blocker(blocker.blocker_id, "Obtained official document")
    completed = service.set_task_status(task.task_id, TaskStatus.COMPLETED)
    assert completed.unresolved_blockers == 0


def test_dependencies_enforce_order_project_and_cycle_rules(tmp_path):
    project, _, service = setup_workflow(tmp_path / "dependencies.sqlite3")
    first = service.create_task(project.project_id, StageType.RESEARCH, "Find sources")
    second = service.create_task(
        project.project_id, StageType.RESEARCH, "Review sources"
    )
    third = service.create_task(project.project_id, StageType.WRITING, "Draft outline")
    other_repository = ProjectRepository(tmp_path / "dependencies.sqlite3")
    other_project = ProjectService(other_repository).create_project("Other project")
    foreign = service.create_task(
        other_project.project_id, StageType.RESEARCH, "Foreign task"
    )

    service.add_dependency(second.task_id, first.task_id)
    service.add_dependency(third.task_id, second.task_id)
    assert service.list_tasks(project.project_id)[1].dependencies == (first.task_id,)
    with pytest.raises(WorkflowConflictError, match="same project"):
        service.add_dependency(second.task_id, foreign.task_id)
    with pytest.raises(WorkflowConflictError, match="later workflow stage"):
        service.add_dependency(first.task_id, third.task_id)
    with pytest.raises(WorkflowConflictError, match="cycle"):
        service.add_dependency(first.task_id, second.task_id)
    with pytest.raises(WorkflowConflictError, match="itself"):
        service.add_dependency(first.task_id, first.task_id)


def test_duplicate_dependency_is_rejected_and_can_be_removed(tmp_path):
    project, _, service = setup_workflow(tmp_path / "dependency-duplicate.sqlite3")
    prerequisite = service.create_task(project.project_id, StageType.RESEARCH, "Source")
    task = service.create_task(project.project_id, StageType.RESEARCH, "Synthesis")
    service.add_dependency(task.task_id, prerequisite.task_id)
    with pytest.raises(WorkflowConflictError, match="already exists"):
        service.add_dependency(task.task_id, prerequisite.task_id)
    assert service.remove_dependency(task.task_id, prerequisite.task_id)
    assert not service.remove_dependency(task.task_id, prerequisite.task_id)


def test_task_completion_requires_all_dependencies_completed(tmp_path):
    project, _, service = setup_workflow(tmp_path / "dependency-guard.sqlite3")
    prerequisite = service.create_task(
        project.project_id, StageType.RESEARCH, "Primary source"
    )
    task = service.create_task(
        project.project_id, StageType.RESEARCH, "Summarize source"
    )
    service.add_dependency(task.task_id, prerequisite.task_id)
    service.set_task_status(task.task_id, TaskStatus.IN_PROGRESS)
    with pytest.raises(WorkflowConflictError, match="incomplete dependencies"):
        service.set_task_status(task.task_id, TaskStatus.COMPLETED)
    service.set_task_status(prerequisite.task_id, TaskStatus.IN_PROGRESS)
    service.set_task_status(prerequisite.task_id, TaskStatus.COMPLETED)
    completed = service.set_task_status(task.task_id, TaskStatus.COMPLETED)
    assert completed.status is TaskStatus.COMPLETED


def test_stage_completion_requires_tasks_and_blockers_to_be_resolved(tmp_path):
    project, repository, service = setup_workflow(tmp_path / "stage-guard.sqlite3")
    task = service.create_task(
        project.project_id, StageType.RESEARCH, "Finish research"
    )
    service.transition_stage(
        project.project_id, StageType.RESEARCH, StageStatus.IN_PROGRESS
    )
    with pytest.raises(WorkflowConflictError, match="incomplete tasks"):
        service.transition_stage(
            project.project_id, StageType.RESEARCH, StageStatus.COMPLETE
        )
    service.set_task_status(task.task_id, TaskStatus.IN_PROGRESS)
    service.set_task_status(task.task_id, TaskStatus.COMPLETED)
    blocker = service.add_blocker(
        project.project_id, StageType.RESEARCH, "Awaiting review board"
    )
    with pytest.raises(WorkflowConflictError, match="unresolved blockers"):
        service.transition_stage(
            project.project_id, StageType.RESEARCH, StageStatus.COMPLETE
        )
    service.resolve_blocker(blocker.blocker_id, "Review board approved")
    service.transition_stage(
        project.project_id, StageType.RESEARCH, StageStatus.COMPLETE
    )
    project_after = ProjectRepository(tmp_path / "stage-guard.sqlite3").get_by_id(
        project.project_id
    )
    assert project_after.stages[0].status is StageStatus.COMPLETE


def test_stage_order_is_enforced_and_reopening_requires_reason(tmp_path):
    project, _, service = setup_workflow(tmp_path / "stage-order.sqlite3")
    with pytest.raises(WorkflowConflictError, match="previous stage"):
        service.transition_stage(
            project.project_id, StageType.WRITING, StageStatus.IN_PROGRESS
        )
    service.transition_stage(
        project.project_id, StageType.RESEARCH, StageStatus.IN_PROGRESS
    )
    service.transition_stage(
        project.project_id, StageType.RESEARCH, StageStatus.COMPLETE
    )
    service.transition_stage(
        project.project_id, StageType.WRITING, StageStatus.IN_PROGRESS
    )
    service.transition_stage(
        project.project_id, StageType.WRITING, StageStatus.COMPLETE
    )
    with pytest.raises(WorkflowConflictError, match="requires a reason"):
        service.transition_stage(
            project.project_id, StageType.WRITING, StageStatus.IN_PROGRESS
        )
    service.transition_stage(
        project.project_id,
        StageType.WRITING,
        StageStatus.IN_PROGRESS,
        "New source requires script revision",
    )


def test_blocker_resolution_requires_nonempty_note_and_is_one_time(tmp_path):
    project, _, service = setup_workflow(tmp_path / "blocker.sqlite3")
    blocker = service.add_blocker(
        project.project_id, StageType.RESEARCH, "Access issue"
    )
    with pytest.raises(ValueError, match="resolution note"):
        service.resolve_blocker(blocker.blocker_id, " ")
    resolved = service.resolve_blocker(blocker.blocker_id, "Access restored")
    assert resolved.resolved_at is not None
    assert resolved.resolution_note == "Access restored"
    with pytest.raises(WorkflowConflictError, match="already resolved"):
        service.resolve_blocker(blocker.blocker_id, "Again")


def test_progress_is_derived_and_cancelled_tasks_are_excluded(tmp_path):
    project, _, service = setup_workflow(tmp_path / "progress.sqlite3")
    first = service.create_task(project.project_id, StageType.RESEARCH, "Task one")
    second = service.create_task(project.project_id, StageType.RESEARCH, "Task two")
    service.create_task(project.project_id, StageType.WRITING, "Task three")
    service.set_task_status(first.task_id, TaskStatus.IN_PROGRESS)
    service.set_task_status(first.task_id, TaskStatus.COMPLETED)
    service.set_task_status(second.task_id, TaskStatus.CANCELLED)
    report = service.progress(project.project_id)
    assert report["total_tasks"] == 3
    assert report["completed_tasks"] == 1
    assert report["cancelled_tasks"] == 1
    assert report["progress_percent"] == 50
    assert report["stages"][0]["progress_percent"] == 100
    assert report["stages"][1]["progress_percent"] == 0


def test_empty_project_progress_is_zero_not_one_hundred(tmp_path):
    project, _, service = setup_workflow(tmp_path / "empty-progress.sqlite3")
    report = service.progress(project.project_id)
    assert report["progress_percent"] == 0
    assert report["total_tasks"] == 0


def test_workflow_event_history_records_operations_in_order(tmp_path):
    project, _, service = setup_workflow(tmp_path / "events.sqlite3")
    task = service.create_task(project.project_id, StageType.RESEARCH, "Gather sources")
    service.set_task_status(task.task_id, TaskStatus.IN_PROGRESS)
    blocker = service.add_blocker(project.project_id, StageType.RESEARCH, "Need access")
    service.resolve_blocker(blocker.blocker_id, "Access granted")
    events = service.events(project.project_id)
    assert [event.event_type for event in events] == [
        "resolved",
        "created",
        "status_changed",
        "created",
    ]
    assert [event.event_id for event in events] == sorted(
        (event.event_id for event in events), reverse=True
    )


def test_workflow_operations_reject_archived_and_on_hold_projects(tmp_path):
    path = tmp_path / "inactive.sqlite3"
    project = ProjectService(ProjectRepository(path)).create_project("Inactive")
    workflow = WorkflowService(WorkflowRepository(path))
    ProjectService(ProjectRepository(path)).archive_project(project.project_id)
    with pytest.raises(WorkflowConflictError, match="archived"):
        workflow.create_task(project.project_id, StageType.RESEARCH, "Not allowed")

    other_path = tmp_path / "on-hold.sqlite3"
    other = ProjectService(ProjectRepository(other_path)).create_project("Paused")
    repository = ProjectRepository(other_path)
    stored = repository.get_by_id(other.project_id)
    ProjectService(repository).update_project(
        replace(stored, status=ProjectStatus.ON_HOLD)
    )
    with pytest.raises(WorkflowConflictError, match="active projects"):
        WorkflowService(WorkflowRepository(other_path)).create_task(
            other.project_id, StageType.RESEARCH, "Not allowed"
        )


def test_missing_project_and_task_are_reported(tmp_path):
    _, _, service = setup_workflow(tmp_path / "missing.sqlite3")
    with pytest.raises(WorkflowNotFoundError, match="Project"):
        service.progress(uuid4())
    with pytest.raises(WorkflowNotFoundError, match="Task"):
        service.set_task_status(uuid4(), TaskStatus.IN_PROGRESS)


def test_cli_add_task_progress_and_stage_commands(tmp_path, capsys):
    path = tmp_path / "cli.sqlite3"
    project = ProjectService(ProjectRepository(path)).create_project("CLI project")
    args = [
        "--database",
        str(path),
        "workflow",
        "task",
        "add",
        str(project.project_id),
        "research",
        "Read standards",
        "--priority",
        "high",
    ]
    assert main(args) == 0
    output = capsys.readouterr().out
    assert "Workflow task created" in output
    progress_args = [
        "--database",
        str(path),
        "workflow",
        "progress",
        str(project.project_id),
    ]
    assert main(progress_args) == 0
    assert "Progress: 0%" in capsys.readouterr().out
    assert (
        main(
            [
                "--database",
                str(path),
                "workflow",
                "stage",
                str(project.project_id),
                "research",
                "in_progress",
            ]
        )
        == 0
    )
    assert "updated successfully" in capsys.readouterr().out


def test_cli_rejects_invalid_date_before_database_access(tmp_path):
    path = tmp_path / "not-created.sqlite3"
    with pytest.raises(SystemExit) as result:
        main(
            [
                "--database",
                str(path),
                "workflow",
                "task",
                "add",
                str(uuid4()),
                "research",
                "Task",
                "--due-date",
                "2027-02-30",
            ]
        )
    assert result.value.code == 2
    assert not path.exists()


def test_completed_stage_must_be_reopened_before_reopening_task(tmp_path):
    project, _, service = setup_workflow(tmp_path / "reopen-stage.sqlite3")
    task = service.create_task(
        project.project_id, StageType.RESEARCH, "Complete research task"
    )
    service.transition_stage(
        project.project_id, StageType.RESEARCH, StageStatus.IN_PROGRESS
    )
    service.set_task_status(task.task_id, TaskStatus.IN_PROGRESS)
    service.set_task_status(task.task_id, TaskStatus.COMPLETED)
    service.transition_stage(
        project.project_id, StageType.RESEARCH, StageStatus.COMPLETE
    )
    with pytest.raises(WorkflowConflictError, match="reopen the stage"):
        service.set_task_status(
            task.task_id, TaskStatus.IN_PROGRESS, "Need another review"
        )
    service.transition_stage(
        project.project_id,
        StageType.RESEARCH,
        StageStatus.IN_PROGRESS,
        "New evidence arrived",
    )
    reopened = service.set_task_status(
        task.task_id, TaskStatus.IN_PROGRESS, "Review new evidence"
    )
    assert reopened.status is TaskStatus.IN_PROGRESS


def test_completed_task_dependencies_cannot_be_removed(tmp_path):
    project, _, service = setup_workflow(tmp_path / "terminal-dependency.sqlite3")
    prerequisite = service.create_task(
        project.project_id, StageType.RESEARCH, "Collect evidence"
    )
    task = service.create_task(
        project.project_id, StageType.RESEARCH, "Synthesize evidence"
    )
    service.add_dependency(task.task_id, prerequisite.task_id)
    service.set_task_status(prerequisite.task_id, TaskStatus.IN_PROGRESS)
    service.set_task_status(prerequisite.task_id, TaskStatus.COMPLETED)
    service.set_task_status(task.task_id, TaskStatus.IN_PROGRESS)
    service.set_task_status(task.task_id, TaskStatus.COMPLETED)
    with pytest.raises(WorkflowConflictError, match="reopen the task"):
        service.remove_dependency(task.task_id, prerequisite.task_id)
