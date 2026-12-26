# Installation, deployment, and recovery

[فارسی](deployment.fa.md)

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
export WANGER_SETUP_CODE='choose-a-long-code'
export WANGER_PUBLIC_ORIGIN=https://studio.example.com
wanger-academy --database /srv/wanger/wanger.db web --host 0.0.0.0 --port 8765
```

The first page asks for `WANGER_SETUP_CODE` before it creates the owner, so a stranger cannot claim
a new server. Without the variable a random code is printed in the server's output.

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

| `WANGER_SETUP_CODE` | Code required to create the first owner on a public server. |
| `WANGER_MAX_UPLOAD_MB` | Largest accepted upload. |
| `WANGER_LOUDNESS_LUFS` | Loudness of finished videos; default `-16`, `off` to leave the sound as it is. |
| `WANGER_BACKUP_DIR` | Folder for backups, best on another disk. |
| `WANGER_UPLOAD_SCANNER`, `WANGER_UPLOAD_SCAN_FAILURE` | Malware scanner; see below. |
| `WANGER_EMAIL`, `WANGER_EMAIL_FROM`, `WANGER_SMTP_URL`, `WANGER_SMTP_USER`, `WANGER_SMTP_PASSWORD` | Outgoing email; see below. |
| `WANGER_LOG_FORMAT=json` | Structured log lines for log collectors. |
| `WANGER_METRICS_TOKEN` | At least 16 characters; turns on `/api/metrics` for that bearer token. |

## Email

Off by default. With `WANGER_EMAIL=smtp`, invitations, address confirmation, password recovery, and
optional notices are handed to your mail server:

```bash
export WANGER_EMAIL=smtp WANGER_EMAIL_FROM='Wanger <studio@example.com>'
export WANGER_SMTP_URL=smtps://mail.example.com:465   # or smtp://…:587, which uses STARTTLS
export WANGER_SMTP_USER=… WANGER_SMTP_PASSWORD=…
```

Settings → “Send a test email” reports only that the server accepted the message, not that it
arrived. `WANGER_EMAIL=file` writes messages to a folder for development and delivers nothing.

## Malware scanning

`WANGER_UPLOAD_SCANNER=clamd://127.0.0.1:3310` (or `clamd:///run/clamav/clamd.ctl`) uses ClamAV.
Any other value is run as a command with the file path added, for example Microsoft Defender's
`MpCmdRun.exe -Scan -ScanType 3 -DisableRemediation -File`. When a configured scanner does not
answer, uploads are refused; `WANGER_UPLOAD_SCAN_FAILURE=allow` accepts them with a warning in the
log. Without a scanner nothing is checked for malware.

## Health and logs

| Address | Meaning |
|---|---|
| `/api/health` | The process answers. |
| `/api/health/ready` | Database, disk, and workers can do their job; HTTP 503 otherwise. |
| `/api/metrics` | Counts for Prometheus-style collectors; needs `WANGER_METRICS_TOKEN`. |

Logs are in `<database>.logs/`, rotate at 5 MB, and have passwords and keys removed.

## Backup, recovery, and updates

See [Backup and restore](backup-and-restore.md) and [Security and accounts](security.md). On a
server, set `WANGER_BACKUP_DIR` to another disk, turn on daily encrypted backups, copy them off the
machine, and keep `WANGER_SECRETS_KEY` and `WANGER_FILE_ENCRYPTION_KEY` in the secret store.

To update: make a backup, stop the service, install the new version, start it, and check
`/api/health/ready`. The database is upgraded at the first start. An older version cannot open an
upgraded database; to go back, restore the backup with the older version.

## Before offering this to the public

This is a single-host application. A public service additionally needs an independent security
review, a chosen payment provider and prices, an email account, terms and privacy documents,
a monitoring service, and a tested off-site backup. None of these is included or implied.
