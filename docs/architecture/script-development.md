# Script Development

## Purpose

Create editable, traceable documentary scripts from approved educational plans.
The workflow supports both human-authored narration and optional AI-assisted
drafting while keeping provider choice replaceable and generated prose visibly
unverified until a human reviews it.

## Workflow

1. Build and approve a content plan using the Phase 2 readiness gate.
2. Run `wanger-academy script draft <plan-id>`.
3. The engine creates a script document using the plan language, stores its
   origin-plan relationship, and creates one ordered section per chapter.
4. Chapter-to-claim relationships are copied into each section as citations.
   Chapters without linked claims block scaffold creation.
5. Write narration with `script section <section-id> --body ...`, or configure
   an OpenAI-compatible endpoint and run `script generate <document-id>`.
6. AI generation requires the source plan to remain approved and every chapter
   to have linked claim citations. Every linked claim must still have at least
   one supporting evidence excerpt and no unresolved contradicting passage.
   Each section is generated separately from its chapter, audience/scope
   context, linked claim statements, and recorded evidence passages.
7. AI output is saved as an unverified draft. Run
   `script review <section-id> --decision accept|reject` after checking the
   current text against the underlying sources.
8. Run `script validate <document-id>`. Empty narration, missing claim links,
   and generated text that is not accepted or has changed since review are
   reported as findings.
9. Save an immutable checkpoint with `script revision <document-id>`.

## Provider boundary

The provider contract is intentionally narrow: one text-generation request in,
one text result out, with optional provider request ID and token usage. The
included standard-library adapter uses the OpenAI chat-completions wire format.
It can target a hosted HTTPS endpoint or a local OpenAI-compatible endpoint
such as Ollama on localhost. No SDK or new runtime dependency is required.

Generation refuses to replace existing non-empty section text unless the CLI
is invoked with the explicit `--overwrite` flag.

The engine has no default provider, model, API key, or network endpoint.
Configuration is explicit through `WANGER_AI_BASE_URL`,
`WANGER_AI_MODEL`, optional `WANGER_AI_PROVIDER_ID`, and
`WANGER_AI_API_KEY`. Remote endpoints must use HTTPS. HTTP is allowed only
for localhost. API keys are never persisted or included in generation records.
No live provider is enabled by the repository itself; free-tier eligibility,
geographic access, rate limits, privacy, and pricing remain provider-specific
and must be checked before configuring a hosted service.

## Prompt and output provenance

Schema v13 adds:
- `script_document_origins`: the approved plan associated with each script.
- `script_generations`: provider, model, endpoint, prompt version, plan snapshot,
  aggregate token usage, and generation timestamps.
- `script_generation_sections`: exact system/user prompts, prompt and output
  hashes, generated text, request IDs, per-section token usage, and review state.

Generation persistence and applying generated section bodies are one database
transaction. The service first obtains every section result; if any provider
call fails, no partial narration is applied. The service also compares each
section's pre-generation content hash before committing, so a concurrent human
edit is never overwritten. Oversized chapter prompts are rejected before any
provider call. Prompt and output hashes are SHA-256. Provider credentials are
not stored.

## Human review and traceability

Every generated section starts as `pending`. An explicit human decision is
required before validation can pass. The review records a hash of the exact
section body reviewed; editing the body after acceptance invalidates that
decision automatically. Rejected sections remain blocked until a later
generation or a new explicit review decision.

Chapter-level claim citations are inherited from the approved plan. The
generation prompt includes claim statements and recorded evidence passages,
but it cannot certify that those sources are accurate or that each generated
sentence is supported. It must flag insufficient context rather than invent
facts. Human reviewers remain responsible for verifying claims, citations,
technical terminology, and translation quality.

## Language and scope boundaries

A script inherits its two-letter language code. Persian and English remain
separate documents from separate approved plans. Automatic translation,
bilingual alignment, terminology dictionaries, sentence-level citation
mapping, automatic fact-checking, narration timing, scene planning, media
generation, voice synthesis, rendering, and publishing are outside Phase 4.

## Persistence and migration

Schema v12 to v13 is transactional and preserves existing projects, plans,
documents, citations, and revisions. The implementation reuses the existing
document and revision snapshot system. Generation records are additive and
cascade with their script document; the source plan is retained with
`ON DELETE RESTRICT` while generation provenance exists.
