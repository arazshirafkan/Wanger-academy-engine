"""Tests for AI-assisted script generation and mandatory review gates."""

import pytest

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.claim_models import EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.models import SourceType
from wanger_academy_engine.planning_models import ContentPlanStatus
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.script_generation import (
    ScriptGenerationError,
    ScriptGenerationService,
)
from wanger_academy_engine.script_generation_repositories import (
    ScriptGenerationRepository,
)
from wanger_academy_engine.script_models import ScriptDraftStatus
from wanger_academy_engine.script_providers import (
    ProviderRequestError,
    TextGenerationResult,
)
from wanger_academy_engine.script_repositories import ScriptDevelopmentRepository
from wanger_academy_engine.script_services import ScriptDevelopmentService
from wanger_academy_engine.storage import database_connection, initialize_database

from tests.test_script_development import _setup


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


def prepare(database, *, add_excerpt=True):
    _, plan, planning, claim = _setup(database)
    claim_repository = ClaimRepository(database)
    with database_connection(database) as connection:
        source_id = connection.execute(
            "SELECT source_id FROM research_sources ORDER BY source_id LIMIT 1"
        ).fetchone()[0]
    if add_excerpt:
        claim_repository.add_evidence_passage(
            claim.claim_id,
            __import__("uuid").UUID(source_id),
            relationship=EvidenceRelationship.SUPPORTS,
            location="Chapter 2, paragraph 4",
            excerpt_text=(
                "Structural foundations transfer loads from the superstructure "
                "into the supporting ground."
            ),
        )
    planning.set_status(plan.plan_id, ContentPlanStatus.APPROVED)
    scripts = ScriptDevelopmentRepository(database)
    script_service = ScriptDevelopmentService(
        scripts, ContentPlanningRepository(database)
    )
    draft = script_service.create_from_plan(plan.plan_id)
    documents = CitationRepository(database)
    generations = ScriptGenerationRepository(database)
    generator = ScriptGenerationService(
        scripts,
        ContentPlanningRepository(database),
        documents,
        claim_repository,
        generations,
        None,
    )
    return draft, script_service, generator, generations, claim, planning


def build_generator(database, provider, *, add_excerpt=True):
    draft, script_service, _, generations, claim, planning = prepare(
        database, add_excerpt=add_excerpt
    )
    scripts = ScriptDevelopmentRepository(database)
    generator = ScriptGenerationService(
        scripts,
        ContentPlanningRepository(database),
        CitationRepository(database),
        ClaimRepository(database),
        generations,
        provider,
    )
    return draft, script_service, generator, generations, claim, planning


def test_generation_persists_provenance_and_requires_human_review(tmp_path):
    database = tmp_path / "generation.sqlite3"
    draft, service, generator, generations, claim, _ = build_generator(
        database, FakeProvider()
    )
    result = generator.generate_script(draft.script_id)
    provider = generator._provider

    assert result.script_id == draft.script_id
    assert result.section_count == 1
    assert result.provider_id == "fake-provider"
    assert result.input_tokens == 100
    assert result.output_tokens == 20
    section = CitationRepository(database).list_sections(draft.document_id)[0]
    assert section.body == "A generated narration draft."
    assert claim.statement in provider.requests[0].user_prompt
    assert "Structural foundations transfer loads" in provider.requests[0].user_prompt
    assert "do not invent" in provider.requests[0].system_prompt.lower()

    records = generations.list_for_script(draft.script_id)
    assert len(records) == 1
    assert records[0]["model_id"] == "fake-model"
    assert records[0]["pending_sections"] == 1
    with database_connection(database) as connection:
        stored = connection.execute(
            """
            SELECT system_prompt, user_prompt, prompt_sha256, generated_text
            FROM script_generation_sections
            """
        ).fetchone()
    assert stored[0] == provider.requests[0].system_prompt
    assert stored[1] == provider.requests[0].user_prompt
    assert len(stored[2]) == 64
    assert stored[3] == "A generated narration draft."

    with pytest.raises(ValueError, match="human review"):
        service.set_status(draft.script_id, ScriptDraftStatus.IN_REVIEW)
    service.set_status(draft.script_id, ScriptDraftStatus.IN_REVIEW)
    generations.review_section(
        section.section_id, decision="accepted", note="Checked against source."
    )
    approved = service.set_status(draft.script_id, ScriptDraftStatus.APPROVED)
    assert approved.status is ScriptDraftStatus.APPROVED
    assert generations.list_for_script(draft.script_id)[0]["accepted_sections"] == 1


def test_generation_requires_a_still_approved_plan(tmp_path):
    database = tmp_path / "approval.sqlite3"
    draft, _, generator, generations, _, _ = build_generator(database, FakeProvider())
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE content_plans SET status='draft' WHERE plan_id=?",
            (str(draft.plan_id),),
        )
    with pytest.raises(ScriptGenerationError, match="remain approved"):
        generator.generate_script(draft.script_id)
    assert generator._provider.requests == []
    assert generations.list_for_script(draft.script_id) == ()


def test_generation_requires_supporting_excerpt(tmp_path):
    database = tmp_path / "no-excerpt.sqlite3"
    draft, _, generator, generations, _, _ = build_generator(
        database, FakeProvider(), add_excerpt=False
    )
    with pytest.raises(ScriptGenerationError, match="supporting evidence excerpt"):
        generator.generate_script(draft.script_id)
    assert generator._provider.requests == []
    assert generations.list_for_script(draft.script_id) == ()


def test_generation_blocks_contradictory_evidence(tmp_path):
    database = tmp_path / "contradiction.sqlite3"
    draft, _, generator, generations, claim, _ = build_generator(
        database, FakeProvider()
    )
    with database_connection(database) as connection:
        source_id = connection.execute(
            "SELECT source_id FROM research_sources ORDER BY source_id LIMIT 1"
        ).fetchone()[0]
    ClaimRepository(database).add_evidence_passage(
        claim.claim_id,
        __import__("uuid").UUID(source_id),
        relationship=EvidenceRelationship.CONTRADICTS,
        location="Chapter 5, paragraph 2",
        excerpt_text="A conflicting passage disputes the proposed load path.",
    )
    with pytest.raises(ScriptGenerationError, match="contradicting evidence"):
        generator.generate_script(draft.script_id)
    assert generator._provider.requests == []
    assert generations.list_for_script(draft.script_id) == ()


def test_generation_refuses_to_overwrite_human_text_by_default(tmp_path):
    database = tmp_path / "overwrite.sqlite3"
    draft, _, generator, generations, _, _ = build_generator(
        database, FakeProvider()
    )
    section = CitationRepository(database).list_sections(draft.document_id)[0]
    with database_connection(database) as connection:
        connection.execute(
            "UPDATE document_sections SET body = ? WHERE section_id = ?",
            ("Human-authored narration.", str(section.section_id)),
        )
    with pytest.raises(ScriptGenerationError, match="overwrite=True"):
        generator.generate_script(draft.script_id)
    assert generator._provider.requests == []
    assert generations.list_for_script(draft.script_id) == ()


def test_failed_second_section_provider_call_never_applies_partial_output(tmp_path):
    database = tmp_path / "partial.sqlite3"
    draft, service, _, generations, claim, planning = prepare(database)
    second = planning.add_chapter(
        draft.plan_id,
        "construction",
        "Construction sequence",
        "Describe the sequence at a high level.",
        position=1,
        estimated_minutes=4,
    )
    planning.link_claim(second.chapter_id, claim.claim_id)
    draft = service.create_from_plan(draft.plan_id)
    provider = FakeProvider(fail_on_call=2)
    generator = ScriptGenerationService(
        ScriptDevelopmentRepository(database),
        ContentPlanningRepository(database),
        CitationRepository(database),
        ClaimRepository(database),
        generations,
        provider,
    )
    with pytest.raises(ScriptGenerationError, match="no generated text was saved"):
        generator.generate_script(draft.script_id)
    assert len(provider.requests) == 2
    assert all(
        not section.body
        for section in CitationRepository(database).list_sections(draft.document_id)
    )
    assert generations.list_for_script(draft.script_id) == ()


def test_concurrent_human_edit_is_not_overwritten(tmp_path):
    database = tmp_path / "concurrent.sqlite3"
    draft, _, _, generations, _, _ = build_generator(database, FakeProvider())
    section = CitationRepository(database).list_sections(draft.document_id)[0]

    def edit_during_request(_request):
        with database_connection(database) as connection:
            connection.execute(
                "UPDATE document_sections SET body = ? WHERE section_id = ?",
                ("Concurrent human edit.", str(section.section_id)),
            )

    provider = FakeProvider(on_generate=edit_during_request)
    generator = ScriptGenerationService(
        ScriptDevelopmentRepository(database),
        ContentPlanningRepository(database),
        CitationRepository(database),
        ClaimRepository(database),
        generations,
        provider,
    )
    with pytest.raises(ScriptGenerationError, match="changed while generation"):
        generator.generate_script(draft.script_id)
    assert (
        CitationRepository(database).list_sections(draft.document_id)[0].body
        == "Concurrent human edit."
    )
    assert generations.list_for_script(draft.script_id) == ()


def test_review_requires_script_in_review_state(tmp_path):
    database = tmp_path / "review-state.sqlite3"
    draft, _, generator, generations, _, _ = build_generator(database, FakeProvider())
    generator.generate_script(draft.script_id)
    section = CitationRepository(database).list_sections(draft.document_id)[0]
    with pytest.raises(ValueError, match="in review"):
        generations.review_section(section.section_id, decision="accepted")
