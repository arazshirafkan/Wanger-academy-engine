# Project Management Architecture

**Status:** Implemented in the current main branch  
**Persistence:** SQLite, transactional migrations  
**Runtime policy:** Python standard library and SQLite only

## 1. Purpose

Project Management owns the documentary-project record and its high-level
workflow metadata. A project is the organizing container for research,
claims, documents, and the later production workflow. It is not itself a
script, publication, or automated pipeline execution.

## 2. Project domain

The immutable `DocumentaryProject` model contains:

- Stable UUID identity and required non-empty title.
- Optional summary, topic, and intended audience.
- A set of two-letter lowercase language codes.
- A lifecycle status: `active`, `on_hold`, or `completed`.
- Creation and update timestamps normalized to timezone-aware UTC.
- Optional target release date.
- The ordered standard workflow stages.
- Optional `archived_at` timestamp.

The model validates its fields and preserves exactly five stages in the
standard order. Each `PipelineStage` contains a stage type, status, and
optional notes.

## 3. Workflow stages

Every new project receives these stages in order:

1. Research
2. Writing
3. Production
4. Review
5. Publication

Each stage has one of three statuses: `pending`, `in_progress`, or
`complete`. These are persisted workflow indicators, not an automation
engine. The current implementation does not automatically advance stages,
enforce cross-stage prerequisites, assign people, create tasks, or trigger
external services.

The project lifecycle status and stage statuses are separate concepts. For
example, a project can be `on_hold` while its Research stage remains
`in_progress`.

## 4. Archive semantics

Archiving is independent from `ProjectStatus`. The lifecycle enum contains
only `active`, `on_hold`, and `completed`; there is no `archived`
lifecycle value.

The authoritative archive indicator is `archived_at`:
- `NULL`: the project is not archived.
- A UTC timestamp: the project is archived.

Archive and restore operations are performed through the project service and
repository, not by changing the ordinary lifecycle status. The system also
records archive/restore events in `project_archive_events`. Updating normal
project metadata preserves the stored archive state.

Archived projects are excluded from the default project list. Use the
`--archived` option to list archived projects.

## 5. Persistence and layer boundaries

The implementation separates responsibilities:

- `models.py`: immutable domain types and validation.
- `repositories.py`: SQLite persistence, row conversion, and transactional
  archive/restore event handling.
- `services.py`: project use cases, existence checks, and orchestration.
- `cli.py`: argument parsing and human/script-friendly command output.
- `storage.py`: database connection and schema initialization/migrations.

Repository SQL uses parameterized values. Project updates preserve creation
timestamps and archive state. Archive/restore writes the project state and
event record transactionally.

## 6. CLI contract

The current project command family includes:

```text
wanger-academy project create <title> [metadata options]
wanger-academy project list [--archived]
wanger-academy project show <project-uuid>
wanger-academy project update <project-uuid> [field options]
wanger-academy project archive <project-uuid>
wanger-academy project restore <project-uuid>
wanger-academy project unarchive <project-uuid>
```

The `unarchive` command is an alias for `restore`. The global
`--database` option selects a non-default SQLite database and must appear
before the command.

## 7. Explicit current limitations

Project Management currently provides metadata and persisted stage status.
It does not provide:
- Automatic workflow execution or stage-transition rules.
- Task assignment, deadlines per stage, notifications, or collaboration.
- Approval gates, release promotion, or publishing state.
- A graphical project dashboard or Telegram/web integration.

These capabilities require separate product and architecture decisions. Do
not implement them implicitly as part of project CRUD or archive handling.

## 8. Data integrity and compatibility

- Project and stage domain values are validated before persistence.
- Stage order is fixed and contains exactly one of each standard stage.
- Archive state is represented by `archived_at`, not the lifecycle enum.
- Archive/restore history is stored separately from ordinary metadata.
- Existing project, stage, and association data must remain intact through
  sequential schema migrations.
- Unsupported future schema versions must continue to fail safely.
