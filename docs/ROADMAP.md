# Wanger Academy Engine Roadmap

**Roadmap status:** Phases 0–25 merged to main; version 1.0 release candidate in review  
**Current schema:** v22  
**Current implementation baseline:** main after Phase 25 production platform  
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
| Smart research | OpenAlex/Crossref discovery, bilingual query expansion, controlled PDF acquisition, page-addressable candidate evidence, contradiction review, source recommendations |
| Content planning | Audience assumptions, scope boundaries, learning objectives, ordered chapters, claim links, duration and evidence-coverage report |
| Claims | Reusable factual/technical claims and evidence relationships |
| Evidence passages | Multiple individually identified passages per claim/source relationship |
| Documents | Documents, ordered sections, plain-text body, citations, bibliography, structural validation |
| Revisions | Immutable revision snapshots and deterministic structural comparison |
| Revision evidence | Schema-v9 snapshots of evidence passages and bibliographic metadata |
| Revision export | Offline `document.md`, `revision.json`, and SHA-256 `manifest.json` package |
| Script development | Offline outline-derived drafts from approved bilingual plans; chapter order becomes empty editable sections and linked claims become citations |
| Editorial quality review | Deterministic checks over immutable revisions for evidence gaps, contradictions, traceability, repetition, editor-supplied term variants, bilingual structure/claim parity, and approximate pacing |
| Quality gates | pytest, Ruff lint/format, GitHub Actions on Python 3.11 and 3.14; M11 also covers Ubuntu and Windows |
| Visual planning and asset management | Script-linked storyboards, scene-to-claim traceability, project-scoped asset metadata, rights and attribution readiness |
| Audio and narration | Immutable narration snapshots, pronunciation review, offline bilingual TTS, per-segment regeneration, measured cue timing, SRT/WebVTT export |
| Video rendering | Canonical render manifests and optional local FFmpeg MP4 rendering from approved assets |
| YouTube release packaging | Deterministic release packages and optional guarded OAuth publishing, scheduling, thumbnails, captions, and safe reconciliation |
| YouTube analytics | Immutable analytics snapshots, normalized CSV import, read-only Analytics API v2 per-video fetch, weighted summaries, comparisons, and cautious diagnostics |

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

## 4. Phase 1: Smart Research Engine

**Status: completed (Smart Research Engine v1).**

The existing Research Intake implementation is the foundation, not the complete
definition of this phase. Phase 1 expands it into a reproducible research
workflow covering:

- Automated scholarly and academic discovery through replaceable public
  providers, beginning with OpenAlex and Crossref.
- Provider-isolated search, query variants, deterministic ranking, deduplication,
  and persisted search provenance.
- Permitted full-text acquisition with strict SSRF, redirect, DNS/IP, content
  type, size, timeout, and licensing safeguards; no paywall circumvention.
- Local PDF extraction with page-level provenance and immutable content hashes.
- Candidate factual/technical claim extraction linked to exact source passages.
- Potential contradiction detection for negation and numeric claims, including
  normalization of common SI length, pressure, force, mass, and percentage
  units plus overlapping numeric ranges. Date, population, and domain-scope
  interpretation remain explicit limitations rather than inferred facts.
- Complementary-source recommendations tied to identified evidence gaps.
- Human review of imported sources, candidate claims, conflict flags, and
  recommendations before downstream editorial use.

Implemented in the Phase 1 release:

- OpenAlex/Crossref discovery with Persian-English query expansion, provider
  isolation, deterministic ranking, deduplication, and immutable search history.
- Transparent metadata-completeness signals; these are not peer-review or
  scientific-validity scores.
- User-confirmed PDF acquisition from a strict host allowlist with HTTPS,
  DNS/IP pinning, redirect denial, content-type, size, timeout, and header
  safeguards. Licensing is not independently certified and paywalls are not
  bypassed.
- Persian/English candidate extraction with exact page offsets, extraction
  version, and a rationale explaining the rule-based heuristic.
- Cross-source polarity and normalized numeric-range conflict candidates,
  including common SI/Persian units.
- Evidence-gap recommendations with concrete scholarly source results.
- Human review, candidate/conflict/recommendation inspection, and auditable
  promotion into the existing canonical claim/evidence model.
- Schema v16 migration, CLI, documentation, and regression/security tests.

The current DOI metadata intake, URL registration without automatic fetching,
local PDF extraction, SHA-256 provenance, and intake review remain in place and
must be reused rather than duplicated. Existing claims/evidence/citation
entities remain the downstream source of truth.

This phase does not make automated scientific-verification claims. Extracted
claims are candidates; conflict flags are review leads; source scores are
transparent heuristics. OCR, figures, tables, equations, and engineering
drawing extraction must remain explicitly unsupported until separately tested.

Architecture and acceptance criteria:
[Smart Research Engine design](superpowers/specs/2026-12-23-smart-research-design.md).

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

The first implementation connects approved plans to the existing editable
document system. It creates a script document only from an approved fa or en
plan, creates ordered editable sections without copying planning summaries into narration,
and carries chapter-linked claims into document citations. It reuses immutable
revisions, evidence snapshots, bibliography, and offline export. Draft, review,
and approval states have append-only event history. Approval requires non-empty sections, at least one linked claim per section,
and evidence passages for cited claims. Editing a reviewed or approved script
resets its status to draft and records an audit event. The initial outline-v1 transfer
is deterministic and offline, with no AI provider, network request, API key, or
new runtime dependency. This is a traceable working scaffold, not finished
narration. Future AI providers must remain optional and record only real
provider/model/prompt metadata.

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

**Status: completed and merged in PR #45.**

- Build a canonical SHA-256 render manifest from an approved storyboard, an
  approved narration track bound to the exact script document, and one
  project-owned narration audio asset.
- Require manually reviewed, contiguous narration cue timings starting at
  zero; reject estimates and mismatched project, script, document, or language.
- Require complete narration-section coverage and exactly one primary local
  image, diagram, video clip, or pre-rendered animation asset per scene.
- Verify human-cleared rights, required attribution, local file existence,
  non-empty inputs, declared SHA-256 values, and bounded media sizes.
- Record absolute input paths, computed SHA-256 hashes, scene durations,
  narration audio, exact generated SRT content, encoding profile, output path,
  and a manifest SHA-256.
- Execute the manifest with optional local FFmpeg using H.264/AAC MP4 output,
  bounded dimensions/frame rate, timeout and thread controls, no shell,
  no interactive input, atomic no-replace output publication, and partial-output cleanup.
- Keep FFmpeg optional and outside Python runtime dependencies. The manifest
  builder and test suite do not require FFmpeg to be installed.
- Add CLI commands, regression tests, README examples, and architecture docs.

The initial adapter renders existing local still images, diagrams, and video
clips and pre-rendered animations with one existing narration recording and SRT subtitles. It does not
generate imagery, interpret animation briefs, create motion graphics or
transitions, synthesize speech, add music/effects, download remote media, or
publish. The manifest is reproducible; bit-identical output across different
FFmpeg/codec builds is not promised.

See [Video Rendering](architecture/video-rendering.md).

## 12. Phase 9: YouTube Packaging and Publishing

**Status: implemented and merged to main via PR #49.**

The offline package builder validates metadata, render-manifest integrity, MP4 signatures, and UTF-8 SRT/WebVTT cue structure; it hashes release assets, records provenance, and emits a private-by-default review package. The optional Google OAuth uploader uses OS-keyring token/session storage, SQLite upload state, resumable chunks, explicit approval, bounded quota-aware retries, exact release-marker reconciliation, private-only timezone-aware scheduling, custom thumbnails, and opt-in caption upload. The Linux/Windows × Python 3.11/3.14 CI matrix passes Ruff and 495 tests (one opt-in live test skipped). An opt-in private-only live smoke test is available but has not been run because it requires the operator's Google OAuth client and channel. If automatic reconciliation cannot verify one exact marker in the 500 most recent uploads, duplicate creation is blocked and manual review is required.

## 13. Phase 10: Analytics and Improvement

**Status: completed and merged to `main` via PR #50.**

The first analytics release adds two explicit ingestion paths: normalized UTF-8
daily CSV import and optional read-only YouTube Analytics API v2 fetch for one
video over a bounded date range. OAuth requests only `yt-analytics.readonly`
and `youtube.readonly`; no upload, channel-management, or monetization scope
is requested.

Schema v17 stores immutable channel/video/date-range snapshots and daily metric
rows with a canonical SHA-256 digest. Missing metrics remain null. Imports
never overwrite older snapshots. Reports include views, watch time, average
view duration/percentage, likes, comments, shares, subscribers gained/lost,
impressions, and impression CTR when available. Summaries use view-weighted
averages and impression-weighted CTR; partial metric coverage is not shown as a
complete total.

Period comparison requires equal-length, non-overlapping windows for the same
channel and same scope (same single video or channel-wide aggregate), with the
same project association. Deterministic
diagnostics identify possible title/thumbnail clarity, opening/pacing, or
distribution issues using conservative sample thresholds. They are prompts for
human investigation, not causal findings or automatic changes. Factual
accuracy, evidence standards, rights clearance, and editorial approval remain
hard constraints and cannot be traded for engagement.

The initial API adapter is per-video and daily. Channel dashboards,
traffic-source/geography/demographic breakdowns, audience-retention curves,
revenue, experiments/A-B testing, automated scheduling, and automatic
content edits remain outside scope. YouTube Analytics data is delayed and
daily boundaries use Pacific time. API credentials are stored in the OS
keyring; CI uses a fake API client. An opt-in read-only live smoke test is
available for an operator-configured Google account; it performs no writes.

See [YouTube Analytics architecture](architecture/youtube-analytics.md).

## 14. Phase 11: Audience and Traffic-Source Analytics

**Status: completed and merged to main via PR #51.**

Schema v18 adds immutable SHA-256-addressed audience analytics snapshots.
Read-only YouTube Analytics API queries collect channel/video traffic-source
categories and per-video sampled audience-retention data using the official
`insightTrafficSourceType` and `elapsedVideoTimeRatio` reports. Response
headers determine column mapping, retention requires one video, and malformed
or duplicate dimension rows are rejected. Conservative editorial diagnostics
identify possible distribution patterns and sampled retention points without
claiming causation or automatically editing content. No paid service, new OAuth
write scope, background collection, or automatic publishing action is added.

The API's sampled retention ratios are not timestamped edit instructions.
Geography, demographics, device reports, detailed referrer reports, revenue,
experiments, and Reporting API bulk ingestion remain out of scope. See
[Audience Analytics architecture](architecture/youtube-audience-analytics.md).

## 15. Phase 12: AI-Assisted Script Generation

**Status: completed and merged to main via PR #52.**

Schema v19 adds immutable generation provenance and per-section human review records. An optional OpenAI-compatible text provider can generate Persian or English documentary narration from a currently approved educational plan, the matching outline-derived script, linked claims, and supporting evidence passages. The prompt treats imported plan fields and source excerpts as untrusted reference data, does not treat claims as proof, and asks the model to mark evidence gaps rather than invent details.

Provider, model, endpoint, prompt version, exact prompt text, token usage when returned, provider request IDs, generated text hashes, and per-section review decisions are recorded. Generated narration remains a draft. Every section must be reviewed by a human; content, citation, claim, or evidence changes reset affected review. Existing script approval requirements and immutable revision/evidence snapshots remain authoritative.

The initial adapter uses the OpenAI-compatible chat-completions wire format over the Python standard library. It supports HTTPS endpoints and HTTP localhost for local models. No SDK, paid API, provider account, API key, or network access is required for installation or tests. Credentials are supplied through an environment variable, not CLI arguments or repository files.

The provider adapter has bounded request timeouts, output-token limits, response-size checks, and sanitized failures. Generation is explicit and foreground-only; no background calls or automatic regeneration occur. This phase does not verify scientific truth, translate between languages, guarantee citation correctness, publish, render media, or approve generated prose. Sending plan metadata and evidence excerpts to a remote provider may disclose that content to that provider; use a local endpoint when that is unacceptable.

See [Script Development and AI Generation](architecture/script-development.md).
## 16. Cross-cutting architecture rules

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

## 17. Next priorities

1. Run the opt-in read-only YouTube Analytics and audience fetch after the operator configures Google OAuth and enables YouTube Analytics API access.
2. Validate AI-assisted script generation against an operator-selected local or remote OpenAI-compatible provider, beginning with synthetic content and then human-reviewed project material.
3. Keep factual quality, evidence provenance, rights clearance, privacy, and human editorial control ahead of engagement metrics or publishing speed.

## 18. Definition of done for future phases

A future phase is complete only when its scope and non-goals are documented,
acceptance criteria are testable, implementation is merged through a reviewed
PR, the relevant GitHub Actions matrix passes, and README/architecture
documentation matches the shipped behavior. A branch, draft PR, or green CI
run alone does not mean a feature is part of the released main branch.


## Phase 12.5: Local Web Application

**Status: merged to main via PR #53 (2026-12-23).**

Build a responsive Persian/English local web interface over the existing SQLite-backed engine and domain services. The CLI remains a first-class interface and the source of truth; this phase adds a presentation/application layer rather than replacing or duplicating the engine.

Scope:
- Central dashboard and project create/manage/archive/restore.
- Production progress, tasks, dependencies, blockers, and history.
- Research source catalogue, intake, smart-research review, and evidence provenance.
- Script editing, revisions, citations, and quality reports.
- Storyboard scene editing and claim/script traceability.
- Project media library, rights/attribution management, and safe previews.
- Existing rendered-video preview and render-manifest inspection.
- Release packaging/readiness and explicitly guarded publishing management.
- Reports and YouTube analytics.
- Complete Persian/English localization, RTL/LTR, and responsive desktop/mobile layouts.

Constraints:
- Local-first, single-user, loopback-bound by default.
- Optional web dependencies; CLI installation remains lightweight.
- Reuse existing services/repositories and schema v20 unless a demonstrated domain requirement justifies a migration.
- No paid service, required cloud hosting, telemetry, or runtime CDN dependency.
- CSRF/origin protection, server-side validation, safe local-file boundaries, and existing publishing safeguards are mandatory.

The first increment provides a dashboard, project lifecycle endpoints, research-source listing, and a bilingual responsive shell. Remaining sections are not complete until their workflows are backed by real domain operations and tests.

Delivery and acceptance details: [Phase 12.5 specification](superpowers/specs/2026-12-23-web-interface-design.md).


## Phase 13: Runtime Infrastructure and User Security

**Status: merged to main via PR #54 (2026-12-23).**

The current implementation increment adds a separate operational SQLite
database for accounts, sessions, and jobs without changing the domain schema
v19. It includes one-time first-owner bootstrap, salted scrypt password hashes,
failed-login lockout, hashed expiring/revocable sessions, workspace roles,
server-side web API authorization, account administration, and OS-keyring API
credential operations. Browser session cookies are HttpOnly and SameSite=Strict;
HTTPS deployments mark them Secure.

Managed file storage confines paths to a configured root, rejects traversal and
symlinks, enforces size limits, and uses atomic writes and restrictive POSIX
permissions. An optional Fernet-backed encrypted store is provided through the
security extra. SQLite online backup and integrity-checked restore primitives
include a mandatory safety backup when replacing an existing database.

A durable single-host SQLite job queue provides idempotency, priorities, leases,
bounded retries, and a worker loop. The first operational worker processes
existing FFmpeg render manifests. Rotating logs include basic credential
redaction, and resource controls cover concurrency, byte, and job-duration
budgets. AI script generation is wrapped by monthly request/token quotas and
optional USD cost accounting using configured per-million-token prices. Remote
binding remains disabled unless an explicit allow flag and HTTPS public origin
are configured.

Completion still requires full regression/security tests, four-environment CI,
review of all edge cases, and documentation parity. This phase does not claim
MFA, password recovery, fine-grained project tenancy, distributed multi-host
queues, encrypted off-site backup automation, or production security
certification. See [Phase 13 architecture](architecture/phase-13-infrastructure.md).


## Phase 14: Complete Web Workspace Integration

**Status: core merged to `main` via PR #56; the release, analytics, and
cancellation workstreams completed via PR #68.**

Phase 12.5 delivered the initial bilingual web foundation: dashboard, project lifecycle, workflow views, research-source listing, and the optional local web server. It did not complete script editing, storyboard/media workflows, rendered-video preview, release/publishing management, or reports/analytics screens. Phase 13 added account/session security, workspace roles, managed-file primitives, backup/restore, a durable single-host job queue and render worker, resource controls, logging, provider key management, usage budgets, and guarded remote binding.

Phase 14 completes the actual user-facing workspace by connecting every advertised screen to existing domain services and secure APIs. It includes a route/authentication audit, project-scoped authorization, script/editorial tools, storyboard/media management, render-job/video review, release/publishing/analytics, operations/account administration, full Persian/English localization, accessibility, responsive behavior, packaging, and operational documentation.

No broad rewrite or schema migration is presumed. Existing CLI and domain services remain the source of truth. Every route must enforce server-side authorization; file operations must be root-confined and bounded; publishing must retain explicit confirmation and reconciliation safeguards. CI uses isolated SQLite fixtures and deterministic provider fakes. Live OAuth and external publishing remain opt-in.

**Acceptance:** full pytest and Ruff checks; Ubuntu/Windows × Python 3.11/3.14 CI; route-level authorization and security regression coverage; real service-backed screens with no placeholders; Persian/English RTL/LTR and responsive/accessibility checks; documentation parity; and a clear separation between simulated and live integrations.

Delivery details: [Phase 14 specification](superpowers/specs/2026-12-23-phase-14-web-workspace-integration.md).


### Phase 14 core delivery (PR #56)

The merged core exposes service-backed project workspace APIs for content plans, documents, script drafts and lifecycle, immutable revisions, quality reports, storyboards/scenes/readiness, media asset registration and rights review, narration tracks/segments/timing/status/subtitle export, DOI metadata intake, settings, and managed render-job enqueue/status. Unfinished publishing and reports placeholders were removed at that point.

Automated integration tests have been added for project workspace aggregation, document editing/revisions/quality, domain-guarded narration creation, project status/settings, render queue confinement/idempotency, and media rights. 

### Phase 14 completion

- YouTube release screen: package a finished project render with its own
  subtitles and an optional rights-cleared thumbnail, verify every packaged
  file, and show locally recorded upload state. Live upload stays in the
  approval-gated CLI because it needs interactive OAuth on the host.
- Analytics screen: import daily CSV data, inspect immutable reports, compare
  equal-length periods, and read audience snapshots, all scoped to a project.
- Cancel renders that are still queued and release their reserved minutes.
- Render encrypted managed media and generated visuals registered by relative
  path. Rendered MP4 files and release packages are stored as plaintext.
- Upload state defaults to a `.youtube.sqlite3` sidecar included in backup
  bundles.
- The CI matrix installs the web extra so web tests run on every platform.


## Phase 15: Document management

**Status: implemented and merged to main via PR #58.**

- Project-scoped managed document uploads for PDF, image, text, Markdown, and DOCX.
- Binary storage reuses the existing root-confined managed file store, including
  optional encryption at rest.
- Immutable binary versions with SHA-256 metadata and soft-delete history.
- Inline PDF/image/text preview and project-scoped substring search over extracted
  text and metadata.
- Page-marked PDF extraction, UTF-8 text/Markdown extraction, and DOCX paragraph
  extraction.
- Optional image and scanned-PDF OCR through Tesseract, Pillow, and pypdfium2.
- Deterministic first-pass technical document indexing for disciplines,
  dimensions/units, and scale strings. It is not a CAD interpreter or engineering
  compliance checker.
- Existing domain schema v19 remains unchanged; document metadata lives in a
  dedicated sidecar SQLite catalogue.


## Phase 16: Audio generation

**Status: complete and merged to `main` via PR #59.**

- Provider-neutral TTS adapter with offline eSpeak NG integration.
- Local Persian and English voice discovery and voice selection.
- Configurable speech speed and neutral/warm/energetic pitch presets.
- WAV generation per narration segment, managed storage, track assembly, and
  authenticated playback.
- Subtitle cue alignment from measured WAV segment durations, explicitly marked
  as TTS-derived until manually reviewed.
- Regeneration of one selected segment while reusing the other generated
  segments and producing a new assembled track.
- Generated audio is registered as a project audio asset with pending rights.
- Schema v20 preserves existing narration rows while adding a distinct TTS
  timing provenance value.

The default eSpeak NG adapter is fully offline and free to run; install the
system executable and voice data. Generated audio rights require human review.
CI uses fake TTS adapters and does not call external TTS services. Implementation
is merged to `main` in PR #59.


## Phase 17: Visual generation

**Status: complete and merged to `main` in PR #60.**

- Architecture and documentary image prompt construction with four named visual styles.
- Local ComfyUI raster-image adapter using an operator-supplied API workflow.
- Loopback-only ComfyUI access, bounded output retrieval, and PNG/JPEG validation.
- Deterministic editable SVG generation for technical flow diagrams and fact-card infographics.
- Generated raster and SVG files can be persisted through managed FileStore and
  registered in the existing project-scoped asset registry with checksum,
  creator, license, attribution, and pending rights status.
- Generated content must remain rights-pending until a human reviews the model,
  workflow, source, and intended use.
- Authenticated Media workspace forms and API endpoints generate and register
  SVG diagrams/infographics and ComfyUI raster images.
- Web integration tests cover SVG creation, project registration, rights state,
  validation, and the unconfigured-provider response.

The initial implementation deliberately does not fetch models, scrape stock
photography, infer licenses, or call hosted image services. Raster generation
requires a separately installed local ComfyUI runtime, a compatible API workflow,
and a license-compatible model. CI uses deterministic fixtures and does not
claim to verify live model quality or third-party model licensing.

Delivery details: [Visual Generation architecture](architecture/visual-generation.md).


## Phase 18: Motion graphics and animation

**Status: complete and merged to `main` in PR #61.**

- Versioned, project/storyboard-scoped motion timelines with strict allowlists.
- Camera movement: static, zoom in/out, and four-direction pan.
- Scene transitions: cut, fade, wipe, slide, circle, and pixelize.
- Visual effects: grayscale, sepia, contrast, and vignette.
- Progressive structural construction overlays using bounded, normalized
  geometry and a fixed palette; these are illustrative graphics, not
  structural simulation or engineering validation.
- Optional rights-cleared background music, mixed beneath narration with
  speech-sidechain ducking.
- Motion timeline editor in the bilingual web workspace, saved in managed
  storage and referenced by deterministic render manifests.
- FFmpeg filter-graph execution remains local, shell-free, and bounded; final
  video duration stays aligned with approved narration despite crossfade overlap.
- CLI support for loading a validated motion timeline JSON file.

See [Motion Graphics and Animation](architecture/motion-graphics.md).

## Phase 19: Editing Studio

**Status: complete and merged to `main` via PR #62 (2026-12-23).**

A bilingual editing workspace that composes existing project services into a
usable editorial and render-review flow:

- Edit storyboard scene titles, visual briefs, shot types, animation briefs,
  narration cues, and ordering while preserving script-section traceability.
- Browse project-owned versioned motion timelines and save new immutable
  timeline versions.
- Adjust narration cue timings on draft/in-review tracks; approved tracks remain
  immutable and require a new review/approval cycle after edits.
- Preview and export approved SRT/WebVTT subtitles.
- Create render manifests for HD, Full HD, 4K UHD, vertical, and square MP4
  profiles with selectable frame rates.
- Queue renders, inspect job status, preview managed MP4 files, and run
  post-render quality checks.
- Use optional local FFprobe to inspect container, streams, codecs, dimensions,
  frame rate, duration, and narration-duration alignment.

No domain-schema migration or mandatory paid/cloud service is introduced.
Render execution remains a local worker responsibility. FFprobe absence is
reported as an inspection limitation, not silently treated as a full quality
pass. See [Editing Studio architecture](architecture/editing-studio.md).

## Phase 20: Multi-user and team management

**Status: complete and merged to `main` via PR #63 (2026-12-24).**

- Independent workspaces with membership-scoped project lists and dashboards.
- Workspace roles: owner, admin, editor, reviewer, and viewer; API middleware
  enforces workspace permissions independently of UI controls.
- One-time invitation tokens, email matching, seven-day expiry, and invitation
  acceptance with a new or existing account. The local-first release returns a
  copyable invitation link; it does not pretend to send email.
- Script collaboration through shared, section-anchored comments and resolution
  history.
- Append-only stage approval/rejection records and reviewer notes.
- Workspace activity history for invitations, membership changes, comments,
  approvals, and project mutations.
- Schema v21 migration preserves existing projects and backfills them into the
  original owner's personal workspace.
- Cross-workspace project and project-resource lookups are rejected by the
  authenticated API. Instance-level provider configuration and the local render
  worker remain installation-wide rather than workspace-specific.

See [Team Workspaces architecture](architecture/team-workspaces.md).

## Phase 21: Templates and configurable workflows

**Status: complete and merged to `main` via PR #64 (2026-12-24).**

- Built-in architecture documentary, civil-engineering documentary, and educational explainer templates.
- Each template carries a document-section outline, a recommended production workflow, and channel defaults.
- Workspace-scoped custom templates with validated names, categories, section outlines, workflow stages, and channel settings.
- Apply a template to a project as a versioned-in-place configuration snapshot; project data and existing documents are not overwritten.
- Generate a real content document with pre-populated section headings from the applied template.
- Per-project channel settings for platform, language, audience, tone, target duration, cadence, visibility, and branding notes.
- Per-project configurable workflow stages with ordered transitions, guarded completion, and reopening rules.
- Template catalogues and project configuration are stored in a dedicated SQLite sidecar; schema v21 and existing project rows remain unchanged.
- All project endpoints inherit the authenticated workspace/project isolation checks. Custom template creation is restricted to workspace managers.
- Applying a template again intentionally resets that project's workflow progress and channel settings; the UI warns before doing so.

See [Templates and Configurable Workflows](architecture/templates-and-workflows.md).


## Phase 22: Advanced AI

**Status: complete and merged to main via PR #65 (2026-12-24).**

- Project-scoped provider/model selection with an offline deterministic default and an optional OpenAI-compatible adapter.
- API keys are stored in the operating-system keyring, not in project databases; remote endpoints require HTTPS except loopback local-model endpoints.
- Five explicit assistance modes: scholarly research support, document analysis, image analysis (vision-capable provider required), quality review, and improvement suggestions.
- Bounded text/image inputs, bounded output tokens/response size, request timeout, and preflight usage reservations.
- Reuses the transactional usage ledger for monthly request/token limits and optional estimated USD cost caps.
- Explicit project memory only: users create categorized facts/decisions/preferences/constraints/notes, choose whether to include memory in each request, and can delete individual items.
- Authenticated project/workspace-scoped APIs and a bilingual AI workspace for provider setup, analysis, image input, budgets, and memory management.
- AI output remains advisory. It never mutates documents, approves content, creates citations, or publishes.
- Offline mode is free and deterministic; it does not pretend to understand image pixels or call an external model.

The optional remote provider, real billing, and vision quality require operator credentials and are not exercised by deterministic CI. Research assistance uses supplied context and the existing Smart Research Engine; it does not claim an independent literature search. See [Advanced AI Assistance](architecture/advanced-ai.md).


## Phase 23: Multi-platform distribution

**Status: complete and merged to main via PR #66 (2026-12-24).**

- Workspace- and project-scoped channel catalogue for YouTube, websites,
  Instagram, TikTok, LinkedIn, X, and Facebook.
- Per-channel, immutable content variants with monotonically increasing
  versions for each content key.
- Authenticated web APIs and a bilingual distribution workspace to create
  channels, author channel-specific variants, inspect schedules, and export
  review bundles.
- ZIP exports include Markdown, description, canonical metadata, platform
  post JSON, SHA-256 inventory, and a human review note; website bundles also
  include an escaped static HTML page.
- Durable release scheduling with explicit approver identity, IANA timezone
  conversion, daylight-saving validation, cancellation, due-queue query, and
  publication URL recording.
- Reuses the existing approval-gated YouTube uploader for actual YouTube
  delivery; the new channel catalogue does not bypass its OAuth and approval
  protections.
- Website and social destinations currently produce deployment-ready/manual
  review bundles. Live website deployment and provider-specific social API
  dispatchers require deployment targets, app credentials, account permissions,
  and platform-specific adapters; these are not falsely represented as live.
- Catalogue data is stored in a dedicated .distribution.sqlite3 sidecar and
  must be included in backup/restore.

See [Multi-platform Distribution](architecture/multiplatform-distribution.md).


## Phase 24: Plans and product economics

**Implementation status: complete and merged to main via PR #67 (2026-12-24).**

- Workspace plans: Free, Professional, and Team with explicit monthly AI-credit,
  project, member, and render-output entitlements.
- Free is the default for every new workspace. Pro/Team upgrade requests are
  recorded as pending and do not activate paid entitlements.
- Project creation and team invitations enforce the configured plan caps, counting
  the workspace owner and pending invitations against member seats.
- Authenticated render jobs reserve declared manifest duration against monthly
  render-minute allowances, settle on worker success, release after terminal
  failure/retries, and expire after 24 hours if abandoned.
- Remote AI requests reserve monthly workspace credits before provider execution;
  successful calls settle against actual token usage and failures release the
  reservation. Offline deterministic assistance remains free.
- Existing provider request/token/cost budgets remain a second independent guard.
- Processing events can record duration and operator-supplied estimated cost.
- Workspace-scoped monthly financial reports group costs by processing category,
  distinguish unpriced AI events from zero-cost events, and use estimated USD.
- The economy ledger is isolated in a `.economy.sqlite3` sidecar.

Paid prices, payment collection, invoices, taxes, subscription renewal, and
refunds are not implemented. Verified `infra backup-bundle` and
`infra restore-bundle` commands preserve the domain database and recognized
SQLite sidecars, including the economy ledger; external media and secrets still
require separate backup handling. See
[Product Plans and Economics](architecture/product-economics.md).

## Phase 25: Production platform and multi-platform publishing

**Implementation status: complete and merged to main via PR #69 (2026-12-26).**

Delivered:

- Schema v22: project research links, source reliability, media-library details, and
  scene media, with migration and rollback tests.
- Browser studios for research, planning, scripts, narration, media, and storyboards.
- Multi-track timeline editor with autosave, versions, crash recovery, and MP4 export.
- Provider-independent AI (Gemini, OpenAI, compatible, local) with encrypted keys,
  health checks, retries, fallback, and mandatory human review of generated scripts.
- Publishing center with nine destination adapters, approval, scheduling, retries,
  duplicate prevention, and an audit trail; content repurposing.
- Five plan tiers, manual assignment, account recovery, rate limits, embedded worker,
  one-click start scripts, and Persian/English guides.

Not delivered: live acceptance of any platform or cloud provider, payments and prices,
email delivery, multi-host execution, and an independent security review. Details are in
[Production platform](architecture/production-platform.md).

## Version 1.0: hardening, acceptance, and release

**Implementation status: release candidate \`1.0.0rc1\` is merged to \`main\` via PR #71 (2026-12-26). It is not a published release: no \`v1.0.0\` tag or GitHub Release exists.**

The implementation work for the 1.0 release candidate is on \`main\`: security hardening, full backup/restore, installation repair and diagnostics, video/audio quality, email and operations integrations, concurrency fixes, bilingual guides, and release documentation. The internal security review records the issues fixed, areas reviewed, accepted risks, and work required before exposing a public service. It is not an independent penetration test or certification.

### Automated acceptance

The CI run for main commit \`7df8e8ef7b8f3dbc3153c96639e8647f75cd4750\` completed its quality matrix (Ubuntu/Windows, Python 3.11/3.14), real-media web integration, browser workflow, Windows installation/backup-restore workflow, and package/dependency-audit jobs successfully. The macOS installation job was cancelled, so that run is not an all-green release gate. A targeted rerun has been requested; its result must be checked before release. See [GitHub Actions](https://github.com/arazshirafkan/Wanger-academy-engine/actions).

The package job's \`pip-audit\` reported no known vulnerabilities in the audited installed dependencies. The unpublished local project itself was skipped by pip-audit because it is not available on PyPI; this is a dependency audit, not a source-code security proof.

### Owner-only acceptance still required

These checks require the owner's physical devices, accounts, credentials, and direct review. CI simulations cannot honestly mark them complete:

- Install and run the candidate on a home Windows 10/11 computer, then create a complete project video.
- Watch the entire rendered video and listen to the complete Persian narration; inspect pronunciation, RTL text, font rendering, synchronization, sound level, and visual defects.
- Create a full backup on the primary computer, verify it, restore it on a second computer, and open the restored project and media.
- Connect the owner's YouTube OAuth application and upload one private test video. Verify the resulting video in YouTube Studio; do not make it public.
- Configure one chosen AI provider with the owner's own key, run the connection test, generate a short sample, and review the result and usage accounting.

The step-by-step evidence and sign-off fields are in the [release checklist](release/checklist.md). Until these are complete, the product remains a release candidate.

### Release procedure

1. Resolve the macOS CI rerun and require every automated job to pass on the final release commit.
2. Complete and record all owner-only acceptance checks.
3. Review the known limitations and internal security review; arrange an independent penetration test before operating a public multi-user service.
4. Only after explicit owner approval, change the package version to \`1.0.0\`, update the changelog and release notes, and merge with green CI.
5. Download the \`release-files\` artifact from that exact commit, verify \`SHA256SUMS\`, and install it on a clean computer.
6. Only with separate explicit owner approval, create and push tag \`v1.0.0\` and publish the GitHub Release.

### Planned after 1.0

- Keyframed animation, masks, green screen, multi-camera and shared editing.
- PostgreSQL, object storage, and render workers on other computers ([scaling design](architecture/scaling-design.md)).
- Payments, only after an explicit owner decision.
