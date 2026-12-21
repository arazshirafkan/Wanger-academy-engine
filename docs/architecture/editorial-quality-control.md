# Editorial and Technical Quality Control

## Purpose and contract

Phase 5 adds deterministic, offline review signals over immutable document
revisions. The checker never edits a document, its claims, evidence, or its
revision snapshot. Review the saved revision ID so the report is reproducible
against the exact text and evidence that were captured at revision time.

The output is an editorial checklist, not a scientific truth verdict, a source
credibility score, or an automated translation assessment. Human review remains
responsible for resolving findings.

## Checks

- Empty documents and narration sections are blockers.
- Cited claims without evidence in the revision snapshot are blockers.
- Contradicting evidence, absence of supporting passages, missing citation
  locators, and missing evidence locations are warnings.
- Evidence sources missing from the revision bibliography are blockers.
- Populated sections without claim citations are flagged for traceability review.
- Duplicate section titles, repeated paragraphs, and repeated long sentences
  are flagged as editorial review signals.
- Word count and an approximate duration are reported. The default estimates
  are 130 whitespace-delimited tokens per minute for English and 110 for
  Persian; pass an explicit rate when a production team uses a different pace.
- User-supplied term-variant groups can detect inconsistent terminology without
  pretending to infer a technical glossary.
- Two revisions from different languages in the same project can be compared
  for section-key parity, claim-citation parity, and large word-count outliers.

The bilingual comparison does not assess translation accuracy, meaning
equivalence, or cultural suitability. Term-variant checks only inspect variants
explicitly supplied by the editor. Word counts are whitespace-delimited
estimates and should be treated cautiously for languages and writing styles
where whitespace does not correspond neatly to spoken words.

## Severity

- **blocker:** a concrete completeness or traceability defect that should be
  resolved before editorial sign-off.
- **warning:** a review need requiring human judgment.
- **info:** a descriptive metric or non-blocking comparison signal.

A warning is not automatically a defect, and an empty bibliography is not
proof that a statement is false. The tool reports what is present in the
revision snapshot, not what is true in the world.

## CLI

Create a document revision first, then run:

~~~bash
wanger-academy document revision create <document-uuid> --note "Ready for QA"
wanger-academy quality check <revision-uuid>
wanger-academy quality check <english-revision-uuid> --compare-revision <persian-revision-uuid>
wanger-academy quality check <revision-uuid> --words-per-minute 125
wanger-academy quality check <revision-uuid> --term-variant "reinforced concrete|reinforced-concrete"
~~~

Repeat `--term-variant` for each separate terminology group. Each group must
contain at least two variants separated by `|`.

## Architecture and data safety

The quality service reads the immutable revision and its captured evidence and
bibliography through the existing CitationRepository. It introduces no schema
migration, runtime dependency, network call, API key, or external provider.
Reports are generated on demand; the immutable revision ID is the stable input,
and no duplicate mutable copy of a report is stored.

Phase 5 does not change the existing script lifecycle or silently approve a
script. It supplies evidence-based review findings for an editor to consider.
Automated scientific verification, source credibility scoring, AI review,
grammar correction, translation validation, and publication gates remain
separate future decisions.
