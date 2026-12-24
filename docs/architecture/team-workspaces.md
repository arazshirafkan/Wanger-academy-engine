# Team Workspaces and Collaboration

Phase 20 adds workspace-scoped project access and team collaboration to the
existing local-first web application. Account credentials and opaque sessions
remain in the identity sidecar database. Workspace membership, project
assignment, invitations, comments, approvals, and activity are persisted in
the primary domain database through schema v21.

## Workspaces and migration

- Each existing account receives a personal workspace if it has no membership.
- Existing projects are assigned to the original active owner workspace during
  backfill; project records and their IDs are not rewritten.
- New projects are assigned to the currently selected workspace.
- Project lists and dashboard totals are filtered to the active workspace.
- A workspace is selected by a validated `X-Wanger-Workspace` request header;
  omitted headers resolve to the user's first membership.
- Every project-scoped API request validates the project/workspace association.
  Direct document, section, revision, script, storyboard, scene, asset,
  narration-track, and content-plan IDs are resolved to their owning project
  before the route is allowed to run.

## Roles

| Role | Read | Edit production data | Comment | Approve stages | Manage members |
|---|---:|---:|---:|---:|---:|
| Owner | Yes | Yes | Yes | Yes | Yes |
| Admin | Yes | Yes | Yes | Yes | Yes |
| Editor | Yes | Yes | Yes | No | No |
| Reviewer | Yes | No | Yes | Yes | No |
| Viewer | Yes | No | No | No | No |

Workspace roles are checked by API middleware and by collaboration handlers;
hiding a button in the browser is not the security boundary. Owner membership
cannot be changed or removed through the regular member-management endpoints.
Global installation-level secrets and operator controls continue to use the
existing IdentityStore permissions.

## Invitations

- Workspace owners/admins can invite an email with admin, editor, reviewer, or
  viewer role.
- Invitation tokens are generated with a cryptographically secure random
  source. Only a SHA-256 token hash is stored.
- Invitations expire after seven days and can be accepted only once by an
  account authenticated or created with the invited email address.
- Acceptance can create a new account with a minimum 12-character password or
  authenticate an existing account.
- The API returns the raw token once so the owner can copy a link. No SMTP,
  third-party email provider, or email-delivery claim is included.

## Script collaboration

Comments are shared within the workspace and can optionally target a script
section. Authors, timestamps, and resolution metadata are retained. Comments
are not live co-editing or presence indicators; updates are fetched when the
workspace view is refreshed.

## Production approvals

Reviewers, admins, and owners can append an approved/rejected decision for one
of the five project stages, with an optional note. Decisions are immutable
history records from the API perspective and appear in the team activity feed.
They do not automatically transition the underlying workflow stage or bypass
existing task/dependency/blocker completion rules.

## Activity history

The workspace activity feed records workspace creation, invitation creation and
acceptance, member role changes/removals, script comments and resolutions,
stage approvals/rejections, and project API mutations. Activity details avoid
recording passwords, invitation tokens, API keys, or request bodies.

## Security and operational boundaries

- Cross-workspace project and mapped project-resource IDs return not-found,
  avoiding disclosure that another workspace owns the resource.
- Workspace selection is validated against the authenticated user's membership.
- Invitation acceptance is the only team endpoint that is public; the token,
  invited-email match, expiry, one-time acceptance, and same-origin mutation
  checks are required.
- Viewer/reviewer/editor restrictions are enforced server-side.
- Existing global research catalogue, provider credentials, runtime settings,
  and local render queue remain installation-wide. They are not represented as
  workspace-private in this phase.
- Managed binary document storage and render output paths retain their existing
  confinement controls; future hosted deployments still require deployment-
  level tenant storage and backup isolation review.

## Validation

Schema v21 migration tests verify that legacy projects survive the upgrade and
that foreign keys remain valid. Web integration tests exercise invitation
acceptance, workspace isolation, reviewer approvals, viewer denial, and team
activity. GitHub Actions is the cross-platform acceptance gate.
