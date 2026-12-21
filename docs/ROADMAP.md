# Wanger Academy Engine Roadmap

**Roadmap status:** Phases 0–7 completed on main; optional Phase 4 AI drafting extension under review  
**Current schema:** main v15; AI drafting review branch v16  
**Current implementation baseline:** main after Phase 7 Audio and Narration  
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

The following capabilities are in the current main branch:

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
| Revisions | Immutable revision snapshots and deterministic structural comparison |
| Revision evidence | Schema-v9 snapshots of evidence passages and bibliographic metadata |
| Revision export | Offline `document.md`, `revision.json`, and SHA-256 `manifest.json` package |
| Script development | Offline outline-derived drafts from approved bilingual plans; chapter order becomes empty editable sections and linked claims become citations |
| AI narration extension (review branch) | Optional OpenAI-compatible provider, evidence-grounded section drafts, prompt/output provenance, mandatory per-section human review and approval gate |
| Editorial quality review | Deterministic checks over immutable revisions for evidence gaps, contradictions, traceability, repetition, editor-supplied term variants, bilingual structure/claim parity, and approximate pacing |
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

**Status: complete and merged in PR #40.**

The baseline implementation (PR #40) connects approved plans to the existing
editable document system. It creates ordered sections without copying planning
summaries into narration, carries chapter-linked claims into citations, and
reuses immutable revisions, evidence snapshots, bibliography, and offline export.
Draft, review, and approval states have append-only event history.

An optional AI narration extension is implemented on a separate schema-v16
review branch. It adds a replaceable OpenAI-compatible provider, evidence-grounded
section prompts, exact prompt/output provenance, token/request metadata,
safe all-or-nothing persistence, overwrite and concurrent-edit guards, and
per-section human review. Script approval is blocked until every generated
section is accepted against its current text and source context. No provider is
selected or bundled by default, no API key is stored, and no live hosted service
is required. Free-tier eligibility, pricing, privacy, and country availability
remain provider-specific.

The extension does not perform automatic translation, sentence-level citation
mapping, or scientific fact-checking. Those remain explicit future capabilities.

## 8. Phase 5: Editorial and Technical Quality Control

**Status: completed and merged to main.**

Added deterministic, offline review reports over immutable document revisions:
- Flag empty documents/sections and cited claims without evidence snapshots.
- Surface contradicting passages, absence of supporting passages, missing citation
  locators, missing evidence locations, and bibliography traceability gaps.
- Flag populated sections without claim citations, duplicate section titles,
  repeated paragraphs, and repeated long sentences.
- Report whitespace-delimited word counts and configurable approximate narration
  duration, with language-specific defaults.
- Accept editor-supplied terminology variant groups and flag multiple variants
  found in one revision.
- Compare two different-language revisions in the same project for section-key
  parity, claim-citation parity, and large word-count outliers.
- Keep reports read-only and reproducible by using immutable revision snapshots.

The checks do not infer missing facts from prose, score source credibility,
prove scientific truth, judge translation accuracy, or automatically approve
scripts. Terminology checks only know variants supplied by an editor. Bilingual
comparison is structural, not semantic. No schema migration, runtime
dependency, external API, or paid service was added.

See [Editorial and Technical Quality Control](architecture/editorial-quality-control.md).

## 9. Phase 6: Visual Planning and Asset Management

Introduce storyboards, scenes, diagrams, animation briefs, and an asset
registry. Track provenance, ownership, licenses, attribution requirements,
source files, and the relationship between visual assets and script claims.

**Status: completed in Phase 6 PR.**

- Added project-scoped visual asset metadata with optional source URI/local path and SHA-256.
- Recorded creator, rights holder, license, attribution, rights status, and notes.
- Added append-only rights-status audit events.
- Added storyboards from approved scripts, scenes tied to exact script sections, shot/animation briefs, narration cues, and ordering.
- Restricted scene-to-claim links to claims already cited by the linked script section.
- Added same-project asset attachment and readiness checks for missing assets, uncleared rights, and missing attribution.
- Added CLI, migration, tests, and architecture documentation.
- No media files are copied, downloaded, generated, rendered, or uploaded.

## 10. Phase 7: Audio and Narration

**Status: completed and merged in PR #44.**

- Create narration tracks only from currently approved immutable script revisions.
- Snapshot paragraph-level narration text and project/language pronunciation entries.
- Preserve revision, section, and paragraph ordering; edits to live scripts or dictionaries do not rewrite existing tracks.
- Maintain pronunciation dictionaries for English and Persian with IPA, respelling, or other notation.
- Require explicit human review for pronunciation entries that appear in a narration track; edits reset dictionary review.
- Estimate cue timing from configurable speaking rates, allow manual millisecond timing, and detect invalid or overlapping cues.
- Provide deterministic SRT and WebVTT export only after narration approval and readiness checks.
- Define a replaceable optional speech-synthesis adapter contract without bundling or invoking a provider.
- Add schema v15 migration, CLI commands, audit events, regression tests, and architecture documentation.

The initial timing is an estimate, not audio synchronization. Term matching is literal and does not infer pronunciation. No audio is generated or stored, and no paid service, API key, external provider, or new runtime dependency is required.

See [Audio and Narration](architecture/audio-and-narration.md).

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

1. Design a reproducible video-rendering manifest and local/open-source rendering adapter for Phase 8.
2. Define media synchronization, resource limits, and failure recovery before rendering.
3. Keep rendering optional and provider-independent.

## 16. Definition of done for future phases

A future phase is complete only when its scope and non-goals are documented,
acceptance criteria are testable, implementation is merged through a reviewed
PR, the relevant GitHub Actions matrix passes, and README/architecture
documentation matches the shipped behavior. A branch, draft PR, or green CI
run alone does not mean a feature is part of the released main branch.
