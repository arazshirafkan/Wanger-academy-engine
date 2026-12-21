"""Traceable human-authored script scaffolds from approved content plans."""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from wanger_academy_engine.citation_models import (
    Citation,
    ContentDocument,
    DocumentSection,
    DocumentType,
)
from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.planning_models import ContentPlanStatus
from wanger_academy_engine.planning_repositories import ContentPlanningRepository
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.script_generation_repositories import (
    ScriptGenerationRepository,
)
from wanger_academy_engine.storage import database_connection


class ScriptDevelopmentError(ValueError):
    """A script operation cannot be completed safely."""


class ScriptDevelopmentService:
    """Create editable script sections while preserving approved claim links."""

    def __init__(
        self,
        plans: ContentPlanningRepository,
        documents: CitationRepository,
        projects: ProjectRepository,
        database_path=None,
    ) -> None:
        self._plans = plans
        self._documents = documents
        self._projects = projects
        self._database_path = database_path
        self._generations = ScriptGenerationRepository(database_path)

    def create_draft(
        self, plan_id: UUID, *, title: str | None = None
    ) -> ContentDocument:
        plan = self._plans.get_plan(plan_id)
        if plan is None:
            raise ScriptDevelopmentError(f"Content plan {plan_id} was not found.")
        if plan.status is not ContentPlanStatus.APPROVED:
            raise ScriptDevelopmentError(
                "script drafts require an approved content plan"
            )
        chapters = self._plans.list_chapters(plan_id)
        if not chapters:
            raise ScriptDevelopmentError("approved plan has no chapters")
        if self._projects.get_by_id(plan.project_id) is None:
            raise ScriptDevelopmentError(f"Project {plan.project_id} was not found.")

        chapter_claims = {}
        with database_connection(self._database_path) as connection:
            for chapter in chapters:
                rows = connection.execute(
                    """
                    SELECT claim_id FROM plan_chapter_claims
                    WHERE chapter_id = ? ORDER BY claim_id
                    """,
                    (str(chapter.chapter_id),),
                ).fetchall()
                claims = tuple(UUID(row[0]) for row in rows)
                if not claims:
                    raise ScriptDevelopmentError(
                        f"chapter {chapter.chapter_key!r} has no linked claims"
                    )
                chapter_claims[chapter.chapter_id] = claims

        document = ContentDocument(
            project_id=plan.project_id,
            title=(title or f"{plan.title} - {plan.language.upper()} Script").strip(),
            language=plan.language,
            document_type=DocumentType.SCRIPT,
        )
        sections = []
        citations = []
        for chapter in chapters:
            section = DocumentSection(
                document_id=document.document_id,
                section_key=chapter.chapter_key,
                title=chapter.title,
                position=chapter.position,
                body="",
            )
            sections.append(section)
            for position, claim_id in enumerate(chapter_claims[chapter.chapter_id]):
                citations.append(
                    Citation(
                        section_id=section.section_id,
                        claim_id=claim_id,
                        locator="",
                        note="Inherited from approved content-plan chapter link.",
                        position=position,
                    )
                )
        self._documents.create_document_bundle(
            document,
            tuple(sections),
            tuple(citations),
            origin_plan_id=plan_id,
        )
        return document

    def update_section(self, section_id: UUID, body: str) -> DocumentSection:
        if not isinstance(body, str):
            raise TypeError("body must be a string")
        section = self._documents.get_section(section_id)
        if section is None:
            raise ScriptDevelopmentError(f"Script section {section_id} was not found.")
        document = self._documents.get_document(section.document_id)
        if document is None:
            raise ScriptDevelopmentError(
                f"Document {section.document_id} was not found."
            )
        if document.document_type is not DocumentType.SCRIPT:
            raise ScriptDevelopmentError("document is not a script")
        updated_at = max(datetime.now(UTC), section.updated_at)
        updated = replace(section, body=body, updated_at=updated_at)
        return self._documents.update_section(updated)

    def validate(self, document_id: UUID) -> dict[str, object]:
        document = self._documents.get_document(document_id)
        if document is None:
            raise ScriptDevelopmentError(f"Document {document_id} was not found.")
        if document.document_type is not DocumentType.SCRIPT:
            raise ScriptDevelopmentError("document is not a script")

        sections = self._documents.list_sections(document_id)
        findings = []
        citation_count = 0
        if not sections:
            findings.append("Script has no sections.")
        for section in sections:
            if not section.body.strip():
                findings.append(
                    f"Section {section.section_key} has no narration draft."
                )
            citations = self._documents.list_citations(section.section_id)
            citation_count += len(citations)
            if not citations:
                findings.append(f"Section {section.section_key} has no linked claims.")
        review_states = self._generations.latest_review_states(document_id)
        for section in sections:
            review = review_states.get(section.section_id)
            if review is None:
                continue
            review_status, reviewed_hash = review
            current_hash = hashlib.sha256(section.body.encode("utf-8")).hexdigest()
            if review_status != "accepted" or reviewed_hash != current_hash:
                findings.append(
                    f"Section {section.section_key} has AI-generated narration "
                    "that still requires human review."
                )
        return {
            "document": document,
            "sections": sections,
            "findings": tuple(findings),
            "section_count": len(sections),
            "citation_count": citation_count,
        }

    def review_section(
        self, section_id: UUID, *, decision: str, note: str | None = None
    ) -> str:
        return self._generations.review_section(
            section_id, decision=decision, note=note
        )

    def list_generations(self, document_id: UUID):
        return self._generations.list_for_document(document_id)

    def create_revision(self, document_id: UUID, *, note: str | None = None):
        return self._documents.create_revision(document_id, change_note=note)
