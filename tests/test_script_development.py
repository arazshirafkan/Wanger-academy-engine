"""Tests for approved-plan script scaffolding and traceability."""
from uuid import uuid4
import pytest
from wanger_academy_engine.citation_models import DocumentType
from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.claim_models import Claim
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.models import DocumentaryProject
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.planning_services import ContentPlanningService
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.script_development import ScriptDevelopmentError, ScriptDevelopmentService
from wanger_academy_engine.storage import database_connection

def setup(path):
    projects=ProjectRepository(path); project=DocumentaryProject(title="Bridge documentary"); projects.save(project)
    plans=ContentPlanningRepository(path); planning=ContentPlanningService(plans,projects)
    plan=planning.create_plan(project.project_id,"Bridge foundations",audience_profile="Public",
        prior_knowledge="Basic physics",scope_in="Foundation types",scope_out="Detailed calculations",language="en")
    planning.add_objective(plan.plan_id,"Explain load transfer.")
    chapter=planning.add_chapter(plan.plan_id,"intro","Why foundations matter","Introduce load transfer.",position=0,estimated_minutes=3)
    claim=Claim("Foundations transfer structural loads to the ground."); ClaimRepository(path).save(claim)
    planning.link_claim(chapter.chapter_id,claim.claim_id)
    with database_connection(path) as con:
        con.execute("UPDATE content_plans SET status='approved' WHERE plan_id=?",(str(plan.plan_id),))
    service=ScriptDevelopmentService(plans,CitationRepository(path),projects,path)
    return service,plan,chapter,claim

def test_scaffold_inherits_order_language_and_claim_citation(tmp_path):
    service,plan,chapter,claim=setup(tmp_path/"script.db")
    doc=service.create_draft(plan.plan_id)
    assert doc.document_type is DocumentType.SCRIPT and doc.language=="en"
    sections=service._documents.list_sections(doc.document_id)
    assert len(sections)==1 and sections[0].section_key==chapter.chapter_key and sections[0].body==""
    citations=service._documents.list_citations(sections[0].section_id)
    assert len(citations)==1 and citations[0].claim_id==claim.claim_id

def test_unapproved_plan_is_rejected(tmp_path):
    service,plan,_,_=setup(tmp_path/"unapproved.db")
    with database_connection(tmp_path/"unapproved.db") as con:
        con.execute("UPDATE content_plans SET status='draft' WHERE plan_id=?",(str(plan.plan_id),))
    with pytest.raises(ScriptDevelopmentError,match="approved"): service.create_draft(plan.plan_id)

def test_chapter_without_claim_is_rejected(tmp_path):
    service,plan,chapter,_=setup(tmp_path/"missing.db")
    with database_connection(tmp_path/"missing.db") as con:
        con.execute("DELETE FROM plan_chapter_claims WHERE chapter_id=?",(str(chapter.chapter_id),))
    with pytest.raises(ScriptDevelopmentError,match="no linked claims"): service.create_draft(plan.plan_id)

def test_section_edit_validation_and_revision(tmp_path):
    service,plan,_,_=setup(tmp_path/"edit.db"); doc=service.create_draft(plan.plan_id)
    section=service._documents.list_sections(doc.document_id)[0]
    assert any("no narration draft" in x for x in service.validate(doc.document_id)["findings"])
    service.update_section(section.section_id,"A foundation transfers loads to soil.")
    report=service.validate(doc.document_id)
    assert report["findings"]==() and report["citation_count"]==1
    revision=service.create_revision(doc.document_id,note="First draft")
    assert revision.document_id==doc.document_id and revision.revision_number==1

def test_non_script_document_cannot_be_validated(tmp_path):
    service,plan,_,_=setup(tmp_path/"notes.db")
    from wanger_academy_engine.citation_models import ContentDocument
    doc=service._documents.create_document(ContentDocument(project_id=plan.project_id,title="Notes",language="en",document_type=DocumentType.NOTES))
    with pytest.raises(ScriptDevelopmentError,match="not a script"): service.validate(doc.document_id)
