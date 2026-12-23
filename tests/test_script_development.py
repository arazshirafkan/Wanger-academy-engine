import pytest

from wanger_academy_engine.claim_models import EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import ClaimService
from wanger_academy_engine.models import SourceType
from wanger_academy_engine.planning_models import ContentPlanStatus
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.planning_services import ContentPlanningService
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.script_models import ScriptDraftStatus
from wanger_academy_engine.script_repositories import ScriptDevelopmentRepository
from wanger_academy_engine.script_services import ScriptDevelopmentService
from wanger_academy_engine.services import ProjectService, ResearchService
from wanger_academy_engine.storage import database_connection, initialize_database


def _setup(database, language="en"):
    projects = ProjectRepository(database)
    project = ProjectService(projects).create_project("Bridge film")
    source = ResearchService(ResearchSourceRepository(database)).create_source(
        "Bridge engineering reference", SourceType.BOOK
    )
    claims = ClaimService(ClaimRepository(database))
    claim = claims.create_claim("A bridge transfers loads to its supports.")
    claims.attach_evidence(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.SUPPORTS,
    )
    plans = ContentPlanningService(ContentPlanningRepository(database), projects)
    plan = plans.create_plan(
        project.project_id,
        "Bridge structure",
        audience_profile="General audience",
        prior_knowledge="Basic physics",
        scope_in="Load paths",
        scope_out="Detailed design calculations",
        language=language,
    )
    plans.add_objective(plan.plan_id, "Explain the load path.")
    chapter = plans.add_chapter(
        plan.plan_id,
        "opening",
        "Opening",
        "Introduce the load path.",
        position=0,
        estimated_minutes=3,
    )
    plans.link_claim(chapter.chapter_id, claim.claim_id)
    return project, plan, plans, claim


def test_script_creation_carries_sections_and_claim_citations(tmp_path):
    database = tmp_path / "script.sqlite3"
    _, plan, plans, claim = _setup(database, "fa")
    plans.set_status(plan.plan_id, ContentPlanStatus.APPROVED)
    service = ScriptDevelopmentService(
        ScriptDevelopmentRepository(database),
        ContentPlanningRepository(database),
    )
    draft = service.create_from_plan(plan.plan_id)

    assert draft.status is ScriptDraftStatus.DRAFT
    assert draft.template_version == "outline-v1"
    with database_connection(database) as connection:
        document = connection.execute(
            """
            SELECT language, document_type
            FROM content_documents
            WHERE document_id = ?
            """,
            (str(draft.document_id),),
        ).fetchone()
        section = connection.execute(
            """
            SELECT title, body
            FROM document_sections
            WHERE document_id = ?
            """,
            (str(draft.document_id),),
        ).fetchone()
        citation = connection.execute(
            """
            SELECT claim_id, locator
            FROM citations c
            JOIN document_sections s ON s.section_id = c.section_id
            WHERE s.document_id = ?
            """,
            (str(draft.document_id),),
        ).fetchone()

    assert tuple(document) == ("fa", "script")
    assert tuple(section) == ("Opening", "")
    assert tuple(citation) == (
        str(claim.claim_id),
        "plan-chapter:opening",
    )


def test_script_creation_requires_approved_plan(tmp_path):
    database = tmp_path / "gate.sqlite3"
    _, plan, _, _ = _setup(database)
    service = ScriptDevelopmentService(
        ScriptDevelopmentRepository(database),
        ContentPlanningRepository(database),
    )

    with pytest.raises(ValueError, match="approved plans"):
        service.create_from_plan(plan.plan_id)


def test_script_status_lifecycle_and_audit_history(tmp_path):
    database = tmp_path / "status.sqlite3"
    _, plan, plans, _ = _setup(database)
    plans.set_status(plan.plan_id, ContentPlanStatus.APPROVED)
    repository = ScriptDevelopmentRepository(database)
    draft = repository.create_from_approved_plan(plan.plan_id)

    with pytest.raises(ValueError, match="invalid script status transition"):
        repository.set_status(draft.script_id, ScriptDraftStatus.APPROVED)

    with database_connection(database) as connection:
        connection.execute(
            "UPDATE document_sections SET body = ? WHERE document_id = ?",
            ("Human-written narration.", str(draft.document_id)),
        )
    reviewed = repository.set_status(draft.script_id, ScriptDraftStatus.IN_REVIEW)
    approved = repository.set_status(reviewed.script_id, ScriptDraftStatus.APPROVED)

    assert approved.status is ScriptDraftStatus.APPROVED
    assert [event["event_type"] for event in repository.history(draft.script_id)] == [
        "created_from_plan",
        "status_changed",
        "status_changed",
    ]


def test_content_edit_resets_script_approval(tmp_path):
    database = tmp_path / "approval-reset.sqlite3"
    _, plan, plans, _ = _setup(database)
    plans.set_status(plan.plan_id, ContentPlanStatus.APPROVED)
    repository = ScriptDevelopmentRepository(database)
    draft = repository.create_from_approved_plan(plan.plan_id)
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE document_sections SET body = ? WHERE document_id = ?",
            ("Initial human narration.", str(draft.document_id)),
        )
    repository.set_status(draft.script_id, ScriptDraftStatus.IN_REVIEW)
    repository.set_status(draft.script_id, ScriptDraftStatus.APPROVED)

    with database_connection(database) as connection:
        connection.execute(
            "UPDATE document_sections SET body = ? WHERE document_id = ?",
            ("Revised narration.", str(draft.document_id)),
        )

    updated = repository.get(draft.script_id)
    assert updated is not None
    assert updated.status is ScriptDraftStatus.DRAFT
    assert repository.history(draft.script_id)[-1]["event_type"] == "content_changed"


def test_approval_rejects_citation_without_evidence(tmp_path):
    database = tmp_path / "no-evidence.sqlite3"
    projects = ProjectRepository(database)
    project = ProjectService(projects).create_project("No evidence")
    claim = ClaimService(ClaimRepository(database)).create_claim(
        "Unsupported statement."
    )
    plans = ContentPlanningService(ContentPlanningRepository(database), projects)
    plan = plans.create_plan(
        project.project_id,
        "Plan",
        audience_profile="Public",
        prior_knowledge="None",
        scope_in="Topic",
        scope_out="Other",
        language="en",
    )
    chapter = plans.add_chapter(
        plan.plan_id,
        "part",
        "Part",
        "Outline summary.",
        position=0,
        estimated_minutes=2,
    )
    plans.link_claim(chapter.chapter_id, claim.claim_id)
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE content_plans SET status = 'approved' WHERE plan_id = ?",
            (str(plan.plan_id),),
        )

    repository = ScriptDevelopmentRepository(database)
    draft = repository.create_from_approved_plan(plan.plan_id)
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE document_sections SET body = ? WHERE document_id = ?",
            ("Human-written narration.", str(draft.document_id)),
        )
    repository.set_status(draft.script_id, ScriptDraftStatus.IN_REVIEW)

    with pytest.raises(ValueError, match="evidence passage"):
        repository.set_status(draft.script_id, ScriptDraftStatus.APPROVED)


def test_v12_to_v13_migration_preserves_existing_project(tmp_path):
    database = tmp_path / "migration.sqlite3"
    initialize_database(database)
    with database_connection(database) as connection:
        connection.execute(
            """
            INSERT INTO projects (
                project_id, title, status, created_at, updated_at
            ) VALUES ('legacy', 'Legacy', 'active', 'now', 'now')
            """
        )
        connection.execute("DROP TRIGGER IF EXISTS script_section_insert_resets_review")
        connection.execute("DROP TRIGGER IF EXISTS script_section_delete_resets_review")
        connection.execute(
            "DROP TRIGGER IF EXISTS script_document_update_resets_review"
        )
        connection.execute("DROP TRIGGER IF EXISTS script_section_update_resets_review")
        connection.execute(
            "DROP TRIGGER IF EXISTS script_citation_insert_resets_review"
        )
        connection.execute(
            "DROP TRIGGER IF EXISTS script_citation_update_resets_review"
        )
        connection.execute(
            "DROP TRIGGER IF EXISTS script_citation_delete_resets_review"
        )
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

        connection.execute("PRAGMA user_version = 12")

    initialize_database(database)
    with database_connection(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        title = connection.execute(
            "SELECT title FROM projects WHERE project_id = 'legacy'"
        ).fetchone()[0]
        names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    assert version == 19
    assert title == "Legacy"
    assert {"script_drafts", "script_draft_events"} <= names
