# Phase 14: Complete Web Workspace Integration

**Status: specification prepared; implementation not started**  
**Base:** merged Phase 12.5 web foundation and Phase 13 runtime/security  
**Domain schema baseline:** v19  
**Branch:** `feat/phase-14-web-workspace-integration`

## Objective

Turn the merged web shell into a complete, secure, bilingual workspace over the existing Wanger Academy domain workflows. The CLI remains a first-class interface and source of truth. The web application must expose real service-backed operations, not placeholder screens or mock business data.

Phase 12.5 delivered the initial web foundation (dashboard, project lifecycle, workflow and research-source listing). Phase 13 delivered the first operational/security layer (accounts, sessions, roles, managed file primitives, backup/restore, durable single-host jobs, resource controls, logging, provider key handling, usage budgets, and guarded remote binding). Neither merge means the remaining product screens are complete.

## Non-goals and constraints

- Do not rewrite the domain architecture or duplicate business rules in HTTP handlers.
- Do not introduce a mandatory hosted service, paid API, telemetry, runtime CDN, or required cloud dependency.
- Keep CLI-only installs functional without web/security extras.
- Keep the domain schema at v19 unless a concrete, reviewed domain requirement proves a migration necessary.
- Keep local loopback operation as the default. Remote operation remains an explicit, documented operator action behind TLS and network controls.
- Use the existing identity/session and role enforcement on every protected API route. Do not rely on hidden buttons or browser checks for authorization.
- Never expose arbitrary filesystem paths, secrets, raw tokens, or unbounded file contents.
- External publishing, upload, scheduling, and destructive actions require explicit confirmation and preserve existing reconciliation/safety gates.
- Live external services are not required for CI. Use deterministic fakes and clearly label simulated coverage.

## Delivery workstreams

### 14.1 — API and authorization audit
- Inventory every existing web route and classify it as public, authenticated read, authenticated write, or owner/admin operation.
- Ensure all protected routes use the central session and role dependencies.
- Verify object-level project scoping and prevent cross-project identifier substitution.
- Add request size, pagination, timeout, and response-shape limits where appropriate.
- Verify CSRF/Origin behavior for local and reverse-proxy deployments, including missing, malformed, and untrusted Origin headers.
- Add security regression tests for unauthenticated access, role escalation, disabled accounts, expired/revoked sessions, path traversal, symlinks, and oversized payloads.

### 14.2 — Script and editorial workspace
- Browse project documents and script lifecycle states.
- Read and edit sections through existing document/script services.
- Show citations, claim/evidence context, bibliography, revision history, and revision comparison.
- Run deterministic editorial/technical quality reports.
- Preserve immutable revisions and explicit review/approval transitions.
- Make Persian/English editing usable with correct direction, keyboard behavior, and safe text rendering.

### 14.3 — Storyboard and media workspace
- Browse storyboards and ordered scenes for a project.
- Create/edit/reorder scenes and manage script-section and claim links through existing services.
- Browse project assets, hashes, rights/attribution, and readiness findings.
- Add bounded, root-confined file ingestion and safe image/video preview only after threat-model review.
- Never interpret a recorded license or rights status as legal certification.
- Ensure media mutations preserve audit/provenance history.

### 14.4 — Render and video review
- Inspect render manifests and readiness failures.
- Enqueue approved render jobs through the durable queue.
- Show job state, bounded logs, retries, and cancellation semantics where safe.
- Preview local rendered MP4 files through an authorized, range-aware endpoint constrained to managed storage.
- Clearly separate render completion, editorial approval, release packaging, and publication.

### 14.5 — Release, publishing, and analytics
- Browse release packages and validation findings.
- Display upload/schedule state and reconciliation status.
- Require explicit confirmation for every external write; default visibility remains private.
- Expose existing analytics snapshots, date coverage, comparisons, and cautious diagnostics.
- Use fake OAuth/provider clients in automated tests; live OAuth acceptance remains opt-in.

### 14.6 — Dashboard and operations
- Add meaningful recent activity, blockers, job queue health, storage/backup status, and provider usage/budget views.
- Expose owner-only account administration and safe credential status/configuration flows.
- Do not display secrets or imply that a backup exists unless a verified backup record/file is available.
- Surface operational warnings without leaking sensitive exception details.

### 14.7 — Localization, accessibility, and responsive UX
- Complete Persian and English translations for all screens, errors, empty states, confirmations, and status labels.
- Verify RTL/LTR layout, keyboard navigation, focus management, semantic labels, contrast, and mobile/tablet/desktop behavior.
- Do not depend on external fonts or network assets.

### 14.8 — Packaging, docs, and release hardening
- Verify clean CLI-only install and optional web/security install.
- Verify package data includes all static assets in wheel builds.
- Document local setup, first-owner bootstrap, role model, file storage, backups, restore drills, worker supervision, hosted reverse-proxy deployment, and incident recovery.
- Update README, roadmap, architecture baseline, and troubleshooting docs in the same delivery.
- Keep production deployment explicitly unsupported until TLS, persistent volumes, keyring, network restrictions, monitoring, restore drills, and security review are completed.

## Test and acceptance gates

1. Full existing pytest suite and Ruff lint/format pass.
2. Required GitHub Actions matrix passes on Ubuntu and Windows with Python 3.11 and 3.14.
3. Every web route has tests for its authorization class and expected failure cases.
4. Integration tests exercise real SQLite/domain services with isolated temporary databases.
5. Security tests cover authentication, role boundaries, object/project isolation, CSRF/Origin, path traversal, symlinks, file size limits, and session revocation.
6. Browser-level smoke tests run when a browser harness is available; otherwise deterministic API/UI contract tests are used and the limitation is recorded.
7. No screen advertised as implemented may display placeholder text or fabricate domain data.
8. Publishing and live provider tests remain opt-in and are not represented as executed when only fakes were used.
9. Documentation accurately distinguishes local tests, simulated integrations, and live external operations.
10. Phase 14 is complete only when all workstreams and acceptance gates are satisfied on `main`.

## Delivery order

1. Audit route coverage, auth dependencies, and security boundaries before adding more UI.
2. Complete script/editorial APIs and screens.
3. Complete storyboard/media APIs and screens.
4. Complete render job and video review flows.
5. Complete release/publishing/analytics screens.
6. Complete operations dashboard and account administration UX.
7. Finish localization/accessibility/responsive checks.
8. Run full matrix, review docs, and merge only after all gates pass.

## Explicit residual risks

Phase 13 is a first operational baseline, not a production security certification. MFA, password recovery/email verification, fine-grained per-project tenancy, distributed multi-host queues, and automated encrypted off-site backup are not included. The initial managed file API does not automatically migrate existing research/media artifacts. A single-host SQLite queue is not suitable for multi-host distributed execution. Hosted deployment requires operator-managed TLS, persistent storage, network controls, keyring/secrets, monitoring, and restore drills.
