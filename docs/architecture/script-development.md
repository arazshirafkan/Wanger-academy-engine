# Script Development

## Purpose
Create a traceable script working document from an approved educational content
plan. The first implementation is deterministic and offline: ordered chapter
titles become editable sections and chapter-linked claims become citations.

## Lifecycle
- A script can only be created from an approved plan in Persian (fa) or English (en).
- The script is a normal script ContentDocument and reuses existing editing.
- Each chapter becomes one ordered section with an empty narration body; the planning summary is not copied into narration.
- Each linked claim becomes a citation with a locator to its plan chapter.
- Status is draft, in_review, or approved, with append-only event history.
- Approval requires non-empty sections, at least one linked claim per section,
  and evidence passages for all cited claims.
- Changes to script sections, citations, or document metadata reset an in-review
  or approved draft to draft and append an audit event.
- Existing immutable document revisions freeze text, citations, evidence, and bibliography.

## Optional AI narration generation

An optional provider-backed generation command can fill the editable sections of a draft created from an approved plan. Generation is allowed only while the script is in draft, the source plan remains approved, the script document still matches the plan's project and language, and every section has linked claim citations with supporting evidence passages.

The initial adapter uses the OpenAI-compatible chat-completions wire format through the Python standard library. HTTPS is required for remote endpoints; plain HTTP is permitted only for localhost/local model servers. Configure WANGER_AI_BASE_URL, WANGER_AI_MODEL, optional WANGER_AI_PROVIDER_ID, and WANGER_AI_API_KEY through the process environment. No provider SDK or paid provider is bundled.

Generation is explicit and foreground-only. The exact system/user prompts, plan snapshot, provider/model/endpoint identifiers, request IDs, token usage when supplied, generated text, and SHA-256 digests are persisted. A failed multi-section generation does not partially overwrite the document. Existing section text is protected unless overwrite is explicitly requested.

Generated text is always untrusted draft material. It is never auto-approved. Every generated section has a pending/accepted/rejected human review record. Edits to section text, citations, linked claims, or supporting evidence reset the affected review to pending. The existing script lifecycle and evidence readiness gates still control final approval.

Plan fields and evidence excerpts can contain sensitive or unpublished work. A remote provider receives the content included in its prompt; use a local OpenAI-compatible endpoint when that disclosure is not acceptable. API keys must not be committed or passed as command-line arguments.

No generation provider, network call, API key, or paid service is required for normal installation, offline workflows, or automated tests.

## Boundaries
This is an outline-derived working scaffold, not finished narration. It does
not verify scientific truth, translate, invent citations, call AI, or publish.
Editorial and technical quality checks belong to Phase 5.

## Persistence
Schema v13 adds script_drafts and script_draft_events without rewriting existing documents, plans, revisions, citations, or research records. Schema v19 adds script_generations and script_generation_sections, preserving existing script/document/revision records and binding provenance to the exact script, plan, and section IDs.
