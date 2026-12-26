"""Encrypted secret storage for provider keys and OAuth tokens.

One small master key lives in the operating-system keyring or in the
``WANGER_SECRETS_KEY`` environment variable. Secrets are Fernet-encrypted in a
SQLite sidecar, so long OAuth payloads work on every keyring backend and a copied
database reveals nothing without the master key.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from wanger_academy_engine.infrastructure import InfrastructureError
from wanger_academy_engine.storage import ScopedConnection

_NAME_RE = re.compile(r"[a-zA-Z0-9_.:-]{1,200}")
MAX_SECRET_LENGTH = 32_768


class SecretVault:
    """Named encrypted secrets with an environment or keyring master key."""

    def __init__(self, database_path: str | Path, *, master_key: str | None = None):
        self.path = Path(database_path)
        self._given_key = master_key
        self._cipher = None

    def _master_key(self) -> bytes:
        configured = self._given_key or os.environ.get("WANGER_SECRETS_KEY")
        if configured:
            return configured.encode("ascii", "replace")
        try:
            import keyring
            from cryptography.fernet import Fernet
            from keyring.errors import KeyringError
        except ImportError as exc:
            raise InfrastructureError(
                "Secure key storage needs the 'cryptography' and 'keyring' packages."
            ) from exc
        account = self._keyring_account()
        try:
            stored = keyring.get_password("wanger-academy", account)
            if stored is None:
                if self.path.exists() and self.names():
                    raise InfrastructureError(
                        "The master key for saved secrets is missing. Restore "
                        "WANGER_SECRETS_KEY or remove and re-enter the secrets."
                    )
                stored = Fernet.generate_key().decode()
                keyring.set_password("wanger-academy", account, stored)
        except KeyringError as exc:
            raise InfrastructureError(
                "No system keyring is available. Set WANGER_SECRETS_KEY to a "
                "Fernet key on this server to store keys securely."
            ) from exc
        return stored.encode()

    def _fernet(self):
        if self._cipher is None:
            try:
                from cryptography.fernet import Fernet

                self._cipher = Fernet(self._master_key())
            except ImportError as exc:
                raise InfrastructureError(
                    "Secure key storage needs the 'cryptography' package."
                ) from exc
            except ValueError as exc:
                raise InfrastructureError(
                    "WANGER_SECRETS_KEY is not a valid Fernet key."
                ) from exc
        return self._cipher

    def export_key(self) -> str:
        """Return the master key for inclusion in an encrypted backup only."""
        return self._master_key().decode("ascii")

    def usable(self) -> bool:
        """Whether saved secrets, if there are any, can be decrypted here."""
        try:
            for name in self.names()[:1]:
                self.get(name)
        except InfrastructureError:
            return False
        return True

    def adopt_key(self, key: str) -> None:
        """Keep a restored master key in the system keyring for this database."""
        if self._given_key or os.environ.get("WANGER_SECRETS_KEY"):
            return  # The operator's own key always wins.
        try:
            import keyring
            from keyring.errors import KeyringError

            keyring.set_password("wanger-academy", self._keyring_account(), key)
        except (ImportError, KeyringError):
            return
        self._cipher = None

    def _keyring_account(self) -> str:
        # Scope the key to this database so two installations never share one.
        digest = hashlib.sha256(str(self.path.resolve()).encode()).hexdigest()
        return "vault-" + digest[:24]

    @contextmanager
    def _db(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=15, factory=ScopedConnection)
        try:
            with db:
                db.execute(
                    """CREATE TABLE IF NOT EXISTS secrets (
                    name TEXT PRIMARY KEY, ciphertext BLOB NOT NULL,
                    updated_at TEXT NOT NULL)"""
                )
                yield db
        finally:
            db.close()
        if os.name == "posix":
            os.chmod(self.path, 0o600)

    @staticmethod
    def _name(name: str) -> str:
        if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
            raise ValueError("invalid secret name")
        return name

    def available(self) -> tuple[bool, str | None]:
        """Report whether secrets can be stored, with a user-facing reason."""
        try:
            self._fernet()
        except InfrastructureError as exc:
            return False, str(exc)
        return True, None

    def set(self, name: str, value: str) -> None:
        name = self._name(name)
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > MAX_SECRET_LENGTH
        ):
            raise ValueError("invalid secret value")
        token = self._fernet().encrypt(value.encode("utf-8"))
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO secrets VALUES (?,?,?)",
                (name, token, datetime.now(UTC).isoformat()),
            )

    def get(self, name: str) -> str | None:
        name = self._name(name)
        if not self.path.exists():
            return None
        with self._db() as db:
            row = db.execute(
                "SELECT ciphertext FROM secrets WHERE name=?", (name,)
            ).fetchone()
        if row is None:
            return None
        from cryptography.fernet import InvalidToken

        try:
            return self._fernet().decrypt(row[0]).decode("utf-8")
        except InvalidToken as exc:
            raise InfrastructureError(
                "A saved secret cannot be decrypted with the current master key."
            ) from exc

    def delete(self, name: str) -> None:
        if self.path.exists():
            with self._db() as db:
                db.execute("DELETE FROM secrets WHERE name=?", (self._name(name),))

    def names(self) -> list[str]:
        if not self.path.exists():
            return []
        with self._db() as db:
            return [row[0] for row in db.execute("SELECT name FROM secrets")]


class VaultKeyStore:
    """Vault-backed key store that still reads keys saved in the OS keyring."""

    def __init__(self, vault: SecretVault, legacy):
        self._vault = vault
        self._legacy = legacy

    def set(self, provider: str, api_key: str) -> None:
        self._vault.set("key:" + provider, api_key)

    def get(self, provider: str) -> str | None:
        value = self._vault.get("key:" + provider)
        if value is None and self._legacy is not None:
            try:
                return self._legacy.get(provider)
            except InfrastructureError:
                return None
        return value

    def delete(self, provider: str) -> None:
        self._vault.delete("key:" + provider)
        if self._legacy is not None:
            try:
                self._legacy.delete(provider)
            except InfrastructureError:
                pass
