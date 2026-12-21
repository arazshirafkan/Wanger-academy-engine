# Script Development

## Purpose

Create a traceable script working document from an approved educational content
plan. The baseline creates ordered editable sections and carries chapter-linked
claims into citations. An optional provider adapter can draft narration while
keeping all generated text explicitly unverified until a human accepts it.

## Lifecycle

- A script can only be created from an approved plan in Persian (fa) or English (en).
- The script is a normal script ContentDocument and reuses existing editing.
- Each chapter becomes one ordered section with an empty narration body; the planning summary is not copied into narration.
- Each linked claim becomes a citation with a locator to its plan chapter.
- Status is draft, in_review, or approved, with append-only event history.
- Optional AI generation is allowed only while the script is draft and its source plan remains approved.
- Each generated section requires at least one supporting evidence excerpt for every linked claim; unresolved contradicting evidence blocks generation.
- Generated text is saved as a draft. Human review happens while the script is in_review, one section at a time.
- Approval requires non-empty sections, at least one linked claim per section, evidence passages for all cited claims, and explicit acceptance of every AI-generated section.
- Changes to section text, citations, linked claim wording, or evidence passages invalidate affected AI review decisions. Existing script lifecycle triggers also reset an in-review or approved draft to draft.
- Existing immutable document revisions freeze text, citations, evidence, and bibliography.

## Provider boundary

The provider contract is intentionally narrow: one text-generation request in,
one text result out, with optional provider request ID and token usage. The
included standard-library adapter uses the OpenAI chat-completions wire format.
It can target a hosted HTTPS endpoint or a local OpenAI-compatible endpoint
such as Ollama on localhost. No SDK or new runtime dependency is required.

The engine has no default provider, model, API key, or network endpoint.
Configuration is explicit through `WANGER_AI_BASE_URL`,
`WANGER_AI_MODEL`, optional `WANGER_AI_PROVIDER_ID`, and
`WANGER_AI_API_KEY`. Remote endpoints must use HTTPS. HTTP is allowed only
for localhost. API keys are never persisted or included in generation records.
No hosted provider is selected by the repository. Free-tier eligibility,
geographic access, rate limits, privacy, and pricing must be checked before
configuring any hosted service.

## Prompt and output provenance

Schema v16 adds:
- `script_generations`: script/plan/document relationship, provider, model,
  endpoint, prompt version, approved-plan snapshot, aggregate token usage, and
  generation timestamps.
- `script_generation_sections`: exact system/user prompts, prompt and output
  SHA-256 hashes, generated text, request IDs, per-section token usage, and
  review state.

Generation persistence and applying generated section bodies are one database
transaction. The service first obtains every section result; if any provider
call fails, no partial narration is applied. Optimistic section-content hashes
prevent concurrent human edits from being overwritten. Prompts over 100,000
characters are rejected before a provider call. Provider credentials are not
stored.

## Human review and traceability

Every generated section starts as `pending`. An explicit accept/reject decision
is required while the script is in review. Approval is blocked until the latest
generation for every AI-generated section has been accepted. The review records
a hash of the exact section body reviewed; editing the body, citations, linked
claim wording, or evidence passages invalidates the decision. Rejected sections
remain blocked until revised and explicitly reviewed.

Chapter-level claim citations are inherited from the approved plan. Generation
requires a supporting evidence excerpt for every claim and blocks unresolved
contradicting evidence. The prompt treats plan summaries as framing rather than
verified facts, treats claims as propositions rather than proof, and asks the
model to flag insufficient information instead of guessing. Human reviewers
remain responsible for verifying claims, citations, technical terminology, and
the quality of the narration.

## Language and scope boundaries

A script inherits its language code. Generation supports Persian (fa) and
English (en), with separate scripts from separate approved plans. Automatic
translation, bilingual semantic alignment, terminology dictionaries,
sentence-level citation mapping, automatic fact-checking, narration timing,
scene planning, media generation, voice synthesis, rendering, and publishing
are outside this extension.

## Persistence and migration

The main branch schema v15 includes visual planning and audio/narration
workflows. The AI-generation review branch adds schema v16 and preserves
existing projects, plans, script drafts, documents, citations, revisions,
visual assets, and narration records.
