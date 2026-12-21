# Wanger Academy Engine: Development Roadmap

**Roadmap baseline:** 2026-12-21  
**Current schema:** v9  
**Planning rule:** one primary implementation PR per milestone; design and implementation status must be reported separately.

This roadmap is intentionally capability-based. A phase is complete only when its code/documentation is merged to `main`, required GitHub Actions checks pass, and the current-state document is updated.

## Completed foundation

| Milestone | Capability | Status |
|---|---|---|
| 1–4 | Project domain, SQLite foundation, migrations, project CLI, archive/restore history | Implemented |
| 5 | Research Management | Implemented, PR #5 |
| 6 | Claim Management | Implemented, PR #6 |
| 7 | Citation Management | Implemented, PR #7 |
| 8 | Document Revision & Versioning | Implemented, PR #8 |
| 9 | Evidence Passage Management | Implemented, PR #19 |
| 10 | Immutable Revision Evidence and Bibliography Snapshots | Implemented, PR #22 |
| 11 | Deterministic Revision Export Package | Implemented, design PR #25 and implementation PR #27 |

## Phase 0: Repository baseline and governance

**Status:** Phase 0 changes are complete on the phase-0 branch; PR #29 is the final review and merge gate.

- [x] Confirm the current main branch and schema baseline.
- [x] Confirm milestone merge history and the actual implemented capabilities.
- [x] Select Milestone 11 implementation PR #27; PR #25 is its merged design contract.
- [x] Close the superseded parallel implementation PR #26 with a clear duplicate/superseded explanation.
- [x] Close obsolete PR #1 and PR #4 after confirming their changes are already present or superseded on main.
- [x] Correct stale milestone status text and historical statements in architecture documents.
- [x] Publish the current architecture/capability baseline.
- [x] Publish the phased development roadmap.
- [x] Align contributor instructions with the required CI matrix and review/merge policy.
- [x] Update README links and feature-status wording.
- Required validation: the complete Ubuntu/Windows × Python 3.11/3.14 GitHub Actions matrix must pass on PR #29 before merge.

## Phase 1: Workflow Engine

**Goal:** turn the persisted five-stage project structure into an operable workflow.

Existing foundation: five ordered stage records and three status values are already part of the project model and persistence. Do not rebuild them. Add explicit use cases and CLI/API operations around the existing model.

Planned scope:
- Stage read/update operations with validated transitions.
- Rules for reopening or completing stages and any prerequisite policy.
- Stage event history with actor/source metadata where available.
- Task/checklist records associated with a stage.
- Blockers and dependencies between tasks/stages.
- Progress calculations with documented semantics.
- CLI commands and regression tests.

Design decisions required before implementation:
- Whether stage transitions are linear or allow parallel/reopened stages.
- Whether completing a stage requires all checklist items to be complete.
- Whether tasks need assignees in the single-user first release.
- How progress is calculated and whether it is weighted.

## Phase 2: Research Intake Pipeline

**Goal:** make research records easier to ingest while preserving provenance.

Planned scope:
- Import bibliographic records from structured files (for example BibTeX/RIS/CSL JSON) with validation and duplicate handling.
- Attach original source files as managed assets with stable IDs and checksums.
- Extract text/metadata through replaceable parsers.
- Track extraction status, parser version, and provenance.
- Connect extracted passages to existing claims/evidence without silently asserting correctness.
- Report evidence coverage and distinct-source coverage.

Explicitly defer web crawling, automatic source trust scores, and paid search services until separately approved.

## Phase 3: Documentary Outline and Script Development

**Goal:** turn research into a structured bilingual documentary script.

Planned scope:
- Documentary brief, intended audience, learning outcomes, and narrative angle.
- Outline, chapters, sections, scenes, and sequence ordering.
- Runtime and narration-word budgets.
- Script drafts and immutable script revisions.
- Sentence/paragraph-to-claim/evidence traceability where the data model can support it.
- Persian/English version relationships and translation review.
- Exportable script formats for downstream production.

Do not add an AI dependency to the core writing model. AI-assisted drafting, if later approved, must be an optional adapter and must preserve human review and evidence traceability.

## Phase 4: Editorial and Technical Quality Assurance

**Goal:** provide reproducible checks before a script enters production.

Planned scope:
- Missing or weak evidence coverage reports.
- Uncited factual statement review workflow.
- Citation and bibliography completeness checks.
- Numeric/unit consistency checks where deterministic.
- Technical review findings and resolution history.
- Language, terminology, and translation review.
- Editorial approval records tied to an immutable revision.

Automated checks must distinguish deterministic validation from human judgment. No numeric "truth score" should be invented.

## Phase 5: Asset and Storyboard Management

**Goal:** map the approved script to production-ready visual assets.

Planned scope:
- Asset catalogue with stable identity, file metadata, checksum, and version.
- Asset types for photographs, diagrams, maps, 3D models, clips, and audio.
- Source/license/attribution and usage-rights records.
- Storyboard scenes and shot lists linked to script sections.
- Asset-to-scene relationships and replacement history.
- Storage adapter boundary so local/free storage can be used initially and replaced later.

## Phase 6: Media Production Engine

**Goal:** produce reviewable audio/video outputs from approved scripts and assets.

Planned scope:
- Narration recording/import and voice-track alignment.
- Subtitle/transcript generation and editing.
- Image/diagram/animation production adapters.
- Timeline and edit-decision representation.
- Audio/video assembly, rendering profiles, and export validation.
- Reproducible production manifests and retryable jobs.

All media providers must be replaceable. The engine must not require a paid service to operate its core project/research/document functionality.

## Phase 7: Publishing Engine

**Goal:** prepare and publish approved videos with traceable outcomes.

Planned scope:
- Metadata and thumbnail packages.
- Platform adapter interface, initially YouTube if approved.
- OAuth/secret handling outside source control.
- Upload state, resumable/retryable publishing jobs, and failure records.
- Scheduled publication and final URL/video ID capture.
- Post-publication metadata and analytics import.

Publishing must require an explicit approval state. A successful render must never imply permission to publish.

## Phase 8: API and Dashboard

**Goal:** make the engine accessible beyond its local CLI.

Planned scope:
- Versioned API over application services.
- Web dashboard for projects, workflow, research, scripts, QA, and production.
- Authentication and authorization boundaries.
- Telegram integration as an optional client, not a second source of truth.
- User notifications and audit records.

Do not couple domain models to a specific web framework or messaging platform.

## Phase 9: Reliability and Scale

**Goal:** prepare the system for long-running production and multiple projects/users.

Planned scope:
- Durable job queue and idempotent workers.
- Retry/backoff, cancellation, and recovery semantics.
- Structured logs, metrics, tracing, and health checks.
- Backup/restore and retention policies.
- Storage lifecycle and integrity checks.
- Security review, dependency/update policy, and operational runbooks.
- Performance and concurrency testing.

## Cross-cutting engineering requirements

- Python standard-library-first core; no mandatory paid provider.
- Replaceable adapters for AI, retrieval, media, storage, and publishing.
- Immutable historical revisions and snapshots.
- Explicit provenance and rights tracking for externally sourced content.
- Schema migrations are sequential, transactional, and tested.
- Every milestone updates its design contract, current-state baseline, README, and tests.
- Full GitHub Actions matrix passes before merge.
- Keep one primary implementation PR per milestone and avoid parallel duplicate implementations.
