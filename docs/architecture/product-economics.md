# Product Plans and Economics

Phase 24 adds a local-first workspace entitlement and cost-metering layer. It is
intentionally separate from the project domain schema and uses
`.economy.sqlite3` beside the primary database.

## Plans

| Entitlement | Free | Professional | Team |
|---|---:|---:|---:|
| Monthly AI credits | 100 | 1,000 | 5,000 |
| Projects per workspace | 3 | 25 | 100 |
| Workspace members | 3 | 5 | 10 |
| Render output allowance | 60 min | 600 min | 3,000 min |

These are initial product defaults, not researched market prices or a promise
that remote compute is free. Paid plan prices remain unset. A Pro/Team request
is recorded as pending; it does not change entitlements, collect payment, or
create a subscription. An operator can assign a plan through the internal
`EconomyStore.set_plan` hook only after the commercial and payment decisions
have been made.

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
- `POST /api/economy/plan-requests`: owner/admin request for Pro or Team.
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
  expire after two hours.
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
