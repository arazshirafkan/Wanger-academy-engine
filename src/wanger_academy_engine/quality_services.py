"""Deterministic, offline editorial checks over immutable revisions.

Findings are review signals. They do not establish scientific truth or
translation accuracy.
"""

import re
from collections import Counter
from uuid import UUID

from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.quality_models import QualityFinding, QualityReport

_DEFAULT_WORDS_PER_MINUTE = {"en": 130, "fa": 110}
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?؟。])\s+")
_WORD = re.compile(r"\b[\w]+\b", re.UNICODE)


class EditorialQualityService:
    """Review a saved revision without mutating its document or evidence."""

    def __init__(self, repository: CitationRepository) -> None:
        self._repository = repository

    def review(
        self,
        revision_id: UUID,
        *,
        compared_revision_id: UUID | None = None,
        words_per_minute: int | None = None,
        term_variant_groups: tuple[tuple[str, ...], ...] = (),
    ) -> QualityReport:
        revision = self._repository.get_revision(revision_id)
        if revision is None:
            raise LookupError(f"Document revision {revision_id} was not found.")
        if words_per_minute is None:
            words_per_minute = _DEFAULT_WORDS_PER_MINUTE.get(revision.language, 120)
        if type(words_per_minute) is not int or not 30 <= words_per_minute <= 300:
            raise ValueError("words_per_minute must be an integer from 30 to 300")

        document = self._repository.get_document(revision.document_id)
        if document is None:
            raise LookupError(f"Document {revision.document_id} was not found.")

        findings: list[QualityFinding] = []
        bibliography_ids = {item.source_id for item in revision.bibliography}
        all_text: list[str] = []
        word_count = 0
        section_titles = Counter(item.title.casefold() for item in revision.sections)

        if not revision.sections:
            findings.append(
                QualityFinding(
                    "document_has_no_sections",
                    "blocker",
                    "The revision contains no sections.",
                )
            )

        for section in revision.sections:
            words = _words(section.body)
            word_count += len(words)
            if section.body.strip():
                all_text.append(section.body)
            else:
                findings.append(
                    QualityFinding(
                        "empty_section",
                        "blocker",
                        "Section has no narration text.",
                        section.section_key,
                    )
                )

            if section_titles[section.title.casefold()] > 1:
                findings.append(
                    QualityFinding(
                        "duplicate_section_title",
                        "warning",
                        f"Section title '{section.title}' is repeated.",
                        section.section_key,
                    )
                )

            if section.body.strip() and not section.citations:
                findings.append(
                    QualityFinding(
                        "populated_section_without_citations",
                        "warning",
                        "Populated section has no claim citations; review whether "
                        "factual or technical statements need traceable claims.",
                        section.section_key,
                    )
                )

            for citation in section.citations:
                evidence = citation.evidence
                if not evidence:
                    findings.append(
                        QualityFinding(
                            "cited_claim_without_evidence",
                            "blocker",
                            "Cited claim has no evidence passage in this revision "
                            "snapshot.",
                            section.section_key,
                            citation.original_citation_id,
                        )
                    )
                    continue

                relationships = {item.relationship for item in evidence}
                if "contradicts" in relationships:
                    findings.append(
                        QualityFinding(
                            "contradicting_evidence",
                            "warning",
                            "The cited claim has at least one contradicting evidence "
                            "passage; editorial resolution is required.",
                            section.section_key,
                            citation.original_citation_id,
                        )
                    )
                if "supports" not in relationships:
                    findings.append(
                        QualityFinding(
                            "no_supporting_passage",
                            "warning",
                            "The cited claim has evidence, but no passage is marked "
                            "as supporting it.",
                            section.section_key,
                            citation.original_citation_id,
                        )
                    )
                if not citation.locator.strip():
                    findings.append(
                        QualityFinding(
                            "citation_locator_missing",
                            "warning",
                            "Citation has no locator to the relevant source passage.",
                            section.section_key,
                            citation.original_citation_id,
                        )
                    )
                for passage in evidence:
                    if not passage.location.strip():
                        findings.append(
                            QualityFinding(
                                "evidence_location_missing",
                                "warning",
                                "An evidence passage has no page, section, timestamp, "
                                "or other source location.",
                                section.section_key,
                                citation.original_citation_id,
                            )
                        )
                    if passage.source_id not in bibliography_ids:
                        findings.append(
                            QualityFinding(
                                "bibliography_source_missing",
                                "blocker",
                                "An evidence source is absent from the revision "
                                "bibliography.",
                                section.section_key,
                                citation.original_citation_id,
                            )
                        )

        findings.extend(_repetition_findings(revision.sections))
        findings.extend(_terminology_findings(all_text, term_variant_groups))

        estimated_minutes = word_count / words_per_minute
        if word_count:
            findings.append(
                QualityFinding(
                    "narration_duration_estimate",
                    "info",
                    f"Approximately {estimated_minutes:.1f} minutes at "
                    f"{words_per_minute} whitespace-delimited words per minute.",
                )
            )
        else:
            findings.append(
                QualityFinding(
                    "narration_duration_unavailable",
                    "warning",
                    "Duration cannot be estimated because the revision has "
                    "no narration.",
                )
            )

        if compared_revision_id is not None:
            if compared_revision_id == revision_id:
                raise ValueError("a revision cannot be compared with itself")
            other = self._repository.get_revision(compared_revision_id)
            if other is None:
                raise LookupError(
                    f"Comparison revision {compared_revision_id} was not found."
                )
            other_document = self._repository.get_document(other.document_id)
            if other_document is None:
                raise LookupError(f"Document {other.document_id} was not found.")
            if document.project_id != other_document.project_id:
                raise ValueError("bilingual revisions must belong to the same project")
            if revision.language == other.language:
                raise ValueError("bilingual comparison requires different languages")
            findings.extend(_bilingual_structure_findings(revision, other))

        return QualityReport(
            revision_id=revision.revision_id,
            document_id=revision.document_id,
            language=revision.language,
            section_count=len(revision.sections),
            word_count=word_count,
            estimated_minutes=estimated_minutes,
            words_per_minute=words_per_minute,
            findings=tuple(_deduplicate_findings(findings)),
            compared_revision_id=compared_revision_id,
        )


def _words(text: str) -> list[str]:
    return _WORD.findall(text)


def _repetition_findings(sections) -> list[QualityFinding]:
    findings = []
    paragraphs: dict[str, str] = {}
    sentences: dict[str, str] = {}
    for section in sections:
        for paragraph in section.body.splitlines():
            normalized = " ".join(paragraph.casefold().split())
            if len(_words(normalized)) >= 8:
                if normalized in paragraphs:
                    findings.append(
                        QualityFinding(
                            "repeated_paragraph",
                            "warning",
                            "Paragraph repeats content from section "
                            f"'{paragraphs[normalized]}'.",
                            section.section_key,
                        )
                    )
                else:
                    paragraphs[normalized] = section.section_key
        for sentence in _SENTENCE_SPLIT.split(section.body):
            normalized = " ".join(sentence.casefold().split())
            if len(_words(normalized)) >= 8:
                if normalized in sentences:
                    findings.append(
                        QualityFinding(
                            "repeated_sentence",
                            "warning",
                            "Sentence repeats content from section "
                            f"'{sentences[normalized]}'.",
                            section.section_key,
                        )
                    )
                else:
                    sentences[normalized] = section.section_key
    return findings


def _terminology_findings(
    texts: list[str], groups: tuple[tuple[str, ...], ...]
) -> list[QualityFinding]:
    findings = []
    combined = "\n".join(texts)
    for group in groups:
        variants = tuple(dict.fromkeys(item.strip() for item in group if item.strip()))
        if len(variants) < 2:
            raise ValueError("each term-variant group must contain at least two terms")
        present = [term for term in variants if _contains_term(combined, term)]
        if len(present) > 1:
            findings.append(
                QualityFinding(
                    "terminology_inconsistent",
                    "warning",
                    "Multiple supplied variants occur in the same revision: "
                    + ", ".join(present)
                    + ". Review against the project's approved glossary.",
                )
            )
    return findings


def _contains_term(text: str, term: str) -> bool:
    if term.isascii() and any(char.isalnum() for char in term):
        pattern = r"(?<![\w])" + re.escape(term) + r"(?![\w])"
        return re.search(pattern, text, re.I) is not None
    return term.casefold() in text.casefold()


def _bilingual_structure_findings(first, second) -> list[QualityFinding]:
    findings = []
    first_sections = {item.section_key: item for item in first.sections}
    second_sections = {item.section_key: item for item in second.sections}
    for key in sorted(first_sections.keys() - second_sections.keys()):
        findings.append(
            QualityFinding(
                "bilingual_section_missing",
                "warning",
                f"Section '{key}' exists in {first.language} "
                f"but not {second.language}.",
                key,
            )
        )
    for key in sorted(second_sections.keys() - first_sections.keys()):
        findings.append(
            QualityFinding(
                "bilingual_section_missing",
                "warning",
                f"Section '{key}' exists in {second.language} "
                f"but not {first.language}.",
                key,
            )
        )
    for key in sorted(first_sections.keys() & second_sections.keys()):
        left = first_sections[key]
        right = second_sections[key]
        left_claims = {item.original_claim_id for item in left.citations}
        right_claims = {item.original_claim_id for item in right.citations}
        if left_claims != right_claims:
            findings.append(
                QualityFinding(
                    "bilingual_claim_coverage_differs",
                    "warning",
                    "The two language revisions cite different claim sets "
                    "for this section.",
                    key,
                )
            )
        left_words = len(_words(left.body))
        right_words = len(_words(right.body))
        if left_words and right_words:
            ratio = max(left_words, right_words) / min(left_words, right_words)
            if ratio > 2.5:
                findings.append(
                    QualityFinding(
                        "bilingual_length_outlier",
                        "info",
                        "Section word counts differ by more than 2.5x; this is a "
                        "pacing-review signal, not a translation-quality verdict.",
                        key,
                    )
                )
    return findings


def _deduplicate_findings(findings):
    seen = set()
    for finding in findings:
        key = (finding.code, finding.section_key, finding.citation_id, finding.message)
        if key not in seen:
            seen.add(key)
            yield finding
