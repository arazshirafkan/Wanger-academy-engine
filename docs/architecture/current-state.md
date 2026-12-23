# Wanger Academy Engine: Current Architecture and Capability Baseline

**Baseline date:** 2026-12-23  
**Default branch baseline:** `main` after Phase 13 runtime infrastructure and user security  
**Current database schema:** v19  
**Runtime:** Python 3.11+, SQLite, `pypdf`, and `tzdata` for portable IANA timezone support

This document is the authoritative snapshot of what exists in the repository. It distinguishes implemented behavior from planned product capabilities. A design document, open pull request, or roadmap item is not an implemented feature.

## 1. Product boundary

Wanger Academy Engine is the backend foundation for organizing bilingual architecture and civil-engineering documentary projects. The released `main` branch is a local Python application with a command-line interface and SQLite persistence. It includes a local, manifest-driven video-rendering path, but it is not an end-to-end automated or hosted multi-user production platform.

The engine should remain modular and provider-independent. AI, research retrieval, media processing, storage, and publishing must be optional adapters rather than hidden requirements of the domain core.

## 2. Implemented capabilities on main

| Area | Implemented behavior | Boundary / not implied |
|---|---|---|
| Project management | Create, list, show, update, archive, restore projects; metadata, languages, target date | No multi-user permissions or hosted workspace |
| Pipeline foundation | Five ordered stages with validated transitions, stage notes, and guarded completion/reopening | No automatic external production actions or hosted workflow service |
| Research catalogue | Reusable source records, bibliographic metadata, DOI normalization, local search, project associations | No broad academic search, arbitrary page fetching, OCR, or source verification |
| Research intake | User-supplied DOI metadata from public Crossref/DataCite, URL reference registration, local PDF text extraction, provenance, and human metadata review | No arbitrary URL fetching, OCR, automatic claim extraction, or scientific verification |
| Content planning | Educational plans, audience assumptions, scope boundaries, learning objectives, ordered chapters, claim traceability, duration and evidence-coverage findings | No script generation, automated truth verdicts, or media production |
| Workflow engine | Stage-scoped tasks, dependencies, blockers, deterministic progress, validated transitions, and transactional audit history | Local single-user only; no task ownership, notifications, hosted dashboard, or distributed execution |
| Script development | Outline-derived scripts plus optional provider-backed Persian/English narration generation from approved plans and supporting evidence; generation provenance and per-section human review | Generated prose is not verified or approved; remote providers may receive supplied plan/evidence content; no translation, fact-check, or publishing |
| Claim management | Reusable claims, project associations, source-linked evidence relationships | Recorded evidence is not a truth verdict or automatic fact-check |
| Evidence passages | Independently identified passages; supports/contradicts/contextualizes; multiple passages per source; summary counts | No automated evidence extraction or credibility scoring |
| Documents and citations | Documents, ordered sections, citations to claims, bibliography derivation, structural validation | No rich editor, inline character anchors, citation-style rendering, or automatic writing |
| Revisions | Immutable saved document revisions, stable revision IDs, comparison, historical section/citation/claim wording | No restore/branching workflow or editorial approval system |
| Revision snapshots | Immutable evidence-passage and bibliography snapshots; legacy-vs-complete marker | Only revision-scoped research evidence is snapshotted |
| Revision export | Deterministic offline package with Markdown, canonical JSON, SHA-256 manifest, atomic no-replace publication on supported Windows/Linux paths | Export is not media production or YouTube publishing |
| Visual planning and asset management | Storyboards from approved scripts; ordered scenes linked to script sections; scene-to-claim traceability; project-scoped asset metadata, rights/attribution, and readiness checks | No file ingestion, license interpretation, media generation, or publishing |
| Audio and narration | Narration tracks snapshotted from approved immutable script revisions; paragraph-level segments; project/language pronunciation dictionaries with human review; estimated and manually editable cue timing; deterministic SRT/WebVTT export after approval | No audio generation/storage, transcription, waveform synchronization, automatic pronunciation inference, or bundled TTS provider |
| Video rendering | Canonical SHA-256 manifests and optional local FFmpeg rendering of existing images, diagrams, video clips, pre-rendered animations, one narration recording, and SRT subtitles to MP4 | No generated media, motion graphics/transitions, music/effects, remote downloads, or publishing |\n| YouTube release packaging | Phase 9 implemented on main via PR #49 | Offline packaging, guarded OAuth publishing, scheduling, thumbnails, captions, and safe reconciliation are available; live OAuth acceptance remains operator-opt-in |
| YouTube analytics | Phases 10–11 implemented on main via PRs #50 and #51 | Immutable daily and audience snapshots, normalized CSV import, read-only Analytics API v2 per-video fetch, traffic-source categories, sampled retention curves, weighted summaries, comparisons, and cautious diagnostics; live OAuth acceptance remains operator-opt-in |
| Editorial quality review | Deterministic, read-only checks over immutable revisions for evidence gaps, contradictions, traceability, repetition, supplied term variants, bilingual structure/claim parity, and approximate pacing | No truth verdict, source credibility score, semantic translation assessment, or automatic approval |
| Local web workspace | Optional bilingual FastAPI application with dashboard, project lifecycle, workflow and research-source views; account bootstrap/login/logout, server-side workspace roles, managed file primitives, backup/restore, durable single-host job queue, render worker, resource limits, rotating logs, keyring-backed provider keys, and usage budgets | Script/storyboard/media/publishing/reporting screens remain incomplete; no production security certification or distributed multi-host execution |\n| Quality automation | Ruff lint/format and pytest in GitHub Actions | No automated scientific fact-checking or grammar correction |

### Revision export package

Milestone 11 is implemented on `main` by PRs #25 and #27. The format is version 1 and was introduced without a schema migration at v9. It exports a persisted immutable revision and its snapshots; it does not read mutable live catalogue data to reconstruct history. The design contract is in [revision-export-package.md](revision-export-package.md).

## 3. Architecture and module boundaries

- `models.py`: project, project status, five-stage pipeline records, and core domain validation.
- `storage.py`: SQLite connections, schema versioning, sequential migrations, and database initialization.
- `workflow.py` and `workflow_cli.py`: task and blocker domain records, transition policies, SQLite workflow persistence, progress calculations, audit history, and CLI commands.
- `repositories.py`: project and research-source persistence.
- `services.py`: project and research use cases.
- `research_intake_models.py`, `research_intake_repositories.py`, `research_intake_services.py`, `research_intake_cli.py`: DOI/URL/PDF intake, provenance, review, and local artifact handling.
- `claim_models.py`, `claim_repositories.py`, `claim_services.py`, `claim_cli.py`: claim and evidence-passage domain, persistence, use cases, and commands.
- `citation_models.py`, `citation_repositories.py`, `citation_services.py`, `citation_cli.py`: documents, sections, citations, revisions, and immutable snapshot reads.
- `planning_models.py`, `planning_repositories.py`, `planning_services.py`, `planning_cli.py`: educational plan domain, persistence, readiness reporting, and commands.
- `script_models.py`, `script_repositories.py`, `script_services.py`, `script_cli.py`: plan-backed script identity, document creation, citations, lifecycle, event history, optional AI narration generation, and per-section human review. `script_generation.py`, `script_generation_repositories.py`, and `script_providers.py` implement generation, provenance, and replaceable provider adapters.
- `quality_models.py`, `quality_services.py`, `quality_cli.py`: deterministic editorial review over immutable revisions, evidence traceability, repetition, editor-supplied term variants, bilingual structure comparison, and pacing estimates.
- `narration_models.py`, `narration_repositories.py`, `narration_services.py`, `narration_cli.py`, `narration_providers.py`: immutable narration snapshots, pronunciation review, subtitle timing/export, and an optional speech-synthesis adapter contract.
- `rendering.py`, `render_cli.py`: validated render-manifest creation, source hashing, resource-bounded local FFmpeg execution, and CLI commands.
- `youtube_analytics.py`, `youtube_analytics_cli.py`, `youtube_audience.py`: explicit CSV/API ingestion, immutable daily and audience snapshots, traffic-source and retention reports, weighted summaries, period comparison, and cautious diagnostics. See [Audience Analytics](youtube-audience-analytics.md). See [Audience Analytics](youtube-audience-analytics.md).
- `revision_export.py`: deterministic serialization, checksums, staging, and safe package publication.
- `cli.py` and `__main__.py`: command-line entry point and project/research commands.
- `tests/`: domain, repository, service, migration, CLI, revision, and export regression coverage.

The current layering is adequate for the next milestones. Do not perform a broad rewrite without a concrete defect or a demonstrated boundary problem.

## 4. Persistence and compatibility

- Current schema version: **19**.
- Migration v13 → v14 adds visual asset, storyboard, scene, scene-asset, scene-claim, and rights audit tables without rewriting existing records.
- Migration v14 → v15 adds narration tracks, segments, pronunciation snapshots, and append-only narration events without rewriting existing records.
- Migration v16 → v17 adds immutable daily YouTube analytics snapshots and metric rows. Migration v17 → v18 adds immutable traffic-source and audience-retention snapshots. Migration v18 → v19 adds immutable AI-generation provenance and per-section review records. Neither migration rewrites existing project, research, evidence, document, or revision records.
- Phase 8 adds no schema migration; render manifests are standalone canonical JSON files.
- Migration v12 → v13 adds script draft/plan/document associations and append-only lifecycle events without rewriting existing records.
- Migration v10 → v11 adds content plans, learning objectives, ordered chapters, and chapter-to-claim relationships without rewriting existing records.
- Migration v11 → v12 adds workflow tasks, dependencies, blockers, and events without rewriting existing projects, content plans, research, evidence, documents, or revisions.
- Migration v9 → v10 adds `research_intakes` provenance and review records; it does not rewrite existing project, source, claim, evidence, document, or revision data.
- PDF files and extracted text are stored as SHA-256 content-addressed local artifacts under `research-intake/` beside the selected database; the database stores relative artifact paths.
- Migrations are sequential and transactional.
- Project archive state is represented by `archived_at`; archive history is recorded separately.
- Evidence and bibliography snapshots are revision-owned historical records, not foreign-key views into mutable source or evidence tables.
- Revision export introduces no schema migration and no mandatory runtime dependency.
- Existing revision snapshot version 0 means historical evidence/bibliography was unavailable; version 1 means a complete snapshot, even when its arrays are empty.

## 5. Validation contract

GitHub Actions is the required merge gate:

| Operating system | Python |
|---|---|
| Ubuntu | 3.11 |
| Ubuntu | 3.14 |
| Windows | 3.11 |
| Windows | 3.14 |

Each matrix job installs the project and development tools, runs `ruff check .`, `ruff format --check .`, and the full `pytest` suite. A passing result in one environment is not a substitute for the full matrix.

## 6. Explicitly not implemented

- Broad automated web/academic source discovery, arbitrary URL fetching/scraping, PDF downloading, OCR, and source authenticity checks. User-supplied DOI metadata lookup and local PDF text extraction are implemented.
- AI-assisted research, claim generation, script writing, translation, or fact-checking.
- Multi-user workflow ownership, assignments, notifications, hosted progress dashboards, and distributed workflow execution. Local stage/task orchestration, dependencies, blockers, progress, and audit events are implemented.
- Scene/shot planning, narration budgeting, and synchronized Persian/English scripts. Structured educational plans, chapter ordering, target duration, and claim-to-chapter traceability are implemented.
- Automated scientific verification, source credibility scoring, semantic translation assessment, AI editorial review, and grammar correction. Deterministic revision-based editorial checks are implemented.
- Media file ingestion, file copying/storage, asset binary versioning, license interpretation, automated rights verification, and stock-provider integration.
- Voice synthesis/transcription, image/animation generation, motion graphics, transitions, music/effects, and graphical editing. Local MP4 rendering from existing approved assets is implemented in Phase 8.
- YouTube Reporting API bulk-report ingestion, detailed traffic-source referrers, geography/demographic/device reports, revenue reports, thumbnail experiments, and automatic content optimization. Phase 11 includes top-level traffic-source categories and the official sampled per-video retention report.
- Hosted API, web dashboard, user authentication, multi-user permissions, and Telegram integration.
- Production job queues, distributed processing, observability, and operational backup/restore tooling.

## 7. Editorial quality review

Phase 5 reviews immutable document revisions without mutating their text,
citations, evidence, or bibliography. It flags empty sections, cited claims
without evidence, contradicting or non-supporting passages, missing citation
locators/evidence locations, bibliography gaps, unreferenced populated sections,
repetition, duplicate titles, and editor-supplied terminology variants. It reports
word count and approximate narration duration and can compare bilingual revision
structure and claim-citation coverage. These are review signals only; they do
not prove truth or translation quality. See
[editorial-quality-control.md](editorial-quality-control.md).

## 8. Visual planning and asset management

Phase 6 adds project-scoped visual asset metadata and script-linked storyboards. A storyboard can only be created from an approved script. Every scene belongs to a section in that script document. Scene-to-claim links are constrained to claims already cited by the linked section. Assets must belong to the same project. Rights status changes are audited append-only. Readiness reports missing scene assets, uncleared rights, and missing attribution. No asset bytes are copied, fetched, generated, rendered, or published. See [visual-planning-asset-management.md](visual-planning-asset-management.md).

## 9. Change policy

When a capability is added, update this baseline and the relevant milestone contract in the same pull request. Mark it implemented only after the code is on `main` and the required CI matrix has passed.


## Script development baseline

Phase 4 creates script working documents only from approved Persian (fa) or
English (en) plans. It creates an empty editable section for each ordered chapter and carries each
chapter-linked claim into a citation; planning summaries are not narration. The
script record binds the source plan to the resulting document, tracks editorial
status, and records append-only status events.

The initial transfer is deterministic and offline (outline-v1). Existing
document revisions freeze the script, citations, evidence passages, and
bibliography. Approval requires non-empty sections and evidence passages for
all cited claims. This is an evidence-presence check, not a truth verdict.
Finished narration generation, translation, AI integration, and automated
editorial/scientific review remain unimplemented.


## Audio and narration

Phase 7 is implemented on `main` by PR #44. Narration tracks are
created only from currently approved immutable script revisions. They preserve
paragraph text and the matching project pronunciation dictionary as snapshots.
Pronunciation matches are literal and human-reviewed. Timing begins as an
explicit estimate and can be manually adjusted; readiness detects invalid and
overlapping ranges. Approved tracks can export deterministic SRT and WebVTT.

A replaceable speech-synthesis adapter protocol is defined, but no provider is
bundled or called. No audio is generated or stored. See
[Audio and Narration](audio-and-narration.md).


## 10. Video rendering

Phase 8 adds canonical SHA-256 render manifests and an optional local FFmpeg
adapter. A plan binds an approved storyboard to an approved narration track
from the exact same script document and project, and to one rights-cleared
local narration audio asset. Every narration cue must be manually timed,
contiguous, and start at zero. Every narration section must be represented by
one or more scenes, and each scene must have exactly one primary local image,
diagram, or video asset. Asset bytes are checked against computed and registered
hashes; license attribution and file/resource limits are enforced.

The manifest captures immutable source identifiers, scene timing and order,
absolute local input paths, hashes, sizes, SRT content, encoding profile, and
output path. Execution verifies the manifest and inputs before invoking
FFmpeg without a shell, with a timeout and thread cap. It never overwrites an
existing output and removes partial output on failure. FFmpeg is an optional
system executable and is not a Python runtime dependency.

The adapter produces H.264/AAC MP4 with SRT subtitles. It does not generate
media, interpret animation briefs, add motion graphics/transitions/music/effects,
download remote assets, or publish. Output is reproducible from its manifest
and inputs, but not promised bit-identical across different FFmpeg/codec builds.
See [video-rendering.md](video-rendering.md).



## 11. YouTube release packaging and publishing

Phase 9 is implemented on `main` via PR #49. It adds deterministic offline
release packages with metadata, MP4, thumbnail, subtitle, render-manifest,
SHA-256, provenance, and review validation. The optional Google OAuth uploader
uses OS-keyring token/session storage, SQLite upload state, resumable transfer,
bounded quota-aware retries, exact release-marker reconciliation, approval
gates, private-by-default publishing, private scheduling, custom thumbnails,
and opt-in caption upload. Live publishing remains operator-opt-in and was
not exercised by CI. See
[youtube-packaging-publishing.md](youtube-packaging-publishing.md).

## 12. YouTube analytics and improvement

Phase 10 is implemented on `main` via PR #50. Schema v17 adds immutable
analytics snapshots and daily per-video metrics with canonical SHA-256
verification and actual returned-date coverage. The CLI supports normalized
daily CSV import, read-only YouTube Analytics API v2 fetch, listing, reporting,
and equal-length period comparisons for a single video or channel-wide CSV
scope. OAuth requests only `yt-analytics.readonly` and `youtube.readonly`;
credentials are stored in the OS keyring. Summaries use view-weighted averages
and impression-weighted CTR where supplied. Comparisons expose absolute and
percentage changes and warn about incomplete returned-date coverage.

Deterministic diagnostics provide cautious prompts for reviewing title/
thumbnail clarity, opening/pacing, or distribution. They never make automatic
content changes and cannot override factual accuracy, evidence standards,
rights clearance, or human editorial approval. YouTube Analytics data is
delayed and daily boundaries follow Pacific time. The targeted API adapter is
per-video; bulk Reporting API ingestion, traffic-source/demographic reports,
granular audience-retention curves, revenue, and automated optimization remain
outside scope. CI passed on Ubuntu/Windows × Python 3.11/3.14 with 519 passed
and 2 opt-in live tests skipped per matrix leg. See
[youtube-analytics.md](youtube-analytics.md).


## Phase 12.5 / Phase 13 development branches

The current web/runtime development stack is not part of main until its PRs are
reviewed, merged, and the required CI matrix passes.

- PR #53 adds the optional local bilingual web application. Its current branch
  still does not complete all script, storyboard, media, publishing, and
  reporting screens.
- PR #54 builds on PR #53 and introduces the first runtime infrastructure
  increment: account/session authentication, workspace roles, managed file
  storage, optional encrypted file storage, database backup/restore, a
  single-host SQLite job queue and render worker, resource limits, rotating
  redacted logs, keyring-backed API key management, and guarded hosted binding.
- These branches use a separate operational database for identity and jobs;
  the documentary domain schema remains v19.
- Production hardening still requires restore drills, host-level resource and
  network controls, keyring/secret provisioning, TLS/reverse-proxy validation,
  and a complete security review. MFA, password recovery, project-level
  multi-tenancy, distributed queues, and automated encrypted off-site backup
  are not implemented.


## 12.5 and 13. Web/runtime implementation status

PR #53 (Phase 12.5) and PR #54 (Phase 13) are merged to `main` on 2026-12-23. The initial web dashboard, project lifecycle, workflow and research-source views are implemented. The web interface still contains placeholder destinations for script, storyboard, media, publishing, and reporting workflows; these are not represented as complete.

Phase 13 provides a first runtime baseline: identity and sessions in a separate operational database, workspace roles, managed file APIs, SQLite backup/restore, a durable single-host job queue and render worker, resource limits, rotating logs, keyring-backed provider key handling, usage budgets, and explicit guarded remote binding. Its PR head passed the reported CI workflow before merge. This is not a production security certification. Restore drills, host-level controls, TLS/reverse-proxy validation, persistent keyring/secrets, monitoring, and security review remain deployment requirements.

## 14. Phase 14 readiness

The next implementation milestone is specified in [Phase 14 Web Workspace Integration](../superpowers/specs/2026-12-23-phase-14-web-workspace-integration.md). Its purpose is to connect every advertised workspace screen to real domain services, enforce route-level and project-level authorization, finish media/render/release/reporting workflows, and complete localization/accessibility/responsive acceptance. No broad rewrite or schema migration is assumed.


## 14. Web product integration implementation branch

The Phase 14 implementation branch connects the existing document, script, quality, storyboard, media, narration, research-intake, settings, and render-queue services to authenticated web APIs. The web workspace aggregates per-project plans, documents, scripts, storyboards, media assets, and narration tracks. Document editing uses the citation service; revisions remain immutable; quality findings are read-only. Script and narration lifecycle changes are delegated to their domain services, so approval gates remain active.

Managed media registration accepts either a source URI or a file already stored in the managed file root. Local file paths are resolved only through that root and hashed before registration. Rights clearance remains a human-entered state, not legal certification. Render enqueue accepts only a JSON manifest already inside managed storage and places a durable render job in the existing single-host queue. A separate worker process must be running; queue submission is not render completion.

This is implementation-branch behavior, not yet a released main-branch baseline. Test and CI results must be recorded before merging.
