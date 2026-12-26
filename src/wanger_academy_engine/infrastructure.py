"""Operational infrastructure primitives for local and hosted deployments.

The infrastructure database is deliberately separate from the documentary
schema: identity, sessions, and jobs can evolve without rewriting domain data.
Secrets are never written to either SQLite database.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import sqlite3
import tempfile
import threading
import time
import zipfile
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from uuid import uuid4

from wanger_academy_engine.media_process import MediaProcessCancelled
from wanger_academy_engine.storage import ScopedConnection


class InfrastructureError(RuntimeError):
    """Base error for infrastructure operations."""


class AuthenticationError(InfrastructureError):
    """Credentials or session are invalid."""


class AccountLockedError(AuthenticationError):
    """Account is temporarily locked after repeated failed logins."""


class PermissionDeniedError(InfrastructureError):
    """The account role does not grant the requested permission."""


class UnsafePathError(InfrastructureError):
    """A requested file path escapes its configured storage root."""


class QueueConflictError(InfrastructureError):
    """A job cannot be changed by the current worker lease."""


class BudgetExceededError(InfrastructureError):
    """A provider usage request would exceed its configured monthly budget."""


_ROLE_PERMISSIONS = {
    "owner": frozenset({"read", "write", "manage_users", "manage_secrets", "operate"}),
    "admin": frozenset({"read", "write", "manage_users", "manage_secrets", "operate"}),
    "editor": frozenset({"read", "write"}),
    "viewer": frozenset({"read"}),
}
_PASSWORD_N = 1 << 14
_PASSWORD_R = 8
_PASSWORD_P = 5
_LEGACY_PASSWORD_P = 1
# Hashes written since version 1.0 carry this marker; older ones have none.
_PASSWORD_V2 = b"v2:"
_PASSWORD_LENGTH = 32
_LOCK_THRESHOLD = 5
_LOCK_SECONDS = 900


def _utc_text(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _now() -> datetime:
    return datetime.now(UTC)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _password_digest(
    password: str, salt: bytes, *, parallelism: int = _PASSWORD_P
) -> bytes:
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_PASSWORD_N,
        r=_PASSWORD_R,
        p=parallelism,
        dklen=_PASSWORD_LENGTH,
    )
    return digest if parallelism == _LEGACY_PASSWORD_P else _PASSWORD_V2 + digest


def _password_matches(password: str, salt: bytes, stored: bytes) -> bool:
    current = stored.startswith(_PASSWORD_V2) and len(stored) > _PASSWORD_LENGTH
    candidate = _password_digest(
        password, salt, parallelism=_PASSWORD_P if current else _LEGACY_PASSWORD_P
    )
    return hmac.compare_digest(candidate, stored)


class IdentityStore:
    """SQLite-backed accounts, role checks, login throttling, and opaque sessions."""

    def __init__(self, database_path: str | Path):
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    user_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    role TEXT NOT NULL CHECK(
                        role IN ('owner','admin','editor','viewer')
                    ),
                    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
                    failed_attempts INTEGER NOT NULL DEFAULT 0,
                    locked_until TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES accounts(user_id)
                        ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
                CREATE TABLE IF NOT EXISTS account_events (
                    event_id INTEGER PRIMARY KEY,
                    actor_user_id TEXT,
                    target_user_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}'
                );
                """
            )
        if os.name == "posix":
            os.chmod(self.path, 0o600)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, factory=ScopedConnection)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=15000")
        return db

    @staticmethod
    def _validate_password(password: str) -> None:
        if not isinstance(password, str) or len(password) < 12:
            raise ValueError("password must contain at least 12 characters")
        if len(password) > 1024:
            raise ValueError("password is too long")

    @staticmethod
    def _normalize_email(email: str) -> str:
        value = email.strip().lower() if isinstance(email, str) else ""
        if len(value) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("a valid email address is required")
        return value

    def account_count(self) -> int:
        with self._connect() as db:
            return int(db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])

    def create_account(
        self, email: str, password: str, *, role: str | None = None
    ) -> dict[str, str]:
        email = self._normalize_email(email)
        self._validate_password(password)
        with self._connect() as db:
            # Two simultaneous first visits must not both become the owner.
            db.execute("BEGIN IMMEDIATE")
            count = int(db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])
            if role is None and count > 0:
                raise ValueError("initial owner bootstrap is already complete")
            assigned_role = role or "owner"
            if assigned_role not in _ROLE_PERMISSIONS:
                raise ValueError("unsupported account role")
            if count == 0 and assigned_role != "owner":
                raise ValueError("the first account must be the owner")
            if count and assigned_role == "owner":
                raise ValueError(
                    "an additional owner must be promoted by an existing owner"
                )
            salt = secrets.token_bytes(16)
            user_id = str(uuid4())
            try:
                db.execute(
                    """INSERT INTO accounts
                    (user_id,email,password_salt,password_hash,role,created_at)
                    VALUES (?,?,?,?,?,?)""",
                    (
                        user_id,
                        email,
                        salt,
                        _password_digest(password, salt),
                        assigned_role,
                        _utc_text(_now()),
                    ),
                )
                db.execute(
                    "INSERT INTO account_events(target_user_id,event_type,occurred_at) "
                    "VALUES (?,?,?)",
                    (user_id, "account_created", _utc_text(_now())),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("an account with this email already exists") from exc
        return {"user_id": user_id, "email": email, "role": assigned_role}

    def authenticate(self, email: str, password: str) -> dict[str, str]:
        email = self._normalize_email(email)
        now = _now()
        failure: AuthenticationError | None = None
        account: dict[str, str] | None = None
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM accounts WHERE email=?", (email,)
            ).fetchone()
            if row is None:
                # Reduce account-enumeration timing differences with dummy scrypt.
                _password_digest(
                    password if isinstance(password, str) else "", bytes(16)
                )
                failure = AuthenticationError("invalid email or password")
            elif not row["active"]:
                failure = AuthenticationError("invalid email or password")
            else:
                attempts = int(row["failed_attempts"])
                if row["locked_until"]:
                    locked_until = datetime.fromisoformat(row["locked_until"])
                    if locked_until > now:
                        failure = AccountLockedError(
                            "account temporarily locked; try again later"
                        )
                    else:
                        attempts = 0
                        db.execute(
                            "UPDATE accounts SET failed_attempts=0, locked_until=NULL "
                            "WHERE user_id=?",
                            (row["user_id"],),
                        )
                if failure is None:
                    if not _password_matches(
                        password, row["password_salt"], row["password_hash"]
                    ):
                        attempts += 1
                        locked_until_text = (
                            _utc_text(now + timedelta(seconds=_LOCK_SECONDS))
                            if attempts >= _LOCK_THRESHOLD
                            else None
                        )
                        db.execute(
                            "UPDATE accounts SET failed_attempts=?, locked_until=? "
                            "WHERE user_id=?",
                            (attempts, locked_until_text, row["user_id"]),
                        )
                        failure = (
                            AccountLockedError(
                                "account temporarily locked; try again later"
                            )
                            if locked_until_text
                            else AuthenticationError("invalid email or password")
                        )
                    else:
                        stored = row["password_hash"]
                        if not stored.startswith(_PASSWORD_V2):
                            stored = _password_digest(password, row["password_salt"])
                        db.execute(
                            "UPDATE accounts SET failed_attempts=0, locked_until=NULL, "
                            "password_hash=? WHERE user_id=?",
                            (stored, row["user_id"]),
                        )
                        account = {
                            "user_id": row["user_id"],
                            "email": row["email"],
                            "role": row["role"],
                        }
        if failure is not None:
            raise failure
        if account is None:
            raise AuthenticationError("invalid email or password")
        return account

    def create_session(
        self, user_id: str, *, ttl_seconds: int = 43200
    ) -> tuple[str, datetime]:
        if not 60 <= ttl_seconds <= 2_592_000:
            raise ValueError("session lifetime must be between 60 seconds and 30 days")
        token = secrets.token_urlsafe(32)
        now = _now()
        expires = now + timedelta(seconds=ttl_seconds)
        with self._connect() as db:
            db.execute(
                "DELETE FROM sessions WHERE expires_at<? OR "
                "(revoked_at IS NOT NULL AND revoked_at<?)",
                (
                    _utc_text(now - timedelta(days=30)),
                    _utc_text(now - timedelta(days=30)),
                ),
            )
            user = db.execute(
                "SELECT active FROM accounts WHERE user_id=?", (user_id,)
            ).fetchone()
            if user is None or not user["active"]:
                raise AuthenticationError("account is unavailable")
            db.execute(
                "INSERT INTO sessions(token_hash,user_id,created_at,expires_at) "
                "VALUES (?,?,?,?)",
                (
                    hashlib.sha256(token.encode()).hexdigest(),
                    user_id,
                    _utc_text(now),
                    _utc_text(expires),
                ),
            )
        return token, expires

    def resolve_session(self, token: str | None) -> dict[str, str] | None:
        if not token or len(token) > 256:
            return None
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        now = _utc_text(_now())
        with self._connect() as db:
            row = db.execute(
                """SELECT a.user_id,a.email,a.role FROM sessions s
                JOIN accounts a ON a.user_id=s.user_id
                WHERE s.token_hash=? AND s.revoked_at IS NULL
                AND s.expires_at>? AND a.active=1""",
                (token_hash, now),
            ).fetchone()
        return dict(row) if row else None

    def revoke_session(self, token: str | None) -> None:
        if not token:
            return
        with self._connect() as db:
            db.execute(
                "UPDATE sessions SET revoked_at=? WHERE token_hash=? "
                "AND revoked_at IS NULL",
                (_utc_text(_now()), hashlib.sha256(token.encode()).hexdigest()),
            )

    def _set_password(self, db: sqlite3.Connection, user_id: str, value: str) -> None:
        """Store a new password and end every existing session."""
        self._validate_password(value)
        salt = secrets.token_bytes(16)
        db.execute(
            "UPDATE accounts SET password_salt=?, password_hash=?, "
            "failed_attempts=0, locked_until=NULL WHERE user_id=?",
            (salt, _password_digest(value, salt), user_id),
        )
        db.execute(
            "UPDATE sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL",
            (_utc_text(_now()), user_id),
        )

    def change_password(self, email: str, current: str, new: str) -> None:
        account = self.authenticate(email, current)
        with self._connect() as db:
            self._set_password(db, account["user_id"], new)
            db.execute(
                "INSERT INTO account_events(target_user_id,event_type,occurred_at) "
                "VALUES (?,?,?)",
                (account["user_id"], "password_changed", _utc_text(_now())),
            )

    def create_reset_token(self, user_id: str) -> str:
        """Issue a one-hour, single-use recovery token; only its hash is stored."""
        token = secrets.token_urlsafe(32)
        with self._connect() as db:
            self._reset_table(db)
            if not db.execute(
                "SELECT 1 FROM accounts WHERE user_id=? AND active=1", (user_id,)
            ).fetchone():
                raise LookupError("account not found")
            db.execute("DELETE FROM password_resets WHERE user_id=?", (user_id,))
            db.execute(
                "INSERT INTO password_resets VALUES (?,?,?)",
                (
                    hashlib.sha256(token.encode()).hexdigest(),
                    user_id,
                    _utc_text(_now() + timedelta(hours=1)),
                ),
            )
        return token

    def begin_signup(self, email: str, password: str) -> str | None:
        """Hold a signup until its address is confirmed; None if already used."""
        email = self._normalize_email(email)
        self._validate_password(password)
        salt, token = secrets.token_bytes(16), secrets.token_urlsafe(32)
        digest = _password_digest(password, salt)
        with self._connect() as db:
            self._signup_table(db)
            db.execute(
                "DELETE FROM pending_signups WHERE expires_at<=? OR email=?",
                (_utc_text(_now()), email),
            )
            if db.execute("SELECT 1 FROM accounts WHERE email=?", (email,)).fetchone():
                return None
            db.execute(
                "INSERT INTO pending_signups VALUES (?,?,?,?,?)",
                (
                    hashlib.sha256(token.encode()).hexdigest(),
                    email,
                    salt,
                    digest,
                    _utc_text(_now() + timedelta(hours=24)),
                ),
            )
        return token

    def finish_signup(self, token: str) -> dict[str, str]:
        """Create the editor account whose owner opened the emailed link."""
        digest = hashlib.sha256(str(token).encode()).hexdigest()
        with self._connect() as db:
            self._signup_table(db)
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM pending_signups WHERE token_hash=? AND expires_at>?",
                (digest, _utc_text(_now())),
            ).fetchone()
            if row is None:
                raise AuthenticationError("the link is invalid or expired")
            user_id = str(uuid4())
            db.execute("DELETE FROM pending_signups WHERE token_hash=?", (digest,))
            try:
                db.execute(
                    """INSERT INTO accounts
                    (user_id,email,password_salt,password_hash,role,created_at)
                    VALUES (?,?,?,?,'editor',?)""",
                    (
                        user_id,
                        row["email"],
                        row["password_salt"],
                        row["password_hash"],
                        _utc_text(_now()),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise AuthenticationError("the link is invalid or expired") from exc
            db.execute(
                "INSERT INTO account_events(target_user_id,event_type,occurred_at) "
                "VALUES (?,?,?)",
                (user_id, "account_created", _utc_text(_now())),
            )
        return {"user_id": user_id, "email": row["email"], "role": "editor"}

    @staticmethod
    def _signup_table(db: sqlite3.Connection) -> None:
        db.execute(
            """CREATE TABLE IF NOT EXISTS pending_signups (
            token_hash TEXT PRIMARY KEY, email TEXT NOT NULL,
            password_salt BLOB NOT NULL, password_hash BLOB NOT NULL,
            expires_at TEXT NOT NULL)"""
        )

    def wants_email(self, user_id: str) -> bool:
        with self._connect() as db:
            self._preference_table(db)
            return (
                db.execute(
                    "SELECT 1 FROM email_preferences WHERE user_id=?", (user_id,)
                ).fetchone()
                is not None
            )

    def set_wants_email(self, user_id: str, wanted: bool) -> None:
        """Remember who asked to receive work notifications by email."""
        with self._connect() as db:
            self._preference_table(db)
            db.execute("DELETE FROM email_preferences WHERE user_id=?", (user_id,))
            if wanted:
                db.execute("INSERT INTO email_preferences VALUES (?)", (user_id,))

    @staticmethod
    def _preference_table(db: sqlite3.Connection) -> None:
        db.execute(
            """CREATE TABLE IF NOT EXISTS email_preferences (
            user_id TEXT PRIMARY KEY REFERENCES accounts(user_id) ON DELETE CASCADE)"""
        )

    @staticmethod
    def _reset_table(db: sqlite3.Connection) -> None:
        db.execute(
            """CREATE TABLE IF NOT EXISTS password_resets (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES accounts(user_id) ON DELETE CASCADE,
            expires_at TEXT NOT NULL)"""
        )

    def reset_password(self, token: str, new: str) -> None:
        digest = hashlib.sha256(str(token).encode()).hexdigest()
        with self._connect() as db:
            self._reset_table(db)
            row = db.execute(
                "SELECT user_id FROM password_resets "
                "WHERE token_hash=? AND expires_at>?",
                (digest, _utc_text(_now())),
            ).fetchone()
            if row is None:
                raise AuthenticationError("the recovery link is invalid or expired")
            self._set_password(db, row["user_id"], new)
            db.execute("DELETE FROM password_resets WHERE token_hash=?", (digest,))
            db.execute(
                "INSERT INTO account_events(target_user_id,event_type,occurred_at) "
                "VALUES (?,?,?)",
                (row["user_id"], "password_reset", _utc_text(_now())),
            )

    def list_accounts(self) -> list[dict[str, str]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT user_id,email,role,active,created_at FROM accounts "
                "ORDER BY created_at,email"
            ).fetchall()
        return [
            {
                "user_id": row["user_id"],
                "email": row["email"],
                "role": row["role"],
                "active": "true" if row["active"] else "false",
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def set_account_role(self, actor_user_id: str, user_id: str, role: str) -> None:
        if role not in _ROLE_PERMISSIONS or role == "owner":
            raise ValueError("unsupported role or owner promotion")
        with self._connect() as db:
            current = db.execute(
                "SELECT role,active FROM accounts WHERE user_id=?", (user_id,)
            ).fetchone()
            if current is None:
                raise LookupError("account not found")
            if current["role"] == "owner" and current["active"]:
                active_owners = db.execute(
                    "SELECT COUNT(*) FROM accounts WHERE role='owner' AND active=1"
                ).fetchone()[0]
                if active_owners <= 1:
                    raise ValueError("the last active owner cannot be demoted")
            cursor = db.execute(
                "UPDATE accounts SET role=? WHERE user_id=?", (role, user_id)
            )
            if cursor.rowcount != 1:
                raise LookupError("account not found")
            db.execute(
                "INSERT INTO account_events(actor_user_id,target_user_id,event_type,"
                "occurred_at,details_json) VALUES (?,?,?,?,?)",
                (
                    actor_user_id,
                    user_id,
                    "role_changed",
                    _utc_text(_now()),
                    json.dumps({"role": role}, sort_keys=True),
                ),
            )

    def set_account_active(self, user_id: str, active: bool) -> None:
        with self._connect() as db:
            current = db.execute(
                "SELECT role,active FROM accounts WHERE user_id=?", (user_id,)
            ).fetchone()
            if current is None:
                raise LookupError("account not found")
            if not active and current["role"] == "owner" and current["active"]:
                active_owners = db.execute(
                    "SELECT COUNT(*) FROM accounts WHERE role='owner' AND active=1"
                ).fetchone()[0]
                if active_owners <= 1:
                    raise ValueError("the last active owner cannot be disabled")
            cursor = db.execute(
                "UPDATE accounts SET active=? WHERE user_id=?",
                (int(active), user_id),
            )
            if cursor.rowcount != 1:
                raise LookupError("account not found")
            db.execute(
                "INSERT INTO account_events(target_user_id,event_type,occurred_at) "
                "VALUES (?,?,?)",
                (
                    user_id,
                    "account_enabled" if active else "account_disabled",
                    _utc_text(_now()),
                ),
            )
            if not active:
                revoke_query = (
                    "UPDATE sessions SET revoked_at=? WHERE user_id=? "
                    "AND revoked_at IS NULL"
                )
                db.execute(revoke_query, (_utc_text(_now()), user_id))

    @staticmethod
    def authorize(account: dict[str, str], permission: str) -> None:
        if permission not in _ROLE_PERMISSIONS.get(account.get("role"), frozenset()):
            raise PermissionDeniedError(f"role does not grant {permission!r}")


class FileStore:
    """Content-addressed file storage with root confinement and atomic writes."""

    def __init__(self, root: str | Path, *, max_file_bytes: int = 100 * 1024 * 1024):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        if type(max_file_bytes) is not int or max_file_bytes <= 0:
            raise ValueError("max_file_bytes must be a positive integer")
        self.max_file_bytes = max_file_bytes
        if os.name == "posix":
            os.chmod(self.root, 0o700)

    def _safe_path(self, relative_path: str | Path) -> Path:
        candidate = Path(relative_path)
        if candidate.is_absolute() or any(
            part in {"..", ""} for part in candidate.parts
        ):
            raise UnsafePathError(
                "file path must be relative and cannot traverse directories"
            )
        target = self.root.joinpath(candidate)
        # Reject symlinks in every existing component, including the final file.
        current = self.root
        for part in candidate.parts:
            current = current / part
            if current.is_symlink():
                raise UnsafePathError(
                    "symbolic links are not allowed in managed storage"
                )
        resolved = target.resolve()
        if resolved != self.root and self.root not in resolved.parents:
            raise UnsafePathError("file path escapes the configured storage root")
        return target

    def put(self, relative_path: str | Path, data: bytes) -> dict[str, Any]:
        if not isinstance(data, bytes):
            raise TypeError("file data must be bytes")
        if len(data) > self.max_file_bytes:
            raise ValueError("file exceeds configured storage size limit")
        target = self._safe_path(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-check after directory creation to reduce symlink-swap exposure.
        target = self._safe_path(relative_path)
        fd, temp_name = tempfile.mkstemp(prefix=".wanger-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name == "posix":
                os.chmod(temp_name, 0o600)
            os.replace(temp_name, target)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
        return {
            "path": str(Path(relative_path)),
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    def put_file(self, relative_path: str | Path, source: Path) -> dict[str, Any]:
        """Move a completed temporary file into the store without loading it."""
        size = source.stat().st_size
        if size > self.max_file_bytes:
            raise ValueError("file exceeds configured storage size limit")
        digest = _file_sha256(source)
        self._safe_path(relative_path).parent.mkdir(parents=True, exist_ok=True)
        target = self._safe_path(relative_path)
        if os.name == "posix":
            os.chmod(source, 0o600)
        os.replace(source, target)
        return {"path": str(Path(relative_path)), "size": size, "sha256": digest}

    def temporary_file(self) -> Path:
        """Create an empty file on the same disk for an incoming upload."""
        folder = self.root / ".incoming"
        folder.mkdir(exist_ok=True)
        handle, name = tempfile.mkstemp(dir=folder)
        os.close(handle)
        return Path(name)

    def read(self, relative_path: str | Path) -> bytes:
        target = self._safe_path(relative_path)
        if not target.is_file():
            raise FileNotFoundError(relative_path)
        if target.stat().st_size > self.max_file_bytes:
            raise ValueError("stored file exceeds configured read limit")
        return target.read_bytes()

    def plain_file(self, relative_path: str | Path) -> Path | None:
        """Return a file that may be sent straight from disk, if it is readable."""
        target = self._safe_path(relative_path)
        return target if target.is_file() else None

    def remove_leftovers(self, *, older_than_seconds: float = 24 * 3600) -> int:
        """Delete unfinished uploads and unfinished videos of stopped programs.

        Only names that this program gives to unfinished work are touched.
        """
        limit = time.time() - older_than_seconds
        removed = 0
        for pattern in (".incoming/*", "**/.wanger-*", "**/.*.partial.mp4"):
            for item in self.root.glob(pattern):
                try:
                    if (
                        not item.is_symlink()
                        and item.is_file()
                        and item.stat().st_mtime < limit
                    ):
                        item.unlink()
                        removed += 1
                except OSError:
                    continue
        return removed

    def delete(self, relative_path: str | Path) -> bool:
        target = self._safe_path(relative_path)
        try:
            target.unlink()
            return True
        except FileNotFoundError:
            return False

    def resolve_media_path(self, path: str | Path) -> Path:
        """Resolve registered media, including root-relative managed paths."""
        candidate = Path(path).expanduser()
        if not candidate.is_absolute():
            try:
                managed = self._safe_path(candidate)
            except UnsafePathError:
                managed = None
            if managed is not None and managed.is_file():
                candidate = managed
        return candidate.resolve(strict=True)

    def read_protected(self, path: Path) -> bytes | None:
        """Return plaintext for encrypted managed files; None for ordinary files."""
        return None


def _cleanup_temp_file(path: str | Path) -> None:
    """Best-effort cleanup for Windows antivirus/indexer file-handle delays."""
    for attempt in range(10):
        try:
            Path(path).unlink()
            return
        except FileNotFoundError:
            return
        except PermissionError:
            if os.name != "nt":
                raise
            if attempt == 9:
                return
            time.sleep(0.1)


class DatabaseBackup:
    """Consistent SQLite online backups with integrity-checked atomic restore."""

    SIDECAR_SUFFIXES = (
        ".identity.sqlite3",
        ".templates.sqlite3",
        ".distribution.sqlite3",
        ".runtime.sqlite3",
        ".ai.sqlite3",
        ".documents.sqlite3",
        ".economy.sqlite3",
        ".youtube.sqlite3",
        ".secrets.sqlite3",
        ".publishing.sqlite3",
        ".editor.sqlite3",
    )

    @classmethod
    def backup_bundle(
        cls, database_path: str | Path, destination: str | Path
    ) -> dict[str, Any]:
        """Create a verified ZIP containing the domain DB and known SQLite sidecars."""
        source = Path(database_path).expanduser().resolve()
        target = Path(destination).expanduser().resolve()
        if target.exists():
            raise FileExistsError(target)
        if not source.is_file():
            raise FileNotFoundError(source)
        databases = [source]
        databases.extend(
            source.with_name(source.name + suffix)
            for suffix in cls.SIDECAR_SUFFIXES
            if source.with_name(source.name + suffix).is_file()
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix=".wanger-bundle-", dir=target.parent
        ) as temp_dir:
            temp_root = Path(temp_dir)
            entries = []
            for database in databases:
                snapshot = temp_root / database.name
                cls.backup(database, snapshot)
                entries.append(
                    {
                        "name": database.name,
                        "sha256": _file_sha256(snapshot),
                        "size": snapshot.stat().st_size,
                    }
                )
            manifest = {
                "format": "wanger-sqlite-bundle-v1",
                "databases": entries,
            }
            temp_archive = temp_root / "bundle.zip"
            with zipfile.ZipFile(
                temp_archive, "w", compression=zipfile.ZIP_DEFLATED
            ) as archive:
                archive.writestr(
                    "manifest.json",
                    json.dumps(manifest, sort_keys=True, indent=2),
                )
                for entry in entries:
                    archive.write(temp_root / entry["name"], entry["name"])
            os.link(temp_archive, target)
        return {
            "path": str(target),
            "size": target.stat().st_size,
            "sha256": _file_sha256(target),
            "databases": [entry["name"] for entry in entries],
        }

    @classmethod
    def restore_bundle(
        cls,
        backup_path: str | Path,
        database_path: str | Path,
        *,
        safety_backup_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Restore a verified database bundle; preserve existing state first."""
        backup = Path(backup_path).expanduser().resolve()
        target = Path(database_path).expanduser().resolve()
        if backup == target or not backup.is_file():
            raise ValueError("a distinct existing backup bundle is required")
        with zipfile.ZipFile(backup) as archive:
            try:
                manifest = json.loads(archive.read("manifest.json"))
            except (KeyError, json.JSONDecodeError) as exc:
                raise InfrastructureError("backup bundle manifest is invalid") from exc
            if not isinstance(manifest, dict):
                raise InfrastructureError("backup bundle manifest is invalid")
            if manifest.get("format") != "wanger-sqlite-bundle-v1":
                raise InfrastructureError("unsupported backup bundle format")
            entries = manifest.get("databases")
            if (
                not isinstance(entries, list)
                or not entries
                or any(not isinstance(entry, dict) for entry in entries)
            ):
                raise InfrastructureError("backup bundle contains no databases")
            names = [entry.get("name") for entry in entries]
            base_names = [
                name
                for name in names
                if isinstance(name, str)
                and not any(name.endswith(suffix) for suffix in cls.SIDECAR_SUFFIXES)
            ]
            if len(base_names) != 1:
                raise InfrastructureError("backup bundle database list is invalid")
            bundle_base_name = base_names[0]
            if (
                not bundle_base_name
                or bundle_base_name in {".", ".."}
                or "/" in bundle_base_name
                or "\\" in bundle_base_name
            ):
                raise InfrastructureError("backup bundle contains an unsafe filename")
            expected_names = {bundle_base_name}
            expected_names.update(
                bundle_base_name + suffix for suffix in cls.SIDECAR_SUFFIXES
            )
            if (
                any(not isinstance(name, str) for name in names)
                or len(names) != len(set(names))
                or any(name not in expected_names for name in names)
            ):
                raise InfrastructureError("backup bundle database list is invalid")
            target.parent.mkdir(parents=True, exist_ok=True)
            target_names = {target.name}
            target_names.update(target.name + suffix for suffix in cls.SIDECAR_SUFFIXES)
            existing = any((target.parent / name).exists() for name in target_names)
            if existing:
                if safety_backup_path is None:
                    raise FileExistsError(
                        "existing restore targets require --safety-backup"
                    )
                cls.backup_bundle(target, safety_backup_path)
            with tempfile.TemporaryDirectory(
                prefix=".wanger-restore-bundle-", dir=target.parent
            ) as temp_dir:
                temp_root = Path(temp_dir)
                staged = []
                for entry in entries:
                    name = entry["name"]
                    data = archive.read(name)
                    staged_file = temp_root / name
                    staged_file.write_bytes(data)
                    if staged_file.stat().st_size != entry.get("size") or _file_sha256(
                        staged_file
                    ) != entry.get("sha256"):
                        raise InfrastructureError(
                            f"backup bundle checksum failed: {name}"
                        )
                    with closing(sqlite3.connect(staged_file)) as check:
                        integrity = check.execute("PRAGMA integrity_check").fetchone()[
                            0
                        ]
                        if integrity != "ok":
                            raise InfrastructureError(
                                f"backup bundle database is corrupt: {name}"
                            )
                    destination_name = (
                        target.name
                        if name == bundle_base_name
                        else target.name + name[len(bundle_base_name) :]
                    )
                    staged.append((staged_file, target.parent / destination_name))
                restored_names = {destination.name for _, destination in staged}
                for suffix in cls.SIDECAR_SUFFIXES:
                    stale_sidecar = target.with_name(target.name + suffix)
                    if stale_sidecar.name not in restored_names:
                        stale_sidecar.unlink(missing_ok=True)
                for staged_file, destination in staged:
                    os.replace(staged_file, destination)
        return {
            "path": str(target),
            "databases": [
                target.name
                if name == bundle_base_name
                else target.name + name[len(bundle_base_name) :]
                for name in names
            ],
            "sha256": _file_sha256(target),
        }

    @staticmethod
    def backup(database_path: str | Path, destination: str | Path) -> dict[str, Any]:
        source = Path(database_path).resolve()
        target = Path(destination).expanduser().resolve()
        if source == target:
            raise ValueError("backup destination must differ from source database")
        if not source.is_file():
            raise FileNotFoundError(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise FileExistsError(target)
        fd, temp_name = tempfile.mkstemp(prefix=".wanger-backup-", dir=target.parent)
        os.close(fd)
        try:
            with (
                closing(sqlite3.connect(source)) as src,
                closing(sqlite3.connect(temp_name)) as dst,
            ):
                src.backup(dst)
                result = dst.execute("PRAGMA integrity_check").fetchone()[0]
                if result != "ok":
                    raise InfrastructureError(
                        f"backup integrity check failed: {result}"
                    )
            os.link(temp_name, target)
            _cleanup_temp_file(temp_name)
        finally:
            _cleanup_temp_file(temp_name)
        digest = _file_sha256(target)
        return {"path": str(target), "size": target.stat().st_size, "sha256": digest}

    @staticmethod
    def restore(
        backup_path: str | Path,
        database_path: str | Path,
        *,
        safety_backup_path: str | Path | None = None,
    ) -> dict[str, Any]:
        backup = Path(backup_path).resolve()
        target = Path(database_path).resolve()
        if backup == target or not backup.is_file():
            raise ValueError("a distinct existing backup file is required")
        with closing(sqlite3.connect(backup)) as check:
            result = check.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                raise InfrastructureError(
                    f"restore rejected: integrity check returned {result}"
                )
            version = int(check.execute("PRAGMA user_version").fetchone()[0])
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if safety_backup_path is None:
                raise FileExistsError(
                    "existing restore target requires --safety-backup"
                )
            DatabaseBackup.backup(target, safety_backup_path)
        fd, temp_name = tempfile.mkstemp(prefix=".wanger-restore-", dir=target.parent)
        os.close(fd)
        try:
            with (
                closing(sqlite3.connect(backup)) as src,
                closing(sqlite3.connect(temp_name)) as dst,
            ):
                src.backup(dst)
                if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise InfrastructureError(
                        "restored database failed integrity check"
                    )
            os.replace(temp_name, target)
        finally:
            _cleanup_temp_file(temp_name)
        return {
            "path": str(target),
            "schema_version": version,
            "sha256": _file_sha256(target),
        }


_ABANDONED = "abandoned"
_INTERRUPTED = "The application stopped while this job was running."


class JobQueue:
    """Durable SQLite queue with leases, idempotency, bounded retries, and recovery."""

    def __init__(self, database_path: str | Path):
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                queue_name TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL CHECK(
                    status IN ('queued','running','done','failed')
                ),
                priority INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL, available_at REAL NOT NULL,
                lease_until REAL, worker_id TEXT, idempotency_key TEXT UNIQUE,
                last_error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL)"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_ready "
                "ON jobs(status,queue_name,priority,available_at)"
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS job_runtime (
                job_id TEXT PRIMARY KEY REFERENCES jobs(job_id),
                progress INTEGER NOT NULL DEFAULT 0,
                cancel_requested INTEGER NOT NULL DEFAULT 0)"""
            )
        if os.name == "posix":
            os.chmod(self.path, 0o600)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, factory=ScopedConnection)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=15000")
        return db

    def enqueue(
        self,
        queue_name: str,
        payload: dict[str, Any],
        *,
        priority: int = 0,
        max_attempts: int = 3,
        delay_seconds: float = 0,
        idempotency_key: str | None = None,
    ) -> str:
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", queue_name):
            raise ValueError("invalid queue name")
        if not isinstance(payload, dict):
            raise TypeError("job payload must be a JSON object")
        if not 1 <= max_attempts <= 20 or not -100 <= priority <= 100:
            raise ValueError("invalid retry or priority limit")
        if not 0 <= delay_seconds <= 31_536_000:
            raise ValueError("invalid job delay")
        encoded = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        now = time.time()
        job_id = str(uuid4())
        with self._connect() as db:
            if idempotency_key:
                # Two requests with one key must agree instead of colliding.
                db.execute("BEGIN IMMEDIATE")
                existing = db.execute(
                    "SELECT job_id FROM jobs WHERE idempotency_key=?",
                    (idempotency_key,),
                ).fetchone()
                if existing:
                    return str(existing["job_id"])
            db.execute(
                """INSERT INTO jobs(job_id,queue_name,payload_json,status,priority,
                max_attempts,available_at,idempotency_key,created_at,updated_at)
                VALUES (?,?,?,'queued',?,?,?,?,?,?)""",
                (
                    job_id,
                    queue_name,
                    encoded,
                    priority,
                    max_attempts,
                    now + delay_seconds,
                    idempotency_key,
                    now,
                    now,
                ),
            )
        return job_id

    def get_payload(self, job_id: str) -> dict[str, Any]:
        """Return a job payload for idempotent enqueue reconciliation."""
        with self._connect() as db:
            row = db.execute(
                "SELECT payload_json FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()
        if row is None:
            raise InfrastructureError("queued job could not be found")
        return json.loads(row["payload_json"])

    def claim(
        self,
        worker_id: str,
        *,
        queue_name: str = "default",
        lease_seconds: int = 300,
    ) -> dict[str, Any] | None:
        if not worker_id or len(worker_id) > 128 or not 10 <= lease_seconds <= 86400:
            raise ValueError("invalid worker identity or lease duration")
        now = time.time()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # Expired leases are retried or terminally failed before selecting work.
            db.execute(
                """UPDATE jobs SET status=CASE
                    WHEN attempts>=max_attempts THEN 'failed'
                    ELSE 'queued'
                END,
                last_error=CASE
                    WHEN attempts>=max_attempts THEN ? ELSE last_error
                END,
                worker_id=NULL,lease_until=NULL,updated_at=?
                WHERE status='running' AND lease_until<?""",
                (_ABANDONED, now, now),
            )
            row = db.execute(
                """SELECT * FROM jobs WHERE status='queued' AND queue_name=?
                AND available_at<=? ORDER BY priority DESC,created_at ASC LIMIT 1""",
                (queue_name, now),
            ).fetchone()
            if row is None:
                return None
            cursor = db.execute(
                """UPDATE jobs SET status='running',attempts=attempts+1,worker_id=?,
                lease_until=?,updated_at=? WHERE job_id=? AND status='queued'""",
                (worker_id, now + lease_seconds, now, row["job_id"]),
            )
            if cursor.rowcount != 1:
                return None
            return {
                "job_id": row["job_id"],
                "queue_name": row["queue_name"],
                "payload": json.loads(row["payload_json"]),
                "attempt": int(row["attempts"]) + 1,
                "worker_id": worker_id,
            }

    def renew(self, job_id: str, worker_id: str, lease_seconds: int) -> bool:
        """Extend a running lease; False means another worker owns the job now."""
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE jobs SET lease_until=? WHERE job_id=? AND worker_id=? "
                "AND status='running'",
                (time.time() + lease_seconds, job_id, worker_id),
            )
        return cursor.rowcount == 1

    def take_abandoned(self, queue_name: str) -> list[dict[str, Any]]:
        """Return payloads of jobs that ended because their worker disappeared."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT job_id,payload_json FROM jobs WHERE queue_name=? "
                "AND status='failed' AND last_error=?",
                (queue_name, _ABANDONED),
            ).fetchall()
            db.executemany(
                "UPDATE jobs SET last_error=? WHERE job_id=?",
                [(_INTERRUPTED, row["job_id"]) for row in rows],
            )
        return [json.loads(row["payload_json"]) for row in rows]

    def complete(self, job_id: str, worker_id: str) -> None:
        self._finish(job_id, worker_id, "done", None)

    def fail(
        self,
        job_id: str,
        worker_id: str,
        error: str,
        *,
        retry_delay_seconds: float = 30,
        terminal: bool = False,
    ) -> bool:
        safe_error = re.sub(
            r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*\S+",
            r"\1=[REDACTED]",
            str(error),
        )[:1000]
        with self._connect() as db:
            row = db.execute(
                "SELECT attempts,max_attempts FROM jobs "
                "WHERE job_id=? AND status='running' AND worker_id=?",
                (job_id, worker_id),
            ).fetchone()
            if row is None:
                raise QueueConflictError("job is not leased to this worker")
            terminal = terminal or int(row["attempts"]) >= int(row["max_attempts"])
            db.execute(
                """UPDATE jobs SET status=?,worker_id=NULL,lease_until=NULL,
                available_at=?,last_error=?,updated_at=? WHERE job_id=?""",
                (
                    "failed" if terminal else "queued",
                    time.time() + max(0, min(retry_delay_seconds, 86400)),
                    safe_error,
                    time.time(),
                    job_id,
                ),
            )
        return terminal

    def set_progress(self, job_id: str, percent: int) -> None:
        with self._connect() as db:
            db.execute(
                """INSERT INTO job_runtime(job_id,progress) VALUES (?,?)
                ON CONFLICT(job_id) DO UPDATE SET progress=excluded.progress""",
                (job_id, max(0, min(100, int(percent)))),
            )

    def request_cancel(self, job_id: str, *, queue_name: str) -> str | None:
        """Cancel waiting work now, or ask its worker to stop running work."""
        if self.cancel(job_id, queue_name=queue_name):
            return "cancelled"
        with self._connect() as db:
            running = db.execute(
                "SELECT 1 FROM jobs WHERE job_id=? AND queue_name=? "
                "AND status='running'",
                (job_id, queue_name),
            ).fetchone()
            if running is None:
                return None
            db.execute(
                """INSERT INTO job_runtime(job_id,cancel_requested) VALUES (?,1)
                ON CONFLICT(job_id) DO UPDATE SET cancel_requested=1""",
                (job_id,),
            )
        return "cancelling"

    def cancel_requested(self, job_id: str) -> bool:
        with self._connect() as db:
            row = db.execute(
                "SELECT cancel_requested FROM job_runtime WHERE job_id=?", (job_id,)
            ).fetchone()
        return bool(row and row[0])

    def get(self, job_id: str) -> dict[str, Any] | None:
        """Return one job without its payload."""
        with self._connect() as db:
            row = db.execute(
                """SELECT j.job_id,queue_name,status,priority,attempts,max_attempts,
                last_error,created_at,updated_at,COALESCE(r.progress,0) AS progress,
                COALESCE(r.cancel_requested,0) AS cancel_requested
                FROM jobs j LEFT JOIN job_runtime r USING(job_id)
                WHERE j.job_id=?""",
                (job_id,),
            ).fetchone()
        return dict(row) if row else None

    def cancel(self, job_id: str, *, queue_name: str) -> bool:
        """Cancel a job that is waiting to run; see request_cancel for running jobs."""
        with self._connect() as db:
            cursor = db.execute(
                """UPDATE jobs SET status='failed',last_error='cancelled by user',
                idempotency_key=NULL,updated_at=?
                WHERE job_id=? AND queue_name=? AND status='queued'""",
                (time.time(), job_id, queue_name),
            )
        return cursor.rowcount == 1

    def _finish(
        self, job_id: str, worker_id: str, status: str, error: str | None
    ) -> None:
        with self._connect() as db:
            cursor = db.execute(
                """UPDATE jobs SET status=?,worker_id=NULL,lease_until=NULL,
                last_error=?,updated_at=? WHERE job_id=? AND status='running'
                    AND worker_id=?""",
                (status, error, time.time(), job_id, worker_id),
            )
            if cursor.rowcount != 1:
                raise QueueConflictError("job is not leased to this worker")

    def counts(self) -> dict[str, int]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT status,COUNT(*) AS total FROM jobs GROUP BY status"
            ).fetchall()
        return {row["status"]: int(row["total"]) for row in rows}

    def recent(self, limit: int = 50) -> tuple[dict[str, Any], ...]:
        """Return bounded job metadata without exposing serialized payloads."""
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("job history limit must be between 1 and 200")
        with self._connect() as db:
            rows = db.execute(
                """
                SELECT j.job_id, queue_name, status, priority, attempts,
                       max_attempts, last_error, created_at, updated_at,
                       COALESCE(r.progress, 0) AS progress,
                       COALESCE(r.cancel_requested, 0) AS cancel_requested
                FROM jobs j LEFT JOIN job_runtime r USING(job_id)
                ORDER BY created_at DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return tuple(dict(row) for row in rows)


@dataclass(frozen=True)
class ResourceLimits:
    max_parallel_jobs: int = 2
    max_input_bytes: int = 100 * 1024 * 1024
    max_output_bytes: int = 500 * 1024 * 1024
    max_job_seconds: int = 3600

    def __post_init__(self) -> None:
        if not 1 <= self.max_parallel_jobs <= 64:
            raise ValueError("max_parallel_jobs must be between 1 and 64")
        if min(self.max_input_bytes, self.max_output_bytes, self.max_job_seconds) <= 0:
            raise ValueError("resource limits must be positive")


class RateLimiter:
    """Process-local sliding-window limiter for expensive or sensitive routes."""

    def __init__(self) -> None:
        self._events: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, *, limit: int, window_seconds: float) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._events) > 10_000:
                self._events = {
                    name: events
                    for name, events in self._events.items()
                    if events and now - events[-1] < 3600
                }
            recent = [
                item
                for item in self._events.get(key, [])
                if now - item < window_seconds
            ]
            allowed = len(recent) < limit
            if allowed:
                recent.append(now)
            self._events[key] = recent
        return allowed


class ResourceGovernor:
    """Process-local concurrency and input-size guard for expensive operations."""

    def __init__(self, limits: ResourceLimits = ResourceLimits()):
        self.limits = limits
        self._slots = threading.BoundedSemaphore(limits.max_parallel_jobs)

    def acquire(self, timeout: float = 0) -> bool:
        return self._slots.acquire(timeout=timeout)

    def release(self) -> None:
        self._slots.release()

    def validate_input(self, path: str | Path) -> int:
        size = Path(path).stat().st_size
        if size > self.limits.max_input_bytes:
            raise ValueError("input exceeds configured resource limit")
        return size

    def validate_output(self, size_bytes: int) -> None:
        if (
            type(size_bytes) is not int
            or not 0 <= size_bytes <= self.limits.max_output_bytes
        ):
            raise ValueError("output exceeds configured resource limit")

    def validate_duration(self, seconds: int) -> None:
        if type(seconds) is not int or not 1 <= seconds <= self.limits.max_job_seconds:
            raise ValueError("job duration exceeds configured resource limit")


class _SecureRotatingFileHandler(RotatingFileHandler):
    def _open(self):
        stream = super()._open()
        if os.name == "posix":
            os.chmod(self.baseFilename, 0o600)
        return stream


class _RedactionFilter(logging.Filter):
    _patterns = (
        (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)\S+"), r"\1[REDACTED]"),
        (
            re.compile(
                r"(?i)((?:api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*)\S+"
            ),
            r"\1[REDACTED]",
        ),
    )

    @classmethod
    def clean(cls, text: str) -> str:
        for pattern, replacement in cls._patterns:
            text = pattern.sub(replacement, text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.clean(record.getMessage())
        record.args = ()
        return True


class _LogFormatter(logging.Formatter):
    """Readable lines, or one JSON object per line; both hide secrets."""

    def __init__(self, *, as_json: bool):
        super().__init__("%(asctime)s %(levelname)s %(name)s %(message)s")
        self._as_json = as_json

    def formatException(self, exc_info) -> str:
        return _RedactionFilter.clean(super().formatException(exc_info))

    def format(self, record: logging.LogRecord) -> str:
        if not self._as_json:
            return super().format(record)
        value = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name.split(".web.")[0],
            "message": _RedactionFilter.clean(record.getMessage()),
        }
        if record.exc_info:
            value["exception"] = self.formatException(record.exc_info)
        return json.dumps(value, ensure_ascii=False)


def configure_logging(
    log_path: str | Path,
    *,
    level: int = logging.INFO,
    logger_name: str = "wanger_academy",
) -> logging.Logger:
    """Configure rotating UTF-8 logs with best-effort secret redaction."""
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(path.parent, 0o700)
    logger = logging.getLogger(logger_name)
    logger.setLevel(level)
    logger.propagate = False
    target = os.path.abspath(path)
    for handler in tuple(logger.handlers):
        # A second application in this process must not write to the first one's log.
        if (
            isinstance(handler, _SecureRotatingFileHandler)
            and handler.baseFilename != target
        ):
            logger.removeHandler(handler)
            handler.close()
    if not any(isinstance(h, _SecureRotatingFileHandler) for h in logger.handlers):
        handler = _SecureRotatingFileHandler(
            path, maxBytes=5_000_000, backupCount=5, encoding="utf-8"
        )
        handler.setFormatter(
            _LogFormatter(as_json=os.environ.get("WANGER_LOG_FORMAT") == "json")
        )
        handler.addFilter(_RedactionFilter())
        logger.addHandler(handler)
        if os.name == "posix":
            os.chmod(path, 0o600)
    return logger


def close_logs(folder: str | Path) -> None:
    """Close the log files in one folder, for example before it is moved."""
    target = os.path.abspath(folder)
    for name in list(logging.root.manager.loggerDict):
        logger = logging.getLogger(name)
        for handler in tuple(logger.handlers):
            if (
                isinstance(handler, _SecureRotatingFileHandler)
                and os.path.dirname(handler.baseFilename) == target
            ):
                logger.removeHandler(handler)
                handler.close()


class EncryptedFileStore(FileStore):
    """FileStore variant that encrypts file bytes with Fernet before writing."""

    def __init__(
        self,
        root: str | Path,
        key: bytes,
        *,
        max_file_bytes: int = 100 * 1024 * 1024,
    ):
        try:
            from cryptography.fernet import Fernet, InvalidToken
        except ImportError as exc:
            raise InfrastructureError(
                "encrypted file storage requires the security extra"
            ) from exc
        self._fernet = Fernet(key)
        self._invalid_token_error = InvalidToken
        self._max_plaintext_bytes = max_file_bytes
        encrypted_limit = max_file_bytes + max_file_bytes // 2 + 1024
        super().__init__(root, max_file_bytes=encrypted_limit)

    def put(self, relative_path: str | Path, data: bytes) -> dict[str, Any]:
        if not isinstance(data, bytes) or len(data) > self._max_plaintext_bytes:
            raise ValueError(
                "file data is invalid or exceeds configured storage size limit"
            )
        encrypted = self._fernet.encrypt(data)
        stored = super().put(relative_path, encrypted)
        return {
            "path": stored["path"],
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "encrypted": True,
        }

    def put_file(self, relative_path: str | Path, source: Path) -> dict[str, Any]:
        if source.stat().st_size > self._max_plaintext_bytes:
            raise ValueError("file exceeds configured storage size limit")
        return self.put(relative_path, source.read_bytes())

    def read(self, relative_path: str | Path) -> bytes:
        try:
            plaintext = self._fernet.decrypt(super().read(relative_path))
        except self._invalid_token_error as exc:
            raise InfrastructureError(
                "stored file authentication/decryption failed"
            ) from exc
        if len(plaintext) > self._max_plaintext_bytes:
            raise InfrastructureError(
                "decrypted file exceeds configured storage size limit"
            )
        return plaintext

    def plain_file(self, relative_path: str | Path) -> Path | None:
        return None

    def read_protected(self, path: Path) -> bytes | None:
        """Decrypt a managed file, leaving external or legacy plaintext files alone."""
        try:
            relative = path.relative_to(self.root)
        except ValueError:
            return None
        with path.open("rb") as stream:
            # Every Fernet token starts with this version/timestamp prefix. Media
            # stored before encryption was enabled does not and stays usable.
            if stream.read(5) != b"gAAAA":
                return None
        return self.read(relative)


def open_file_store(database_path: str | Path) -> FileStore:
    """Open the managed store shared by the web application and render workers."""
    database = Path(database_path)
    root = os.environ.get("WANGER_FILE_STORAGE_ROOT") or database.with_name(
        database.name + ".files"
    )
    encryption_key = os.environ.get("WANGER_FILE_ENCRYPTION_KEY")
    # Encryption works on whole files in memory, so its default stays small.
    configured = os.environ.get("WANGER_MAX_UPLOAD_MB", "").strip()
    try:
        megabytes = int(configured or (100 if encryption_key else 1024))
    except ValueError as exc:
        raise ValueError("WANGER_MAX_UPLOAD_MB must be a whole number") from exc
    if not 1 <= megabytes <= 20_480:
        raise ValueError("WANGER_MAX_UPLOAD_MB must be between 1 and 20480")
    limit = megabytes * 1024 * 1024
    if encryption_key:
        return EncryptedFileStore(
            root, encryption_key.encode("ascii"), max_file_bytes=limit
        )
    return FileStore(root, max_file_bytes=limit)


class JobWorker:
    """Execute registered queue handlers in a dedicated worker process."""

    def __init__(
        self,
        queue: JobQueue,
        handlers: dict[str, Any],
        *,
        worker_id: str | None = None,
        on_success: Any | None = None,
        on_terminal_failure: Any | None = None,
        pass_context: bool = False,
    ):
        self.queue = queue
        self.handlers = dict(handlers)
        self.worker_id = worker_id or f"worker-{uuid4()}"
        self.on_success = on_success
        self.on_terminal_failure = on_terminal_failure
        # Context-aware handlers also receive the job ID for progress and cancel.
        self.pass_context = pass_context

    def run_once(
        self, *, queue_name: str = "default", lease_seconds: int = 300
    ) -> bool:
        job = self.queue.claim(
            self.worker_id, queue_name=queue_name, lease_seconds=lease_seconds
        )
        for payload in self.queue.take_abandoned(queue_name):
            if self.on_terminal_failure is not None:
                self.on_terminal_failure(payload)
        if job is None:
            return False
        handler = self.handlers.get(job["queue_name"])
        if handler is None:
            terminal = self.queue.fail(
                job["job_id"], self.worker_id, "no handler registered for queue"
            )
            if terminal and self.on_terminal_failure is not None:
                self.on_terminal_failure(job["payload"])
            return True
        finished = threading.Event()

        def keep_lease() -> None:
            while not finished.wait(lease_seconds / 3):
                try:
                    if not self.queue.renew(
                        job["job_id"], self.worker_id, lease_seconds
                    ):
                        return
                except sqlite3.Error:
                    continue

        threading.Thread(target=keep_lease, daemon=True, name="job-lease").start()
        try:
            try:
                if self.pass_context:
                    handler(job["payload"], job["job_id"])
                else:
                    handler(job["payload"])
            finally:
                finished.set()
            if self.on_success is not None:
                self.on_success(job["payload"])
        except Exception as exc:
            cancelled = isinstance(exc, MediaProcessCancelled)
            terminal = self.queue.fail(
                job["job_id"],
                self.worker_id,
                str(exc) if cancelled else f"{type(exc).__name__}: {exc}",
                terminal=cancelled,
            )
            if terminal and self.on_terminal_failure is not None:
                self.on_terminal_failure(job["payload"])
        else:
            self.queue.complete(job["job_id"], self.worker_id)
        return True

    def run_forever(
        self,
        stop_event: threading.Event,
        *,
        queue_name: str = "default",
        idle_sleep_seconds: float = 1.0,
        lease_seconds: int = 300,
    ) -> None:
        if not 0.05 <= idle_sleep_seconds <= 60:
            raise ValueError("idle sleep must be between 0.05 and 60 seconds")
        while not stop_event.is_set():
            if not self.run_once(queue_name=queue_name, lease_seconds=lease_seconds):
                stop_event.wait(idle_sleep_seconds)


class UsageLedger:
    """Transactional monthly provider quotas and optional estimated cost accounting."""

    DEFAULT_MONTHLY_REQUESTS = 100
    DEFAULT_MONTHLY_INPUT_TOKENS = 200_000
    DEFAULT_MONTHLY_OUTPUT_TOKENS = 100_000

    def __init__(self, database_path: str | Path):
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS usage_limits (
                    provider_id TEXT PRIMARY KEY,
                    monthly_requests INTEGER NOT NULL,
                    monthly_input_tokens INTEGER NOT NULL,
                    monthly_output_tokens INTEGER NOT NULL,
                    monthly_cost_usd REAL,
                    input_price_per_million REAL,
                    output_price_per_million REAL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS usage_events (
                    reservation_id TEXT PRIMARY KEY,
                    provider_id TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    cost_usd REAL,
                    input_price_per_million REAL,
                    output_price_per_million REAL,
                    status TEXT NOT NULL CHECK(
                        status IN ('reserved','completed','failed')
                    ),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_usage_month
                ON usage_events(provider_id, created_at, status);
                """
            )
        if os.name == "posix":
            os.chmod(self.path, 0o600)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, factory=ScopedConnection)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=15000")
        return db

    @staticmethod
    def _provider(provider_id: str) -> str:
        if not isinstance(provider_id, str) or not re.fullmatch(
            r"[a-zA-Z0-9_.-]{1,64}", provider_id
        ):
            raise ValueError("invalid provider identifier")
        return provider_id

    def set_limits(
        self,
        provider_id: str,
        *,
        monthly_requests: int = DEFAULT_MONTHLY_REQUESTS,
        monthly_input_tokens: int = DEFAULT_MONTHLY_INPUT_TOKENS,
        monthly_output_tokens: int = DEFAULT_MONTHLY_OUTPUT_TOKENS,
        monthly_cost_usd: float | None = None,
        input_price_per_million: float | None = None,
        output_price_per_million: float | None = None,
    ) -> None:
        provider_id = self._provider(provider_id)
        for name, value in (
            ("monthly_requests", monthly_requests),
            ("monthly_input_tokens", monthly_input_tokens),
            ("monthly_output_tokens", monthly_output_tokens),
        ):
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        for name, value in (
            ("monthly_cost_usd", monthly_cost_usd),
            ("input_price_per_million", input_price_per_million),
            ("output_price_per_million", output_price_per_million),
        ):
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
            ):
                raise ValueError(f"{name} must be a non-negative number or None")
        if (input_price_per_million is None) != (output_price_per_million is None):
            raise ValueError(
                "input and output token prices must be configured together"
            )
        if monthly_cost_usd is not None and (
            input_price_per_million is None or output_price_per_million is None
        ):
            raise ValueError("cost limits require both input and output token prices")
        with self._connect() as db:
            db.execute(
                """INSERT INTO usage_limits (
                    provider_id,monthly_requests,monthly_input_tokens,
                    monthly_output_tokens,monthly_cost_usd,input_price_per_million,
                    output_price_per_million,updated_at
                ) VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(provider_id) DO UPDATE SET
                    monthly_requests=excluded.monthly_requests,
                    monthly_input_tokens=excluded.monthly_input_tokens,
                    monthly_output_tokens=excluded.monthly_output_tokens,
                    monthly_cost_usd=excluded.monthly_cost_usd,
                    input_price_per_million=excluded.input_price_per_million,
                    output_price_per_million=excluded.output_price_per_million,
                    updated_at=excluded.updated_at""",
                (
                    provider_id,
                    monthly_requests,
                    monthly_input_tokens,
                    monthly_output_tokens,
                    monthly_cost_usd,
                    input_price_per_million,
                    output_price_per_million,
                    _utc_text(_now()),
                ),
            )

    def reserve(
        self,
        provider_id: str,
        model_id: str,
        *,
        estimated_input_tokens: int,
        max_output_tokens: int,
    ) -> str:
        provider_id = self._provider(provider_id)
        if (
            not model_id
            or not isinstance(model_id, str)
            or len(model_id) > 128
            or type(estimated_input_tokens) is not int
            or estimated_input_tokens < 1
            or type(max_output_tokens) is not int
            or max_output_tokens < 1
        ):
            raise ValueError("invalid usage reservation")
        now = _now()
        month_start = datetime(now.year, now.month, 1, tzinfo=UTC)
        reservation_id = str(uuid4())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            stale_before = _utc_text(now - timedelta(hours=2))
            db.execute(
                "UPDATE usage_events SET status='failed',updated_at=? "
                "WHERE status='reserved' AND updated_at<?",
                (_utc_text(now), stale_before),
            )
            limits = db.execute(
                "SELECT * FROM usage_limits WHERE provider_id=?", (provider_id,)
            ).fetchone()
            request_limit = (
                limits["monthly_requests"] if limits else self.DEFAULT_MONTHLY_REQUESTS
            )
            input_limit = (
                limits["monthly_input_tokens"]
                if limits
                else self.DEFAULT_MONTHLY_INPUT_TOKENS
            )
            output_limit = (
                limits["monthly_output_tokens"]
                if limits
                else self.DEFAULT_MONTHLY_OUTPUT_TOKENS
            )
            rows = db.execute(
                """SELECT COUNT(*) AS requests,
                    COALESCE(
                        SUM(CASE WHEN status IN ('reserved','completed')
                        THEN input_tokens ELSE 0 END),0) AS input_tokens,
                    COALESCE(SUM(CASE WHEN status IN ('reserved','completed')
                        THEN output_tokens ELSE 0 END),0) AS output_tokens,
                    COALESCE(SUM(cost_usd),0) AS
                        cost_usd
                FROM usage_events
                WHERE provider_id=? AND created_at>=?""",
                (provider_id, _utc_text(month_start)),
            ).fetchone()
            if rows["requests"] + 1 > request_limit:
                raise BudgetExceededError("monthly provider request limit reached")
            if rows["input_tokens"] + estimated_input_tokens > input_limit:
                raise BudgetExceededError("monthly provider input-token limit reached")
            if rows["output_tokens"] + max_output_tokens > output_limit:
                raise BudgetExceededError("monthly provider output-token limit reached")
            cost_limit = limits["monthly_cost_usd"] if limits else None
            input_price = limits["input_price_per_million"] if limits else None
            output_price = limits["output_price_per_million"] if limits else None
            estimated_cost = None
            if input_price is not None and output_price is not None:
                estimated_cost = (
                    estimated_input_tokens * input_price
                    + max_output_tokens * output_price
                ) / 1_000_000
                if (
                    cost_limit is not None
                    and rows["cost_usd"] + estimated_cost > cost_limit
                ):
                    raise BudgetExceededError("monthly provider cost limit reached")
            db.execute(
                """INSERT INTO usage_events (
                    reservation_id,provider_id,model_id,input_tokens,output_tokens,
                    cost_usd,input_price_per_million,output_price_per_million,
                    status,created_at,updated_at
                ) VALUES (?,?,?,?,?,?,?,?,'reserved',?,?)""",
                (
                    reservation_id,
                    provider_id,
                    model_id,
                    estimated_input_tokens,
                    max_output_tokens,
                    estimated_cost,
                    input_price,
                    output_price,
                    _utc_text(now),
                    _utc_text(now),
                ),
            )
        return reservation_id

    def settle(
        self,
        reservation_id: str,
        *,
        actual_input_tokens: int,
        actual_output_tokens: int,
    ) -> None:
        if (
            type(actual_input_tokens) is not int
            or actual_input_tokens < 0
            or type(actual_output_tokens) is not int
            or actual_output_tokens < 0
        ):
            raise ValueError("actual token counts must be non-negative integers")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT provider_id,status,input_price_per_million,
                    output_price_per_million
                FROM usage_events WHERE reservation_id=?""",
                (reservation_id,),
            ).fetchone()
            if row is None or row["status"] != "reserved":
                raise LookupError("usage reservation is not active")
            cost = None
            if row["input_price_per_million"] is not None:
                cost = (
                    actual_input_tokens * row["input_price_per_million"]
                    + actual_output_tokens * row["output_price_per_million"]
                ) / 1_000_000
            db.execute(
                """UPDATE usage_events SET input_tokens=?,output_tokens=?,
                    cost_usd=?,status='completed',updated_at=?
                WHERE reservation_id=? AND status='reserved'""",
                (
                    actual_input_tokens,
                    actual_output_tokens,
                    cost,
                    _utc_text(_now()),
                    reservation_id,
                ),
            )

    def release(self, reservation_id: str) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """UPDATE usage_events SET status='failed',updated_at=?
                WHERE reservation_id=? AND status='reserved'""",
                (_utc_text(_now()), reservation_id),
            )

    def summary(self, provider_id: str) -> dict[str, Any]:
        provider_id = self._provider(provider_id)
        now = _now()
        month_start = datetime(now.year, now.month, 1, tzinfo=UTC)
        with self._connect() as db:
            limits = db.execute(
                "SELECT * FROM usage_limits WHERE provider_id=?", (provider_id,)
            ).fetchone()
            usage = db.execute(
                """SELECT COUNT(*) AS requests,
                    COALESCE(
                        SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END),0
                    ) AS failed_requests,
                    COALESCE(SUM(CASE WHEN status IN ('reserved','completed')
                        THEN input_tokens ELSE 0 END),0) AS input_tokens,
                    COALESCE(SUM(CASE WHEN status IN ('reserved','completed')
                        THEN output_tokens ELSE 0 END),0) AS output_tokens,
                    COUNT(cost_usd) AS priced_requests,
                    SUM(cost_usd) AS cost_usd
                FROM usage_events
                WHERE provider_id=? AND created_at>=?""",
                (provider_id, _utc_text(month_start)),
            ).fetchone()
        if usage["priced_requests"] == usage["requests"]:
            known_cost = usage["cost_usd"]
        else:
            known_cost = None
        return {
            "provider_id": provider_id,
            "month": month_start.strftime("%Y-%m"),
            "limits": dict(limits)
            if limits
            else {
                "monthly_requests": self.DEFAULT_MONTHLY_REQUESTS,
                "monthly_input_tokens": self.DEFAULT_MONTHLY_INPUT_TOKENS,
                "monthly_output_tokens": self.DEFAULT_MONTHLY_OUTPUT_TOKENS,
                "monthly_cost_usd": None,
                "input_price_per_million": None,
                "output_price_per_million": None,
            },
            "usage": {
                "requests": int(usage["requests"]),
                "failed_requests": int(usage["failed_requests"]),
                "input_tokens": int(usage["input_tokens"]),
                "output_tokens": int(usage["output_tokens"]),
                "cost_usd": known_cost,
            },
        }


class BudgetedProvider:
    """Wrap a text provider with transactional quotas and token/cost accounting."""

    def __init__(self, provider: Any, ledger: UsageLedger):
        self._provider = provider
        self._ledger = ledger
        self.provider_id = provider.provider_id
        self.model_id = provider.model_id
        self.endpoint_url = provider.endpoint_url

    def generate(self, request: Any) -> Any:
        estimated_input = max(
            1, (len(request.system_prompt) + len(request.user_prompt) + 3) // 4
        )
        reservation_id = self._ledger.reserve(
            self.provider_id,
            self.model_id,
            estimated_input_tokens=estimated_input,
            max_output_tokens=request.max_output_tokens,
        )
        try:
            result = self._provider.generate(request)
        except Exception:
            self._ledger.release(reservation_id)
            raise
        actual_input = result.input_tokens
        if actual_input is None:
            actual_input = estimated_input
        actual_output = result.output_tokens
        if actual_output is None:
            actual_output = max(1, (len(result.text) + 3) // 4)
        self._ledger.settle(
            reservation_id,
            actual_input_tokens=actual_input,
            actual_output_tokens=actual_output,
        )
        return result


class APIKeyStore:
    """Store API credentials in the operating-system keyring, never in SQLite/files."""

    def __init__(self, service_name: str = "wanger-academy"):
        self.service_name = service_name

    @staticmethod
    def _provider_name(provider: str) -> str:
        if not isinstance(provider, str) or not re.fullmatch(
            r"[a-zA-Z0-9_.-]{1,64}", provider
        ):
            raise ValueError("invalid provider identifier")
        return provider

    @staticmethod
    def _load_keyring():
        try:
            import keyring
        except ImportError as exc:
            raise InfrastructureError(
                "API-key storage requires the optional keyring package"
            ) from exc
        return keyring

    def set(self, provider: str, api_key: str) -> None:
        provider = self._provider_name(provider)
        if not isinstance(api_key, str) or not api_key.strip() or len(api_key) > 4096:
            raise ValueError("invalid API key")
        keyring = self._load_keyring()
        try:
            keyring.set_password(self.service_name, provider, api_key)
        except keyring.errors.KeyringError as exc:
            raise InfrastructureError(
                "the operating-system keyring is unavailable"
            ) from exc

    def get(self, provider: str) -> str | None:
        provider = self._provider_name(provider)
        keyring = self._load_keyring()
        try:
            return keyring.get_password(self.service_name, provider)
        except keyring.errors.KeyringError as exc:
            raise InfrastructureError(
                "the operating-system keyring is unavailable"
            ) from exc

    def delete(self, provider: str) -> None:
        provider = self._provider_name(provider)
        keyring = self._load_keyring()
        try:
            keyring.delete_password(self.service_name, provider)
        except keyring.errors.PasswordDeleteError:
            pass
        except keyring.errors.KeyringError as exc:
            raise InfrastructureError(
                "the operating-system keyring is unavailable"
            ) from exc
