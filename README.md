# Wanger Academy Engine

An open-source, modular Python foundation for organizing the research, writing,
production, quality review, and publishing workflows for bilingual engineering
documentaries.

The current version provides immutable project and pipeline-stage models, SQLite
persistence with schema migrations, an application service layer, and a command-line
interface (CLI). Media generation and external integrations are not implemented yet.

## Requirements

- Python 3.11 or newer
- pip

## Installation

Create and activate a virtual environment:

```bash
python -m venv .venv
```

Install the project and development tools:

```bash
python -m pip install -e ".[dev]"
```

## CLI

Run the CLI:

```bash
wanger-academy --help
```

The module entry point is also available:

```bash
python -m wanger_academy_engine
```

The global `--database` option selects a SQLite database file. If omitted, the
application uses `data/wanger_academy.db` under the project root.

### Create a project

```bash
wanger-academy project create "Bridge documentary" \
  --summary "A documentary about bridge engineering" \
  --topic infrastructure \
  --audience "Engineering students" \
  --language en --language fa \
  --target-release-date 2028-04-05
```

Language options accept two lowercase letters and can be repeated.

### List and inspect projects

```bash
wanger-academy project list
wanger-academy project list --archived
wanger-academy project show <PROJECT_UUID>
```

The list command shows unarchived projects by default. Use `--archived` to list
archived projects.

### Archive and restore

```bash
wanger-academy project archive <PROJECT_UUID>
wanger-academy project restore <PROJECT_UUID>
```

`project unarchive` is also available as an alias for `project restore`.

### Update a project

Pass at least one field to change:

```bash
wanger-academy project update <PROJECT_UUID> \
  --title "Updated title" \
  --topic "Transport infrastructure" \
  --language en --language fa
```

Optional text fields and the target release date can be cleared with
`--clear-summary`, `--clear-topic`, `--clear-audience`,
`--clear-languages`, and `--clear-target-release-date`. The `--status`
option accepts `active`, `on_hold`, or `completed`.

### Use a specific database

Place the global database option before the command:

```bash
wanger-academy --database ./data/demo.sqlite3 project list
```

## Development checks

Run the quality checks from the repository root:

```bash
ruff check .
ruff format --check .
pytest
```

## Project layout

Application code lives under `src/wanger_academy_engine/`, with tests in
`tests/`. The current engine focuses on project metadata, ordered workflow stages,
SQLite persistence, and project-management commands. Media generation and external
service integrations remain out of scope.
