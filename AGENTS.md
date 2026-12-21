# Development guidance

## Architecture and scope

- Keep application code in `src/wanger_academy_engine/` and tests in `tests/`.
- Keep domain models and pipeline contracts independent of the CLI, SQLite, and external providers.
- Keep persistence in repositories and use-case orchestration in services.
- Prefer the Python standard library for runtime functionality. Add a dependency only for a documented requirement and an explicit project decision.
- Keep AI, source retrieval, media generation, storage, and publishing behind replaceable adapters. The core engine must remain usable without an AI provider or network access.
- Do not add paid services, external APIs, credentials, or media-rendering tools without an explicit project decision.
- Do not commit secrets, personal data, generated media, local databases, or machine-specific files.

## Changes and compatibility

- Keep public interfaces typed, small, and covered by focused tests.
- Every schema change must use the sequential migration framework, preserve existing data, and include migration and rollback coverage.
- Preserve immutable revision and snapshot semantics. Never rebuild historical content from mutable live records.
- Update the relevant architecture document, README, and roadmap when behavior or scope changes.
- Keep non-goals explicit. Do not describe planned capabilities as implemented.

## Validation and pull requests

- Open a focused pull request from a feature branch; do not push feature work directly to `main`.
- The required GitHub Actions matrix is Ubuntu and Windows on Python 3.11 and 3.14. Ruff lint, Ruff format, and the complete pytest suite must pass before merge.
- Local checks may be useful during development, but they do not replace the required GitHub Actions matrix.
- Report exactly which checks ran and their actual result. Never claim tests or formatting checks passed unless the corresponding CI run confirms it.
- Review the complete diff, migration impact, public API compatibility, failure behavior, and documentation before merge.
- Do not merge a pull request until its review and required CI are complete and the project owner has explicitly authorized the merge.
