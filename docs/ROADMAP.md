# Wanger Academy Engine Roadmap

**Roadmap status:** Phases 0–3 merged to main; Phase 4 implementation complete on its review branch, awaiting merge  
**Current schema:** main v12; Phase 4 review branch v13  
**Current implementation baseline:** main after Phase 3 Workflow Engine  
**Policy:** free/open-source tooling first; no paid API, hosted dependency,
or service requiring a payment method without a separate explicit decision.

## 1. Product objective

Build a modular engine for producing high-quality Persian and English
architecture and civil-engineering documentaries. The intended workflow runs
from project setup and traceable research through educational planning,
scriptwriting, quality review, visual/audio production, video rendering,
publishing, and learning from audience analytics.

The project prioritizes factual traceability, editorial quality, reproducible
artifacts, and replaceable providers over publishing frequency.

## 2. Implemented baseline

The following capabilities are in the current main baseline or are explicitly identified as Phase 4 review-branch additions:

| Area | Current state |
|---|---|
| Project management | Project metadata, languages, audience, target date, lifecycle status, five persisted stages |
| Archive history | Separate archive/restore state using `archived_at` and event history |
| Research catalogue | Local source records, metadata, DOI normalization, search, project associations |
| Research intake | Public Crossref/DataCite DOI metadata, URL reference registration, local PDF text extraction, SHA-256 provenance, human review |
| Content planning | Audience assumptions, scope boundaries, learning objectives, ordered chapters, claim links, duration and evidence-coverage report |
| Claims | Reusable factual/technical claims and evidence relationships |
| Evidence passages | Multiple individually identified passages per claim/source relationship |
| Documents | Documents, ordered sections, plain-text body, citations, bibliography, structural validation |
| Script development (Phase 4 review branch; not yet in main) | Approved-plan scaffolds, optional AI drafts via replaceable OpenAI-compatible adapter, prompt/output provenance, human review gate |
| Revisions | Immutable revision snapshots and deterministic structural comparison |
| Revision evidence | Schema-v9 snapshots of evidence passages and bibliographic metadata |
| Revision export | Offline `document.md`, `revision.json`, and SHA-256 `manifest.json` package |
| Quality gates | pytest, Ruff lint/format, GitHub Actions on Python 3.11 and 3.14; M11 also covers Ubuntu and Windows |

The five project stages now have a local task workflow in main, including validated transitions, dependencies, blockers, derived progress, and audit history. This workflow does not trigger external production actions.

## 3. Phase 0: Stabilization and architecture documentation

**Status: completed**

- Reviewed and merged the Milestone 11 design and implementation in order.
- Confirmed the export implementation against the design contract.
- Kept the export offline, deterministic, dependency-free, and schema-v9
  compatible.
- Consolidated project architecture and roadmap documentation.
- Corrected stale milestone status and superseded statements.
- Updated README capability summaries and architecture links.
- Identified and closed obsolete or superseded pull requests after confirming
  their changes were already present in main.

## 4. Phase 1: Research Intake

**Status: completed**

- Added schema v10 provenance records with unique intake identity, provider, retrieval timestamp, source link, review state, and PDF artifact metadata.
- Added public DOI metadata lookup through Crossref with DataCite fallback, local catalogue caching, bounded responses, timeout handling, and explicit provider errors.
- Added URL reference registration without fetching arbitrary pages or scraping.
- Added local PDF storage using SHA-256 content addressing and selectable-text extraction with pypdf.
- Added file-size, page-count, extracted-text, encrypted-file, and PDF-header safeguards.
- Added pending/accepted/rejected human metadata review and CLI commands to inspect intake provenance and read extracted text.
- Kept abstracts, OCR, claim extraction, scientific verification, and arbitrary URL fetching out of scope.
- Added architecture documentation, README examples, migration tests, provider tests, PDF tests, and CLI tests.

The URL no-fetch boundary is intentional. General web-page fetching requires a separate SSRF, DNS, redirect, content-type, licensing, and resource-limit design.

## 5. Phase 2: Content Planning

**Status: completed**

- Added schema v11 educational content plans, learning objectives, ordered
  chapters, and chapter-to-claim relationships.
- Added audience profile, prior knowledge, included/excluded scope, language,
  and target runtime.
- Added deterministic duration and evidence-coverage reporting, including
  claims with contradicting evidence.
- Blocked approval while readiness findings remain.
- Preserved existing claim, evidence, and source records as the source of truth.
- Added migration, domain, repository, service, CLI, and documentation coverage.
- Kept script generation, automated fact-checking, and AI integrations out of
  scope.

## 6. Phase 3: Workflow Engine

**Status: completed and merged to main (PR #35)**

Turn the five persisted project stages into an auditable task workflow:
- Explicit, validated stage transitions and reopening with a reason.
- Tasks scoped to one project stage, with priority, due date, and status.
- Task dependencies restricted to the same project and same/earlier stages;
  reject cycles and dependencies on later stages.
- Stage-level and task-level blockers with resolution notes.
- Completion guards: dependencies and blockers must be resolved before task
  completion; all non-cancelled tasks and blockers must be resolved before a
  stage can complete.
- Deterministic stage/project progress derived from persisted tasks.
- Append-only workflow event history for task, dependency, blocker, and stage
  changes.
- CLI commands for task, dependency, blocker, stage, progress, and history.
- Transactional schema v11 to v12 migration; preserve all existing records,
  including Phase 2 content plans and chapter-to-claim links.

The first implementation is intentionally single-user and local. Ownership,
assignments, notifications, recurring tasks, distributed workers, and a hosted
dashboard are not part of this phase.

## 7. Phase 4: Script Development

**Status: implementation complete on the Phase 4 review branch; awaiting merge.**

- Create language-specific script documents only from approved content plans,
  and persist the origin-plan relationship.
- Create ordered, editable sections from plan chapters.
- Inherit chapter-linked claim IDs as document citations; reject chapters with
  no linked claims rather than fabricating references.
- Generate section narration through an optional provider interface compatible
  with OpenAI chat completions; support hosted HTTPS endpoints and local
  localhost endpoints without an SDK dependency.
- Build prompts from the approved plan, chapter context, linked claim
  statements, and recorded evidence passages. Require a supporting evidence
  excerpt for every claim and block unresolved contradicting evidence. Do not
  copy planning summaries as narration or silently invent missing facts.
- Persist prompt text/version/hash, provider/model/endpoint, plan snapshot,
  request IDs, token usage, output text/hash, and generation timestamps.
- Require explicit human review per generated section. Validation rejects
  unreviewed, rejected, or post-review-edited AI text.
- Apply all generated section bodies and provenance in one database
  transaction; a failed provider call never applies partial narration.
  Optimistic content hashes prevent concurrent human edits from being overwritten.
- Save immutable checkpoints through the existing revision snapshot system.
- Add schema v13 migration; no new runtime dependency.

No hosted provider is selected or bundled by default. Users explicitly
configure a compatible endpoint and credentials. Free-tier eligibility,
country access, privacy, model availability, and rate limits remain provider
specific and must be checked before use. AI output is not factual QA.
Persian and English remain separate scripts; automatic translation, bilingual
alignment, terminology dictionaries, sentence-level citation mapping, and
automatic fact-checking remain future work.

## 8. Phase 5: Editorial and Technical Quality Control

Build deterministic checks and human-review reports for:
- Unsupported statements and missing evidence.
- Contradictory or low-confidence evidence.
- Terminology consistency and bilingual quality.
- Repetition, structure, pacing, and estimated narration duration.
- Citation completeness and source traceability.

Automated checks should identify review needs, not claim to prove truth.

## 9. Phase 6: Visual Planning and Asset Management

Introduce storyboards, scenes, diagrams, animation briefs, and an asset
registry. Track provenance, ownership, licenses, attribution requirements,
source files, and the relationship between visual assets and script claims.

## 10. Phase 7: Audio and Narration

Plan narration text, pronunciation dictionaries, timing, subtitles, and
optional text-to-speech adapters. Preserve human review of pronunciation and
technical terminology. Keep SRT/VTT generation deterministic where possible.

## 11. Phase 8: Video Rendering

Build a reproducible rendering pipeline for images, diagrams, animation,
narration, subtitles, and sound. Use replaceable local/open-source tooling
where practical, with explicit resource requirements and render manifests.

## 12. Phase 9: YouTube Packaging and Publishing

Prepare titles, descriptions, chapters, thumbnails, language metadata, and
upload artifacts. Add upload/scheduling only after authentication, quotas,
retry behavior, idempotency, and explicit human approval are designed.

## 13. Phase 10: Analytics and Improvement

Collect permitted channel/video metrics such as impressions, click-through
rate, retention, and audience response. Use them to improve future planning
without allowing engagement metrics to override factual quality.

## 14. Cross-cutting architecture rules

1. Preserve the existing domain/repository/service/CLI separation.
2. Keep SQLite migrations transactional and backward-compatible.
3. Use immutable snapshots for historical artifacts that must be reproducible.
4. Keep provider integrations behind narrow interfaces.
5. Do not make paid services or paid API keys mandatory.
6. Do not commit credentials, tokens, personal data, or generated secrets.
7. Treat external content as untrusted input and preserve provenance.
8. Require explicit human review before publication.
9. Add tests for domain rules, persistence, migrations, CLI behavior, and
   failure cases.
10. Keep each milestone small enough to review independently.

## 15. Next priorities

1. Review and merge the completed Phase 4 implementation after the full GitHub Actions matrix passes.
2. Begin Phase 5: deterministic editorial and technical quality-control checks.
3. Define bilingual terminology and alignment contracts before implementing automatic translation.

## 16. Definition of done for future phases

A future phase is complete only when its scope and non-goals are documented,
acceptance criteria are testable, implementation is merged through a reviewed
PR, the relevant GitHub Actions matrix passes, and README/architecture
documentation matches the shipped behavior. A branch, draft PR, or green CI
run alone does not mean a feature is part of the released main branch.
