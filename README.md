# Wanger Academy Engine

An open-source, modular Python engine for organizing the research, writing,
production, quality review, and publishing workflows for bilingual engineering
documentaries.

**New here?** Follow the [Persian guide](docs/guide/user-guide.fa.md) or the
[English guide](docs/guide/user-guide.md). Double-click `start-windows.bat`, or run
`./start.sh` on macOS and Linux. The whole workflow, from research to a finished video,
runs in the browser; the command line stays available for developers and administrators.

| Guide | For |
|---|---|
| [User guide](docs/guide/user-guide.md) · [راهنمای فارسی](docs/guide/user-guide.fa.md) | Making and publishing a video |
| [Backup and restore](docs/guide/backup-and-restore.md) · [فارسی](docs/guide/backup-and-restore.fa.md) | Keeping your work safe |
| [AI and voices](docs/guide/ai-and-voices.md) · [فارسی](docs/guide/ai-and-voices.fa.md) | Optional AI, narration voices, costs |
| [Platform connections](docs/guide/platform-connections.md) · [فارسی](docs/guide/platform-connections.fa.md) | YouTube, Instagram, TikTok, and others |
| [Security and accounts](docs/guide/security.md) · [فارسی](docs/guide/security.fa.md) | Privacy, lost passwords, uploads |
| [Deployment](docs/guide/deployment.md) · [فارسی](docs/guide/deployment.fa.md) | Servers, all settings, email, monitoring |
| [Known limitations](docs/guide/known-limitations.md) · [فارسی](docs/guide/known-limitations.fa.md) | What is not included or not proven |
| [Changelog](CHANGELOG.md) · [Release checklist](docs/release/checklist.md) | Version 1.0 release candidate |
| [Production platform](docs/architecture/production-platform.md) | Architecture and exact limits |

The current release includes project and workflow management; a reusable
research-source catalogue; bilingual scholarly discovery; guarded PDF acquisition;
page-addressable claim/evidence extraction; contradiction review and source
recommendations; claims and evidence passages; structured documents,
citations, and bibliographies; immutable document revisions with historical
evidence snapshots; deterministic offline revision export; controlled research
intake; structured educational content planning; offline outline-derived script
scaffolds; deterministic editorial quality review over immutable revisions;
offline storyboards with visual-asset provenance and rights tracking;
revision-bound narration planning, pronunciation review, subtitle timing, and
deterministic SRT/WebVTT export; and manifest-driven local MP4 rendering from
rights-cleared existing images, diagrams, video clips, pre-rendered animations,
and a recorded narration track.

Bilingual TTS audio generation is now available through an optional provider adapter. Local visual generation is available through a ComfyUI adapter and deterministic SVG diagrams/infographics; see the visual-generation guide. Offline YouTube release packaging and an optional approval-gated uploader are available. Uploads require a configured Google OAuth desktop client, local OS keyring, and explicit operator approval.

Multi-platform distribution now includes project-scoped YouTube, website, and social destination channels; immutable channel-specific content versions; timezone-aware release scheduling; and downloadable review bundles. The publishing center can also send approved posts to YouTube, Instagram, Facebook, TikTok, LinkedIn, X, Pinterest, WordPress, or a signed webhook, using the owner's own developer apps. These adapters are tested against simulated servers only; none has been accepted live yet. See the [multi-platform distribution guide](docs/architecture/multiplatform-distribution.md).

Workspace product economics now includes Free, Student, Professional, Studio, and Enterprise entitlements; project/member limits; monthly AI credits; monthly render-minute reservations; provider-cost estimates;
processing-cost entries; and workspace-scoped financial reports. Paid prices and payment processing are intentionally not configured: upgrade requests remain pending until an operator makes a separate commercial/payment decision. See the [product plans and economics guide](docs/architecture/product-economics.md). Full backups contain databases and media in one verified file; see [Backup and restore](docs/guide/backup-and-restore.md).

Motion graphics are available through a storyboard-linked timeline with camera moves, crossfades and wipe transitions, color effects, progressive construction overlays, and optional rights-cleared background music ducked under narration. Timelines are validated, hashed into render manifests, and executed locally with FFmpeg; see the [motion graphics guide](docs/architecture/motion-graphics.md).

The bilingual editing studio brings scene editing, narration-cue timing, approved subtitle export, versioned motion-timeline management, multiple MP4 output profiles (HD, Full HD, 4K, vertical, and square), render-queue status, managed video preview, and optional FFprobe-based output checks into one workspace. `wanger-academy web` runs the render and publishing worker itself; technical stream inspection requires FFprobe. See the [editing studio guide](docs/architecture/editing-studio.md).

## Requirements

- Python 3.11 or newer
- pip

## Installation

```bash
python -m venv .venv
```

Activate the virtual environment, then install the project and development tools:

```bash
python -m pip install -e ".[dev]"
```

## Command-line usage

Show the version:

```bash
wanger-academy --version
```

Create a documentary project:

```bash
wanger-academy project create "How Bridges Are Built" --summary "A documentary about modern bridge construction" --topic "Bridge engineering" --audience "General audience" --language en --language fa --target-release-date 2027-06-01
```

List active projects (the default) or archived projects:

```bash
wanger-academy project list
wanger-academy project list --archived
```

Inspect, update, archive, and restore a project by its UUID:

```bash
wanger-academy project show <project-uuid>
wanger-academy project update <project-uuid> --title "Updated title"
wanger-academy project archive <project-uuid>
wanger-academy project restore <project-uuid>
```

Manage research sources independently from projects:

```bash
wanger-academy research source add "Design of Concrete Structures" --type book --author "A. Author" --publisher "Example Press" --publication-date 2022-05-01 --language en
wanger-academy research source add "Bridge Dynamics" --type journal_article --author "B. Researcher" --doi 10.1234/bridge.2022 --url https://example.org/bridge
wanger-academy research source list
wanger-academy research source search "bridge"
wanger-academy research source show <source-uuid>
wanger-academy research source update <source-uuid> --title "Revised source title"
```

Attach a reusable source to a project, classify its relevance, and add
project-specific notes:

```bash
wanger-academy research project attach <project-uuid> <source-uuid> --relevance primary --notes "Core structural reference"
wanger-academy research project list <project-uuid>
wanger-academy research project detach <project-uuid> <source-uuid>
```

Supported source types: `journal_article`, `book`, `book_chapter`,
`conference_paper`, `technical_report`, `standard`, `thesis`, `dataset`,
`website`, and `other`. Relevance values: `primary`, `supporting`,
`background`, and `disputed`. DOI values may be entered as bare identifiers
or DOI URLs; uniqueness is enforced on the normalized DOI. Detaching a source
does not delete its reusable catalogue record.

Import DOI metadata, register a URL reference, or extract selectable text from
a local PDF while retaining intake provenance and a human-review status:

```bash
wanger-academy research intake doi 10.1234/bridge.2024
wanger-academy research intake url https://example.org/bridge --title "Bridge Engineering Reference" --author "A. Author"
wanger-academy research intake pdf ./references/bridge-study.pdf --type technical_report
wanger-academy research intake list --review-status pending
wanger-academy research intake show <intake-uuid>
wanger-academy research intake review <intake-uuid> --decision accept
wanger-academy research intake text <intake-uuid>
```

DOI metadata is retrieved from the public Crossref API, with DataCite as a
fallback. No API key or paid tier is required. DOI metadata is cached in the
local catalogue. URL intake records the supplied reference but does not fetch
or scrape the remote page. PDF files are stored locally beside the selected
SQLite database and text is extracted locally with the open-source `pypdf`
library. PDF intake is limited to 50 MiB and 1,000 pages; encrypted PDFs are
rejected. Empty selectable text is recorded as empty, not silently OCR'd.

Every intake starts as `pending`. Accept/reject records a human metadata
review only; it does not certify scientific truth, peer review, or publication
readiness. Abstracts are not imported automatically. Extracted PDF text is
never silently promoted to claims or evidence.

Record reusable factual or technical claims separately from their sources. Link
each claim to sources as supporting, contradicting, or contextualizing evidence.
The displayed evidence summary is derived from those relationships and is not
a verdict that a claim is objectively true:

```bash
wanger-academy claim add "Concrete reaches 30 MPa at 28 days" --context "Specified mix and curing conditions"
wanger-academy claim search "concrete"
wanger-academy claim show <claim-uuid>
wanger-academy claim update <claim-uuid> --context "Standard laboratory curing"
wanger-academy claim evidence add <claim-uuid> <source-uuid> --relationship supports --location "p. 14, Table 3" --excerpt "Short user-entered excerpt"
wanger-academy claim evidence list <claim-uuid>
wanger-academy claim evidence show <evidence-uuid>
wanger-academy claim evidence update <evidence-uuid> --relationship contradicts
wanger-academy claim evidence detach <evidence-uuid>
wanger-academy claim evidence source-list <source-uuid>
wanger-academy claim evidence summary <claim-uuid>
wanger-academy claim project attach <project-uuid> <claim-uuid> --notes "Used in episode 2"
wanger-academy claim project list <project-uuid>
```

Evidence relationships: `supports`, `contradicts`, and `contextualizes`.
Each evidence passage has its own UUID, so multiple passages from the same
source can be recorded and managed independently. The older pair-based
`claim evidence attach` command remains a compatibility alias for `add`;
each invocation creates a new passage. Pair-based detach is replaced by
passage-ID detach.

Derived summaries: `supported`, `contradicted`, `mixed`, and
`insufficient`. These summaries describe recorded evidence polarity only;
they do not authenticate sources or establish objective truth. Passage counts
and distinct source counts are reported separately because several passages
from one source are not independent corroboration. Optional excerpts are
user-entered notes limited to 500 characters.


Create documents for a project, organize them into stable sections, and cite
reusable claims at precise locations:

```bash
wanger-academy document add <project-uuid> "Bridge construction script" --language en --type script
wanger-academy document list <project-uuid>
wanger-academy document show <document-uuid>
wanger-academy document section add <document-uuid> introduction "Introduction" --position 0
wanger-academy document section list <document-uuid>
wanger-academy document citation attach <section-uuid> <claim-uuid> --locator "paragraph 3"
wanger-academy document citation list <section-uuid>
wanger-academy document citation detach <citation-uuid>
wanger-academy document bibliography <document-uuid>
wanger-academy document validate <document-uuid>
```

A bibliography is derived from the sources attached as evidence to claims cited
in the document. Sources are deduplicated by their stable source IDs. Validation
reports structural integrity only; it does not judge factual truth or source
quality. A cited claim without linked evidence is a warning, not an invented
bibliography entry.

Create immutable revision snapshots, inspect them, compare revisions, and export
a revision as an offline package containing Markdown, canonical JSON, and a
SHA-256 manifest. The export destination must not already exist:

```bash
wanger-academy document revision create <document-uuid> --note "Editorial checkpoint"
wanger-academy document revision list <document-uuid>
wanger-academy document revision show <revision-uuid>
wanger-academy document revision compare <revision-a-uuid> <revision-b-uuid>
wanger-academy document revision export <revision-uuid> --output ./exports/bridge-revision-1
```

Revision export is local and offline. It does not publish or modify the saved
revision. Windows and Linux use atomic no-replace directory publication;
unsupported platforms fail safely.

Use a non-default SQLite database by placing `--database` before the command:

```bash
wanger-academy --database ./data/dev.sqlite3 project list
```

The CLI also supports `project unarchive` as an alias for `project restore`.


## Video rendering

Build a reproducible render manifest from an approved storyboard, the
corresponding approved narration track, and a rights-cleared local audio asset.
The plan checks that every narration cue has manually reviewed, contiguous
timing, each narration section is represented by scenes, and each scene has
exactly one primary local image, diagram, or video asset. Input files are
checked for existence, size, and SHA-256 integrity. The manifest captures all
source IDs, input paths and hashes, scene timing, SRT subtitle content, render
profile, output path, and its own SHA-256 digest.

~~~bash
wanger-academy render plan <storyboard-uuid> <narration-track-uuid> <audio-asset-uuid> --output ./exports/bridge.mp4
wanger-academy render run ./exports/bridge.render.json --ffmpeg ffmpeg --threads 2 --timeout-seconds 3600
~~~

Planning does not render or modify media. The run command uses a locally
installed FFmpeg executable, never invokes a shell, applies resource limits,
and never overwrites an existing output. FFmpeg is optional and is not a
Python runtime dependency. The initial adapter renders existing images,
diagrams, and video clips with one recorded narration asset and SRT subtitles
to H.264/AAC MP4. It does not generate images, animation, speech, music, or
effects, and does not download remote assets. See
[Video Rendering architecture](docs/architecture/video-rendering.md).

## YouTube release packaging

Prepare an offline, private-by-default release package from a verified render manifest and MP4. Supply editor-reviewed metadata as UTF-8 JSON with `title`, `description`, `language` (`en` or `fa`), optional `category_id`, `tags`, and `chapters` (each with `start_seconds` and `title`). Optional thumbnail files must be PNG/JPEG; subtitles must be SRT/VTT.

~~~bash
wanger-academy youtube package ./exports/bridge.render.json ./exports/bridge.mp4 --metadata ./release-metadata.json --thumbnail ./exports/thumbnail.jpg --subtitles ./exports/subtitles.srt --output ./exports/bridge-youtube-release
~~~

The new output directory contains `release.json`, `manifest.json`, `description.txt`, `REVIEW.md`, and verified copies of the release files. SHA-256 hashes and script/render provenance are recorded. Existing destinations are rejected. Package creation never contacts YouTube. Optional upload support is available with `pip install -e '.[youtube]'` and Google OAuth desktop client credentials. OAuth refresh tokens and resumable session URLs are stored in the operating-system keyring, while non-secret upload state is kept in a separate SQLite database. Uploads require `youtube upload start ... --approve`; visibility defaults to private. If an upload outcome is ambiguous, the engine searches the channel's recent uploads for an exact release marker before allowing any further action. Scheduling uses YouTube's private-only publishAt field.

## Development checks

```bash
ruff check .
ruff format --check .
pytest
```

## Architecture

Application code lives under `src/wanger_academy_engine/`; tests live under
`tests/`. Domain models, persistence, services, and the CLI are kept in
separate layers. SQLite schema changes are versioned and migrated
transactionally.

Architecture and product planning:
- [Current architecture and capability baseline](docs/architecture/current-state.md)
- [Project management](docs/architecture/project-management.md)
- [Workflow engine](docs/architecture/workflow-engine.md)
- [Research management](docs/architecture/research-management.md)
- [Research intake](docs/architecture/research-intake.md)
- [Claim management](docs/architecture/claim-management.md)
- [Evidence passage management](docs/architecture/evidence-passage-management.md)
- [Citation management](docs/architecture/citation-management.md)
- [Document revision and versioning](docs/architecture/document-revision-versioning.md)
- [Revision evidence snapshots](docs/architecture/revision-evidence-snapshots.md)
- [Revision export package](docs/architecture/revision-export-package.md)
- [Audio and Narration](docs/architecture/audio-and-narration.md)
- [Video Rendering](docs/architecture/video-rendering.md)
- [YouTube Packaging and Publishing design](docs/architecture/youtube-packaging-publishing.md)
- [Advanced AI assistance](docs/architecture/advanced-ai.md)
- [Production platform](docs/architecture/production-platform.md)
- [Development roadmap](docs/ROADMAP.md)

## Current limitations

The engine retrieves bibliographic metadata for user-supplied DOIs from the
public Crossref and DataCite APIs. It does not independently verify scientific
claims, fetch arbitrary web pages for AI prompts, or certify engineering
safety/compliance. Optional Phase 22 AI assistance is available through a
deterministic offline mode or an operator-configured OpenAI-compatible model;
remote inference is never enabled by default. AI output is advisory and does
not auto-edit, approve, or publish documents. OCR remains optional. The engine
can render existing local still images, diagrams, video clips, pre-rendered
animations, one recorded narration asset, and generated SRT subtitles to MP4
through optional local FFmpeg. FFmpeg is not a hidden runtime dependency.


## Educational content planning

Create a structured plan before drafting a script. Plans capture the audience,
assumed prior knowledge, included/excluded scope, language, target runtime,
learning objectives, ordered chapters, and links from chapters to existing
research claims.

~~~bash
wanger-academy plan create <project-uuid> "How Bridges Work" --audience-profile "General audience" --prior-knowledge "Basic physics" --scope-in "Bridge types and load paths" --scope-out "Detailed design calculations" --language en --target-duration 18
wanger-academy plan objective <plan-uuid> "Explain how loads travel through a bridge"
wanger-academy plan chapter <plan-uuid> introduction "The bridge problem" --summary "Introduce the need to cross obstacles" --position 0 --minutes 3
wanger-academy plan link-claim <chapter-uuid> <claim-uuid>
wanger-academy plan report <plan-uuid>
wanger-academy plan status <plan-uuid> in_review
wanger-academy plan list <project-uuid>
~~~

The readiness report identifies chapters without claims, claims without
recorded evidence, claims with contradicting evidence, and target-runtime
mismatches. These are review signals, not scientific truth scores. A plan
cannot be approved while readiness findings remain. See
[Content Planning architecture](docs/architecture/content-planning.md).


## Workflow Engine

Turn the five project stages into an auditable task workflow with dependencies,
blockers, progress reports, and event history:

~~~bash
wanger-academy workflow task add <project-uuid> research "Collect primary sources" --priority high --due-date 2027-02-01
wanger-academy workflow task list <project-uuid>
wanger-academy workflow task status <task-uuid> in_progress
wanger-academy workflow dependency add <task-uuid> <prerequisite-task-uuid>
wanger-academy workflow blocker add <project-uuid> research "Waiting for an official document"
wanger-academy workflow blocker list <project-uuid> --open-only
wanger-academy workflow blocker resolve <blocker-uuid> --note "Official document received"
wanger-academy workflow stage <project-uuid> research in_progress
wanger-academy workflow progress <project-uuid>
wanger-academy workflow history <project-uuid>
~~~

Tasks cannot be completed before their dependencies and task-level blockers
are resolved. Stages advance in order and cannot complete while non-cancelled
tasks or blockers remain. Reopening completed work requires a reason. Progress
is derived from persisted task states. The first version is local and
single-user; assignments, notifications, hosted dashboards, and automatic
production actions are not included. See
[Workflow Engine architecture](docs/architecture/workflow-engine.md).


## Script development

Create an editable script working document from an approved Persian or English
content plan. Each ordered chapter becomes an empty narration section, and every
linked claim is carried into the section as a citation. Planning summaries remain
planning briefs and are not copied into narration. The workflow reuses document
editing, immutable revisions, evidence snapshots, bibliography, and offline export.

~~~bash
wanger-academy script create <approved-plan-uuid>
wanger-academy script list <project-uuid>
wanger-academy script show <script-uuid>
wanger-academy script status <script-uuid> in_review
wanger-academy script status <script-uuid> approved
~~~

A script can only be created from an approved plan. Editorial approval requires
non-empty section text, at least one linked claim per section, and an evidence
passage for every cited claim. Editing approved script content resets its status
to draft so it must pass review again.
This is an evidence-presence gate, not a scientific truth verdict. The initial
outline-v1 chapter scaffold is deterministic and offline; it does not pretend
to generate finished narration or invent AI provider/model metadata. Write the
resulting sections with document section update, then save and export immutable
revisions with the existing document revision commands. See
[Script Development architecture](docs/architecture/script-development.md).

## Editorial quality review

Run deterministic, offline quality checks against an immutable revision. The
report flags evidence gaps and contradictions, citation/source traceability
problems, repeated text, duplicate section titles, and inconsistent variants
that the editor explicitly supplies. It reports word count and approximate
narration duration. Two different-language revisions from the same project can
be compared for section and claim-citation coverage. These checks do not prove
scientific truth or translation accuracy and do not automatically approve a
script.

~~~bash
wanger-academy quality check <revision-uuid>
wanger-academy quality check <english-revision-uuid> --compare-revision <persian-revision-uuid>
wanger-academy quality check <revision-uuid> --words-per-minute 125
wanger-academy quality check <revision-uuid> --term-variant "reinforced concrete|reinforced-concrete"
~~~

Repeat `--term-variant` for each editor-defined terminology group. See
[Editorial and Technical Quality Control](docs/architecture/editorial-quality-control.md).


## Visual planning and asset rights

Create a storyboard from an approved script, then plan scenes against exact script sections. Register assets as metadata only; the engine never copies or downloads the referenced files. Rights status must be reviewed by a human.

~~~bash
wanger-academy visual storyboard create <approved-script-uuid> "Bridge load path"
wanger-academy visual scene add <storyboard-uuid> <script-section-uuid> opening "Establishing shot" --visual-brief "Wide view of the bridge and river" --shot-type wide --position 0
wanger-academy visual asset add <project-uuid> "Bridge diagram" --type diagram --source-uri https://example.org/diagram --license "CC BY 4.0" --attribution "Diagram by Studio, CC BY 4.0"
wanger-academy visual asset rights <asset-uuid> cleared --note "License and attribution reviewed"
wanger-academy visual scene attach-asset <scene-uuid> <asset-uuid> --role primary
wanger-academy visual scene link-claim <scene-uuid> <claim-uuid>
wanger-academy visual storyboard readiness <storyboard-uuid>
~~~

The registry stores provenance, license and attribution metadata, and human-reviewed rights status. It does not interpret license terms, establish copyright ownership, or give legal advice. See [Visual Planning and Asset Management](docs/architecture/visual-planning-asset-management.md).


## Narration and subtitles

Create a narration track only from a revision belonging to an approved script.
The track snapshots paragraph text and the project's pronunciation dictionary,
so later edits do not silently alter an existing narration plan:

~~~bash
wanger-academy narration track create <revision-uuid> --words-per-minute 130
wanger-academy narration track list <project-uuid>
wanger-academy narration track show <track-uuid>
wanger-academy narration track readiness <track-uuid>
~~~

Add and review pronunciation entries for English or Persian technical terms.
New entries are pending; changing a pronunciation resets its review status.
The track can also record review of the exact pronunciation snapshot it uses:

~~~bash
wanger-academy narration pronunciation add <project-uuid> en "reinforced concrete" "/ˌriːɪnˈfɔːrst ˈkɑːnkriːt/" --notation ipa
wanger-academy narration pronunciation list <project-uuid> --language en
wanger-academy narration pronunciation track-list <track-uuid>
wanger-academy narration pronunciation review <entry-uuid> --note "Checked by editor"
wanger-academy narration pronunciation track-review <track-uuid> <entry-uuid> --note "Snapshot pronunciation checked"
~~~

Subtitle timing starts as a clearly labelled estimate based on words per minute.
After checking recorded speech, replace cue times in milliseconds, review the
track, and export SRT or WebVTT:

~~~bash
wanger-academy narration timing set <segment-uuid> --start-ms 0 --end-ms 2500
wanger-academy narration track status <track-uuid> in_review
wanger-academy narration track status <track-uuid> approved
wanger-academy narration subtitle export <track-uuid> --format srt --output ./output/narration.srt
wanger-academy narration subtitle export <track-uuid> --format vtt --output ./output/narration.vtt
~~~

Timing is not audio-synchronized until manually reviewed. The optional
speech-synthesis interface is only an adapter contract; no provider, audio
generation, network request, paid service, or credential is bundled. See
[Audio and Narration](docs/architecture/audio-and-narration.md).


## Video rendering

Build a reproducible render manifest from an approved storyboard, an approved
narration track with manually reviewed contiguous cue timings, and one
project-owned narration recording. Each scene must have exactly one primary
local visual asset with human-cleared rights and verified file content.

~~~bash
wanger-academy render plan <storyboard-uuid> <narration-track-uuid> <audio-asset-uuid> --output ./exports/bridge.mp4
wanger-academy render run ./exports/bridge.render.json --ffmpeg ffmpeg --threads 2 --timeout-seconds 3600
~~~

The planning command does not render or modify media. The execution command
requires a locally installed FFmpeg executable. It verifies the manifest and
all input hashes, writes H.264/AAC MP4 with embedded SRT subtitles, applies
resource limits, and refuses to overwrite an existing output. FFmpeg is an
optional system dependency and is not installed or invoked by the normal test
suite. The renderer uses existing local images, diagrams, video clips, or
pre-rendered animations; it does not generate media, add motion graphics,
synthesize speech, download remote files, or publish to YouTube.

See [Video Rendering architecture](docs/architecture/video-rendering.md).


## Smart research discovery and candidate analysis

Search public scholarly metadata providers and inspect provider-specific failures:

~~~bash
wanger-academy research smart search "seismic performance of reinforced concrete bridges" --limit 20
wanger-academy research smart import-doi 10.1234/example.doi
wanger-academy research smart fetch-pdf https://arxiv.org/pdf/2401.00001.pdf --title "Example paper" --doi 10.1234/example.doi --confirm-open-access
~~~

Analyse candidate claims from one or more already imported local PDFs, compare
claims across distinct sources, preserve page boundaries, and check each stored
SHA-256 digest:

~~~bash
wanger-academy research smart claims <intake-uuid-1> <intake-uuid-2> --query "reinforced concrete bridge seismic performance"
wanger-academy research smart history
wanger-academy research smart candidates --review-status pending
wanger-academy research smart show-candidate <candidate-uuid>
wanger-academy research smart conflicts --review-status pending
wanger-academy research smart show-conflict <conflict-uuid>
wanger-academy research smart recommendations --review-status pending
wanger-academy research smart show-recommendation <recommendation-uuid>
wanger-academy research smart review-candidate <candidate-uuid> --decision accept
wanger-academy research smart promote-candidate <candidate-uuid>
wanger-academy research smart review-conflict <conflict-uuid> --decision confirm
wanger-academy research smart review-recommendation <recommendation-uuid> --decision accept
~~~

The first provider adapters use the public OpenAlex and Crossref APIs without
credentials. Search preserves the original query and adds one conservative
Persian-English civil-engineering lexicon variant when known terms are present;
all variants are retained in search history. Search results are discovery
candidates; use the DOI import command
to add a selected DOI to the provenance-aware intake catalogue. Search runs,
candidate claims, potential conflicts, and complementary-topic recommendations
with their concrete scholarly results are persisted in SQLite with review
history. A source intake must be
accepted before its candidate claim can be accepted; both source intakes and
candidate claims must be accepted before a potential contradiction can be
confirmed. The PDF command requires an explicit user confirmation of open-access rights
and accepts only direct HTTPS PDF URLs on a narrow repository allowlist. The
downloader does not bypass paywalls or independently verify licensing. It
rejects redirects, private/reserved DNS addresses, non-PDF responses, and
oversized downloads. Search ranking is deterministic metadata triage. The displayed 0–100 source
signal weights DOI, source type, citation metadata, publication date, authors,
publisher/venue, and available URLs. It is a metadata-completeness heuristic,
not a peer-review check or scientific quality certification. Claim extraction
uses conservative Persian/English sentence cues with page-local source offsets;
Persian/Arabic numerals and common Persian/English SI units are normalized for
candidate comparison. It remains a sentence heuristic, not full semantic
extraction. Potential cross-source contradictions are review leads, not verified
conflicts. The current contradiction heuristic
normalizes a limited set of common SI length, pressure, force, mass, and
percentage units and checks interval overlap. It does not yet resolve
population, date, time-scope, or domain-specific unit context. Distinct source
IDs do not prove independent research provenance; shared datasets, authorship,
and citation lineage are not yet modeled. Candidate analysis persists reviewable candidates, evidence provenance, and
external source suggestions discovered by searching evidence-gap topic
expansions. After the source intake and candidate are explicitly accepted, the promotion
command creates or reuses a canonical claim and attaches its exact page/offset
passage to the existing evidence catalogue. This records traceability; it does
not certify scientific truth.

See [Smart Research Engine design](docs/superpowers/specs/2026-12-23-smart-research-design.md).


## YouTube release packaging and publishing

Build a private, reviewable release package from a verified render manifest and MP4.
Optional thumbnail and subtitle files are copied into the package and included in
its SHA-256 inventory:

~~~bash
wanger-academy youtube package ./exports/bridge.render.json ./exports/bridge.mp4 --metadata ./metadata/youtube.json --thumbnail ./assets/thumbnail.jpg --subtitles ./exports/bridge.fa.srt --output ./releases/bridge
~~~

Install the optional Google API dependencies before uploading:

~~~bash
python -m pip install -e ".[youtube]"
~~~

Create a Google Cloud OAuth Desktop application, enable YouTube Data API v3,
and keep the downloaded client-secrets JSON outside the repository. Uploading
requires explicit approval and defaults to private. Scheduling requires a
future RFC3339 timestamp and keeps the video private until YouTube's scheduler
publishes it:

~~~bash
wanger-academy youtube upload status ./releases/bridge --state-db ./data/youtube_uploads.db
wanger-academy youtube upload start ./releases/bridge --client-secrets ./secrets/client_secret.json --state-db ./data/youtube_uploads.db --approve
wanger-academy youtube upload start ./releases/bridge --client-secrets ./secrets/client_secret.json --state-db ./data/youtube_uploads.db --upload-captions --approve
wanger-academy youtube upload start ./releases/bridge --client-secrets ./secrets/client_secret.json --state-db ./data/youtube_uploads.db --visibility private --schedule-at 2027-01-15T18:00:00+00:00 --approve
~~~

OAuth refresh tokens and resumable session URLs are stored in the operating
system keyring, not in SQLite or release packages. SQLite contains only
non-secret upload state. OAuth requests youtube.upload and youtube.readonly.
The uploader adds an exact SHA-256 release marker to the uploaded description
and scans the channel's 500 most recent uploads when an ambiguous result has no
resumable session. If the marker is missing or multiple matches exist, it
blocks duplicate creation and requires manual reconciliation in YouTube Studio.
Custom thumbnails are uploaded automatically. Subtitle tracks are uploaded
only when --upload-captions is supplied; this explicitly requests the broader
youtube.force-ssl permission and may trigger a fresh Google consent screen.

See [YouTube Packaging and Publishing](docs/architecture/youtube-packaging-publishing.md).


The opt-in live smoke test uploads one private video to the configured channel.
Run it only when you explicitly intend to create that private test upload:

~~~bash
export WANGER_YOUTUBE_LIVE_TEST_APPROVED=1
export WANGER_YOUTUBE_CLIENT_SECRETS=/path/to/client_secret.json
export WANGER_YOUTUBE_PACKAGE=/path/to/release
export WANGER_YOUTUBE_STATE_DB=/path/to/youtube_uploads.db
pytest -m not slow tests/test_youtube_live.py
~~~

On PowerShell, set the same environment variables with $env:NAME = "value"
before running pytest. The normal CI suite leaves this live test skipped.


## YouTube analytics and improvement

Import a normalized UTF-8 daily CSV (include `date`, `video_id`, and
recognized metric columns), or fetch one video's daily report with read-only
OAuth. Raw YouTube Studio exports may need column/date normalization before
import. Analytics collection is explicit; nothing is fetched in the background.

~~~bash
wanger-academy --database ./data/wanger_academy.db analytics import ./exports/video.csv --channel-id UCxxxxxxxx --start-date 2026-01-01 --end-date 2026-01-31
python -m pip install -e ".[youtube]"
wanger-academy --database ./data/wanger_academy.db analytics fetch --video-id VIDEO_ID --start-date 2026-01-01 --end-date 2026-01-31 --client-secrets ./secrets/client_secret.json
# Add --channel-id CHANNEL_ID if the Google account manages multiple channels
wanger-academy --database ./data/wanger_academy.db analytics list
wanger-academy --database ./data/wanger_academy.db analytics report REPORT_ID
wanger-academy --database ./data/wanger_academy.db analytics compare EARLIER_REPORT_ID LATER_REPORT_ID
~~~

The API integration requests only `yt-analytics.readonly` and
`youtube.readonly`; its OAuth token is stored in the OS keyring. It does not
request upload or monetization permissions. The API fetch includes views,
watch time, average view duration/percentage, likes, comments, shares, and
subscriber changes. YouTube Studio thumbnail impressions and impression CTR are
not included in that targeted query; the separate YouTube Reporting API bulk
workflow is not implemented in this phase. Those metrics remain available
when a normalized CSV source provides them. CSV imports and API fetches create
immutable, SHA-256-addressed snapshots in SQLite. Re-importing a period creates
a new snapshot rather than overwriting history. Missing metrics remain null;
weighted averages and click-through rates are not calculated as unweighted
daily means.

Comparison requires equal-length, non-overlapping periods for the same channel,
same single video, and same project association. The deterministic diagnostics
suggest what to inspect when CTR, average view percentage, or views fall. They
are not causal explanations and never modify titles, thumbnails, scripts, or
publishing settings. Evidence quality, technical accuracy, rights clearance,
and human editorial approval remain non-negotiable.

YouTube Analytics reporting is delayed and day boundaries follow Pacific time.
The report displays both the requested date range and the actual dates returned
by YouTube, so missing recent days are not mistaken for zero activity. The
initial API adapter fetches one video's daily report; it is not a full
channel dashboard. Traffic-source, geography, demographic, audience-retention
curve, revenue, and A/B test reports are outside this release.

See [YouTube Analytics architecture](docs/architecture/youtube-analytics.md).

### Audience and traffic-source analytics

Fetch read-only traffic-source categories or sampled audience-retention data from the official YouTube Analytics API. The reports are stored as immutable SHA-256 snapshots and produce conservative editorial inspection prompts.

```powershell
wanger-academy --database .\data\wanger_academy.db analytics audience-fetch --kind traffic_sources --start-date 2026-01-01 --end-date 2026-01-31 --client-secrets .\secrets\oauth-client.json
wanger-academy --database .\data\wanger_academy.db analytics audience-fetch --kind retention --video-id VIDEO_ID --start-date 2026-01-01 --end-date 2026-01-31 --client-secrets .\secrets\oauth-client.json
wanger-academy --database .\data\wanger_academy.db analytics audience-report REPORT_ID
```

Traffic-source reports can optionally be filtered to one `--video-id`. Retention requires one video ID. Add `--channel-id` for accounts managing multiple channels and `--project-id` to associate a snapshot with an existing project. These commands reuse the read-only OAuth scopes and OS keyring from Phase 10. They do not edit or publish content. See [Audience Analytics architecture](docs/architecture/youtube-audience-analytics.md).

## AI-assisted script generation (optional)

Create a script from an approved plan using the existing offline workflow, then optionally generate Persian or English narration with an OpenAI-compatible provider. The generation command requires a matching approved plan and supporting evidence passages for every cited claim.

Install no extra SDK. Configure the endpoint and model in the process environment. For example, in PowerShell:

~~~powershell
$env:WANGER_AI_BASE_URL = "http://localhost:11434/v1"
$env:WANGER_AI_MODEL = "your-local-model"
# Set WANGER_AI_API_KEY only when your provider requires it.
wanger-academy --database .\data\wanger_academy.db script generate SCRIPT_ID --max-output-tokens 1800
wanger-academy --database .\data\wanger_academy.db script generations SCRIPT_ID
wanger-academy --database .\data\wanger_academy.db script review SECTION_ID --decision accept --note "Reviewed against cited evidence"
wanger-academy --database .\data\wanger_academy.db script status SCRIPT_ID in_review
~~~

For a remote provider, use an HTTPS base URL. Plain HTTP is allowed only for localhost. Set WANGER_AI_PROVIDER_ID to identify the provider in provenance; WANGER_AI_API_KEY is read from the environment and must never be committed. The adapter uses the OpenAI-compatible chat-completions format, so it can work with a local model server or a compatible hosted endpoint. Costs, availability, data retention, and provider privacy terms are determined by the endpoint operator, not by this project.

Every generation records provider/model/prompt provenance, token usage when returned, output hashes, and per-section review state. Generated text remains unapproved until a human reviews each section and completes the existing script approval workflow. Evidence gaps are marked for editorial checking; model output is not scientific verification. If the plan or evidence is confidential, prefer a local endpoint because prompts include project and supporting-evidence content.

See [Script Development and AI Generation](docs/architecture/script-development.md).

## Local web interface (Phase 12.5)

Install the web extra and start the local-only server:

```bash
python -m pip install -e ".[web]"
wanger-academy web
```

Open http://127.0.0.1:8765 in a browser. The server binds to loopback only; non-loopback binding is intentionally rejected. The web interface uses the same local SQLite database as the CLI. The web extra is optional, so CLI-only installations do not need FastAPI or Uvicorn.

Phase 12.5 delivered the dashboard, project lifecycle, workflow views, and research-source catalogue. Phase 14 connects the document, script, storyboard, media, narration, research-intake, settings, render-queue, YouTube release-packaging, and analytics services to authenticated web workflows. The CLI keeps its own YouTube upload and analytics commands. See [Phase 14 specification](docs/superpowers/specs/2026-12-23-phase-14-web-workspace-integration.md).


## Runtime infrastructure and user security (Phase 13, merged)

Install the optional local web and security components:

~~~bash
python -m pip install -e ".[web,security]"
wanger-academy web
~~~

On first launch, create the workspace owner account in the browser. Owners and
admins can create independent workspaces, invite teammates with scoped roles,
review shared script comments, record production-stage approvals, and inspect
the workspace activity feed. Invitations use seven-day, one-time links that
must be shared with the invitee; SMTP delivery is not configured. Workspace
roles and project isolation are enforced by the API, not only by the browser.
See [Team Workspaces](docs/architecture/team-workspaces.md).

Create and restore verified SQLite backups:

~~~bash
wanger-academy infra backup ./backups/wanger-academy.sqlite3
wanger-academy infra restore ./backups/wanger-academy.sqlite3 --safety-backup ./backups/pre-restore.sqlite3
~~~

Restore requires a separate safety-backup path when the target database already
exists. Stop the web application and workers before restoring. Backup files are
not encrypted by the backup command; store them on encrypted volumes and retain
protected off-site copies.

Queue an existing render manifest and process it in a separate worker:

~~~bash
wanger-academy infra render-enqueue ./exports/bridge.render.json
wanger-academy infra worker
~~~

Run the worker with the same `--database`, `WANGER_FILE_STORAGE_ROOT`, and
`WANGER_FILE_ENCRYPTION_KEY` values as the web application so it can read
managed and encrypted media.

The queue is durable but single-host SQLite, not a distributed multi-host queue.
The operating system or hosting platform should supervise the worker process.

Remote binding is disabled by default. To run behind a TLS-terminating reverse
proxy, explicitly configure `WANGER_ALLOW_REMOTE=1` and
`WANGER_PUBLIC_ORIGIN=https://your-domain.example`. Configure private persistent
storage, network restrictions, a persistent OS keyring or protected environment
secrets, and tested backup retention before exposing a hosted deployment.

See [Phase 13 Runtime Infrastructure](docs/architecture/phase-13-infrastructure.md)
for security boundaries, operational details, and remaining hardening work.


Manage AI provider keys without placing them in shell history or process arguments:

~~~bash
wanger-academy infra key set openai-compatible
wanger-academy infra key status openai-compatible
wanger-academy infra key delete openai-compatible
~~~

The set command reads the key without echoing it and stores it in the operating
system keyring. Script generation checks the keyring first and retains
WANGER_AI_API_KEY as an environment-variable override.


AI script generation has default monthly limits of 100 provider requests,
200,000 estimated input tokens, and 100,000 output tokens per provider profile.
Set a USD cost ceiling by supplying the provider's input/output price per
million tokens:

~~~bash
wanger-academy infra budget set openai-compatible-gpt-model \
  --monthly-requests 100 \
  --monthly-input-tokens 200000 \
  --monthly-output-tokens 100000 \
  --monthly-cost-usd 10 \
  --input-price-per-million 2.0 \
  --output-price-per-million 8.0
wanger-academy infra budget show openai-compatible-gpt-model
~~~

Use the same provider ID for key storage, budget configuration, and script
execution. For example, configure the profile above, store its key with
`wanger-academy infra key set openai-compatible-gpt-model`, then pass
`--provider-id openai-compatible-gpt-model` to `wanger-academy script generate`.
Use a distinct provider ID when model prices differ. The ledger records
provider-reported token counts when available and estimates otherwise; its USD
figure is not a billing statement.


## Project document library

The authenticated web workspace includes a project-scoped document library for
PDF, image, TXT, Markdown, and DOCX files. It supports managed uploads, inline
preview, extracted-text search, immutable binary versions, page-aware PDF text
extraction, and deterministic technical-document indexing. Image OCR and scanned
PDF OCR are optional: install the project with the [ocr] extra and install the
Tesseract system binary, pypdfium2 for scanned PDFs, and the required language packs. OCR is never reported
as successful when the runtime dependency is missing.

The initial technical analysis is a text-indexing aid, not a CAD geometry parser,
structural calculation engine, code-compliance check, or substitute for a
qualified engineering review. See docs/architecture/document-management.md for
the storage model, API surface, and operational limits.


## Optional bilingual TTS

The web narration workspace discovers installed Persian and English voices from
eSpeak NG, generates WAV audio offline, supports voice selection, speed
(0.75–1.25×), neutral/warm/energetic pitch presets, and regenerates individual
segments without synthesizing the remaining segments again. Generated audio is
stored in the managed file store and can be previewed per segment or as a full
track.

Install the web extra and the local eSpeak NG system executable:

```bash
pip install -e ".[web]"
# Debian / Ubuntu
sudo apt install espeak-ng
# macOS
brew install espeak-ng
```

On Windows, install the eSpeak NG package and add `espeak-ng.exe` to PATH.
No API key, network connection, hosted TTS service, or paid provider is used.
The voice quality is more synthetic than neural cloud voices. Tone presets
adjust pitch only. Generated assets start with pending usage rights and must
be reviewed before rendering. TTS-derived subtitle timing is marked `tts` and
must be manually reviewed before render-manifest creation.


## Visual generation

The visual-generation module builds architecture and documentary image prompts
using four named visual styles. Raster image generation is supported through
a local ComfyUI API workflow; the engine does not download model weights or
call hosted image services. Configure WANGER_COMFYUI_URL,
WANGER_COMFYUI_WORKFLOW, and WANGER_COMFYUI_PROMPT_NODE. Only loopback URLs
are accepted by the adapter.

Technical flow diagrams and fact-card infographics can be generated directly
from the authenticated Media workspace and exported as editable SVG. Raster
image generation is available from the same workspace when local ComfyUI is
configured. Outputs are saved to managed project storage and registered with
SHA-256 provenance and pending rights. All generated images and graphics still
require source/model and license review before rendering or publishing. See
[Visual Generation](docs/architecture/visual-generation.md).
