# Wanger Academy Engine Roadmap

**Roadmap status:** Phases 0–12 completed and merged to main via reviewed PR #52; Phase 12.5 in progress
**Current schema:** v19
**Current implementation baseline:** main after Phase 12 AI-Assisted Script Generation
**Policy:** free/open-source tooling first; no paid API, hosted dependency, or service requiring a payment method without a separate explicit decision.

## Phase 12.5: Local Web Application

**Status: in progress; registered on branch feat/phase-12-5-web-interface.**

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
- Reuse existing services/repositories and schema v19 unless a demonstrated domain requirement justifies a migration.
- No paid service, required cloud hosting, telemetry, or runtime CDN dependency.
- CSRF/origin protection, server-side validation, safe local-file boundaries, and existing publishing safeguards are mandatory.

Delivery and acceptance details: docs/superpowers/specs/2026-12-23-web-interface-design.md.