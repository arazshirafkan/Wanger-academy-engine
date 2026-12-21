"""Tests for AI-assisted script generation and mandatory human review."""

import pytest

from wanger_academy_engine.citation_models import ContentDocument, DocumentType
from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.claim_models import Claim, EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.models import DocumentaryProject, ResearchSource, SourceType
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.planning_services import ContentPlanningService
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.script_development import ScriptDevelopmentService
from wanger_academy_engine.script_generation import (
    ScriptGenerationError,
    ScriptGenerationService,
)
from wanger_academy_engine.script_generation_repositories import (
    ScriptGenerationRepository,
)
from wanger_academy_engine.script_providers import (
    ProviderRequestError,
    TextGenerationResult,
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
    claim_repository = ClaimRepository(path)
    claim_repository.save(claim)
    source = ResearchSource(
        "Foundation engineering handbook",
        SourceType.BOOK,
        authors=("Engineering Editor",),
        publisher="Technical Press",
    )
    ResearchSourceRepository(path).save_source(source)
    claim_repository.add_evidence_passage(
        claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.SUPPORTS,
        location="Chapter 2",
        excerpt_text="Foundations transfer structural loads into the supporting soil.",
    )
    planning.link_claim(chapter.chapter_id, claim.claim_id)
    with database_connection(path) as connection:
        connection.execute(
            "UPDATE content_plans SET status='approved' WHERE plan_id=?",
            (str(plan.plan_id),),
        )
    service = ScriptDevelopmentService(plans, CitationRepository(path), projects, path)
    return service, plan, chapter, claim


class FakeProvider:
    provider_id = "fake-provider"
    model_id = "fake-model"
    endpoint_url = "https://fake.example.test/v1/chat/completions"

    def __init__(self, *, fail_on_call=None, on_generate=None):
        self.requests = []
        self.fail_on_call = fail_on_call
        self.on_generate = on_generate

    def generate(self, request):
        self.requests.append(request)
        if self.on_generate is not None:
            self.on_generate(request)
        if self.fail_on_call == len(self.requests):
            raise ProviderRequestError("rate_limited", "rate limited")
        return TextGenerationResult(
            text="A generated narration draft.",
            provider_request_id=f"request-{len(self.requests)}",
            input_tokens=100,
            output_tokens=20,
        )


def build_generator(path, provider):
    plans = ContentPlanningRepository(path)
    claims = ClaimRepository(path)
    documents = CitationRepository(path)
    generations = ScriptGenerationRepository(path)
    return ScriptGenerationService(
        plans, claims, documents, generations, provider
    ), generations


def test_generation_persists_prompts_outputs_and_requires_human_review(tmp_path):
    path = tmp_path / "generation.db"
    development, plan, _, claim = setup(path)
    document = development.create_draft(plan.plan_id)
    provider = FakeProvider()
    generator, generations = build_generator(path, provider)

    result = generator.generate_document(document.document_id)

    assert result.section_count == 1
    assert result.provider_id == "fake-provider"
    assert result.input_tokens == 100
    assert result.output_tokens == 20
    section = development._documents.list_sections(document.document_id)[0]
    assert section.body == "A generated narration draft."
    assert claim.statement in provider.requests[0].user_prompt
    assert "do not invent" in provider.requests[0].system_prompt.lower()
    records = generations.list_for_document(document.document_id)
    assert len(records) == 1
    assert records[0]["model_id"] == "fake-model"
    assert records[0]["accepted_sections"] == 0
    assert records[0]["pending_sections"] == 1
    assert records[0]["rejected_sections"] == 0
    with database_connection(path) as connection:
        stored_prompt = connection.execute(
            "SELECT system_prompt, user_prompt, prompt_sha256, generated_text "
            "FROM script_generation_sections"
        ).fetchone()
    assert stored_prompt[0] == provider.requests[0].system_prompt
    assert stored_prompt[1] == provider.requests[0].user_prompt
    assert len(stored_prompt[2]) == 64
    assert stored_prompt[3] == "A generated narration draft."

    report = development.validate(document.document_id)
    assert any("requires human review" in item for item in report["findings"])
    development.review_section(section.section_id, decision="accepted", note="Reviewed")
    assert development.validate(document.document_id)["findings"] == ()
    assert (
        generations.list_for_document(document.document_id)[0]["accepted_sections"]
        == 1
    )

    development.update_section(section.section_id, "A revised narration draft.")
    assert any(
        "requires human review" in item
        for item in development.validate(document.document_id)["findings"]
    )


def test_generation_requires_a_still_approved_plan(tmp_path):
    path = tmp_path / "approval.db"
    development, plan, _, _ = setup(path)
    document = development.create_draft(plan.plan_id)
    with database_connection(path) as connection:
        connection.execute(
            "UPDATE content_plans SET status='draft' WHERE plan_id=?",
            (str(plan.plan_id),),
        )
    provider = FakeProvider()
    generator, generations = build_generator(path, provider)
    with pytest.raises(ScriptGenerationError, match="remain approved"):
        generator.generate_document(document.document_id)
    assert provider.requests == []
    assert generations.list_for_document(document.document_id) == ()


def test_failed_provider_call_does_not_apply_partial_script_text(tmp_path):
    path = tmp_path / "failed.db"
    development, plan, _, _ = setup(path)
    document = development.create_draft(plan.plan_id)
    provider = FakeProvider(fail_on_call=1)
    generator, generations = build_generator(path, provider)

    with pytest.raises(ScriptGenerationError, match="no generated text was saved"):
        generator.generate_document(document.document_id)

    sections = development._documents.list_sections(document.document_id)
    assert all(not section.body for section in sections)
    assert generations.list_for_document(document.document_id) == ()


def test_generation_requires_plan_origin_and_citations(tmp_path):
    path = tmp_path / "origin.db"
    development, plan, _, _ = setup(path)
    document = development._documents.create_document(
        ContentDocument(
            project_id=plan.project_id,
            title="Manual script",
            language="en",
            document_type=DocumentType.SCRIPT,
        )
    )
    provider = FakeProvider()
    generator, _ = build_generator(path, provider)
    with pytest.raises(ScriptGenerationError, match="provenance"):
        generator.generate_document(document.document_id)
    assert provider.requests == []


def test_generation_refuses_to_overwrite_existing_narration_by_default(tmp_path):
    path = tmp_path / "overwrite.db"
    development, plan, _, _ = setup(path)
    document = development.create_draft(plan.plan_id)
    section = development._documents.list_sections(document.document_id)[0]
    development.update_section(section.section_id, "Human-authored narration.")
    provider = FakeProvider()
    generator, generations = build_generator(path, provider)

    with pytest.raises(ScriptGenerationError, match="overwrite=True"):
        generator.generate_document(document.document_id)

    assert provider.requests == []
    assert development._documents.get_section(section.section_id).body == (
        "Human-authored narration."
    )
    assert generations.list_for_document(document.document_id) == ()


def test_later_section_provider_failure_never_applies_partial_output(tmp_path):
    path = tmp_path / "partial.db"
    development, plan, _, _ = setup(path)
    plans = ContentPlanningRepository(path)
    planning = ContentPlanningService(plans, ProjectRepository(path))
    second = planning.add_chapter(
        plan.plan_id,
        "construction",
        "Construction sequence",
        "Describe the sequence at a high level.",
        position=1,
        estimated_minutes=4,
    )
    second_claim = Claim("Construction proceeds through planned work stages.")
    claim_repository = ClaimRepository(path)
    claim_repository.save(second_claim)
    source = ResearchSource(
        "Construction management handbook",
        SourceType.BOOK,
        authors=("Project Engineer",),
        publisher="Technical Press",
    )
    ResearchSourceRepository(path).save_source(source)
    claim_repository.add_evidence_passage(
        second_claim.claim_id,
        source.source_id,
        relationship=EvidenceRelationship.SUPPORTS,
        location="Chapter 1",
        excerpt_text="Construction work is organized into planned work stages.",
    )
    planning.link_claim(second.chapter_id, second_claim.claim_id)
    document = development.create_draft(plan.plan_id)
    provider = FakeProvider(fail_on_call=2)
    generator, generations = build_generator(path, provider)

    with pytest.raises(ScriptGenerationError, match="no generated text was saved"):
        generator.generate_document(document.document_id)

    assert len(provider.requests) == 2
    assert all(
        not section.body
        for section in development._documents.list_sections(document.document_id)
    )
    assert generations.list_for_document(document.document_id) == ()



def test_concurrent_section_edit_is_not_overwritten_by_generation(tmp_path):
    path = tmp_path / "concurrent-edit.db"
    development, plan, _, _ = setup(path)
    document = development.create_draft(plan.plan_id)
    section = development._documents.list_sections(document.document_id)[0]

    def edit_during_provider_call(_request):
        development.update_section(section.section_id, "Concurrent human edit.")

    provider = FakeProvider(on_generate=edit_during_provider_call)
    generator, generations = build_generator(path, provider)

    with pytest.raises(ScriptGenerationError, match="changed while generation"):
        generator.generate_document(document.document_id)

    assert development._documents.get_section(section.section_id).body == (
        "Concurrent human edit."
    )
    assert generations.list_for_document(document.document_id) == ()


def test_generation_rejects_claim_without_supporting_excerpt(tmp_path):
    path = tmp_path / "no-evidence.db"
    development, plan, _, claim = setup(path)
    document = development.create_draft(plan.plan_id)
    claim_repository = ClaimRepository(path)
    for passage in claim_repository.list_evidence(claim.claim_id):
        claim_repository.detach_evidence_passage(passage.evidence_id)
    provider = FakeProvider()
    generator, generations = build_generator(path, provider)

    with pytest.raises(ScriptGenerationError, match="no supporting evidence excerpt"):
        generator.generate_document(document.document_id)

    assert provider.requests == []
    assert generations.list_for_document(document.document_id) == ()
