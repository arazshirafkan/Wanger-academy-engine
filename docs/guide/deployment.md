# Installation, deployment, and recovery

## Personal computer

`start-windows.bat` and `start.sh` create `.venv`, install the web application, and open it. The
server listens on `127.0.0.1` only. Data lives in `data/` inside the project folder:
`wanger_academy.db`, its `.sqlite3` companions, and `wanger_academy.db.files` (media).

## Private server

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[web,security]"
export WANGER_SECRETS_KEY="$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
export WANGER_ALLOW_REMOTE=1
export WANGER_PUBLIC_ORIGIN=https://studio.example.com
wanger-academy --database /srv/wanger/wanger.db web --host 0.0.0.0 --port 8765
```

Generate `WANGER_SECRETS_KEY` once and keep it in the service's secret store. Losing it makes
saved API keys and platform tokens unreadable. Put a reverse proxy with TLS in front, allow
uploads up to the configured media size, and block direct access to port 8765. Run **one**
application process: jobs and SQLite are designed for a single host. For a separate worker,
start the web process with `--no-worker` and run `wanger-academy --database … infra worker`.
That worker renders videos only: scheduled publishing runs inside the web process, so do not use
`--no-worker` on an installation that publishes.

## Settings

| Variable | Purpose |
|---|---|
| `WANGER_SECRETS_KEY` | Fernet key for stored API keys and tokens. Without it the system keyring is used. |
| `WANGER_ALLOW_REMOTE`, `WANGER_PUBLIC_ORIGIN` | Both are required to listen beyond loopback. |
| `WANGER_ALLOW_SIGNUP=1` | Let visitors create accounts. Off by default. |
| `WANGER_DEFAULT_PLAN` | Plan for new workspaces: `free`, `student`, `professional`, `studio`, `enterprise`. |
| `WANGER_FILE_STORAGE_ROOT`, `WANGER_FILE_ENCRYPTION_KEY` | Media location and optional encryption at rest. |
| `WANGER_AI_DEFAULT_PROVIDER`, `WANGER_AI_DEFAULT_MODEL`, `WANGER_AI_BASE_URL` | Administrator's default AI provider. |
| `WANGER_GEMINI_API_KEY`, `WANGER_OPENAI_API_KEY`, `WANGER_AI_API_KEY` | Administrator keys; never sent to browsers. |
| `WANGER_ALLOW_LOCAL_AI=1` | On a remote installation, allow users to reach models on the server itself. |
| `WANGER_SPEECH_MODEL` | Speech model of the configured AI provider, offered as a cloud voice. |
| `WANGER_PIPER_VOICES`, `WANGER_PIPER_BINARY` | Folder of Piper `.onnx` voices and its executable. |
| `WANGER_<PLATFORM>_CLIENT_ID`, `…_CLIENT_SECRET` | Publishing apps shared by all workspaces. |
| `WANGER_LINKEDIN_VERSION` | LinkedIn API version header. |
| `WANGER_SUBTITLE_FONT` | Font family used for text in videos. |

## Backup and restore

Settings → Download backup, or `wanger-academy infra backup-bundle backup.zip`. Restore with the
application stopped: `wanger-academy infra restore-bundle backup.zip --safety-backup before.zip`.
Bundles contain databases only. Copy the media folder and keep `WANGER_SECRETS_KEY` separately.
Test a restore before relying on it.

## Account recovery

An administrator creates a one-hour link in Settings → Users. If the owner is locked out, run on
the server:

```bash
wanger-academy --database /srv/wanger/wanger.db infra recover-account owner@example.com --origin https://studio.example.com
```

With `start.sh`/`start-windows.bat` omit `--database` and `--origin` and use the program inside
`.venv`. No email is sent; this installation has no mail service.

## Before offering this to the public

This is a single-host application. A public service additionally needs an independent security
review, a chosen payment provider and prices, email delivery, terms and privacy documents,
monitoring, and a tested off-site backup. None of these is included or implied.
