"""Workspace-scoped multi-channel distribution planning and release variants.

YouTube's official uploader remains the only live social-platform adapter.
Websites and other social networks receive deterministic, reviewable export
bundles until their operator-configured deployment/API adapters are installed.
No credentials are stored in this catalogue.
"""

from __future__ import annotations

import hashlib
import html
import json
import sqlite3
import zipfile
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from wanger_academy_engine.storage import ScopedConnection

PLATFORMS = {"youtube", "website", "instagram", "tiktok", "linkedin", "x", "facebook"}
STATUSES = {"scheduled", "cancelled", "published", "failed"}


class DistributionError(ValueError):
    """Invalid channel, content version, or release schedule."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _schedule_utc(value: str, timezone_name: str) -> str:
    try:
        local = datetime.fromisoformat(value)
        zone = ZoneInfo(timezone_name)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise DistributionError("invalid local ISO datetime or IANA timezone") from exc
    if local.tzinfo is not None:
        raise DistributionError("scheduled_at must be local and timezone-naive")
    first = local.replace(tzinfo=zone, fold=0)
    second = local.replace(tzinfo=zone, fold=1)
    if first.utcoffset() != second.utcoffset():
        raise DistributionError(
            "schedule falls in an ambiguous daylight-saving transition"
        )
    result = first.astimezone(UTC)
    if result <= datetime.now(UTC):
        raise DistributionError("scheduled publication must be in the future")
    return result.isoformat()


class DistributionStore:
    """SQLite catalogue for channels, immutable content versions, and schedules."""

    def __init__(self, database_path: str | Path):
        self.path = str(database_path)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS distribution_channels (
                    channel_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    name TEXT NOT NULL,
                    external_id TEXT,
                    settings_json TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    UNIQUE(workspace_id, project_id, platform, name)
                );
                CREATE INDEX IF NOT EXISTS idx_distribution_channels_scope
                    ON distribution_channels(workspace_id, project_id);
                CREATE TABLE IF NOT EXISTS distribution_versions (
                    version_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    channel_id TEXT NOT NULL,
                    content_key TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    description TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(channel_id, content_key, version),
                    FOREIGN KEY(channel_id) REFERENCES distribution_channels(channel_id)
                );
                CREATE INDEX IF NOT EXISTS idx_distribution_versions_scope
                    ON distribution_versions(workspace_id, project_id, channel_id);
                CREATE TABLE IF NOT EXISTS distribution_schedules (
                    schedule_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    channel_id TEXT NOT NULL,
                    version_id TEXT NOT NULL,
                    scheduled_at TEXT NOT NULL,
                    timezone TEXT NOT NULL,
                    status TEXT NOT NULL,
                    approved_by TEXT NOT NULL,
                    external_url TEXT,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(channel_id)
                        REFERENCES distribution_channels(channel_id),
                    FOREIGN KEY(version_id) REFERENCES distribution_versions(version_id)
                );
                CREATE INDEX IF NOT EXISTS idx_distribution_due
                    ON distribution_schedules(status, scheduled_at);
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30, factory=ScopedConnection)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        return db

    @staticmethod
    def _channel(row: sqlite3.Row) -> dict:
        item = dict(row)
        item["settings"] = json.loads(item.pop("settings_json"))
        item["enabled"] = bool(item["enabled"])
        return item

    @staticmethod
    def _version(row: sqlite3.Row) -> dict:
        item = dict(row)
        item["metadata"] = json.loads(item.pop("metadata_json"))
        return item

    @staticmethod
    def _schedule(row: sqlite3.Row) -> dict:
        return dict(row)

    def _scope_channel(self, db, workspace_id: str, project_id: str, channel_id: str):
        row = db.execute(
            """SELECT * FROM distribution_channels
               WHERE channel_id=? AND workspace_id=? AND project_id=?""",
            (channel_id, workspace_id, project_id),
        ).fetchone()
        if row is None:
            raise DistributionError("channel not found in this workspace project")
        return row

    def _scope_version(self, db, workspace_id: str, project_id: str, version_id: str):
        row = db.execute(
            """SELECT * FROM distribution_versions
               WHERE version_id=? AND workspace_id=? AND project_id=?""",
            (version_id, workspace_id, project_id),
        ).fetchone()
        if row is None:
            raise DistributionError(
                "content version not found in this workspace project"
            )
        return row

    def channels(self, workspace_id: str, project_id: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM distribution_channels
                   WHERE workspace_id=? AND project_id=? ORDER BY created_at, name""",
                (workspace_id, project_id),
            ).fetchall()
        return [self._channel(row) for row in rows]

    def add_channel(
        self,
        workspace_id: str,
        project_id: str,
        *,
        platform: str,
        name: str,
        external_id: str | None = None,
        settings: dict | None = None,
    ) -> dict:
        if platform not in PLATFORMS:
            raise DistributionError("unsupported distribution platform")
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise DistributionError("channel name must contain 1–120 characters")
        if external_id is not None and (
            not isinstance(external_id, str) or len(external_id) > 200
        ):
            raise DistributionError("external channel ID is invalid")
        settings = settings or {}
        if not isinstance(settings, dict) or len(_json(settings)) > 12000:
            raise DistributionError("channel settings must be a small JSON object")
        forbidden = {
            "access_token",
            "refresh_token",
            "api_key",
            "client_secret",
            "password",
        }
        if any(str(key).lower() in forbidden for key in settings):
            raise DistributionError(
                "credentials must use a secure provider credential store"
            )
        channel_id = str(uuid4())
        with self._connect() as db:
            try:
                db.execute(
                    """INSERT INTO distribution_channels
                       (channel_id, workspace_id, project_id, platform, name,
                        external_id, settings_json, created_at)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (
                        channel_id,
                        workspace_id,
                        project_id,
                        platform,
                        name.strip(),
                        external_id,
                        _json(settings),
                        _now(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise DistributionError(
                    "a channel with this platform and name already exists"
                ) from exc
            row = db.execute(
                "SELECT * FROM distribution_channels WHERE channel_id=?", (channel_id,)
            ).fetchone()
        return self._channel(row)

    def create_version(
        self,
        workspace_id: str,
        project_id: str,
        channel_id: str,
        *,
        content_key: str,
        title: str,
        body: str,
        description: str = "",
        metadata: dict | None = None,
        created_by: str,
    ) -> dict:
        if (
            not isinstance(content_key, str)
            or not content_key.strip()
            or len(content_key) > 160
        ):
            raise DistributionError("content_key must contain 1–160 characters")
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise DistributionError("title must contain 1–500 characters")
        if not isinstance(body, str) or not body.strip() or len(body) > 2_000_000:
            raise DistributionError("body must contain 1–2,000,000 characters")
        if not isinstance(description, str) or len(description) > 100_000:
            raise DistributionError("description is too long")
        if (
            not isinstance(created_by, str)
            or not created_by.strip()
            or len(created_by) > 128
        ):
            raise DistributionError("created_by is required")
        metadata = metadata or {}
        if not isinstance(metadata, dict) or len(_json(metadata)) > 100_000:
            raise DistributionError("version metadata must be a small JSON object")
        version_id = str(uuid4())
        with self._connect() as db:
            self._scope_channel(db, workspace_id, project_id, channel_id)
            current = db.execute(
                """SELECT COALESCE(MAX(version),0) AS v FROM distribution_versions
                   WHERE channel_id=? AND content_key=?""",
                (channel_id, content_key.strip()),
            ).fetchone()["v"]
            version = int(current) + 1
            db.execute(
                """INSERT INTO distribution_versions
                   (version_id, workspace_id, project_id, channel_id, content_key,
                    version,
                    title,
                    body,
                    description,
                    metadata_json,
                    created_by,
                    created_at
                )
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    version_id,
                    workspace_id,
                    project_id,
                    channel_id,
                    content_key.strip(),
                    version,
                    title.strip(),
                    body,
                    description,
                    _json(metadata),
                    created_by.strip(),
                    _now(),
                ),
            )
            row = db.execute(
                "SELECT * FROM distribution_versions WHERE version_id=?", (version_id,)
            ).fetchone()
        return self._version(row)

    def versions(
        self, workspace_id: str, project_id: str, channel_id: str | None = None
    ) -> list[dict]:
        with self._connect() as db:
            if channel_id:
                self._scope_channel(db, workspace_id, project_id, channel_id)
                rows = db.execute(
                    """SELECT * FROM distribution_versions
                       WHERE workspace_id=? AND project_id=? AND channel_id=?
                       ORDER BY content_key, version DESC""",
                    (workspace_id, project_id, channel_id),
                ).fetchall()
            else:
                rows = db.execute(
                    """SELECT * FROM distribution_versions
                       WHERE workspace_id=? AND project_id=?
                       ORDER BY created_at DESC""",
                    (workspace_id, project_id),
                ).fetchall()
        return [self._version(row) for row in rows]

    def schedule(
        self,
        workspace_id: str,
        project_id: str,
        channel_id: str,
        version_id: str,
        *,
        local_datetime: str,
        timezone: str,
        approved_by: str,
    ) -> dict:
        if (
            not isinstance(approved_by, str)
            or not approved_by.strip()
            or len(approved_by) > 128
        ):
            raise DistributionError("explicit approver identity is required")
        scheduled_at = _schedule_utc(local_datetime, timezone)
        schedule_id = str(uuid4())
        with self._connect() as db:
            self._scope_channel(db, workspace_id, project_id, channel_id)
            version = self._scope_version(db, workspace_id, project_id, version_id)
            if version["channel_id"] != channel_id:
                raise DistributionError(
                    "content version belongs to a different channel"
                )
            now = _now()
            db.execute(
                """INSERT INTO distribution_schedules
                   (schedule_id, workspace_id, project_id, channel_id, version_id,
                    scheduled_at, timezone, status, approved_by, created_at, updated_at)
                   VALUES(?,?,?,?,?,?,?,'scheduled',?,?,?)""",
                (
                    schedule_id,
                    workspace_id,
                    project_id,
                    channel_id,
                    version_id,
                    scheduled_at,
                    timezone,
                    approved_by.strip(),
                    now,
                    now,
                ),
            )
            row = db.execute(
                "SELECT * FROM distribution_schedules WHERE schedule_id=?",
                (schedule_id,),
            ).fetchone()
        return self._schedule(row)

    def schedules(self, workspace_id: str, project_id: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM distribution_schedules
                   WHERE workspace_id=? AND project_id=? ORDER BY scheduled_at""",
                (workspace_id, project_id),
            ).fetchall()
        return [self._schedule(row) for row in rows]

    def due(self, *, now: str | None = None, limit: int = 100) -> list[dict]:
        if not 1 <= limit <= 500:
            raise DistributionError("due item limit must be between 1 and 500")
        moment = now or _now()
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM distribution_schedules
                   WHERE status='scheduled' AND scheduled_at<=?
                   ORDER BY scheduled_at LIMIT ?""",
                (moment, limit),
            ).fetchall()
        return [self._schedule(row) for row in rows]

    def cancel(self, workspace_id: str, project_id: str, schedule_id: str) -> dict:
        with self._connect() as db:
            row = db.execute(
                """SELECT * FROM distribution_schedules
                   WHERE schedule_id=? AND workspace_id=? AND project_id=?""",
                (schedule_id, workspace_id, project_id),
            ).fetchone()
            if row is None:
                raise DistributionError("schedule not found in this workspace project")
            if row["status"] != "scheduled":
                raise DistributionError("only a pending schedule can be cancelled")
            db.execute(
                """UPDATE distribution_schedules SET status='cancelled', updated_at=?
                   WHERE schedule_id=?""",
                (_now(), schedule_id),
            )
            result = db.execute(
                "SELECT * FROM distribution_schedules WHERE schedule_id=?",
                (schedule_id,),
            ).fetchone()
        return self._schedule(result)

    def record_published(
        self,
        workspace_id: str,
        project_id: str,
        schedule_id: str,
        *,
        external_url: str,
    ) -> dict:
        if (
            not isinstance(external_url, str)
            or not external_url.startswith("https://")
            or len(external_url) > 2000
        ):
            raise DistributionError("published URL must be an HTTPS URL")
        with self._connect() as db:
            row = db.execute(
                """SELECT * FROM distribution_schedules
                   WHERE schedule_id=? AND workspace_id=? AND project_id=?""",
                (schedule_id, workspace_id, project_id),
            ).fetchone()
            if row is None:
                raise DistributionError("schedule not found in this workspace project")
            if row["status"] != "scheduled":
                raise DistributionError(
                    "only a pending schedule can be marked published"
                )
            db.execute(
                """UPDATE distribution_schedules SET status='published',
                   external_url=?, updated_at=? WHERE schedule_id=?""",
                (external_url, _now(), schedule_id),
            )
            result = db.execute(
                "SELECT * FROM distribution_schedules WHERE schedule_id=?",
                (schedule_id,),
            ).fetchone()
        return self._schedule(result)

    def export_bundle(
        self, workspace_id: str, project_id: str, version_id: str
    ) -> bytes:
        with self._connect() as db:
            version = self._scope_version(db, workspace_id, project_id, version_id)
            channel = self._scope_channel(
                db, workspace_id, project_id, version["channel_id"]
            )
        payload = {
            "package_version": 1,
            "project_id": project_id,
            "channel": self._channel(channel),
            "content_version": self._version(version),
            "generated_at": _now(),
            "publication_mode": (
                "existing_approval_gated_youtube_uploader"
                if channel["platform"] == "youtube"
                else "manual_platform_export"
            ),
        }
        canonical = _json(payload).encode("utf-8") + b"\n"
        post = (
            _json(
                {
                    "platform": channel["platform"],
                    "title": version["title"],
                    "body": version["body"],
                    "description": version["description"],
                    "metadata": json.loads(version["metadata_json"]),
                }
            ).encode("utf-8")
            + b"\n"
        )
        files = {
            "content.md": version["body"].encode("utf-8"),
            "description.txt": version["description"].encode("utf-8"),
            "metadata.json": canonical,
            "platform-post.json": post,
        }
        if channel["platform"] == "website":
            page = (
                '<!doctype html><html lang="en"><meta charset="utf-8">'
                '<meta name="viewport" '
                'content="width=device-width,initial-scale=1">'
                "<title>"
                + html.escape(version["title"])
                + "</title><main><h1>"
                + html.escape(version["title"])
                + "</h1><pre>"
                + html.escape(version["body"])
                + "</pre></main></html>\n"
            )
            files["index.html"] = page.encode("utf-8")
        manifest = {
            "package_sha256": hashlib.sha256(canonical).hexdigest(),
            "files": {
                name: hashlib.sha256(content).hexdigest()
                for name, content in sorted(files.items())
            },
        }
        stream = BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
            archive.writestr("manifest.json", _json(manifest) + "\n")
            archive.writestr(
                "PUBLISHING.md",
                "# Wanger Academy distribution package\n\n"
                f"Platform: {channel['platform']}\n\n"
                f"Channel: {channel['name']}\n\n"
                "This bundle is an export for human review. It does not publish "
                "to a remote website or social network. YouTube uploads must use "
                "the existing approval-gated YouTube publishing workflow.\n",
            )
        return stream.getvalue()
