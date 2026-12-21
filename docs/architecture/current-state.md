# Wanger Academy Engine: Current Architecture and Capability Baseline

**Baseline date:** 2026-12-21  
**Default branch baseline:** `main` after Milestone 11 and Phase 0 documentation consolidation  
**Current database schema:** v9  
**Runtime:** Python 3.11+ and SQLite; no mandatory runtime dependencies

This document is the authoritative snapshot of what exists in the repository. It distinguishes implemented behavior from planned product capabilities. A design document, open pull request, or roadmap item is not an implemented feature.

## 1. Product boundary

Wanger Academy Engine is the backend foundation for organizing bilingual architecture and civil-engineering documentary projects. The current repository is a local Python application with a command-line interface and SQLite persistence. It is not yet an automated video-production platform or a hosted multi-user service.

The engine should remain modular and provider-independent. AI, research retrieval, media processing, storage, and publishing must be optional adapters rather than hidden requirements of the domain core.

## 2. Implemented capabilities on main

| Area | Implemented behavior | Boundary / not implied |
|---|---|---|
| Project management | Create, list, show, update, archive, restore projects; metadata, languages, target date | No multi-user permissions or hosted workspace |
| Pipeline foundation | Five ordered stages persisted per project; statuses `pending`, `in_progress`, `complete`; stage notes | No dedicated workflow transition service, task board, dependency graph, or stage CLI yet |
| Research catalogue | Reusable source records, bibliographic metadata, DOI normalization, local search, project associations | No network search, DOI resolution, PDF import, OCR, or source verification |
| Claim management | Reusable claims, project associations, source-linked evidence relationships | Recorded evidence is not a truth verdict or automatic fact-check |
| Evidence passages | Independently identified passages; supports/contradicts/contextualizes; multiple passages per source; summary counts | No automated evidence extraction or credibility scoring |
| Documents and citations | Documents, ordered sections, citations to claims, bibliography derivation, structural validation | No rich editor, inline character anchors, citation-style rendering, or automatic writing |
| Revisions | Immutable saved document revisions, stable revision IDs, comparison, historical section/citation/claim wording | No restore/branching workflow or editorial approval system |
| Revision snapshots | Immutable evidence-passage and bibliography snapshots; legacy-vs-complete marker | Only revision-scoped research evidence is snapshotted |
| Revision export | Deterministic offline package with Markdown, canonical JSON, SHA-256 manifest, atomic no-replace publication on supported Windows/Linux paths | Export is not media production or YouTube publishing |
| Quality automation | Ruff lint/format and pytest in GitHub Actions | No full documentary editorial/scientific QA engine |

### Revision export package

Milestone 11 is implemented on `main` by PRs #25 and #27. The format is version 1 and keeps schema v9 unchanged. It exports a persisted immutable revision and its snapshots; it does not read mutable live catalogue data to reconstruct history. The design contract is in [revision-export-package.md](revision-export-package.md).

## 3. Architecture and module boundaries

- `models.py`: project, project status, five-stage pipeline records, and core domain validation.
- `storage.py`: SQLite connections, schema versioning, sequential migrations, and database initialization.
- `repositories.py`: project and research-source persistence.
- `services.py`: project and research use cases.
- `claim_models.py`, `claim_repositories.py`, `claim_services.py`, `claim_cli.py`: claim and evidence-passage domain, persistence, use cases, and commands.
- `citation_models.py`, `citation_repositories.py`, `citation_services.py`, `citation_cli.py`: documents, sections, citations, revisions, and immutable snapshot reads.
- `revision_export.py`: deterministic serialization, checksums, staging, and safe package publication.
- `cli.py` and `__main__.py`: command-line entry point and project/research commands.
- `tests/`: domain, repository, service, migration, CLI, revision, and export regression coverage.

The current layering is adequate for the next milestones. Do not perform a broad rewrite without a concrete defect or a demonstrated boundary problem.

## 4. Persistence and compatibility

- Current schema version: **9**.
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

- Automated web/academic source discovery, DOI lookup, scraping, PDF downloads, OCR, and source authenticity checks.
- AI-assisted research, claim generation, script writing, translation, or fact-checking.
- Full workflow orchestration: stage transition policies, tasks, owners, dependencies, blockers, progress dashboards, and audit events.
- Documentary outline, chapter/scene/shot planning, runtime and narration budgeting, and synchronized Persian/English scripts.
- Editorial/scientific QA beyond current structural validation and evidence summaries.
- Media asset library, rights/licensing records, storyboard, shot list, and asset versioning.
- Voice recording/synthesis, subtitles, image/animation generation, editing, rendering, and transcoding.
- YouTube authentication, upload, scheduling, channel analytics, and publication retry management.
- Hosted API, web dashboard, user authentication, multi-user permissions, and Telegram integration.
- Production job queues, distributed processing, observability, and operational backup/restore tooling.

## 7. Change policy

When a capability is added, update this baseline and the relevant milestone contract in the same pull request. Mark it implemented only after the code is on `main` and the required CI matrix has passed.
