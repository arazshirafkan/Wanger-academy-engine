# Workflow Engine

**Status:** Implemented in PR #35  
**Schema:** v12  
**Runtime:** Python 3.11+, SQLite, standard library only

## Purpose

The workflow engine turns the five persisted project stages into an auditable, task-based process. It remains local and single-user; it does not introduce accounts, task owners, notifications, background workers, or hosted services.

## Domain model

- A task belongs to exactly one project and one of the five standard stages.
- Task statuses are pending, in_progress, completed, and cancelled.
- Priorities are low, normal, high, and critical. Due dates are calendar dates.
- A task may depend on another task in the same project and the same or an earlier stage. Self-dependencies, duplicate edges, later-stage dependencies, cross-project edges, and dependency cycles are rejected.
- Blockers may apply to an entire stage or one task. Resolution requires a non-empty explanation.
- Stage transitions are pending -> in_progress -> complete. A completed stage can be reopened to in_progress only with a reason.
- Completed or cancelled tasks can be reopened only with a reason, and only after their stage has been reopened. Other invalid status transitions are rejected.

## Completion rules

- A task can be completed only when every dependency is completed and it has no unresolved task-level blocker.
- A stage can be completed only when every task is completed or cancelled and there are no unresolved blockers.
- Cancelling a task is an explicit terminal decision and does not count as completed work. Cancelled tasks are excluded from the progress denominator.
- Project and stage progress are calculated from persisted task states. If there are no eligible tasks, progress is 0%, not an invented 100%.
- Workflow operations reject archived, on-hold, and completed projects.

## Audit history

Every task creation/status transition, dependency addition/removal, blocker creation/resolution, and stage transition appends a workflow event in the same SQLite transaction as the corresponding state change.

## CLI

```text
wanger-academy workflow task add <project-id> <stage> <title> [--priority normal] [--due-date YYYY-MM-DD]
wanger-academy workflow task list <project-id> [--stage research]
wanger-academy workflow task status <task-id> <pending|in_progress|completed|cancelled> [--note REASON]
wanger-academy workflow dependency add <task-id> <depends-on-task-id>
wanger-academy workflow dependency remove <task-id> <depends-on-task-id>
wanger-academy workflow blocker add <project-id> <stage> <description> [--task-id UUID]
wanger-academy workflow blocker list <project-id> [--open-only]
wanger-academy workflow blocker resolve <blocker-id> --note REASON
wanger-academy workflow stage <project-id> <stage> <pending|in_progress|complete> [--note REASON]
wanger-academy workflow progress <project-id>
wanger-academy workflow history <project-id> [--limit 100]
```

## Persistence and migration

Schema v11 -> v12 adds workflow_tasks, workflow_task_dependencies, workflow_blockers, and workflow_events. The migration is transactional and does not rewrite existing project, content plan, research, evidence, document, revision, or intake records.

## Non-goals

- User accounts, task ownership, multi-user collaboration, notifications.
- Custom milestone records independent of the five fixed project stages; the five stage transitions are the current milestone structure.
- Automatic stage advancement or external production actions.
- Recurring tasks, scheduling engines, job queues, and distributed execution.
- Web dashboards, API endpoints, or Telegram integration.
- AI-generated task plans or automatic truth verification.

## Acceptance criteria

- Existing schema-v11 databases migrate atomically to v12 without data loss.
- Task and blocker records validate domain types and persist round-trip.
- Dependencies reject cross-project, later-stage, duplicate, self, and cyclic relationships.
- Task completion enforces dependency and task-blocker rules.
- Stage completion enforces task and blocker rules.
- Reopening terminal work requires a reason.
- Progress is deterministic and derived from non-cancelled tasks.
- Audit events are written atomically with state changes.
- CLI behavior and failures are covered by tests.
- Ruff and the complete pytest matrix pass on Ubuntu and Windows with Python 3.11 and 3.14.
