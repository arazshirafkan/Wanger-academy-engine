# Wanger Academy Engine Roadmap

**Roadmap status:** Phase 0 documentation and Milestone 11 stabilization completed  
**Current schema:** v9  
**Current implementation baseline:** main branch after Milestone 11  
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
| Claims | Reusable factual/technical claims and evidence relationships |
| Evidence passages | Multiple individually identified passages per claim/source relationship |
| Documents | Documents, ordered sections, plain-text body, citations, bibliography, structural validation |
| Revisions | Immutable revision snapshots and deterministic structural comparison |
| Revision evidence | Schema-v9 snapshots of evidence passages and bibliographic metadata |
| Revision export | Offline `document.md`, `revision.json`, and SHA-256 `manifest.json` package |
| Quality gates | pytest, Ruff lint/format, GitHub Actions on Python 3.11 and 3.14; M11 also covers Ubuntu and Windows |

The five project stages are currently status records. They do not execute
automated workflows or trigger production actions.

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

## 4. Proposed next phases

These are proposed product phases, not yet implemented milestones. Each phase
must receive its own design review, acceptance criteria, implementation PR,
and successful GitHub Actions run before it is considered complete.

### Phase 1: Research Intake

Turn the manually maintained research catalogue into a controlled intake
workflow.

Potential scope:
- Import metadata from user-supplied DOI, URL, and local documents.
- Preserve source URL, retrieval time, original file identity, and extraction
  provenance.
- Add PDF text extraction and, only if justified, optional OCR.
- Keep extracted text separate from short user-authored evidence notes.
- Require human confirmation before imported metadata or extracted claims
  become trusted project records.

Guardrails:
- No scraping or external provider until its legal, technical, and cost
  implications are reviewed.
- Prefer local/offline and free/open-source components.
- Network access must be explicit, bounded, and testable.
- Never treat successful ingestion as proof of source authenticity or truth.

### Phase 2: Content Planning

Create a structured educational plan before script drafting:
- Audience knowledge assumptions and learning objectives.
- Topic scope, outline, chapters, and narrative sequence.
- Mapping of claims, evidence, and source snapshots to planned sections.
- Estimated duration and coverage requirements.
- Explicit identification of unresolved or disputed claims.

### Phase 3: Script Development

Add a script workflow that:
- Produces drafts from approved outlines and traceable claims.
- Supports Persian and English with explicit language and terminology rules.
- Keeps model/provider integrations behind replaceable interfaces.
- Stores prompts, model/provider metadata, and human revisions where
  appropriate.
- Never silently invents citations or presents generated prose as verified.

Any AI provider must be optional and replaceable. Free-tier limits, regional
availability, data handling, and terms must be checked before adoption.

### Phase 4: Editorial and Technical Quality Control

Build deterministic checks and human-review reports for:
- Unsupported statements and missing evidence.
- Contradictory or low-confidence evidence.
- Terminology consistency and bilingual quality.
- Repetition, structure, pacing, and estimated narration duration.
- Citation completeness and source traceability.

Automated checks should identify review needs, not claim to prove truth.

### Phase 5: Visual Planning and Asset Management

Introduce storyboards, scenes, diagrams, animation briefs, and an asset
registry. Track provenance, ownership, licenses, attribution requirements,
source files, and the relationship between visual assets and script claims.

### Phase 6: Audio and Narration

Plan narration text, pronunciation dictionaries, timing, subtitles, and
optional text-to-speech adapters. Preserve human review of pronunciation and
technical terminology. Keep SRT/VTT generation deterministic where possible.

### Phase 7: Video Rendering

Build a reproducible rendering pipeline for images, diagrams, animation,
narration, subtitles, and sound. Use replaceable local/open-source tooling
where practical, with explicit resource requirements and render manifests.

### Phase 8: YouTube Packaging and Publishing

Prepare titles, descriptions, chapters, thumbnails, language metadata, and
upload artifacts. Add upload/scheduling only after authentication, quotas,
retry behavior, idempotency, and explicit human approval are designed.

### Phase 9: Analytics and Improvement

Collect permitted channel/video metrics such as impressions, click-through
rate, retention, and audience response. Use them to improve future planning
without allowing engagement metrics to override factual quality.

## 5. Cross-cutting architecture rules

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

## 6. Next priorities

1. Design Research Intake boundaries and threat/cost model.
2. Define Content Planning domain objects and traceability to claims/evidence.
3. Specify Script Development interfaces only after the planning model is
   stable.

## 7. Definition of done for future phases

A future phase is complete only when its scope and non-goals are documented,
acceptance criteria are testable, implementation is merged through a reviewed
PR, the relevant GitHub Actions matrix passes, and README/architecture
documentation matches the shipped behavior. A branch, draft PR, or green CI
run alone does not mean a feature is part of the released main branch.
