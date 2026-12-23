# Phase 12.5: Local Web Application

**Status: in progress**
**Baseline:** Phase 12, schema v19
**Branch:** feat/phase-12-5-web-interface

## Objective
Add a practical, responsive, bilingual web interface for the existing local-first Wanger Academy Engine without replacing the CLI, duplicating domain rules, or introducing paid/hosted dependencies.

The web application is a presentation and application layer over existing SQLite-backed services and repositories. CLI workflows remain supported and share the same database.

## Product requirements
1. Central dashboard: project counts, stage progress, active work, recent activity, blockers, and production readiness.
2. Project management: create, list, inspect, edit, archive, and restore projects through existing project services.
3. Production progress: stage/task status, dependencies, blockers, progress, and workflow history; actions use existing transition guards.
4. Research management: search and inspect sources, register references, review intake and smart-research candidates, and inspect evidence provenance.
5. Script editor: browse documents and sections, edit content, inspect citations/bibliography, create and compare revisions, and run quality reports.
6. Storyboard editor: browse scenes, ordering, script-section and claim links, visual briefs, attached assets, and rights readiness.
7. Media library: project-scoped asset metadata, local file references, hashes, rights/attribution, and safe preview of supported local media.
8. Video preview: preview an existing rendered local MP4 and inspect its render manifest; do not imply preview means approved release.
9. Publishing management: inspect release packages, readiness, upload/schedule state, and require explicit confirmation before external writes.
10. Reports and analytics: quality reports, production status, release history, and imported/API analytics snapshots.
11. Persian and English: complete translations, language switch, correct RTL/LTR, Persian-capable typography, locale-aware dates/numbers.
12. Responsive layout: usable desktop, tablet, and mobile layouts, keyboard navigation, and accessible labels.

## Architecture decisions
- Keep this phase local-first and single-user. No accounts, multi-tenancy, cloud sync, or remote exposure.
- Add optional web dependencies; do not make them mandatory for CLI users.
- Serve UI and API from one local origin; bind to loopback by default. Non-loopback binding requires explicit acknowledgement and documented security implications.
- Reuse existing service/repository/domain layers. HTTP handlers must not issue ad-hoc SQL or bypass domain validation.
- Reuse SQLite and its migration lifecycle. No migration solely to render UI state.
- Keep browser assets build-free and vendor-free where practical; no paid APIs, telemetry, external fonts, CDN runtime dependency, or required internet access.
- Protect mutations against CSRF, validate input server-side, constrain filesystem access to configured project/media roots, and never expose arbitrary local paths or secrets.
- External publishing remains guarded by existing approval and reconciliation safeguards. Clearly distinguish preview, package, and actual publish operations.

## Delivery sequence
### 12.5.1 — Web foundation
- Optional web dependencies and wanger-academy web command.
- Loopback-only server, health endpoint, static asset delivery, safe configuration.
- API error model, request validation, CSRF/origin protection, and integration tests.

### 12.5.2 — Dashboard and projects
- Bilingual responsive shell and navigation.
- Dashboard aggregates and project CRUD/archive/restore.
- Workflow progress, tasks, blockers, and history.

### 12.5.3 — Research and writing
- Research catalogue/intake/smart-research views.
- Script editor with revision and citation context.
- Quality review reports.

### 12.5.4 — Visual production
- Storyboard scene editor.
- Media metadata library and rights readiness.
- Safe local media previews and rendered-video preview.

### 12.5.5 — Release and analytics
- Release package/readiness screens.
- Explicitly guarded publishing actions.
- Reports and analytics snapshot views.

### 12.5.6 — Hardening and acceptance
- Persian/English parity, RTL/LTR, responsive checks.
- Accessibility, security, and regression tests.
- Browser-level smoke tests where available; deterministic fake fixtures for unavailable browser/device or external-service environments.
- Documentation for install, run, backup, network exposure, and troubleshooting.

## Acceptance criteria
- Existing CLI tests and commands continue to work unchanged.
- A clean install without the web extra still supports the CLI.
- With the web extra installed, the app starts locally and opens a functional dashboard.
- Displayed data comes from the same SQLite-backed domain services as the CLI.
- Project, workflow, research, script, storyboard, asset, release, and analytics screens use real domain operations, not decorative mock data.
- Mutations have server-side validation and audit behavior consistent with the domain.
- External publishing requires explicit confirmation and preserves existing safety gates.
- Persian and English are complete, with correct RTL/LTR and usable mobile/desktop layouts.
- Tests cover success, invalid input, missing records, origin failures, unsafe paths, and simulated unavailable external services.
- Documentation distinguishes verified local tests from simulated integrations and live external operations.