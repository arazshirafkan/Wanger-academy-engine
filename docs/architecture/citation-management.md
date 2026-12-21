# Milestone 7: Citation Management

**Status:** Implemented as the schema-v6 document/citation foundation; later
milestones extend its historical and export behavior.  
**Target schema at introduction:** v6  
**Runtime policy:** Python standard library and SQLite only

## Purpose and boundaries

Citation Management connects reusable claims to the precise locations where they
are used in documentary content. It does not duplicate research sources or
claims, and it does not generate factual judgments.

The model deliberately separates:
- `ResearchSource`: the reusable bibliographic record.
- `Claim`: the proposition being asserted.
- `ClaimEvidence`: the relationship between a claim and its research sources.
- `ContentDocument`: a script or notes document owned by a project.
- `DocumentSection`: a stable, ordered section within a document.
- `Citation`: the use of a claim in a section, with an optional locator.

Resolution path:

`ContentDocument → DocumentSection → Citation → Claim → ClaimEvidence → ResearchSource`

## Scope

Included:
- Create/list/show script and notes documents.
- Add and list ordered sections with stable section keys.
- Attach/list/detach citations from a section to existing claims.
- Derive a deterministic bibliography from the evidence sources of cited claims.
- Validate basic structural integrity and report warnings/information.

Excluded:
- Rich-text editor, collaboration, Telegram/web integration.
- AI-generated claims or citations, network access, DOI resolution, URL checks.
- PDF parsing, OCR, DOCX/PDF/HTML document import/export, citation-style rendering.
- Truth verification, source credibility scores, or scientific-quality ratings.

## Domain and persistence

Schema v6 adds `content_documents`, `document_sections`, and `citations`.
Documents cascade with their owning project. Sections cascade with their
document. Citations cascade with their section, while deleting a cited claim is
restricted to prevent silent loss of documentary references.

Document language is a two-letter lowercase code. Initial document types are
`script` and `notes`. Section keys are unique within a document and positions
are unique, non-negative integers. Citation locator is normalized to an empty
string when absent; the tuple (section_id, claim_id, locator) is unique, as is
the citation position within a section.

The migration is transactional, sequential from v5, and checks foreign-key
integrity. Fresh databases advance through all migrations to v6.

## Bibliography and validation semantics

Bibliography sources are the union of evidence sources linked to claims cited
in the document. The list is deduplicated by source UUID and sorted by
case-insensitive title, then source UUID. Claims without evidence remain valid
citations but contribute no fabricated source entry.

Validation findings:
- `empty_document` (warning): no sections.
- `empty_section` (info): a section has no citations.
- `cited_claim_without_evidence` (warning): a cited claim has no evidence.

The report is structural only. It does not establish that a claim is true,
that a source is authentic, or that evidence is scientifically sufficient.

## CLI

```text
wanger-academy document add <project-id> <title> --language en --type script
wanger-academy document list <project-id>
wanger-academy document show <document-id>
wanger-academy document section add <document-id> <section-key> <title> --position 0
wanger-academy document section list <document-id>
wanger-academy document citation attach <section-id> <claim-id> --locator "paragraph 3"
wanger-academy document citation list <section-id>
wanger-academy document citation detach <citation-id>
wanger-academy document bibliography <document-id>
wanger-academy document validate <document-id>
```

## Acceptance criteria

- v5 databases migrate atomically to v6; legacy v0-v4 paths still reach v6.
- Foreign keys prevent orphaned documents, sections, and citations.
- Duplicate section keys, section positions, citation locators, and citation
  positions are rejected deterministically by SQLite constraints.
- Repository methods return immutable domain objects.
- Bibliography is deduplicated and deterministic.
- Validation never describes its output as a truth verdict.
- CLI behavior is scriptable and covered by tests.
- Ruff and the complete pytest suite pass in CI on Python 3.11 and 3.14.

## Evolution after Milestone 7

This document preserves the original schema-v6 design contract. The current
implementation evolved through:
- Milestone 8 (schema v7): editable document sections and immutable revisions.
- Milestone 9 (schema v8): independently identified evidence passages.
- Milestone 10 (schema v9): immutable evidence and bibliography snapshots.
- Milestone 11: deterministic offline export of a persisted revision as
  Markdown, canonical JSON, and a SHA-256 manifest.

For current behavior, read the corresponding milestone documents linked from
the repository README and `docs/ROADMAP.md`. The original exclusions above
remain applicable where not superseded by these explicit later milestones.
