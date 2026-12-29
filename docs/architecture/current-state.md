# Wanger Academy Engine: Current Architecture and Capability Baseline

**Baseline date:** 2026-12-29  
**Baseline:** Phases 0–25 plus version 1.0.0rc1 hardening, merged to `main` via PR #71; not yet published as a release  
**Current database schema:** v22  
**Runtime:** Python 3.11+, SQLite, `pypdf`, `python-docx`, `tzdata`, and optional local eSpeak NG executable for TTS

This document is the authoritative snapshot of what exists in the repository. It distinguishes implemented behavior from planned product capabilities. A design document, open pull request, or roadmap item is not an implemented feature.

## 1. Product boundary

Wanger Academy Engine is the backend foundation for organizing bilingual architecture and civil-engineering documentary projects. The released `main` branch is a local Python application with a command-line interface and SQLite persistence. It includes an optional authenticated web workspace with teams and a local, manifest-driven video-rendering path. It is self-hosted on a single machine, not a managed cloud service.

The engine should remain modular and provider-independent. AI, research retrieval, media processing, storage, and publishing must be optional adapters rather than hidden requirements of the domain core.

## 2. Implemented capabilities on main

| Area | Implemented behavior | Boundary / not implied |
|---|---|---|
| Project management | Create, list, show, update, archive, restore projects; metadata, languages, target date | Workspace roles apply to the web API; the CLI has full local access |
| Pipeline foundation | Five ordered stages with validated transitions, stage notes, and guarded completion/reopening | No automatic external production actions or hosted workflow service |
| Research catalogue | Reusable source records, bibliographic metadata, DOI normalization, local search, project associations | No broad academic search, arbitrary page fetching, OCR, or source verification |
| Research intake | User-supplied DOI metadata from public Crossref/DataCite, URL reference registration, local PDF text extraction, provenance, and human metadata review | No arbitrary URL fetching, OCR, automatic claim extraction, or scientific verification |
| Content planning | Educational plans, audience assumptions, scope boundaries, learning objectives, ordered chapters, claim traceability, duration and evidence-coverage findings | No script generation, automated truth verdicts, or media production |
| Workflow engine | Stage-scoped tasks, dependencies, blockers, deterministic progress, validated transitions, and transactional audit history | No task ownership, notifications, or distributed execution |
| Script development | Outline-derived scripts plus optional provider-backed Persian/English narration generation from approved plans and supporting evidence; generation provenance and per-section human review | Generated prose is not verified or approved; remote providers may receive supplied plan/evidence content; no translation, fact-check, or publishing |
| Claim management | Reusable claims, project associations, source-linked evidence relationships | Recorded evidence is not a truth verdict or automatic fact-check |
| Evidence passages | Independently identified passages; supports/contradicts/contextualizes; multiple passages per source; summary counts | No automated evidence extraction or credibility scoring |
| Documents and citations | Documents, ordered sections, citations to claims, immutable revisions, web editing, PDF/image previews, managed uploads, binary version history, text extraction, optional OCR, project-scoped search, and technical text triage | No CAD geometry interpreter, automatic engineering validation, or legal review |
| Revisions | Immutable saved document revisions, stable revision IDs, comparison, historical section/citation/claim wording | No restore/branching workflow or editorial approval system |
| Revision snapshots | Immutable evidence-passage and bibliography snapshots; legacy-vs-complete marker | Only revision-scoped research evidence is snapshotted |
| Revision export | Deterministic offline package with Markdown, canonical JSON, SHA-256 manifest, atomic no-replace publication on supported Windows/Linux paths | Export is not media production or YouTube publishing |
| Visual planning and asset management | Storyboards from approved scripts; ordered scenes linked to script sections; scene-to-claim traceability; managed image/audio/video assets, file upload, SHA-256 integrity, rights/attribution, and readiness checks | No CAD geometry interpretation or automatic license interpretation; image generation is a separate optional adapter |
| Audio and narration | Immutable narration snapshots; Persian/English local eSpeak NG TTS; voice selection, speed and pitch presets; per-segment WAV generation and regeneration; measured segment-duration subtitle alignment; managed audio assets; deterministic SRT/WebVTT export after manual timing review | No neural voice acting, voice cloning, transcription, or word-level phoneme alignment |
| Video rendering | Canonical SHA-256 manifests and optional local FFmpeg rendering of existing images, diagrams, video clips, pre-rendered animations, one narration recording, and SRT subtitles to MP4 | Motion timelines, transitions, effects, and background music are optional; no remote downloads or publishing |
| YouTube release packaging | Phase 9 implemented on main via PR #49 | Offline packaging, guarded OAuth publishing, scheduling, thumbnails, captions, and safe reconciliation are available; live OAuth acceptance remains operator-opt-in |
| YouTube analytics | Phases 10–11 implemented on main via PRs #50 and #51 | Immutable daily and audience snapshots, normalized CSV import, read-only Analytics API v2 per-video fetch, traffic-source categories, sampled retention curves, weighted summaries, comparisons, and cautious diagnostics; live OAuth acceptance remains operator-opt-in |
| Editorial quality review | Deterministic, read-only checks over immutable revisions for evidence gaps, contradictions, traceability, repetition, supplied term variants, bilingual structure/claim parity, and approximate pacing | No truth verdict, source credibility score, semantic translation assessment, or automatic approval |
| Local web workspace | Bilingual FastAPI dashboard integrating project lifecycle, research intake, document editing/library, script development, quality review, storyboard, media, narration/TTS, settings, and render queue; account/session roles, managed files, backup/restore, durable single-host jobs, resource limits, logs, keyring-backed provider keys, and usage budgets | No production security certification or distributed multi-host execution |
| Production platform (Phase 25) | Browser workflow from research to finished video: evidence coverage, planning, script editing with AI drafts and review, narration controls, media uploads with rights expiry, storyboard builder, multi-track timeline editor, repurposing, publishing center for nine destinations, five-tier plans, account recovery, embedded worker; see [production-platform.md](production-platform.md) | No platform or cloud AI provider has been accepted live in this repository; no payments or multi-host execution |
| Operation (1.0 candidate) | Verified full backups with media, optional encryption and schedule, restore at the next start; self-repairing start scripts and `doctor`; SMTP email; optional malware scanner; readiness, metrics, and diagnostics | Mail server and scanner come from the operator; no independent security certification |
| Quality automation | Four-environment Ubuntu/Windows × Python 3.11/3.14 Ruff and pytest matrix; real-media web integration; Chromium production/editor/upgrade workflow; Windows and macOS installation workflows; package build, installed-wheel smoke test, and dependency audit | The recorded macOS installation job was cancelled and is being retried; owner-device/live-service acceptance is separate. No automated scientific fact-checking or grammar correction |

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
- `youtube_analytics.py`, `youtube_analytics_cli.py`, `youtube_audience.py`: explicit CSV/API ingestion, immutable daily and audience snapshots, traffic-source and retention reports, weighted summaries, period comparison, and cautious diagnostics. See [Audience Analytics](youtube-audience-analytics.md).
- `revision_export.py`: deterministic serialization, checksums, staging, and safe package publication.
- `cli.py` and `__main__.py`: command-line entry point and project/research commands.
- `tests/`: domain, repository, service, migration, CLI, revision, and export regression coverage.

The current layering is adequate for the next milestones. Do not perform a broad rewrite without a concrete defect or a demonstrated boundary problem.

## 4. Persistence and compatibility

- Current schema version: **22**.
- Migration v19 → v20 records TTS-derived subtitle timing separately from manual timing. Migration v20 → v21 adds workspaces, memberships, invitations, comments, approvals, and activity, and backfills existing projects.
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

- Arbitrary URL fetching/scraping, automatic PDF downloading, and source authenticity checks. Smart Research queries supported scholarly metadata providers only.
- Automated scientific verification, source credibility scoring, semantic translation assessment, translation, and grammar correction. AI output is advisory.
- Task assignment, live co-editing, and distributed multi-host workers.
- CAD geometry interpretation, structural calculation, and engineering-compliance checks.
- License interpretation, automated rights verification, and stock-media providers.
- Neural voice acting, voice cloning, transcription, and word-level alignment.
- AI video generation, keyframed animation, masks, and green screen.
- YouTube Reporting API bulk ingestion, detailed referrers, geography/demographic/device reports, revenue, thumbnail experiments, and automatic content optimization.
- Live acceptance of the publishing connections with real accounts; they are tested against simulated servers only.
- Paid prices, payment collection, invoices, taxes, renewals, and refunds.
- MFA, automatic copying of backups to another machine, and Telegram integration.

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

Phase 6 adds project-scoped visual asset metadata and script-linked storyboards. Phase 15 adds managed document uploads and binary versioning, PDF/image preview, text extraction, optional OCR, project-scoped search, and text-based engineering triage. Visual assets can be registered from managed files; SHA-256 integrity and rights status are recorded. Rights clearance remains a human-entered state, not legal certification. Technical triage does not parse CAD geometry or validate engineering calculations. See [visual-planning-asset-management.md](visual-planning-asset-management.md) and [document-management.md](document-management.md).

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
Optional AI narration drafts arrived in Phase 12 and advisory AI review in
Phase 22. Translation and automated scientific verification remain
unimplemented.


## Audio and narration

Phase 7 is implemented on `main` by PR #44. Narration tracks are created only
from approved immutable script revisions and preserve paragraph text plus the
project pronunciation dictionary as snapshots. Pronunciation matches remain
literal and human-reviewed.

Phase 16 adds an offline eSpeak NG provider for Persian and English, live local
voice discovery, speed control, neutral/warm/energetic pitch presets, segment
WAV generation, full-track assembly, managed storage, authenticated playback,
and selected-segment regeneration. Subtitle cues are aligned to measured WAV
segment durations. TTS timing is explicitly marked as machine-generated and
blocks approval until an editor manually confirms the cue timings. Generated
audio assets start with pending usage rights. The local eSpeak NG executable
must be installed on the host. See [Audio and Narration](audio-and-narration.md).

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
media, interpret animation briefs, download remote assets, or publish. Motion,
transitions, effects, and music come from an optional Phase 18 timeline. Output is reproducible from its manifest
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
outside scope. Release-candidate CI on commit `7df8e8ef7b8f3dbc3153c96639e8647f75cd4750` collected 851 tests per quality-matrix leg: Ubuntu/Python 3.11 and 3.14 each passed 826 with 25 skipped; Windows/Python 3.11 and 3.14 each passed 823 with 28 skipped. Real-media web integration passed 846 with 5 skipped. The browser workflow, Windows installation/backup-restore workflow, and package/dependency-audit job passed. The macOS installation job was cancelled, so the run was not fully green; a targeted retry is required. The dependency audit found no known vulnerabilities in audited installed dependencies; the unpublished project itself was skipped by pip-audit. See
[youtube-analytics.md](youtube-analytics.md).


## 12.5–16. Web, document, and audio implementation status

The following phases are merged to `main`:

- **Phase 12.5 / PR #53:** bilingual local web application and dashboard.
- **Phase 13 / PR #54:** account/session foundation, workspace roles, managed
  file storage, backup/restore, durable single-host queue and render worker,
  resource limits, rotating logs, keyring-backed provider keys, and usage
  budgets.
- **Phase 14 / PR #56:** integrated project workspace APIs and UI for plans,
  documents, scripts, storyboards, assets, narration, settings, and rendering;
  incomplete publishing/reporting destinations were removed rather than shown
  as working features.
- **Phase 15 / PR #58:** managed document library, PDF/image previews, text
  extraction, optional Tesseract OCR, document search, immutable binary
  versions, and first-pass technical text analysis.
- **Phase 16 / PR #59:** offline bilingual eSpeak NG TTS, voice selection,
  speed/pitch controls, WAV generation, measured segment timing, full-track
  playback, and selected-segment regeneration.

**Phase 16 schema:** v20. Phase 16 adds a data-preserving v19-to-v20
migration that records TTS-derived subtitle timing separately from manually
reviewed timing. TTS timing must be manually confirmed before narration approval
or render-manifest creation.

This is a local single-host product baseline, not a production security
certification. Deployment still requires installation of eSpeak NG for speech
generation, restore drills, host-level controls, TLS/reverse-proxy validation,
persistent keyring/secrets, monitoring, and security review.

## 13. Phases 17–24 and web completion

Phases 17–24 are merged to `main` (PRs #60–#67): visual generation, motion
graphics, the editing studio, team workspaces, templates, advanced AI,
multi-platform distribution, and product economics. Their contracts are linked
from the [roadmap](../ROADMAP.md).

The Phase 14 completion work (PR #68) closes the remaining web-workspace gaps:

- `release_workspace.py` builds and verifies project-scoped YouTube packages in
  managed storage; the web workspace also shows local upload state.
- Project analytics can be imported, inspected, and compared in the browser.
- Queued renders can be cancelled, which releases their render-minute
  reservation. Running renders are not interrupted.
- Rendering resolves managed relative paths (used by generated visuals) and
  decrypts encrypted managed inputs into a private temporary directory.
