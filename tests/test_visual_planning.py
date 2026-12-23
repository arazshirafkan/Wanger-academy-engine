import sqlite3
from uuid import UUID

import pytest

from wanger_academy_engine.citation_models import ContentDocument, DocumentSection
from wanger_academy_engine.citation_repositories import CitationRepository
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
from wanger_academy_engine.services import ProjectService, ResearchService
from wanger_academy_engine.storage import database_connection, initialize_database
from wanger_academy_engine.visual_models import RightsStatus, VisualAssetType
from wanger_academy_engine.visual_repositories import VisualRepository


def _script(db):
    project = ProjectService(ProjectRepository(db)).create_project("Visual test")
    claims = ClaimService(ClaimRepository(db))
    claim = claims.create_claim("Bridge loads travel to supports.")
    source = ResearchService(ResearchSourceRepository(db)).create_source(
        "Bridge source", SourceType.BOOK
    )
    claims.attach_evidence(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.SUPPORTS,
    )
    plans = ContentPlanningService(ContentPlanningRepository(db), ProjectRepository(db))
    plan = plans.create_plan(
        project.project_id,
        "Bridge",
        audience_profile="Public",
        prior_knowledge="Basic",
        scope_in="Loads",
        scope_out="Design",
        language="en",
    )
    plans.add_objective(plan.plan_id, "Explain how bridge loads reach supports.")
    chapter = plans.add_chapter(
        plan.plan_id,
        "opening",
        "Opening",
        "Intro",
        position=0,
        estimated_minutes=2,
    )
    plans.link_claim(chapter.chapter_id, claim.claim_id)
    plans.set_status(plan.plan_id, ContentPlanStatus.APPROVED)
    scripts = ScriptDevelopmentRepository(db)
    draft = scripts.create_from_approved_plan(plan.plan_id)
    with database_connection(db) as connection:
        connection.execute(
            "UPDATE document_sections SET body='Narration.' WHERE document_id=?",
            (str(draft.document_id),),
        )
        section_row = connection.execute(
            "SELECT section_id FROM document_sections WHERE document_id=?",
            (str(draft.document_id),),
        ).fetchone()
    scripts.set_status(draft.script_id, ScriptDraftStatus.IN_REVIEW)
    scripts.set_status(draft.script_id, ScriptDraftStatus.APPROVED)
    return project, draft, claim, UUID(section_row[0])


def test_visual_storyboard_asset_and_claim_links(tmp_path):
    db = tmp_path / "visual.db"
    project, draft, claim, section = _script(db)
    repo = VisualRepository(db)
    board = repo.create_storyboard(draft.script_id, "Bridge visuals")
    scene = repo.add_scene(
        board.storyboard_id,
        section,
        scene_key="opening",
        title="Opening",
        visual_brief="Wide bridge shot",
        shot_type="wide",
        position=0,
    )
    asset = repo.create_asset(
        project.project_id,
        title="Bridge diagram",
        asset_type=VisualAssetType.DIAGRAM,
        source_uri="https://example.org/diagram",
        license_name="CC BY 4.0",
        attribution_text="Diagram by Studio, CC BY 4.0",
        rights_status=RightsStatus.CLEARED,
        notes="Reviewed",
    )
    repo.attach_asset(scene.scene_id, asset.asset_id)
    repo.link_claim(scene.scene_id, claim.claim_id)
    assert repo.readiness(board.storyboard_id) == ()


def test_storyboard_requires_approved_script(tmp_path):
    db = tmp_path / "not-approved.db"
    _, draft, _, _ = _script(db)
    with database_connection(db) as connection:
        connection.execute(
            "UPDATE script_drafts SET status='draft' WHERE script_id=?",
            (str(draft.script_id),),
        )
    with pytest.raises(ValueError, match="approved script"):
        VisualRepository(db).create_storyboard(draft.script_id, "Not approved")


def test_scene_cannot_use_another_documents_section(tmp_path):
    db = tmp_path / "cross.db"
    project, draft, _, _ = _script(db)
    repo = VisualRepository(db)
    board = repo.create_storyboard(draft.script_id, "Board")
    other = CitationRepository(db).create_document(
        ContentDocument(project.project_id, "Other", "en")
    )
    other_section = CitationRepository(db).add_section(
        DocumentSection(other.document_id, "other", "Other", 0)
    )
    with pytest.raises(ValueError, match="belong to the storyboard"):
        repo.add_scene(
            board.storyboard_id,
            other_section.section_id,
            scene_key="bad",
            title="Bad",
            visual_brief="Brief",
        )


def test_rights_gate_and_same_project_guard(tmp_path):
    db = tmp_path / "rights.db"
    project, draft, _, section = _script(db)
    repo = VisualRepository(db)
    board = repo.create_storyboard(draft.script_id, "Board")
    scene = repo.add_scene(
        board.storyboard_id,
        section,
        scene_key="shot",
        title="Shot",
        visual_brief="Brief",
    )
    asset = repo.create_asset(
        project.project_id,
        title="Uncleared",
        asset_type=VisualAssetType.IMAGE,
        source_uri="https://example.org/x",
    )
    repo.attach_asset(scene.scene_id, asset.asset_id)
    assert any(
        item["code"] == "asset_rights_not_cleared"
        for item in repo.readiness(board.storyboard_id)
    )
    with pytest.raises(ValueError, match="documented permission"):
        repo.set_rights(asset.asset_id, RightsStatus.CLEARED)
    other = ProjectService(ProjectRepository(db)).create_project("Other")
    foreign = repo.create_asset(
        other.project_id,
        title="Foreign",
        asset_type=VisualAssetType.IMAGE,
        source_uri="https://example.org/y",
    )
    with pytest.raises(ValueError, match="same project"):
        repo.attach_asset(scene.scene_id, foreign.asset_id)


def test_scene_claim_must_be_cited_by_linked_section(tmp_path):
    db = tmp_path / "claim.db"
    _, draft, _, section = _script(db)
    repo = VisualRepository(db)
    board = repo.create_storyboard(draft.script_id, "Board")
    scene = repo.add_scene(
        board.storyboard_id,
        section,
        scene_key="shot",
        title="Shot",
        visual_brief="Brief",
    )
    other = ClaimService(ClaimRepository(db)).create_claim("Uncited statement")
    with pytest.raises(ValueError, match="already cited"):
        repo.link_claim(scene.scene_id, other.claim_id)


def test_asset_metadata_validation_and_rights_history(tmp_path):
    db = tmp_path / "metadata.db"
    project = ProjectService(ProjectRepository(db)).create_project("Assets")
    repo = VisualRepository(db)
    with pytest.raises(ValueError, match="64 lowercase"):
        repo.create_asset(
            project.project_id,
            title="Bad hash",
            asset_type=VisualAssetType.IMAGE,
            local_path="images/a.png",
            sha256="not-a-hash",
        )
    asset = repo.create_asset(
        project.project_id,
        title="Asset",
        asset_type=VisualAssetType.IMAGE,
        local_path="images/a.png",
        rights_holder="Studio",
    )
    repo.set_rights(asset.asset_id, RightsStatus.CLEARED, notes="Permission documented")
    with database_connection(db) as connection:
        event = connection.execute(
            "SELECT from_status, to_status, note "
            "FROM visual_asset_rights_events WHERE asset_id=?",
            (str(asset.asset_id),),
        ).fetchone()
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE visual_asset_rights_events SET note='tampered' "
                "WHERE asset_id=?",
                (str(asset.asset_id),),
            )
    assert tuple(event) == ("pending", "cleared", "Permission documented")


def test_v13_to_v15_migration_preserves_existing_project(tmp_path):
    db = tmp_path / "migration.db"
    initialize_database(db)
    with database_connection(db) as connection:
        connection.execute(
            "INSERT INTO projects "
            "(project_id, title, status, created_at, updated_at) "
            "VALUES ('keep', 'Keep', 'active', 'now', 'now')"
        )
        connection.execute("DROP TRIGGER visual_asset_rights_audit")
        connection.execute("DROP TRIGGER visual_asset_rights_events_no_update")
        connection.execute("DROP TRIGGER visual_asset_rights_events_no_delete")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE {table}")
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

        connection.execute("PRAGMA user_version=13")
    initialize_database(db)
    with database_connection(db) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 20
        title = connection.execute(
            "SELECT title FROM projects WHERE project_id='keep'"
        ).fetchone()[0]
        assert title == "Keep"
        table_rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        names = {row[0] for row in table_rows}
    assert {
        "visual_assets",
        "visual_storyboards",
        "visual_scenes",
        "visual_scene_assets",
        "visual_scene_claims",
        "visual_asset_rights_events",
    } <= names


def test_scene_editor_updates_metadata_and_preserves_section_link(tmp_path):
    db = tmp_path / "scene-editor.db"
    _, draft, _, section = _script(db)
    repo = VisualRepository(db)
    board = repo.create_storyboard(draft.script_id, "Editor board")
    scene = repo.add_scene(
        board.storyboard_id,
        section,
        scene_key="opening",
        title="Original title",
        visual_brief="Original visual",
        shot_type="wide",
        position=0,
    )
    updated = repo.update_scene(
        scene.scene_id,
        title="Revised title",
        visual_brief="A closer view of the bridge deck.",
        animation_brief="Pan slowly from left to right.",
        narration_cue="Introduce the bridge structure.",
        position=2,
    )
    assert updated.title == "Revised title"
    assert updated.visual_brief == "A closer view of the bridge deck."
    assert updated.animation_brief == "Pan slowly from left to right."
    assert updated.narration_cue == "Introduce the bridge structure."
    assert updated.position == 2
    assert updated.section_id == section


def test_scene_editor_rejects_invalid_values_and_unknown_fields(tmp_path):
    db = tmp_path / "scene-editor-invalid.db"
    _, draft, _, section = _script(db)
    repo = VisualRepository(db)
    board = repo.create_storyboard(draft.script_id, "Editor board")
    scene = repo.add_scene(
        board.storyboard_id,
        section,
        scene_key="opening",
        title="Opening",
        visual_brief="Wide shot",
    )
    with pytest.raises(ValueError, match="non-negative"):
        repo.update_scene(scene.scene_id, position=-1)
    with pytest.raises(ValueError, match="supported scene fields"):
        repo.update_scene(scene.scene_id, project_id=UUID(int=1))
