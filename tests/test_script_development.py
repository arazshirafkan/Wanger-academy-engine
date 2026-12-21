"""Tests for approved-plan script scaffolding and traceability."""

from uuid import uuid4

import pytest

from wanger_academy_engine.citation_models import (
    Citation,
    ContentDocument,
    DocumentSection,
    DocumentType,
)
from wanger_academy_engine.citation_repositories import (
    CitationRepository,
    MissingCitationClaimError,
)
from wanger_academy_engine.claim_models import Claim
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.models import DocumentaryProject
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.planning_services import ContentPlanningService
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.script_development import (
    ScriptDevelopmentError,
    ScriptDevelopmentService,
)
from wanger_academy_engine.storage import database_connection


def setup(path):
    projects = ProjectRepository(path)
    project = DocumentaryProject(title="Bridge documentary")
    projects.save(project)
    plans = ContentPlanningRepository(path)
    planning = ContentPlanningService(plans, projects)
    plan = planning.create_plan(
        project.project_id,
        "Bridge foundations",
        audience_profile="Public",
        prior_knowledge="Basic physics",
        scope_in="Foundation types",
        scope_out="Detailed calculations",
        language="en",
    )
    planning.add_objective(plan.plan_id, "Explain load transfer.")
    chapter = planning.add_chapter(
        plan.plan_id,
        "intro",
        "Why foundations matter",
        "Introduce load transfer.",
        position=0,
        estimated_minutes=3,
    )
    claim = Claim("Foundations transfer structural loads to the ground.")
    ClaimRepository(path).save(claim)
    planning.link_claim(chapter.chapter_id, claim.claim_id)
    with database_connection(path) as connection:
        connection.execute(
            "UPDATE content_plans SET status='approved' WHERE plan_id=?",
            (str(plan.plan_id),),
        )
    service = ScriptDevelopmentService(plans, CitationRepository(path), projects, path)
    return service, plan, chapter, claim


def test_scaffold_inherits_order_language_and_claim_citation(tmp_path):
    service, plan, chapter, claim = setup(tmp_path / "script.db")
    document = service.create_draft(plan.plan_id)

    assert document.document_type is DocumentType.SCRIPT
    assert document.language == "en"
    sections = service._documents.list_sections(document.document_id)
    assert len(sections) == 1
    assert sections[0].section_key == chapter.chapter_key
    assert sections[0].body == ""
    citations = service._documents.list_citations(sections[0].section_id)
    assert len(citations) == 1
    assert citations[0].claim_id == claim.claim_id


def test_unapproved_plan_is_rejected(tmp_path):
    path = tmp_path / "unapproved.db"
    service, plan, _, _ = setup(path)
    with database_connection(path) as connection:
        connection.execute(
            "UPDATE content_plans SET status='draft' WHERE plan_id=?",
            (str(plan.plan_id),),
        )
    with pytest.raises(ScriptDevelopmentError, match="approved"):
        service.create_draft(plan.plan_id)


def test_chapter_without_claim_is_rejected(tmp_path):
    path = tmp_path / "missing.db"
    service, plan, chapter, _ = setup(path)
    with database_connection(path) as connection:
        connection.execute(
            "DELETE FROM plan_chapter_claims WHERE chapter_id=?",
            (str(chapter.chapter_id),),
        )
    with pytest.raises(ScriptDevelopmentError, match="no linked claims"):
        service.create_draft(plan.plan_id)


def test_section_edit_validation_and_revision(tmp_path):
    service, plan, _, _ = setup(tmp_path / "edit.db")
    document = service.create_draft(plan.plan_id)
    section = service._documents.list_sections(document.document_id)[0]

    report = service.validate(document.document_id)
    assert any("no narration draft" in item for item in report["findings"])
    service.update_section(section.section_id, "A foundation transfers loads to soil.")
    report = service.validate(document.document_id)
    assert report["findings"] == ()
    assert report["citation_count"] == 1

    revision = service.create_revision(document.document_id, note="First draft")
    assert revision.document_id == document.document_id
    assert revision.revision_number == 1


def test_non_script_document_cannot_be_validated(tmp_path):
    service, plan, _, _ = setup(tmp_path / "notes.db")
    document = service._documents.create_document(
        ContentDocument(
            project_id=plan.project_id,
            title="Notes",
            language="en",
            document_type=DocumentType.NOTES,
        )
    )
    with pytest.raises(ScriptDevelopmentError, match="not a script"):
        service.validate(document.document_id)


def test_non_script_document_section_cannot_be_edited(tmp_path):
    service, plan, _, _ = setup(tmp_path / "notes-edit.db")
    document = service._documents.create_document(
        ContentDocument(
            project_id=plan.project_id,
            title="Notes",
            language="en",
            document_type=DocumentType.NOTES,
        )
    )
    section = service._documents.add_section(
        DocumentSection(
            document_id=document.document_id,
            section_key="notes",
            title="Notes",
            position=0,
            body="Original notes.",
        )
    )
    with pytest.raises(ScriptDevelopmentError, match="not a script"):
        service.update_section(section.section_id, "Changed notes.")
    assert service._documents.get_section(section.section_id).body == "Original notes."


def test_document_bundle_rolls_back_when_a_citation_is_invalid(tmp_path):
    service, plan, _, _ = setup(tmp_path / "atomic.db")
    repository = service._documents
    document = ContentDocument(
        project_id=plan.project_id,
        title="Atomic script",
        language="en",
        document_type=DocumentType.SCRIPT,
    )
    section = DocumentSection(
        document_id=document.document_id,
        section_key="intro",
        title="Introduction",
        position=0,
        body="",
    )
    invalid_citation = Citation(
        section_id=section.section_id,
        claim_id=uuid4(),
        locator="",
        note="Invalid claim should abort the bundle.",
        position=0,
    )
    with pytest.raises(MissingCitationClaimError):
        repository.create_document_bundle(
            document, (section,), (invalid_citation,)
        )
    assert repository.get_document(document.document_id) is None
    assert repository.get_section(section.section_id) is None
