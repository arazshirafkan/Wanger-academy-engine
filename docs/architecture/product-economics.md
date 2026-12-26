# Product Plans and Economics

Phase 24 adds a local-first workspace entitlement and cost-metering layer. It is
intentionally separate from the project domain schema and uses
`.economy.sqlite3` beside the primary database.

## Plans

| Entitlement | Free | Student | Professional | Studio | Enterprise |
|---|---:|---:|---:|---:|---:|
| Monthly AI credits | 100 | 400 | 1,000 | 5,000 | 50,000 |
| Projects per workspace | 3 | 10 | 25 | 100 | 1,000 |
| Workspace members | 3 | 3 | 5 | 10 | 200 |
| Render output (minutes) | 60 | 180 | 600 | 3,000 | 30,000 |
| Media storage (MB) | 2,048 | 10,240 | 51,200 | 204,800 | 2,048,000 |
| Publishing accounts | 2 | 4 | 10 | 30 | 200 |
| Maximum video height | 1,080 | 1,080 | 2,160 | 2,160 | 2,160 |

Earlier `pro` and `team` records are migrated to `professional` and `studio`.

These are initial product defaults, not researched market prices or a promise
that remote compute is free. Paid plan prices remain unset. An upgrade request
is recorded as pending; it does not change entitlements, collect payment, or
create a subscription. The installation operator assigns plans on the Plan & usage page or through
`PUT /api/admin/workspaces/{id}/plan`. This collects no payment. `PaymentProvider`
is the contract a future gateway adapter must satisfy; none is included. Local
installations start new workspaces on `studio` unless `WANGER_DEFAULT_PLAN` is set.

## AI credits and cost controls

Remote AI calls reserve credits before provider execution. The initial meter
charges one credit per 1,000 estimated tokens, rounded up with a one-credit
minimum. Successful calls settle against actual reported tokens, capped at the
reservation; failed calls release the reservation. Offline deterministic
assistance consumes no AI credits. The existing provider request/token/cost
budget remains a second, independent safety ceiling.

If token prices are configured in the AI budget, the AI event records an
estimated USD cost. Otherwise the event is explicitly marked unpriced; reports
must not interpret an unknown provider cost as zero. Processing events accept
operator-supplied duration and estimated cost, which supports render/compute
cost reporting without pretending the application can infer cloud invoices.

## APIs and access

- `GET /api/economy/plans`: plan catalogue and entitlements.
- `GET /api/economy`: active workspace plan, limits, and current-month usage.
- `POST /api/economy/plan-requests`: owner/admin upgrade request.
- `GET /api/economy/financial-report?month=YYYY-MM`: workspace-scoped cost report.
- `POST /api/economy/processing`: owner/admin records a processing-cost event.

Project creation and member invitations enforce their plan caps. Remote AI
analysis enforces monthly credits transactionally. Workspace isolation is
applied by the existing authenticated workspace middleware.

## Financial-report semantics

All monetary amounts are estimated USD, stored as integer micro-dollars, and
aggregated by month, event type, and category. The report exposes
`cost_complete=false` and an `unpriced_events` count whenever a remote AI
event has no configured token prices. These are operational estimates, not
invoices, tax records, accounting statements, or payment transactions.

## Deliberate non-goals

- No payment processor, card collection, subscription renewal, tax, invoice,
  refunds, or real-money charge is connected.
- No paid plan activates merely because a user requested an upgrade.
- No paid hosted model or service is enabled by default.
- Authenticated render enqueue reserves the manifest's declared output duration
  against the workspace's monthly render allowance. Successful worker execution
  settles the reservation; failed jobs release it, and abandoned reservations
  expire after 24 hours.
- Existing runtime provider budgets remain independent and should not be
  removed; plan credits are the customer-facing entitlement layer.

Use `wanger infra backup-bundle <destination.zip>` to create a verified
multi-database snapshot of the domain database and known SQLite sidecars,
including `.economy.sqlite3`. Restore with
`wanger infra restore-bundle <backup.zip> --safety-backup <before.zip>`.
The restore command verifies each database and checksum before replacing
targets. If any target already exists, a safety bundle is mandatory. The
bundle covers SQLite databases, not the external media directory or secrets;
back those up separately.
