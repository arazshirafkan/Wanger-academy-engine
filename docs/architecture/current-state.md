# Wanger Academy Engine: Current Architecture and Capability Baseline

**Baseline date:** 2026-12-22  
**Default branch baseline:** `main` after Phase 3 Workflow Engine (PR #35)  
**Database schema:** main v12; Phase 4 review branch v13  
**Runtime:** Python 3.11+, SQLite, and the open-source `pypdf` runtime dependency

This document is the authoritative snapshot of what exists in the repository. It distinguishes implemented behavior from planned product capabilities. A design document, open pull request, or roadmap item is not an implemented feature.

## 1. Product boundary

Wanger Academy Engine is the backend foundation for organizing bilingual architecture and civil-engineering documentary projects. The current repository is a local Python application with a command-line interface and SQLite persistence. It is not yet an automated video-production platform or a hosted multi-user service.

The engine should remain modular and provider-independent. AI, research retrieval, media processing, storage, and publishing must be optional adapters rather than hidden requirements of the domain core.

## 2. Implemented capabilities on main

| Area | Implemented behavior | Boundary / not implied |
|---|---|---|
| Project management | Create, list, show, update, archive, restore projects; metadata, languages, target date | No multi-user permissions or hosted workspace |
| Pipeline foundation | Five ordered stages with validated transitions, stage notes, and guarded completion/reopening | No automatic external production actions or hosted workflow service |
| Research catalogue | Reusable source records, bibliographic metadata, DOI normalization, local search, project associations | No broad academic search, arbitrary page fetching, OCR, or source verification |
| Research intake | User-supplied DOI metadata from public Crossref/DataCite, URL reference registration, local PDF text extraction, provenance, and human metadata review | No arbitrary URL fetching, OCR, automatic claim extraction, or scientific verification |
| Content planning | Educational plans, audience assumptions, scope boundaries, learning objectives, ordered chapters, claim traceability, duration and evidence-coverage findings | No automated truth verdicts or media production |
| Script development (Phase 4 review branch; not yet in main) | Approved-plan scaffolds, optional provider-neutral AI narration, prompt/output provenance, mandatory human review, structural validation, immutable revision checkpoints | No automatic translation, sentence-level citation verification, or synchronized bilingual alignment |
| Workflow engine | Stage-scoped tasks, dependencies, blockers, deterministic progress, validated transitions, and transactional audit history | Local single-user only; no task ownership, notifications, hosted dashboard, or distributed execution |
| Claim management | Reusable claims, project associations, source-linked evidence relationships | Recorded evidence is not a truth verdict or automatic fact-check |
| Evidence passages | Independently identified passages; supports/contradicts/contextualizes; multiple passages per source; summary counts | No automated evidence extraction or credibility scoring |
| Documents and citations | Documents, ordered sections, citations to claims, bibliography derivation, structural validation | No rich editor, inline character anchors, citation-style rendering, or automatic writing |
| Revisions | Immutable saved document revisions, stable revision IDs, comparison, historical section/citation/claim wording | No restore/branching workflow or editorial approval system |
| Revision snapshots | Immutable evidence-passage and bibliography snapshots; legacy-vs-complete marker | Only revision-scoped research evidence is snapshotted |
| Revision export | Deterministic offline package with Markdown, canonical JSON, SHA-256 manifest, atomic no-replace publication on supported Windows/Linux paths | Export is not media production or YouTube publishing |
| Quality automation | Ruff lint/format and pytest in GitHub Actions | No full documentary editorial/scientific QA engine |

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
- `script_development.py`, `script_generation.py`, `script_generation_repositories.py`, `script_providers.py`, and `script_cli.py` on the Phase 4 review branch: approved-plan scaffolds, inherited claim citations, optional provider-neutral AI narration, prompt/output provenance, mandatory human review, structural validation, and revision checkpoints.
- `revision_export.py`: deterministic serialization, checksums, staging, and safe package publication.
- `cli.py` and `__main__.py`: command-line entry point and project/research commands.
- `tests/`: domain, repository, service, migration, CLI, revision, and export regression coverage.

The current layering is adequate for the next milestones. Do not perform a broad rewrite without a concrete defect or a demonstrated boundary problem.

## 4. Persistence and compatibility

- Main schema version: **12**; Phase 4 review-branch schema version: **13**.
- Migration v10 → v11 adds content plans, learning objectives, ordered chapters, and chapter-to-claim relationships without rewriting existing records.
- Migration v11 → v12 adds workflow tasks, dependencies, blockers, and events without rewriting existing projects, content plans, research, evidence, documents, or revisions.
- Phase 4 branch migration v12 → v13 adds script-to-plan provenance and AI-generation prompt/output/review records without rewriting existing documents, citations, or revisions. This migration is not on main until PR #39 is merged.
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
- AI-assisted research, claim generation, automatic translation, or fact-checking. Phase 4 supports optional provider-neutral narration drafts, but does not certify factual correctness or sentence-level citation support.
- Multi-user workflow ownership, assignments, notifications, hosted progress dashboards, and distributed workflow execution. Local stage/task orchestration, dependencies, blockers, progress, and audit events are implemented.
- Scene/shot planning, narration budgeting, and synchronized Persian/English scripts. Phase 4 generates separate language-specific drafts from separate approved plans but does not synchronize translations or allocate narration timing.
- Editorial/scientific QA beyond current structural validation and evidence summaries.
- Media asset library, rights/licensing records, storyboard, shot list, and asset versioning.
- Voice recording/synthesis, subtitles, image/animation generation, editing, rendering, and transcoding.
- YouTube authentication, upload, scheduling, channel analytics, and publication retry management.
- Hosted API, web dashboard, user authentication, multi-user permissions, and Telegram integration.
- Production job queues, distributed processing, observability, and operational backup/restore tooling.

## 7. Change policy

When a capability is added, update this baseline and the relevant milestone contract in the same pull request. Mark it implemented only after the code is on `main` and the required CI matrix has passed.
