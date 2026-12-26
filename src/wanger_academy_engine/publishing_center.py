"""Accounts, approvals, schedules, uploads, history, and notifications.

Guarantees:
* a post is ``published`` only after the platform confirmed it, and a draft saved
  on the platform is ``delivered``, not published;
* a failure after the final publish call began is never retried automatically,
  because the platform may already have accepted the post;
* one destination cannot receive the same file twice without an explicit override.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from wanger_academy_engine.infrastructure import InfrastructureError
from wanger_academy_engine.publishing_platforms import (
    ADAPTERS,
    HttpTransport,
    PublishContext,
    PublishError,
    rfc3339,
)
from wanger_academy_engine.secret_vault import SecretVault
from wanger_academy_engine.storage import ScopedConnection

STATUSES = (
    "draft",
    "scheduled",
    "queued",
    "uploading",
    "processing",
    "published",
    "delivered",
    "failed",
    "cancelled",
)
MAX_ATTEMPTS = 5
LEASE_SECONDS = 6 * 3600
STATE_MINUTES = 15


class PublishingError(ValueError):
    """A publishing request cannot be accepted."""


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp(value: datetime | None = None) -> str:
    return (value or _now()).astimezone(UTC).isoformat()


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class PublishingCenter:
    """Workspace-scoped publishing state with an injectable HTTP transport."""

    def __init__(
        self,
        database_path: str | Path,
        vault: SecretVault,
        files,
        *,
        http: Any | None = None,
        adapters: dict[str, Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.path = Path(database_path)
        self.vault = vault
        self.files = files
        self._renewing = threading.Lock()
        self.http = http or HttpTransport()
        self.adapters = adapters or ADAPTERS
        self._sleep = sleep
        self.on_notify: Callable[[str, str, str], None] | None = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL,
                    platform TEXT NOT NULL, remote_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN
                        ('connected','needs_reconnect','disconnected')),
                    connected_by TEXT NOT NULL, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (workspace_id, platform, remote_id));
                CREATE TABLE IF NOT EXISTS oauth_states (
                    state_hash TEXT PRIMARY KEY, browser_hash TEXT NOT NULL,
                    workspace_id TEXT NOT NULL, user_id TEXT NOT NULL,
                    platform TEXT NOT NULL, redirect_uri TEXT NOT NULL,
                    verifier TEXT NOT NULL, expires_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS posts (
                    post_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    account_id TEXT NOT NULL REFERENCES accounts(account_id),
                    platform TEXT NOT NULL, media_path TEXT NOT NULL,
                    media_sha256 TEXT NOT NULL, media_json TEXT NOT NULL,
                    title TEXT NOT NULL, description TEXT NOT NULL,
                    tags_json TEXT NOT NULL, options_json TEXT NOT NULL,
                    thumbnail_path TEXT, captions TEXT,
                    ai_generated INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL CHECK (status IN
                        ('draft','scheduled','queued','uploading','processing',
                         'published','delivered','failed','cancelled')),
                    approval TEXT NOT NULL CHECK (approval IN
                        ('pending','approved','not_required')),
                    approved_by TEXT, scheduled_at TEXT, timezone TEXT,
                    progress INTEGER NOT NULL DEFAULT 0,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at TEXT, lease_until TEXT,
                    committing INTEGER NOT NULL DEFAULT 0,
                    needs_check INTEGER NOT NULL DEFAULT 0,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    remote_id TEXT, remote_url TEXT, detail TEXT, error TEXT,
                    metrics_json TEXT, metrics_at TEXT, published_at TEXT,
                    dedupe_key TEXT UNIQUE, created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS idx_posts_workspace
                    ON posts(workspace_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_posts_ready
                    ON posts(status, next_attempt_at, scheduled_at);
                CREATE TABLE IF NOT EXISTS audit (
                    event_id INTEGER PRIMARY KEY, workspace_id TEXT NOT NULL,
                    post_id TEXT, account_id TEXT, actor TEXT NOT NULL,
                    event TEXT NOT NULL, detail TEXT, occurred_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS notifications (
                    notification_id INTEGER PRIMARY KEY, workspace_id TEXT NOT NULL,
                    kind TEXT NOT NULL, message TEXT NOT NULL, link TEXT,
                    created_at TEXT NOT NULL, read_at TEXT);
                CREATE TABLE IF NOT EXISTS policies (
                    workspace_id TEXT PRIMARY KEY,
                    require_approval INTEGER NOT NULL DEFAULT 1,
                    max_attempts INTEGER NOT NULL DEFAULT 5);
                CREATE TABLE IF NOT EXISTS slots (
                    slot_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL,
                    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
                    time TEXT NOT NULL, timezone TEXT NOT NULL,
                    UNIQUE (workspace_id, weekday, time, timezone));
                """
            )
        if os.name == "posix":
            os.chmod(self.path, 0o600)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=15, factory=ScopedConnection)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def _audit(
        self, db, workspace, event, actor, *, post=None, account=None, detail=""
    ):
        db.execute(
            "INSERT INTO audit(workspace_id,post_id,account_id,actor,event,detail,"
            "occurred_at) VALUES (?,?,?,?,?,?,?)",
            (workspace, post, account, actor, event, detail[:1000], _stamp()),
        )

    # Notifications ------------------------------------------------------------

    def notify(self, workspace: str, kind: str, message: str, link: str | None = None):
        with self._db() as db:
            db.execute(
                "INSERT INTO notifications(workspace_id,kind,message,link,created_at) "
                "VALUES (?,?,?,?,?)",
                (workspace, kind, message[:500], link, _stamp()),
            )
        if self.on_notify is not None:
            self.on_notify(workspace, kind, message[:500])

    def notifications(self, workspace: str) -> dict[str, Any]:
        with self._db() as db:
            rows = db.execute(
                """SELECT notification_id AS id, kind, message, link, created_at,
                read_at FROM notifications WHERE workspace_id=?
                ORDER BY notification_id DESC LIMIT 50""",
                (workspace,),
            ).fetchall()
        items = [dict(row) for row in rows]
        return {"items": items, "unread": sum(not item["read_at"] for item in items)}

    def mark_read(self, workspace: str) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE notifications SET read_at=? "
                "WHERE workspace_id=? AND read_at IS NULL",
                (_stamp(), workspace),
            )

    # Policy -------------------------------------------------------------------

    def policy(self, workspace: str) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute(
                "SELECT require_approval, max_attempts FROM policies "
                "WHERE workspace_id=?",
                (workspace,),
            ).fetchone()
        if row is None:
            return {"require_approval": True, "max_attempts": MAX_ATTEMPTS}
        return {
            "require_approval": bool(row["require_approval"]),
            "max_attempts": row["max_attempts"],
        }

    def set_policy(
        self, workspace: str, *, require_approval: bool, max_attempts: int, actor: str
    ) -> dict[str, Any]:
        if not 1 <= max_attempts <= 10:
            raise PublishingError("Retries must be between 1 and 10.")
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO policies VALUES (?,?,?)",
                (workspace, int(require_approval), max_attempts),
            )
            self._audit(
                db,
                workspace,
                "policy_changed",
                actor,
                detail=f"require_approval={require_approval}, attempts={max_attempts}",
            )
        return self.policy(workspace)

    # Accounts -----------------------------------------------------------------

    def _adapter(self, platform: str):
        adapter = self.adapters.get(platform)
        if adapter is None:
            raise PublishingError("This platform is not supported.")
        return adapter

    def _app(self, workspace: str, platform: str) -> dict[str, str] | None:
        raw = self.vault.get(f"app:{workspace}:{platform}")
        if raw:
            return json.loads(raw)
        prefix = f"WANGER_{platform.upper()}_"
        client_id = os.environ.get(prefix + "CLIENT_ID", "").strip()
        secret = os.environ.get(prefix + "CLIENT_SECRET", "").strip()
        return {"client_id": client_id, "client_secret": secret} if client_id else None

    def set_app(
        self, workspace: str, platform: str, client_id: str, secret: str, actor: str
    ) -> None:
        if self._adapter(platform).auth != "oauth":
            raise PublishingError("This platform does not use an OAuth app.")
        if not client_id.strip() or not secret.strip():
            raise PublishingError("Enter both the client ID and the client secret.")
        self.vault.set(
            f"app:{workspace}:{platform}",
            json.dumps(
                {"client_id": client_id.strip(), "client_secret": secret.strip()}
            ),
        )
        with self._db() as db:
            self._audit(db, workspace, "app_configured", actor, detail=platform)

    def platforms(self, workspace: str) -> list[dict[str, Any]]:
        result = []
        for adapter in sorted(self.adapters.values(), key=lambda item: item.priority):
            item = adapter.describe()
            try:
                item["app_configured"] = adapter.auth != "oauth" or bool(
                    self._app(workspace, adapter.platform)
                )
            except InfrastructureError:
                item["app_configured"] = False
            result.append(item)
        return result

    def begin_oauth(
        self, workspace: str, user_id: str, platform: str, redirect_uri: str
    ) -> dict[str, str]:
        adapter = self._adapter(platform)
        app = self._app(workspace, platform)
        if adapter.auth != "oauth" or app is None:
            raise PublishingError(
                f"Enter the {adapter.label} app ID and secret before connecting."
            )
        usable, reason = self.vault.available()
        if not usable:
            raise PublishingError(reason or "Secure storage is unavailable.")
        state, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        with self._db() as db:
            db.execute("DELETE FROM oauth_states WHERE expires_at<?", (_stamp(),))
            db.execute(
                "INSERT INTO oauth_states VALUES (?,?,?,?,?,?,?,?)",
                (
                    _hash(state),
                    _hash(browser),
                    workspace,
                    user_id,
                    platform,
                    redirect_uri,
                    verifier,
                    _stamp(_now() + timedelta(minutes=STATE_MINUTES)),
                ),
            )
        return {
            "url": adapter.authorization(
                app["client_id"], redirect_uri, state, verifier
            ),
            "browser": browser,
        }

    def finish_oauth(self, state: str, browser: str, code: str, limit: int) -> dict:
        """Consume a one-time state bound to the browser that started sign-in."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM oauth_states WHERE state_hash=?", (_hash(state),)
            ).fetchone()
            valid = (
                row is not None
                and secrets.compare_digest(row["browser_hash"], _hash(browser))
                and row["expires_at"] > _stamp()
            )
            if valid:
                db.execute(
                    "DELETE FROM oauth_states WHERE state_hash=?", (row["state_hash"],)
                )
        if not valid:
            raise PublishingError("This sign-in link expired. Start again.")
        adapter = self._adapter(row["platform"])
        app = self._app(row["workspace_id"], row["platform"])
        if app is None:
            raise PublishingError("The platform app is no longer configured.")
        if not code:
            raise PublishingError("The sign-in was not completed.")
        token = adapter.exchange(
            self.http, app, code, row["redirect_uri"], row["verifier"]
        )
        found = adapter.destinations(self.http, token)
        if not found:
            raise PublishingError(
                f"{adapter.label} returned no channel or page you can publish to."
            )
        return self._save_accounts(
            row["workspace_id"], row["platform"], token, found, row["user_id"], limit
        )

    def oauth_workspace(self, state: str) -> str | None:
        with self._db() as db:
            row = db.execute(
                "SELECT workspace_id FROM oauth_states WHERE state_hash=?",
                (_hash(state),),
            ).fetchone()
        return row[0] if row else None

    def connect_credentials(
        self, workspace: str, user: str, platform: str, values: dict, limit: int
    ) -> dict:
        adapter = self._adapter(platform)
        if adapter.auth != "credentials":
            raise PublishingError("Connect this platform with its sign-in page.")
        usable, reason = self.vault.available()
        if not usable:
            raise PublishingError(reason or "Secure storage is unavailable.")
        token, found = adapter.connect(self.http, values)
        return self._save_accounts(workspace, platform, token, found, user, limit)

    def _save_accounts(self, workspace, platform, token, found, user, limit) -> dict:
        saved, skipped = [], 0
        for item in found:
            now = _stamp()
            with self._db() as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT account_id, status FROM accounts WHERE workspace_id=? "
                    "AND platform=? AND remote_id=?",
                    (workspace, platform, item["remote_id"]),
                ).fetchone()
                active = db.execute(
                    "SELECT COUNT(*) FROM accounts WHERE workspace_id=? "
                    "AND status!='disconnected'",
                    (workspace,),
                ).fetchone()[0]
                if (row is None or row["status"] == "disconnected") and active >= limit:
                    skipped += 1
                    continue
                account_id = row["account_id"] if row else str(uuid4())
                # Save the token first: an account row never points to nothing.
                self.vault.set(
                    f"oauth:{account_id}",
                    json.dumps({**token, **item.get("token", {})}),
                )
                db.execute(
                    """INSERT INTO accounts VALUES (?,?,?,?,?,'connected',?,?,?)
                    ON CONFLICT(workspace_id,platform,remote_id) DO UPDATE SET
                    label=excluded.label, status='connected',
                    connected_by=excluded.connected_by,
                    updated_at=excluded.updated_at""",
                    (
                        account_id,
                        workspace,
                        platform,
                        item["remote_id"],
                        item["label"],
                        user,
                        now,
                        now,
                    ),
                )
                self._audit(
                    db, workspace, "account_connected", user, account=account_id
                )
            saved.append(account_id)
        if not saved:
            raise PublishingError("Your plan's connected account limit is reached.")
        return {"connected": len(saved), "skipped": skipped, "platform": platform}

    def accounts(self, workspace: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                """SELECT account_id AS id, platform, label, status, remote_id,
                created_at, updated_at FROM accounts
                WHERE workspace_id=? AND status!='disconnected'
                ORDER BY platform, label""",
                (workspace,),
            ).fetchall()
        return [
            {**dict(row), "platform_label": self.adapters[row["platform"]].label}
            for row in rows
            if row["platform"] in self.adapters
        ]

    def _account(self, workspace: str, account_id: str) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM accounts WHERE workspace_id=? AND account_id=?",
                (workspace, account_id),
            ).fetchone()
        if row is None or row["status"] == "disconnected":
            raise LookupError("Connected account not found")
        return dict(row)

    def disconnect(self, workspace: str, account_id: str, actor: str) -> None:
        account = self._account(workspace, account_id)
        adapter = self._adapter(account["platform"])
        try:
            token = self.vault.get(f"oauth:{account_id}")
            if token and adapter.auth == "oauth":
                app = self._app(workspace, account["platform"]) or {}
                adapter.revoke(self.http, app, json.loads(token))
        except (PublishError, InfrastructureError):
            pass  # Local removal must succeed even if the platform is offline.
        self.vault.delete(f"oauth:{account_id}")
        with self._db() as db:
            db.execute(
                "UPDATE accounts SET status='disconnected', updated_at=? "
                "WHERE account_id=?",
                (_stamp(), account_id),
            )
            db.execute(
                """UPDATE posts SET status='cancelled', updated_at=?,
                dedupe_key=NULL, error='The account was disconnected.'
                WHERE account_id=? AND status IN ('draft','scheduled','queued')""",
                (_stamp(), account_id),
            )
            self._audit(
                db, workspace, "account_disconnected", actor, account=account_id
            )

    def _token(self, account: dict[str, Any], *, force: bool = False) -> dict:
        # Some platforms accept a refresh token once, so only one caller renews it.
        with self._renewing:
            return self._current_token(account, force=force)

    def _current_token(self, account: dict[str, Any], *, force: bool) -> dict:
        raw = self.vault.get(f"oauth:{account['account_id']}")
        if raw is None:
            raise PublishError("Reconnect this account.", code="auth")
        token = json.loads(raw)
        expires = token.get("expires_at")
        if not force and (not expires or expires > time.time() + 300):
            return token
        adapter = self._adapter(account["platform"])
        app = self._app(account["workspace_id"], account["platform"])
        if app is None:
            raise PublishError("The platform app is not configured.", code="auth")
        fresh = adapter.refresh(self.http, app, token)
        self.vault.set(f"oauth:{account['account_id']}", json.dumps(fresh))
        return fresh

    def account_options(self, workspace: str, account_id: str) -> dict[str, Any]:
        """Load live choices such as playlists or allowed visibility levels."""
        account = self._account(workspace, account_id)
        adapter, token = self._adapter(account["platform"]), self._token(account)
        result: dict[str, Any] = {}
        if hasattr(adapter, "playlists"):
            result["playlists"] = adapter.playlists(self.http, token)
        if hasattr(adapter, "creator_info"):
            info = adapter.creator_info(self.http, token)
            result["privacy_levels"] = info.get("privacy_level_options", [])
        return result

    # Posts --------------------------------------------------------------------

    def _media(self, relative: str, probe: Callable[[Path], dict]) -> tuple[Path, dict]:
        path = self.files._safe_path(relative)
        if not path.is_file() or path.suffix.lower() != ".mp4":
            raise PublishingError("Choose a finished MP4 video.")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        media = {
            "size_bytes": path.stat().st_size,
            "sha256": digest.hexdigest(),
            **probe(path),
        }
        return path, media

    def check(self, workspace, account_id, relative, post, probe) -> dict[str, Any]:
        account = self._account(workspace, account_id)
        _path, media = self._media(relative, probe)
        problems = self._adapter(account["platform"]).validate(media, post)
        return {"media": media, "problems": problems}

    def create_post(
        self,
        workspace: str,
        user: str,
        *,
        project_id: str,
        account_id: str,
        media_path: str,
        title: str,
        description: str,
        tags: list[str],
        options: dict[str, Any],
        probe: Callable[[Path], dict],
        thumbnail_path: str | None = None,
        captions: str | None = None,
        ai_generated: bool = False,
        allow_duplicate: bool = False,
    ) -> dict[str, Any]:
        account = self._account(workspace, account_id)
        post = {
            "title": title,
            "description": description,
            "tags": tags,
            "options": options,
            "has_thumbnail": bool(thumbnail_path),
        }
        checked = self.check(workspace, account_id, media_path, post, probe)
        if checked["problems"]:
            raise PublishingError(" ".join(checked["problems"]))
        media, post_id, now = checked["media"], str(uuid4()), _stamp()
        key = _hash(f"{account_id}:{media['sha256']}")
        if allow_duplicate:
            key = _hash(key + post_id)
        policy = self.policy(workspace)
        # AI-written material always waits for a person, whatever the policy says.
        approval = (
            "pending" if policy["require_approval"] or ai_generated else "not_required"
        )
        try:
            with self._db() as db:
                db.execute(
                    """INSERT INTO posts(post_id,workspace_id,project_id,account_id,
                    platform,media_path,media_sha256,media_json,title,description,
                    tags_json,options_json,thumbnail_path,captions,ai_generated,
                    status,approval,dedupe_key,created_by,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'draft',?,?,?,?,?)""",
                    (
                        post_id,
                        workspace,
                        project_id,
                        account_id,
                        account["platform"],
                        media_path,
                        media["sha256"],
                        json.dumps(media),
                        title.strip(),
                        description.strip(),
                        json.dumps(tags, ensure_ascii=False),
                        json.dumps(options, ensure_ascii=False),
                        thumbnail_path,
                        captions,
                        int(ai_generated),
                        approval,
                        key,
                        user,
                        now,
                        now,
                    ),
                )
                self._audit(db, workspace, "created", user, post=post_id)
        except sqlite3.IntegrityError as exc:
            raise PublishingError(
                "This video already has a post for that account. Confirm the "
                "duplicate if you really want to send it again."
            ) from exc
        return self.get(workspace, post_id)

    _COLUMNS = """p.post_id AS id, p.project_id, p.account_id, p.platform,
        a.label AS account, p.media_path, p.media_json, p.title, p.description,
        p.tags_json, p.options_json, p.ai_generated, p.status, p.approval,
        p.approved_by, p.scheduled_at, p.timezone, p.progress, p.attempts,
        p.next_attempt_at, p.needs_check, p.cancel_requested, p.remote_id,
        p.remote_url, p.detail, p.error, p.metrics_json, p.metrics_at,
        p.published_at, p.created_at, p.updated_at"""

    @staticmethod
    def _public(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        for name in ("media", "tags", "options", "metrics"):
            raw = item.pop(name + "_json")
            item[name] = json.loads(raw) if raw else None
        for name in ("ai_generated", "needs_check", "cancel_requested"):
            item[name] = bool(item[name])
        return item

    def posts(self, workspace: str, *, project_id: str | None = None) -> list[dict]:
        query = (
            f"SELECT {self._COLUMNS} FROM posts p JOIN accounts a USING(account_id) "
            "WHERE p.workspace_id=?"
        )
        values: tuple = (workspace,)
        if project_id:
            query += " AND p.project_id=?"
            values += (project_id,)
        with self._db() as db:
            rows = db.execute(
                query + " ORDER BY p.created_at DESC LIMIT 500", values
            ).fetchall()
        return [self._public(row) for row in rows]

    def get(self, workspace: str, post_id: str) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute(
                f"SELECT {self._COLUMNS} FROM posts p JOIN accounts a "
                "USING(account_id) WHERE p.workspace_id=? AND p.post_id=?",
                (workspace, post_id),
            ).fetchone()
        if row is None:
            raise LookupError("Post not found")
        return self._public(row)

    def history(self, workspace: str, post_id: str) -> list[dict[str, Any]]:
        self.get(workspace, post_id)
        with self._db() as db:
            rows = db.execute(
                "SELECT event, detail, actor, occurred_at FROM audit "
                "WHERE post_id=? ORDER BY event_id",
                (post_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def edit(
        self, workspace: str, post_id: str, changes: dict[str, Any], actor: str
    ) -> dict[str, Any]:
        """Edit an unsent post. Any change invalidates an earlier approval."""
        post = self.get(workspace, post_id)
        if post["status"] not in {"draft", "scheduled", "failed"}:
            raise PublishingError("Only posts that were not sent can be edited.")
        merged = {
            key: changes.get(key, post[key])
            for key in ("title", "description", "tags", "options")
        }
        with self._db() as db:
            thumbnail = db.execute(
                "SELECT thumbnail_path FROM posts WHERE post_id=?", (post_id,)
            ).fetchone()[0]
        problems = self._adapter(post["platform"]).validate(
            post["media"], {**merged, "has_thumbnail": bool(thumbnail)}
        )
        if problems:
            raise PublishingError(" ".join(problems))
        needs = self.policy(workspace)["require_approval"] or post["ai_generated"]
        with self._db() as db:
            db.execute(
                """UPDATE posts SET title=?, description=?, tags_json=?,
                options_json=?, approval=?, approved_by=NULL,
                status=CASE WHEN ? THEN 'draft' ELSE status END, updated_at=?
                WHERE post_id=? AND status IN ('draft','scheduled','failed')""",
                (
                    merged["title"].strip(),
                    merged["description"].strip(),
                    json.dumps(merged["tags"], ensure_ascii=False),
                    json.dumps(merged["options"], ensure_ascii=False),
                    "pending" if needs else "not_required",
                    int(needs),
                    _stamp(),
                    post_id,
                ),
            )
            self._audit(db, workspace, "edited", actor, post=post_id)
        return self.get(workspace, post_id)

    def approve(self, workspace: str, post_id: str, actor: str) -> dict[str, Any]:
        post = self.get(workspace, post_id)
        if post["status"] not in {"draft", "failed"}:
            raise PublishingError("Only an unsent post can be approved.")
        with self._db() as db:
            db.execute(
                "UPDATE posts SET approval='approved', approved_by=?, updated_at=? "
                "WHERE post_id=?",
                (actor, _stamp(), post_id),
            )
            self._audit(db, workspace, "approved", actor, post=post_id)
        return self.get(workspace, post_id)

    @staticmethod
    def parse_local_time(value: str, timezone: str) -> datetime:
        try:
            zone = ZoneInfo(timezone)
            local = datetime.fromisoformat(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise PublishingError("Choose a valid date, time, and time zone.") from exc
        if local.tzinfo is None:
            local = local.replace(tzinfo=zone)
            # A local time inside a clock change gap does not exist.
            if local.astimezone(UTC).astimezone(zone).replace(
                tzinfo=None
            ) != local.replace(tzinfo=None):
                raise PublishingError("That local time does not exist. Choose another.")
        return local.astimezone(UTC)

    def send(
        self,
        workspace: str,
        post_id: str,
        actor: str,
        *,
        when: str | None = None,
        timezone: str = "UTC",
        next_slot: bool = False,
    ) -> dict[str, Any]:
        """Queue now, or schedule in the user's own time zone."""
        post = self.get(workspace, post_id)
        if post["status"] not in {"draft", "scheduled"}:
            raise PublishingError("This post was already sent or stopped.")
        if post["approval"] == "pending":
            raise PublishingError("Review and approve this post first.")
        scheduled = None
        if next_slot:
            scheduled, timezone = self._next_slot(workspace)
        elif when:
            scheduled = self.parse_local_time(when, timezone)
        if scheduled is not None:
            if scheduled <= _now():
                raise PublishingError("Choose a time in the future.")
            if scheduled > _now() + timedelta(days=366):
                raise PublishingError("Schedule posts at most one year ahead.")
        with self._db() as db:
            db.execute(
                """UPDATE posts SET status=?, scheduled_at=?, timezone=?, error=NULL,
                next_attempt_at=NULL, attempts=0, cancel_requested=0, updated_at=?
                WHERE post_id=?""",
                (
                    "scheduled" if scheduled else "queued",
                    _stamp(scheduled) if scheduled else None,
                    timezone if scheduled else None,
                    _stamp(),
                    post_id,
                ),
            )
            self._audit(
                db,
                workspace,
                "scheduled" if scheduled else "queued",
                actor,
                post=post_id,
                detail=_stamp(scheduled) if scheduled else "",
            )
        return self.get(workspace, post_id)

    def cancel(self, workspace: str, post_id: str, actor: str) -> dict[str, Any]:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status, committing FROM posts "
                "WHERE workspace_id=? AND post_id=?",
                (workspace, post_id),
            ).fetchone()
            if row is None:
                raise LookupError("Post not found")
            if row["status"] in {"draft", "scheduled", "queued", "failed"}:
                db.execute(
                    "UPDATE posts SET status='cancelled', dedupe_key=NULL, "
                    "updated_at=? WHERE post_id=?",
                    (_stamp(), post_id),
                )
                self._audit(db, workspace, "cancelled", actor, post=post_id)
            elif row["status"] == "uploading" and not row["committing"]:
                db.execute(
                    "UPDATE posts SET cancel_requested=1 WHERE post_id=?", (post_id,)
                )
                self._audit(db, workspace, "cancel_requested", actor, post=post_id)
            else:
                raise PublishingError(
                    "The platform already has this post. Remove it on the platform."
                )
        return self.get(workspace, post_id)

    def retry(
        self, workspace: str, post_id: str, actor: str, *, confirmed: bool = False
    ) -> dict[str, Any]:
        post = self.get(workspace, post_id)
        if post["status"] != "failed":
            raise PublishingError("Only failed posts can be retried.")
        if post["needs_check"] and not confirmed:
            raise PublishingError(
                "The platform may already have this post. Check the account first, "
                "then confirm that it is not there."
            )
        if post["approval"] == "pending":
            raise PublishingError("Review and approve this post first.")
        if post["needs_check"]:
            self.vault.delete(f"upload:{post_id}")
        with self._db() as db:
            db.execute(
                """UPDATE posts SET status='queued', attempts=0, next_attempt_at=NULL,
                error=NULL, needs_check=0, committing=0, cancel_requested=0,
                progress=0, updated_at=? WHERE post_id=?""",
                (_stamp(), post_id),
            )
            self._audit(db, workspace, "retried", actor, post=post_id)
        return self.get(workspace, post_id)

    # Recurring slots ----------------------------------------------------------

    def slots(self, workspace: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "SELECT slot_id AS id, weekday, time, timezone FROM slots "
                "WHERE workspace_id=? ORDER BY weekday, time",
                (workspace,),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_slot(self, workspace: str, weekday: int, at: str, timezone: str) -> None:
        if not 0 <= weekday <= 6 or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
            raise PublishingError("Choose a weekday and a time such as 18:30.")
        try:
            ZoneInfo(timezone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise PublishingError("Choose a valid time zone.") from exc
        try:
            with self._db() as db:
                db.execute(
                    "INSERT INTO slots VALUES (?,?,?,?,?)",
                    (str(uuid4()), workspace, weekday, at, timezone),
                )
        except sqlite3.IntegrityError as exc:
            raise PublishingError("This weekly time already exists.") from exc

    def remove_slot(self, workspace: str, slot_id: str) -> None:
        with self._db() as db:
            db.execute(
                "DELETE FROM slots WHERE workspace_id=? AND slot_id=?",
                (workspace, slot_id),
            )

    def _next_slot(self, workspace: str) -> tuple[datetime, str]:
        slots = self.slots(workspace)
        if not slots:
            raise PublishingError("Add a weekly publishing time first.")
        with self._db() as db:
            taken = {
                row[0]
                for row in db.execute(
                    "SELECT scheduled_at FROM posts "
                    "WHERE workspace_id=? AND status='scheduled'",
                    (workspace,),
                )
            }
        options = []
        for slot in slots:
            zone = ZoneInfo(slot["timezone"])
            hour, minute = map(int, slot["time"].split(":"))
            today = _now().astimezone(zone).date()
            for days in range(366):
                day = today + timedelta(days=days)
                if day.weekday() != slot["weekday"]:
                    continue
                moment = datetime(
                    day.year, day.month, day.day, hour, minute, tzinfo=zone
                ).astimezone(UTC)
                if moment > _now() and _stamp(moment) not in taken:
                    options.append((moment, slot["timezone"]))
                    break
        if not options:
            raise PublishingError("No free weekly publishing time was found.")
        return min(options)

    # Worker -------------------------------------------------------------------

    def _claim(self) -> tuple[str, dict[str, Any]] | None:
        now = _stamp()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute(
                "SELECT post_id, workspace_id, committing FROM posts "
                "WHERE status='uploading' AND lease_until<?",
                (now,),
            ).fetchall():
                if row["committing"]:
                    message = (
                        "The app stopped during the final step. Check the platform "
                        "before retrying."
                    )
                    db.execute(
                        """UPDATE posts SET status='failed', needs_check=1, error=?,
                        updated_at=? WHERE post_id=?""",
                        (message, now, row["post_id"]),
                    )
                    self._audit(
                        db,
                        row["workspace_id"],
                        "interrupted",
                        "system",
                        post=row["post_id"],
                        detail=message,
                    )
                else:
                    db.execute(
                        "UPDATE posts SET status='queued' WHERE post_id=?",
                        (row["post_id"],),
                    )
            db.execute(
                "UPDATE posts SET status='queued', updated_at=? "
                "WHERE status='scheduled' AND scheduled_at<=?",
                (now, now),
            )
            row = db.execute(
                """SELECT * FROM posts WHERE status IN ('queued','processing')
                AND (next_attempt_at IS NULL OR next_attempt_at<=?)
                AND (lease_until IS NULL OR lease_until<=?)
                ORDER BY status DESC, created_at LIMIT 1""",
                (now, now),
            ).fetchone()
            if row is None:
                return None
            action = "poll" if row["status"] == "processing" else "publish"
            lease = _stamp(_now() + timedelta(seconds=LEASE_SECONDS))
            db.execute(
                "UPDATE posts SET lease_until=?, status=?, updated_at=? "
                "WHERE post_id=?",
                (
                    lease,
                    "uploading" if action == "publish" else "processing",
                    now,
                    row["post_id"],
                ),
            )
            return action, dict(row)

    def _update(self, post_id: str, **values: Any) -> None:
        values["updated_at"] = _stamp()
        with self._db() as db:
            db.execute(
                f"UPDATE posts SET {','.join(f'{key}=?' for key in values)} "
                "WHERE post_id=?",
                (*values.values(), post_id),
            )

    def _flag(self, post_id: str, column: str) -> bool:
        if column not in {"cancel_requested", "committing"}:
            raise ValueError("unsupported flag")
        with self._db() as db:
            return bool(
                db.execute(
                    f"SELECT {column} FROM posts WHERE post_id=?", (post_id,)
                ).fetchone()[0]
            )

    def _context(self, post: dict, account: dict, token: dict) -> PublishContext:
        post_id = post["post_id"]
        path = self.files._safe_path(post["media_path"])
        if not path.is_file():
            raise PublishError("The video file no longer exists.")
        media = json.loads(post["media_json"])
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != post["media_sha256"]:
            raise PublishError("The video changed after this post was prepared.")
        saved = self.vault.get(f"upload:{post_id}")
        options = json.loads(post["options_json"])
        options["idempotency_key"] = post_id
        options["ai_generated"] = bool(post["ai_generated"])
        thumbnail = (
            self.files.read(post["thumbnail_path"]) if post["thumbnail_path"] else None
        )
        return PublishContext(
            token=token,
            account=account,
            media_path=path,
            media=media,
            title=post["title"],
            description=post["description"],
            tags=json.loads(post["tags_json"]),
            options=options,
            http=self.http,
            checkpoint=json.loads(saved) if saved else {},
            save=lambda value: self.vault.set(f"upload:{post_id}", json.dumps(value)),
            progress=lambda value: self._update(post_id, progress=value),
            committing=lambda: self._update(post_id, committing=1),
            cancelled=lambda: self._flag(post_id, "cancel_requested"),
            thumbnail=thumbnail,
            captions=post["captions"],
            sleep=self._sleep,
        )

    def process_next(self) -> bool:
        """Run one upload or status check. Returns whether work was found."""
        claimed = self._claim()
        if claimed is None:
            return False
        action, post = claimed
        workspace = post["workspace_id"]
        try:
            account = self._account(workspace, post["account_id"])
            adapter = self._adapter(post["platform"])
            ctx = self._context(post, account, self._token(account))
            if action == "publish":
                result = adapter.publish(ctx)
            else:
                result = adapter.poll(ctx, post["remote_id"])
            self._succeed(post, result)
        except PublishError as exc:
            self._fail(action, post, exc)
        except Exception as exc:
            # Unknown failures are treated conservatively and never auto-retried.
            self._fail(
                action,
                post,
                PublishError(f"Unexpected problem: {type(exc).__name__}"),
            )
        return True

    def _succeed(self, post: dict, result) -> None:
        post_id, workspace = post["post_id"], post["workspace_id"]
        values: dict[str, Any] = {
            "remote_id": result.remote_id or post["remote_id"],
            "remote_url": result.url or post["remote_url"],
            "detail": result.detail or post["detail"],
            "lease_until": None,
            "error": None,
            "progress": 100,
        }
        if result.status == "processing":
            waited = _now() - datetime.fromisoformat(post["created_at"])
            pause = 30 if waited < timedelta(hours=1) else 600
            values |= {
                "status": "processing",
                "next_attempt_at": _stamp(_now() + timedelta(seconds=pause)),
            }
            self._update(post_id, **values)
            if post["status"] != "processing":
                with self._db() as db:
                    self._audit(
                        db,
                        workspace,
                        "uploaded",
                        "system",
                        post=post_id,
                        detail=result.remote_id or "",
                    )
            return
        # A platform-side draft is "delivered"; it is never called published.
        if result.status == "draft":
            values["detail"] = result.detail or "Saved as a draft on the platform."
        values |= {
            "status": "delivered" if result.status == "draft" else "published",
            "published_at": _stamp(),
            "next_attempt_at": None,
            "committing": 0,
        }
        event = "delivered_as_draft" if result.status == "draft" else "published"
        self._update(post_id, **values)
        self.vault.delete(f"upload:{post_id}")
        with self._db() as db:
            self._audit(
                db, workspace, event, "system", post=post_id, detail=result.url or ""
            )
        self.notify(workspace, event, post["title"], "publishing")

    def _fail(self, action: str, post: dict, exc: PublishError) -> None:
        post_id, workspace = post["post_id"], post["workspace_id"]
        if exc.code == "cancelled":
            self._update(
                post_id,
                status="cancelled",
                lease_until=None,
                dedupe_key=None,
                cancel_requested=0,
            )
            with self._db() as db:
                self._audit(db, workspace, "cancelled", "system", post=post_id)
            return
        if exc.code == "auth":
            with self._db() as db:
                db.execute(
                    "UPDATE accounts SET status='needs_reconnect', updated_at=? "
                    "WHERE account_id=? AND status='connected'",
                    (_stamp(), post["account_id"]),
                )
        message = str(exc)
        attempts = post["attempts"] + 1
        committed = action == "publish" and self._flag(post_id, "committing")
        # An explicit rejection proves nothing was published.
        ambiguous = committed and exc.code not in {"rejected", "auth", "quota"}
        limit = self.policy(workspace)["max_attempts"]
        if exc.retryable and not ambiguous and attempts < limit:
            delay = min(6 * 3600, 60 * 4 ** (attempts - 1))
            if exc.code == "quota":
                delay = max(delay, 3600)
            self._update(
                post_id,
                status="processing" if action == "poll" else "queued",
                attempts=attempts,
                error=message,
                lease_until=None,
                committing=0,
                next_attempt_at=_stamp(_now() + timedelta(seconds=delay)),
            )
            event = "retry_scheduled"
        else:
            # A failed status check also leaves the real outcome unknown.
            unknown = ambiguous or (action == "poll" and exc.code != "failed")
            if unknown:
                message += " The post may exist on the platform; check before retrying."
            self._update(
                post_id,
                status="failed",
                attempts=attempts,
                error=message,
                lease_until=None,
                needs_check=int(unknown),
                next_attempt_at=None,
            )
            event = "failed"
            self.notify(
                workspace, "failed", f"{post['title']}: {message}", "publishing"
            )
        with self._db() as db:
            self._audit(db, workspace, event, "system", post=post_id, detail=message)

    def refresh_metrics(self, workspace: str, post_id: str) -> dict[str, Any]:
        post = self.get(workspace, post_id)
        if post["status"] != "published" or not post["remote_id"]:
            raise PublishingError("Analytics are available after publication.")
        account = self._account(workspace, post["account_id"])
        metrics = self._adapter(post["platform"]).metrics(
            self.http, self._token(account), account, post["remote_id"]
        )
        self._update(post_id, metrics_json=json.dumps(metrics), metrics_at=_stamp())
        return self.get(workspace, post_id)

    def summary(self, workspace: str) -> dict[str, int]:
        counts = dict.fromkeys(STATUSES, 0)
        with self._db() as db:
            for row in db.execute(
                "SELECT status, COUNT(*) AS n FROM posts WHERE workspace_id=? "
                "GROUP BY status",
                (workspace,),
            ):
                counts[row["status"]] = row["n"]
        return counts


__all__ = ["PublishingCenter", "PublishingError", "STATUSES", "rfc3339"]
