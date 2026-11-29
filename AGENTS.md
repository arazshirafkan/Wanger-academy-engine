# Development guidance

- Keep application code in `src/wanger_academy_engine/` and tests in `tests/`.
- Keep domain models and pipeline contracts independent of the CLI.
- Use the Python standard library for runtime functionality unless a concrete
  requirement justifies a new runtime dependency.
- Do not add paid services, external APIs, AI models, or media rendering tools
  without an explicit project decision.
- Keep public interfaces small, typed, and covered by focused tests.
- Do not commit secrets, personal data, generated media, or local project data.
- Before proposing changes, run `ruff check .`, `ruff format --check .`, and
  `pytest`.
