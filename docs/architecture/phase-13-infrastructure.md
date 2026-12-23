# Phase 13: Runtime Infrastructure and User Security

**Status: implementation in progress on PR #54**  
**Base:** Phase 12.5 local web application branch  
**Domain schema:** remains v19; operational state uses a separate SQLite database.

## Goals

Provide a secure operational foundation without coupling deployment concerns to the documentary domain model. The CLI remains usable without the web or security extras. Local installation remains the default; remote binding is an explicit operator decision.

## Components

### Accounts, sessions, and permissions

- The first account created through the web bootstrap endpoint receives the owner role. Bootstrap is one-time and enforced inside the account-store transaction, not only by a UI check.
- Passwords are stored as salted scrypt hashes. Plaintext passwords are never persisted.
- Five consecutive failed logins temporarily lock the account for 15 minutes.
- Sessions use cryptographically random opaque tokens. Only SHA-256 token hashes are stored; sessions expire and can be revoked. Browser cookies are HttpOnly and SameSite=Strict, and Secure is enabled for HTTPS.
- Roles are owner, admin, editor, and viewer. The API checks read/write and administrative permissions server-side. Disabling an account revokes its active sessions.
- Identity/session records live in a separate *.identity.sqlite3 database so the domain schema and old single-user databases are not rewritten.

The initial account API is /api/auth/bootstrap, /api/auth/login, /api/auth/logout, and /api/auth/me. Bootstrap status is available at /api/auth/bootstrap/status. Account administration is under /api/admin/users.

### File storage

FileStore confines relative paths to a configured root, rejects symlinks and path traversal, enforces size limits, writes atomically, and applies restrictive POSIX directory/file permissions. EncryptedFileStore adds authenticated Fernet encryption when the optional security extra is installed. Its encryption key must be supplied by the operator and stored outside the repository and file tree. The authenticated web API exposes PUT/GET/DELETE under /api/files/{relative_path}. Set WANGER_FILE_STORAGE_ROOT to choose a private storage root. Set WANGER_FILE_ENCRYPTION_KEY to a Fernet key (generated with cryptography.fernet.Fernet.generate_key()) to encrypt new managed files at rest. Existing research/media workflows are not silently moved; callers must opt into the managed store and preserve their existing provenance records.

### Backups and recovery

DatabaseBackup uses SQLite's online backup API, then runs PRAGMA integrity_check before publishing a backup. Backups are published without overwriting an existing destination and include a SHA-256 digest. Restore validates the backup before replacing anything. If the target database already exists, a separate safety-backup destination is mandatory; the current database is preserved before restore. Stop application and worker processes before restoring a live database. The backup file is not encrypted by this component; protect it with encrypted disk/volume storage and off-site retention.

CLI:

~~~bash
wanger-academy infra backup ./backups/wanger.sqlite3
wanger-academy infra restore ./backups/wanger.sqlite3 --safety-backup ./backups/pre-restore.sqlite3
~~~

### Background jobs

JobQueue persists JSON jobs in a separate runtime SQLite database. It supports priority, delayed availability, idempotency keys, bounded retries, worker leases, expired-lease recovery, and worker ownership checks. JobWorker executes registered handlers and records completion/failure. The first CLI handler is the existing manifest-driven FFmpeg renderer:

~~~bash
wanger-academy infra render-enqueue ./exports/bridge.render.json
wanger-academy infra worker
wanger-academy infra worker --once
~~~

Workers are separate processes and should be supervised by the operating system or deployment platform. A single worker is suitable for local operation; hosted deployments should use a dedicated worker process and shared durable storage. The queue is SQLite-backed and is intended for a single host, not a distributed multi-host queue. Do not mount its database on an unreliable network filesystem.

### Provider usage and cost limits

AI script generation is wrapped by a transactional usage ledger. Each provider
has monthly request, input-token, and output-token quotas. New provider profiles
default to 100 requests, 200,000 estimated input tokens, and 100,000 output
tokens per UTC month. Owners can override these limits. If the provider's
per-million input/output prices are configured, the ledger also reserves and
records estimated USD cost. Prices must be supplied for the provider/model
profile being used; use the same provider ID for key storage, budget setup, and
script execution, and use a distinct ID when model prices differ.

~~~bash
wanger-academy infra budget set openai-compatible-gpt-model \
  --monthly-requests 100 \
  --monthly-input-tokens 200000 \
  --monthly-output-tokens 100000 \
  --monthly-cost-usd 10 \
  --input-price-per-million 2.0 \
  --output-price-per-million 8.0
wanger-academy infra budget show openai-compatible-gpt-model
~~~

The ledger uses provider-reported token counts when available and approximate
text estimates otherwise. Failed provider attempts count against the monthly
request limit; their token estimates are released from token quotas. Cost is
therefore an estimate, not a billing statement; provider dashboards remain the
source of truth. The wrapper enforces configured quotas before requests and
stops later requests when a monthly limit has been reached.

### Errors, resource limits, and secrets

- configure_logging writes rotating UTF-8 logs and applies basic redaction to common credential patterns. Applications must still avoid logging request bodies, raw provider responses, passwords, or secret-bearing exception data.
- ResourceGovernor limits concurrent work and validates input/output byte budgets. Existing rendering additionally enforces FFmpeg thread and timeout limits. OS/container memory and CPU quotas remain the deployment operator's responsibility.
- APIKeyStore stores provider credentials in the operating-system keyring. The API exposes set/delete/status operations but never returns secret values. Install the security extra for keyring and encrypted file support. Headless servers must configure a persistent keyring backend; otherwise use protected environment variables supported by the relevant provider adapter. Never put credentials in CLI arguments, source files, logs, or the Git repository.

### Local and hosted operation

Local mode binds only to loopback:

~~~bash
python -m pip install -e ".[web,security]"
wanger-academy web
~~~

Remote binding remains disabled unless both WANGER_ALLOW_REMOTE=1 and WANGER_PUBLIC_ORIGIN=https://your-domain.example are configured. Put the application behind a TLS-terminating reverse proxy, restrict inbound access, configure a persistent private data volume, and run a separately supervised worker. The configured public origin is used for exact Origin validation and the session cookie is marked Secure. Do not expose the app directly to the public internet without TLS, host/network restrictions, monitoring, and tested backup retention.

## Security boundaries and remaining hardening

This phase supplies the first operational foundation, not a claim of completed production certification. Password reset, MFA, email verification, fine-grained per-project tenancy, distributed queues, automatic encrypted off-site backup, and a full security audit are not included. The initial account model is workspace-wide. File encryption is opt-in and key lifecycle/rotation remains an operator responsibility. Logging redaction is defense-in-depth, not a guarantee that arbitrary application messages contain no secrets. A production rollout must test restore procedures, configure TLS and persistent secrets, and review the host's filesystem and process permissions.
