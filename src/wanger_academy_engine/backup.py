"""Complete backups: databases and media together, verified and restorable.

A backup is a ZIP archive with a SHA-256 manifest. With a passphrase the archive
is encrypted (AES-256-GCM, key derived with scrypt) and also carries the master
key for saved API keys, which is never written to an unencrypted backup.

A restore first unpacks and verifies everything beside the live data. Only then
are files swapped by renaming, with a journal, so an interruption at any point is
completed or discarded at the next start. The replaced data is kept.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import struct
import tempfile
import threading
import zipfile
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from wanger_academy_engine import __version__
from wanger_academy_engine.infrastructure import (
    DatabaseBackup,
    InfrastructureError,
    open_file_store,
)
from wanger_academy_engine.storage import SCHEMA_VERSION

logger = logging.getLogger("wanger_academy.backup")

FORMAT = "wanger-backup-v2"
_MAGIC = b"WANGERBK2\n"
_CHUNK = 1024 * 1024
_NAME = re.compile(r"wanger-\d{8}-\d{6}(?:-\d+)?\.(?:zip|wbk)")
# Work files of running jobs; they are recreated and never referenced by data.
_SKIPPED_FOLDERS = {".incoming"}
_MANAGED_TAIL = re.compile(r"(?:^|[\\/])(projects[\\/][0-9a-f-]{36}[\\/].+)$")


class BackupError(InfrastructureError):
    """A backup could not be created, verified, or restored."""


# Encryption --------------------------------------------------------------------


def _derive(passphrase: str, salt: bytes) -> bytes:
    if not isinstance(passphrase, str) or len(passphrase) < 12:
        raise BackupError("The backup passphrase must have at least 12 characters.")
    return hashlib.scrypt(
        passphrase.encode(),
        salt=salt,
        n=1 << 16,
        r=8,
        p=1,
        dklen=32,
        maxmem=128 * 1024 * 1024,
    )


def _cipher(passphrase: str, salt: bytes):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        raise BackupError("Encrypted backups need the 'cryptography' package.") from exc
    return AESGCM(_derive(passphrase, salt))


def _encrypt(source: Path, target: Path, passphrase: str) -> None:
    salt, prefix = secrets.token_bytes(16), secrets.token_bytes(7)
    header = _MAGIC + salt + prefix
    cipher = _cipher(passphrase, salt)
    with source.open("rb") as reader, target.open("wb") as writer:
        writer.write(header)
        counter, chunk = 0, reader.read(_CHUNK)
        while True:
            following = reader.read(_CHUNK)
            # The final flag is authenticated, so truncation is detected.
            nonce = prefix + struct.pack("!IB", counter, not following)
            writer.write(cipher.encrypt(nonce, chunk, header))
            if not following:
                break
            counter, chunk = counter + 1, following
        writer.flush()
        os.fsync(writer.fileno())


def _decrypt(source: Path, target: Path, passphrase: str) -> None:
    from cryptography.exceptions import InvalidTag

    with source.open("rb") as reader, target.open("wb") as writer:
        header = reader.read(len(_MAGIC) + 23)
        if len(header) != len(_MAGIC) + 23:
            raise BackupError("The backup file is damaged.")
        salt, prefix = header[len(_MAGIC) : -7], header[-7:]
        cipher = _cipher(passphrase, salt)
        counter, chunk = 0, reader.read(_CHUNK + 16)
        while True:
            following = reader.read(_CHUNK + 16)
            nonce = prefix + struct.pack("!IB", counter, not following)
            try:
                writer.write(cipher.decrypt(nonce, chunk, header))
            except (InvalidTag, ValueError) as exc:
                raise BackupError(
                    "The passphrase is wrong or the backup file is damaged."
                ) from exc
            if not following:
                return
            counter, chunk = counter + 1, following


def is_encrypted(path: str | Path) -> bool:
    with Path(path).open("rb") as stream:
        return stream.read(len(_MAGIC)) == _MAGIC


# Creating ----------------------------------------------------------------------


def _databases(database: Path) -> dict[str, Path]:
    """Map archive names to the domain database and its existing sidecars."""
    found = {"database.sqlite3": database}
    for suffix in DatabaseBackup.SIDECAR_SUFFIXES:
        path = database.with_name(database.name + suffix)
        if path.is_file():
            found["database" + suffix] = path
    return found


def _snapshot(databases: dict[str, Path], folder: Path) -> None:
    """Copy every database at one common moment."""
    locks: list[sqlite3.Connection] = []
    try:
        for path in databases.values():
            lock = sqlite3.connect(path, timeout=30, isolation_level=None)
            locks.append(lock)
            # Readers continue; writers wait briefly while the copies are made.
            lock.execute("BEGIN IMMEDIATE")
        for name, path in databases.items():
            with (
                closing(sqlite3.connect(path, timeout=30)) as source,
                closing(sqlite3.connect(folder / name)) as copy,
            ):
                source.backup(copy)
                # A copied WAL database would otherwise need extra files.
                copy.execute("PRAGMA journal_mode=DELETE")
    finally:
        for lock in locks:
            if lock.in_transaction:
                lock.execute("ROLLBACK")
            lock.close()


def _media_files(root: Path) -> Iterator[tuple[str, Path]]:
    for folder, folders, names in os.walk(root):
        base = Path(folder)
        folders[:] = sorted(
            name
            for name in folders
            if not (base / name).is_symlink()
            and not (base == root and name in _SKIPPED_FOLDERS)
        )
        for name in sorted(names):
            path = base / name
            if path.is_symlink() or name.endswith(".partial.mp4"):
                continue
            yield path.relative_to(root).as_posix(), path


def _referenced(folder: Path) -> set[str]:
    """Managed files that the copied databases need."""
    wanted: set[str] = set()
    for name, query in (
        (
            "database.sqlite3",
            "SELECT local_path FROM visual_assets WHERE local_path IS NOT NULL",
        ),
        (
            "database.documents.sqlite3",
            "SELECT storage_path FROM managed_document_versions JOIN "
            "managed_documents USING(document_id) WHERE deleted_at IS NULL",
        ),
    ):
        if not (folder / name).is_file():
            continue
        with closing(sqlite3.connect(folder / name)) as db:
            try:
                rows = db.execute(query).fetchall()
            except sqlite3.OperationalError:
                continue
        for (value,) in rows:
            tail = managed_tail(value)
            if tail:
                wanted.add(tail)
    return wanted


def managed_tail(value: str) -> str | None:
    """Return ``projects/<id>/...`` from a stored path of any machine or system."""
    match = _MANAGED_TAIL.search(str(value))
    return match[1].replace("\\", "/") if match else None


def _add(archive: zipfile.ZipFile, name: str, path: Path, compress: bool) -> dict:
    digest, size = hashlib.sha256(), 0
    info = zipfile.ZipInfo(name, datetime.now(UTC).timetuple()[:6])
    info.compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    with path.open("rb") as source, archive.open(info, "w", force_zip64=True) as sink:
        while chunk := source.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
            sink.write(chunk)
    return {"path": name, "size": size, "sha256": digest.hexdigest()}


def create_backup(
    database: str | Path,
    destination: str | Path,
    *,
    passphrase: str | None = None,
    master_key: str | None = None,
) -> dict[str, Any]:
    """Write one verified archive with every database and managed file."""
    source = Path(database).expanduser().resolve()
    target = Path(destination).expanduser().resolve()
    if not source.is_file():
        raise BackupError("There is no database to back up yet.")
    if target.exists():
        raise BackupError("A file with this backup name already exists.")
    root = open_file_store(source).root
    if target.is_relative_to(root):
        raise BackupError("Backups cannot be stored inside the media folder.")
    target.parent.mkdir(parents=True, exist_ok=True)
    needed = sum(path.stat().st_size for _name, path in _media_files(root)) + sum(
        path.stat().st_size for path in _databases(source).values()
    )
    needed = needed * (2 if passphrase else 1) + 64 * 1024 * 1024
    if shutil.disk_usage(target.parent).free < needed:
        raise BackupError("There is not enough free disk space for a backup.")
    with tempfile.TemporaryDirectory(prefix=".wanger-backup-", dir=target.parent) as t:
        folder = Path(t)
        snapshots = folder / "db"
        snapshots.mkdir()
        databases = _databases(source)
        _snapshot(databases, snapshots)
        plain = folder / "backup.zip"
        with zipfile.ZipFile(plain, "w") as archive:
            entries = [
                {
                    **_add(archive, "databases/" + name, snapshots / name, True),
                }
                for name in databases
            ]
            stored = set()
            for name, path in _media_files(root):
                try:
                    entries.append(_add(archive, "files/" + name, path, False))
                    stored.add(name)
                except FileNotFoundError:
                    continue  # Deleted while the backup was running.
            if passphrase and master_key:
                key_file = folder / "key"
                key_file.write_text(master_key, encoding="ascii")
                entries.append(_add(archive, "secrets/master-key", key_file, False))
                key_file.unlink()
            file_key = os.environ.get("WANGER_FILE_ENCRYPTION_KEY", "")
            manifest = {
                "format": FORMAT,
                "application_version": __version__,
                "schema_version": SCHEMA_VERSION,
                "created_at": datetime.now(UTC).isoformat(),
                "entries": entries,
                "missing_media": sorted(_referenced(snapshots) - stored),
                "includes_master_key": bool(passphrase and master_key),
                "file_encryption_key_id": (
                    hashlib.sha256(file_key.encode()).hexdigest()[:16]
                    if file_key
                    else None
                ),
            }
            archive.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=1),
                zipfile.ZIP_DEFLATED,
            )
        verify_backup(plain)
        finished = plain
        if passphrase:
            finished = folder / "backup.wbk"
            _encrypt(plain, finished, passphrase)
            plain.unlink()
        if os.name == "posix":
            os.chmod(finished, 0o600)
        with finished.open("rb+") as stream:
            os.fsync(stream.fileno())
        os.replace(finished, target)
    return _summary(target, manifest)


def _summary(path: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    entries = manifest["entries"]
    return {
        "name": path.name,
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "created_at": manifest["created_at"],
        "application_version": manifest["application_version"],
        "schema_version": manifest["schema_version"],
        "databases": sum(e["path"].startswith("databases/") for e in entries),
        "media_files": sum(e["path"].startswith("files/") for e in entries),
        "missing_media": manifest["missing_media"],
        "includes_master_key": manifest["includes_master_key"],
        "encrypted": is_encrypted(path),
    }


# Verifying ---------------------------------------------------------------------


def _safe_entry(name: Any) -> bool:
    if not isinstance(name, str) or "\\" in name or "\0" in name or ":" in name:
        return False
    parts = PurePosixPath(name).parts
    if name != "/".join(parts) or name.startswith("/") or ".." in parts:
        return False
    if name == "secrets/master-key":
        return True
    if parts[0] == "databases" and len(parts) == 2:
        allowed = {"database" + s for s in DatabaseBackup.SIDECAR_SUFFIXES}
        return parts[1] in allowed | {"database.sqlite3"}
    return parts[0] == "files" and len(parts) >= 2


def _read_manifest(archive: zipfile.ZipFile) -> dict[str, Any]:
    try:
        if archive.getinfo("manifest.json").file_size > 256 * 1024 * 1024:
            raise BackupError("The backup manifest is not valid.")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest["format"] != FORMAT:
            raise BackupError("This file is not a supported Wanger Academy backup.")
        names = [entry["path"] for entry in manifest["entries"]]
        valid = (
            all(_safe_entry(name) for name in names)
            and len(names) == len({name.casefold() for name in names})
            and "databases/database.sqlite3" in names
            and all(
                type(entry["size"]) is int
                and entry["size"] >= 0
                and re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])
                for entry in manifest["entries"]
            )
            and type(manifest["schema_version"]) is int
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise BackupError("The backup manifest is not valid.") from exc
    if not valid:
        raise BackupError("The backup manifest is not valid.")
    listed = {info.filename for info in archive.infolist()}
    if listed != {*names, "manifest.json"} or len(archive.infolist()) != len(listed):
        raise BackupError("The backup contents do not match its manifest.")
    if manifest["schema_version"] > SCHEMA_VERSION:
        raise BackupError(
            "This backup was made by a newer version. Update the application first."
        )
    return manifest


def _unpack(archive: zipfile.ZipFile, manifest: dict, folder: Path | None) -> None:
    """Check every byte; with a folder, also write the verified files."""
    for entry in manifest["entries"]:
        name, digest, size = entry["path"], hashlib.sha256(), 0
        target = folder.joinpath(*name.split("/")) if folder else None
        if target:
            target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with archive.open(name) as source:
                sink = target.open("wb") if target else None
                try:
                    while chunk := source.read(_CHUNK):
                        size += len(chunk)
                        if size > entry["size"]:
                            break
                        digest.update(chunk)
                        if sink:
                            sink.write(chunk)
                finally:
                    if sink:
                        sink.close()
        except (zipfile.BadZipFile, EOFError, OSError, ValueError) as exc:
            raise BackupError(f"The backup is damaged: {name}") from exc
        if size != entry["size"] or digest.hexdigest() != entry["sha256"]:
            raise BackupError(f"The backup is damaged: {name}")
        if target and os.name == "posix":
            os.chmod(target, 0o600)


def _check_databases(folder: Path) -> None:
    for path in sorted(folder.glob("database*.sqlite3")):
        try:
            with closing(sqlite3.connect(path)) as db:
                healthy = db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                version = db.execute("PRAGMA user_version").fetchone()[0]
        except sqlite3.DatabaseError:
            healthy, version = False, 0
        if not healthy:
            raise BackupError(f"A database in the backup is damaged: {path.name}")
        if path.name == "database.sqlite3" and version > SCHEMA_VERSION:
            raise BackupError(
                "This backup was made by a newer version. Update the application first."
            )


def verify_backup(path: str | Path, *, passphrase: str | None = None) -> dict[str, Any]:
    """Check the manifest, every checksum, and every database of one backup."""
    source = Path(path).expanduser().resolve()
    with tempfile.TemporaryDirectory(prefix=".wanger-verify-", dir=source.parent) as t:
        plain = _plain_archive(source, Path(t), passphrase)
        with _open_archive(plain) as archive:
            manifest = _read_manifest(archive)
            databases = {
                **manifest,
                "entries": [
                    e for e in manifest["entries"] if e["path"].startswith("databases/")
                ],
            }
            _unpack(archive, databases, Path(t))
            others = [e for e in manifest["entries"] if e not in databases["entries"]]
            _unpack(archive, {"entries": others}, None)
        _check_databases(Path(t) / "databases")
    return _summary(source, manifest)


def _open_archive(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise BackupError("This file is not a readable backup.") from exc


def _plain_archive(source: Path, folder: Path, passphrase: str | None) -> Path:
    if not source.is_file():
        raise BackupError("The backup file was not found.")
    if not is_encrypted(source):
        return source
    if not passphrase:
        raise BackupError("This backup is encrypted. Enter its passphrase.")
    plain = folder / "plain.zip"
    _decrypt(source, plain, passphrase)
    return plain


# Restoring ---------------------------------------------------------------------


def _staging(database: Path) -> Path:
    return database.with_name(database.name + ".restoring")


def prepare_restore(
    backup: str | Path, database: str | Path, *, passphrase: str | None = None
) -> dict[str, Any]:
    """Unpack and verify a backup beside the live data without changing it."""
    source = Path(backup).expanduser().resolve()
    target = Path(database).expanduser().resolve()
    staging = _staging(target)
    if (staging / "journal.json").exists():
        raise BackupError("Another restore is already waiting for a restart.")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(mode=0o700)
    try:
        plain = _plain_archive(source, staging, passphrase)
        with _open_archive(plain) as archive:
            manifest = _read_manifest(archive)
            size = sum(entry["size"] for entry in manifest["entries"])
            if shutil.disk_usage(staging).free < size + 64 * 1024 * 1024:
                raise BackupError("There is not enough free disk space to restore.")
            _unpack(archive, manifest, staging / "new")
        if plain != source:
            plain.unlink()
        new = staging / "new"
        _check_databases(new / "databases")
        _make_safe(new / "databases")
        (new / "files").mkdir(exist_ok=True)
        root = open_file_store(target).root
        relocate_media(new / "databases" / "database.sqlite3", root, new / "files")
        journal = {
            "backup": source.name,
            "created_at": manifest["created_at"],
            "previous": f"{target.name}.before-restore-"
            f"{datetime.now(UTC):%Y%m%d-%H%M%S}",
            "media_root": str(root),
            "old_moved": False,
        }
        _write_json(staging / "journal.json", journal)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {
        **_summary(source, manifest),
        "restart_required": True,
        "file_key_matches": manifest["file_encryption_key_id"]
        == (
            hashlib.sha256(
                os.environ["WANGER_FILE_ENCRYPTION_KEY"].encode()
            ).hexdigest()[:16]
            if os.environ.get("WANGER_FILE_ENCRYPTION_KEY")
            else None
        ),
    }


def _write_json(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _make_safe(folder: Path) -> None:
    """Old state must not sign anyone in or repeat work that already happened."""
    changes = {
        "database.identity.sqlite3": [
            "DELETE FROM sessions",
            "DELETE FROM password_resets",
        ],
        "database.runtime.sqlite3": [
            "UPDATE jobs SET status='failed', worker_id=NULL, lease_until=NULL, "
            "last_error='Stopped by restoring a backup.' "
            "WHERE status IN ('queued','running')",
        ],
        "database.publishing.sqlite3": [
            "UPDATE posts SET status='failed', needs_check=1, lease_until=NULL, "
            "error='Restored from a backup. Check the platform before sending "
            "again.' WHERE status IN ('scheduled','queued','uploading','processing')",
            "DELETE FROM oauth_states",
        ],
    }
    for name, statements in changes.items():
        if not (folder / name).is_file():
            continue
        with closing(sqlite3.connect(folder / name)) as db, db:
            for statement in statements:
                try:
                    db.execute(statement)
                except sqlite3.OperationalError:
                    continue  # The table did not exist in that version yet.


def relocate_media(database: Path, root: Path, present: Path | None = None) -> int:
    """Point stored media at this installation after a move or restore."""
    if not database.is_file():
        return 0
    changed = 0
    with closing(sqlite3.connect(database, timeout=30)) as db, db:
        try:
            rows = db.execute(
                "SELECT asset_id, local_path FROM visual_assets "
                "WHERE local_path IS NOT NULL"
            ).fetchall()
        except sqlite3.OperationalError:
            return 0
        for asset_id, value in rows:
            tail = managed_tail(value)
            if tail is None or value == str(root / tail):
                continue
            if Path(value).is_absolute() and present is None and Path(value).exists():
                continue
            if not (present or root).joinpath(tail).is_file():
                continue
            db.execute(
                "UPDATE visual_assets SET local_path=? WHERE asset_id=?",
                (str(root / tail), asset_id),
            )
            changed += 1
    return changed


def finish_restore(database: str | Path) -> dict[str, Any] | None:
    """Apply a prepared restore. Call before anything opens the databases."""
    target = Path(database).expanduser().resolve()
    staging = _staging(target)
    if not staging.is_dir():
        return None
    journal_path = staging / "journal.json"
    if not journal_path.is_file():
        # The application stopped while unpacking; live data was not touched.
        shutil.rmtree(staging, ignore_errors=True)
        return None
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    previous = target.parent / journal["previous"]
    root = Path(journal["media_root"])
    if not journal["old_moved"]:
        previous.mkdir(mode=0o700, exist_ok=True)
        names = [target.name]
        names += [target.name + s for s in DatabaseBackup.SIDECAR_SUFFIXES]
        for name in names:
            for suffix in ("", "-wal", "-shm", "-journal"):
                old = target.with_name(name + suffix)
                if old.exists():
                    os.replace(old, previous / old.name)
        _move_children(root, previous / "files")
        journal["old_moved"] = True
        _write_json(journal_path, journal)
    for path in sorted((staging / "new" / "databases").glob("database*")):
        suffix = path.name.removeprefix("database")
        name = target.name if suffix == ".sqlite3" else target.name + suffix
        os.replace(path, target.with_name(name))
    _move_children(staging / "new" / "files", root)
    secrets_kept = _restore_master_key(target, staging / "new", previous)
    shutil.rmtree(staging, ignore_errors=True)
    result = {
        "backup": journal["backup"],
        "previous_data": str(previous),
        "saved_keys_usable": secrets_kept,
    }
    logger.warning("Backup restored; the earlier data was kept")
    return result


def _move_children(source: Path, target: Path) -> None:
    """Move a folder's contents; safe to repeat after an interruption."""
    if not source.is_dir():
        return
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    for item in sorted(source.iterdir()):
        destination = target / item.name
        if destination.is_dir():
            # Half of a copy between two disks; the source is still complete.
            shutil.rmtree(destination)
        shutil.move(item, destination)


def _restore_master_key(target: Path, new: Path, previous: Path) -> bool:
    from wanger_academy_engine.secret_vault import SecretVault

    path = target.with_name(target.name + ".secrets.sqlite3")
    vault = SecretVault(path)
    key_file = new / "secrets" / "master-key"
    if key_file.is_file() and not vault.usable():
        vault.adopt_key(key_file.read_text(encoding="ascii"))
    if vault.usable():
        return True
    # Unreadable secrets would block saving new ones, so set them aside.
    os.replace(path, previous / "unreadable-secrets.sqlite3")
    return False


# Scheduling and retention --------------------------------------------------------


def _order(name: str) -> tuple[str, int]:
    """Sort by time, then by the number added within the same second."""
    parts = name.rsplit(".", 1)[0].split("-")
    return "-".join(parts[1:3]), int(parts[3]) if len(parts) > 3 else 0


class BackupManager:
    """Keep dated backups in one folder and create them on a schedule."""

    def __init__(self, database: str | Path, vault=None):
        self.database = Path(database).expanduser().resolve()
        configured = os.environ.get("WANGER_BACKUP_DIR", "").strip()
        self.folder = (
            Path(configured).expanduser().resolve()
            if configured
            else self.database.with_name(self.database.name + ".backups")
        )
        self.vault = vault
        self._lock = threading.Lock()

    @property
    def _state_path(self) -> Path:
        return self.folder / "settings.json"

    def state(self) -> dict[str, Any]:
        default = {
            "every_hours": 0,
            "keep": 7,
            "last_success": None,
            "last_attempt": None,
            "last_error": None,
        }
        try:
            stored = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = {}
        return default | {k: v for k, v in stored.items() if k in default}

    def _save(self, **changes: Any) -> dict[str, Any]:
        self.folder.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(self.folder, 0o700)
        value = self.state() | changes
        _write_json(self._state_path, value)
        return value

    def configure(
        self, *, every_hours: int, keep: int, passphrase: str | None = None
    ) -> dict[str, Any]:
        """Change the schedule; an empty passphrase turns encryption off."""
        if every_hours not in {0, 24, 168} or not 1 <= keep <= 60:
            raise ValueError("choose off, daily, or weekly and keep 1 to 60 backups")
        if passphrase:
            _derive(passphrase, b"length check only")
        if passphrase is not None and self.vault is not None:
            if passphrase:
                self.vault.set("backup:passphrase", passphrase)
            else:
                self.vault.delete("backup:passphrase")
        return self._save(every_hours=every_hours, keep=keep)

    @property
    def busy(self) -> bool:
        return self._lock.locked()

    def _passphrase(self) -> str | None:
        return self.vault.get("backup:passphrase") if self.vault else None

    def encrypts(self) -> bool:
        return bool(self.vault and "backup:passphrase" in self.vault.names())

    def list(self) -> list[dict[str, Any]]:
        if not self.folder.is_dir():
            return []
        found = [p for p in self.folder.iterdir() if _NAME.fullmatch(p.name)]
        return [
            {
                "name": path.name,
                "size_bytes": path.stat().st_size,
                "created_at": datetime.fromtimestamp(
                    path.stat().st_mtime, UTC
                ).isoformat(),
                "encrypted": path.suffix == ".wbk",
            }
            for path in sorted(found, key=lambda p: _order(p.name), reverse=True)
        ]

    def path(self, name: str) -> Path:
        path = self.folder / name
        if not _NAME.fullmatch(name) or not path.is_file():
            raise LookupError("backup not found")
        return path

    def create(self) -> dict[str, Any]:
        """Create one verified backup now, then apply the retention limit."""
        if not self._lock.acquire(blocking=False):
            raise BackupError("A backup is already running.")
        try:
            started = datetime.now(UTC)
            self._save(last_attempt=started.isoformat())
            passphrase = self._passphrase()
            stem, suffix = f"wanger-{started:%Y%m%d-%H%M%S}", 0
            extension = ".wbk" if passphrase else ".zip"
            while (target := self.folder / f"{stem}{extension}").exists():
                suffix += 1
                stem = f"wanger-{started:%Y%m%d-%H%M%S}-{suffix}"
            result = create_backup(
                self.database,
                target,
                passphrase=passphrase,
                master_key=self.vault.export_key() if passphrase else None,
            )
            self._save(last_success=datetime.now(UTC).isoformat(), last_error=None)
            self.prune()
            return result
        except Exception as exc:
            message = str(exc) if isinstance(exc, BackupError) else type(exc).__name__
            self._save(last_error=message[:300])
            raise
        finally:
            self._lock.release()

    def prune(self) -> list[str]:
        """Delete the oldest backups beyond the limit; never the newest one."""
        removed = [item["name"] for item in self.list()[max(1, self.state()["keep"]) :]]
        for name in removed:
            (self.folder / name).unlink(missing_ok=True)
        return removed

    def due(self) -> bool:
        state = self.state()
        if not state["every_hours"] or not self.database.is_file():
            return False
        now = datetime.now(UTC)
        attempt = state["last_attempt"]
        if attempt and now - datetime.fromisoformat(attempt) < timedelta(hours=1):
            return False
        success = state["last_success"]
        return success is None or now - datetime.fromisoformat(success) >= timedelta(
            hours=state["every_hours"]
        )
