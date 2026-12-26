# Production platform

The browser covers research, planning, scripts, narration, media, storyboards, editing,
rendering, repurposing, and publishing. Existing CLI commands and stored data keep working.

## Structure

| Layer | Modules |
|---|---|
| Studio data and routes | `production_studio.py`, `web_studio_routes.py`; schema v22 |
| Editor and rendering | `timeline_editor.py`, `media_process.py`, `rendering.py`, `job_runtime.py` |
| AI and speech adapters | `ai_providers.py`, `ai_assistant.py`, `speech_providers.py` |
| Publishing | `publishing_platforms.py` (adapters), `publishing_center.py` (state machine) |
| Repurposing | `repurposing.py`, `visual_cards.py` |
| Security | `secret_vault.py`, `infrastructure.py` (sessions, recovery, rate limits), `upload_scanner.py`, `http_safety.py` |
| Operation | `backup.py`, `diagnostics.py`, `media_tools.py`, `email_delivery.py`, `start.py` |
| Interface | `web_static/`: plain JavaScript, no build step, no third-party scripts |

Timelines, publishing, and secrets live in SQLite sidecars beside the main database and are
included in backup bundles.

## Rules the code enforces

- Only media whose rights are cleared and not expired can be rendered.
- Approved scripts return to draft when changed. Narration uses immutable revisions.
- An AI-written section must be accepted by a person before script approval.
- Posts need approval by default. Editing a post removes its approval.
- “Published” requires confirmation from the platform. An upload interrupted at the publish step
  is marked for a manual check and is not resent automatically.
- The same video is not sent twice to one account unless a person allows it.
- Saving an older editor version over a newer one is refused (HTTP 409).
- API keys and tokens are encrypted at rest and never returned by the API.
- Custom AI and webhook addresses must resolve to public hosts, except a local model on a local
  installation.

## AI

Presets: offline rules, Gemini, OpenAI, local models (Ollama, LM Studio), and other
OpenAI-compatible services. Requests pass workspace credits and the project budget, retry
transient failures, and may use an administrator-configured fallback. “Evidence check” compares
text with evidence saved in the project; it never declares a fact true.

## Limits

- Platform adapters, cloud AI, cloud speech, Piper, and AI images were tested against simulated
  servers or not at all, never against live accounts.
- Publishing runs inside the web process. One process per installation is supported.
- The browser preview approximates the FFmpeg output. Blur, fonts, and ducking can differ.
- Lower thirds, titles, camera moves, transitions, and effects are supported. Keyframed object
  animation, masks, chroma key, and frame-accurate multi-camera editing are not.
- Email and malware scanning work only after the operator connects a mail server or scanner.
  Payments do not exist.
- Larger installations: [scaling design](scaling-design.md). All limits for users:
  [known limitations](../guide/known-limitations.md).

## Tests

`tests/test_web_studio_flow.py` runs the API workflow with real eSpeak NG and FFmpeg and simulated
publishing. `tests/e2e/studio_flow.js` clicks through the same workflow in Chromium from an empty
installation and downloads the finished video; `editor_flow.js` then checks editing, saving, a lost
connection, and recovery. `upgrade_check.sh` does the same on data from an older version.
`tests/performance/measure.py` measures speed and memory. Platform, AI, and voice service tests use
simulated HTTP servers.
