# Wanger Academy Engine

An open-source, modular Python foundation for organizing the research, writing,
production, quality review, and publishing workflows for bilingual engineering
documentaries. The current version provides only a minimal project model,
pipeline stage contract, and command-line entry point.

## Requirements

- Python 3.11 or newer
- pip

## Development setup

```bash
python -m venv .venv
```

Activate the virtual environment, then install the project and development tools:

```bash
python -m pip install -e ".[dev]"
```

## Run

```bash
python -m wanger_academy_engine
```

The initial CLI prints the project name and version. It does not call external
services or produce media.

## Checks

```bash
ruff check .
ruff format --check .
pytest
```

## Project layout

Application code lives under `src/wanger_academy_engine/`, with tests in
`tests/`. The engine currently defines only foundational typed models and
pipeline contracts; media generation and integrations are out of scope.
