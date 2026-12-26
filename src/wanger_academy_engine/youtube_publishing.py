"""Approval-gated YouTube publishing with durable resumable upload state.

The Google client is optional. OAuth tokens are stored in the OS keyring, never
in the project database, package directory, or repository.
"""

from __future__ import annotations

import hashlib
import json
import random
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from wanger_academy_engine.storage import ScopedConnection

SCOPE = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
CAPTIONS_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
CHUNK_SIZE = 8 * 1024 * 1024
MAX_RETRIES = 5


class PublishingError(RuntimeError):
    """Publishing could not safely proceed."""


class ApprovalRequiredError(PublishingError):
    """An explicit approval for this exact release is required."""


@dataclass(frozen=True)
class UploadState:
    release_digest: str
    package_path: str
    status: str
    session_uri: str | None
    bytes_uploaded: int
    video_id: str | None
    visibility: str
    scheduled_at: str | None
    updated_at: str


class ResumableProvider(Protocol):
    def begin(
        self, package: Path, metadata: dict[str, Any], visibility: str
    ) -> tuple[str, int] | str: ...
    def transfer(
        self, session_uri: str, package: Path, offset: int, visibility: str
    ) -> tuple[int, str | None]: ...
    def reconcile(self, release_digest: str) -> str | None: ...


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _api_retry(operation):
    """Retry transient/rate-limit failures, never hard quota or permission errors."""
    for attempt in range(MAX_RETRIES + 1):
        try:
            return operation()
        except Exception as exc:
            response = getattr(exc, "resp", None)
            status = getattr(response, "status", None)
            reason = None
            try:
                payload = json.loads(exc.content.decode("utf-8"))
                reason = payload["error"]["errors"][0]["reason"]
            except (AttributeError, KeyError, TypeError, ValueError):
                pass
            retryable = (
                isinstance(exc, (OSError, TimeoutError))
                or status in {429, 500, 502, 503, 504}
                or (
                    status == 403
                    and reason in {"rateLimitExceeded", "userRateLimitExceeded"}
                )
            )
            if not retryable or attempt >= MAX_RETRIES:
                raise
            retry_after = response.get("retry-after") if response else None
            try:
                delay = float(retry_after)
            except (TypeError, ValueError):
                try:
                    retry_time = parsedate_to_datetime(retry_after)
                    delay = (retry_time - datetime.now(UTC)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    delay = min(60.0, (2**attempt) + random.uniform(0, 1))
            time.sleep(max(0.0, min(delay, 60.0)))


def parse_schedule(value: str, timezone_name: str) -> str:
    """Convert local ISO datetime to UTC, rejecting invalid daylight-saving times."""
    try:
        zone = ZoneInfo(timezone_name)
        local = datetime.fromisoformat(value)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise PublishingError("invalid ISO datetime or IANA timezone") from exc
    if local.tzinfo is not None:
        raise PublishingError("schedule datetime must be local and timezone-naive")
    first = local.replace(tzinfo=zone, fold=0)
    second = local.replace(tzinfo=zone, fold=1)
    if first.utcoffset() != second.utcoffset():
        raise PublishingError(
            "schedule falls in an ambiguous daylight-saving transition"
        )
    utc = first.astimezone(UTC)
    if utc <= datetime.now(UTC):
        raise PublishingError("scheduled publication must be in the future")
    return utc.isoformat()


class UploadStateStore:
    """SQLite state store. OAuth credentials and session URLs are not stored here."""

    def __init__(self, database_path: str | Path):
        self.path = str(database_path)
        with self._session() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS youtube_uploads (
                    release_digest TEXT PRIMARY KEY,
                    package_path TEXT NOT NULL,
                    status TEXT NOT NULL,
                    bytes_uploaded INTEGER NOT NULL DEFAULT 0,
                    video_id TEXT,
                    visibility TEXT NOT NULL,
                    scheduled_at TEXT,
                    last_error TEXT,
                    updated_at TEXT NOT NULL
                )
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30, factory=ScopedConnection)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=30000")
        return db

    @contextmanager
    def _session(self):
        db = self._connect()
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, digest: str) -> UploadState | None:
        with self._session() as db:
            row = db.execute(
                """
                SELECT release_digest, package_path, status, bytes_uploaded,
                       video_id, visibility, scheduled_at, updated_at
                FROM youtube_uploads
                WHERE release_digest=?
                """,
                (digest,),
            ).fetchone()
        if row is None:
            return None
        return UploadState(*row[:3], None, row[3], *row[4:])

    def reserve(
        self, digest: str, package: Path, visibility: str, scheduled_at: str | None
    ) -> UploadState:
        with self._session() as db:
            db.execute(
                """INSERT OR IGNORE INTO youtube_uploads
                (
                    release_digest, package_path, status, bytes_uploaded,
                    visibility, scheduled_at, updated_at
                )
                VALUES(?,?, 'pending',0,?,?,?)""",
                (digest, str(package), visibility, scheduled_at, _utc_now()),
            )
            row = db.execute(
                """
                SELECT release_digest, package_path, status, bytes_uploaded,
                       video_id, visibility, scheduled_at, updated_at
                FROM youtube_uploads
                WHERE release_digest=?
                """,
                (digest,),
            ).fetchone()
        if row[1] != str(package) or row[5] != visibility or row[6] != scheduled_at:
            raise PublishingError(
                "this release digest is already reserved with different settings"
            )
        return UploadState(*row[:3], None, row[3], *row[4:])

    def update(
        self,
        digest: str,
        *,
        status: str,
        bytes_uploaded: int | None = None,
        video_id: str | None = None,
        error: str | None = None,
    ) -> None:
        if status not in {
            "pending",
            "uploading",
            "uploaded",
            "failed",
            "needs_reconciliation",
        }:
            raise PublishingError("invalid upload state")
        with self._session() as db:
            db.execute(
                """UPDATE youtube_uploads SET status=?,
                bytes_uploaded=COALESCE(?,bytes_uploaded),
                video_id=COALESCE(?,video_id), last_error=?, updated_at=?
                WHERE release_digest=?""",
                (status, bytes_uploaded, video_id, error, _utc_now(), digest),
            )


class GoogleYouTubeProvider:
    """Official Google API client adapter using a keyring-backed OAuth refresh token."""

    def __init__(self, credentials: Any, *, upload_captions: bool = False):
        try:
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise PublishingError(
                "install the 'youtube' optional dependencies first"
            ) from exc
        self.client = build(
            "youtube", "v3", credentials=credentials, cache_discovery=False
        )
        self.upload_captions = upload_captions

    @staticmethod
    def authenticate(
        client_secrets: str,
        account_key: str = "default",
        *,
        include_captions: bool = False,
    ):
        scopes = [*SCOPE, CAPTIONS_SCOPE] if include_captions else SCOPE
        try:
            import keyring
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
        except ImportError as exc:
            raise PublishingError(
                "install the 'youtube' optional dependencies first"
            ) from exc
        token = keyring.get_password("wanger-academy-youtube", account_key)
        credentials = None
        if token:
            try:
                payload = json.loads(token)
                granted = set(payload.get("scopes", []))
                if not set(scopes).issubset(granted):
                    credentials = None
                else:
                    credentials = Credentials.from_authorized_user_info(payload, scopes)
            except (ValueError, TypeError):
                keyring.delete_password("wanger-academy-youtube", account_key)
        if credentials and credentials.expired and credentials.refresh_token:
            from google.auth.transport.requests import Request

            credentials.refresh(Request())
            keyring.set_password(
                "wanger-academy-youtube", account_key, credentials.to_json()
            )
        if not credentials or not credentials.valid:
            flow = InstalledAppFlow.from_client_secrets_file(client_secrets, scopes)
            credentials = flow.run_local_server(
                host="localhost",
                port=0,
                open_browser=True,
                access_type="offline",
                prompt="consent",
            )
            keyring.set_password(
                "wanger-academy-youtube", account_key, credentials.to_json()
            )
        return credentials

    def _request(self, package: Path, metadata: dict[str, Any], visibility: str):
        from googleapiclient.http import MediaFileUpload

        body = {
            "snippet": {
                "title": metadata["title"],
                "description": metadata.get("description", ""),
                "tags": metadata.get("tags", []),
                "categoryId": str(metadata.get("category_id", "27")),
                "defaultLanguage": metadata.get("language", "en"),
            },
            "status": {
                "privacyStatus": visibility,
                "selfDeclaredMadeForKids": bool(metadata.get("made_for_kids", False)),
            },
        }
        if metadata.get("publish_at"):
            body["status"]["publishAt"] = metadata["publish_at"]
        media = MediaFileUpload(
            str(package / "video.mp4"),
            chunksize=CHUNK_SIZE,
            resumable=True,
            mimetype="video/mp4",
        )
        return self.client.videos().insert(
            part="snippet,status", body=body, media_body=media
        )

    @staticmethod
    def _session_key(digest: str) -> str:
        return "session:" + digest

    def save_session(self, digest: str, uri: str) -> None:
        import keyring

        keyring.set_password("wanger-academy-youtube", self._session_key(digest), uri)

    def load_session(self, digest: str) -> str | None:
        import keyring

        return keyring.get_password("wanger-academy-youtube", self._session_key(digest))

    def clear_session(self, digest: str) -> None:
        import keyring

        try:
            keyring.delete_password("wanger-academy-youtube", self._session_key(digest))
        except keyring.errors.PasswordDeleteError:
            pass

    def begin(self, package: Path, metadata: dict[str, Any], visibility: str) -> str:
        request = self._request(package, metadata, visibility)
        response, _ = _api_retry(lambda: request.next_chunk(num_retries=0))
        if response is not None:
            return "completed:" + response["id"]
        uri = getattr(request, "resumable_uri", None)
        if not uri:
            raise PublishingError("Google API did not return a resumable session URI")
        progress = int(getattr(request, "resumable_progress", 0))
        return uri, progress

    def transfer(
        self, session_uri: str, package: Path, offset: int, visibility: str
    ) -> tuple[int, str | None]:
        # Reconstruct the resumable request and restore its server-issued session.
        release = json.loads((package / "release.json").read_text(encoding="utf-8"))
        request = self._request(package, release["metadata"], visibility)
        request.resumable_uri = session_uri
        request.resumable_progress = offset
        response, _ = _api_retry(lambda: request.next_chunk(num_retries=0))
        progress = int(getattr(request, "resumable_progress", offset))
        return progress, response.get("id") if response else None

    def finalize_assets(
        self, package: Path, video_id: str, release: dict[str, Any]
    ) -> None:
        """Apply the package thumbnail after the video upload is confirmed."""
        from googleapiclient.http import MediaFileUpload

        for name, info in release.get("files", {}).items():
            if not name.startswith("thumbnail."):
                continue
            media = MediaFileUpload(
                str(package / name),
                mimetype=info.get("media_type", "application/octet-stream"),
                resumable=False,
            )
            thumbnail_request = self.client.thumbnails().set(
                videoId=video_id, media_body=media
            )
            _api_retry(lambda request=thumbnail_request: request.execute(num_retries=0))
        if self.upload_captions:
            for name, _info in release.get("files", {}).items():
                if not name.startswith("subtitles."):
                    continue
                subtitle_path = package / name
                digest = hashlib.sha256(subtitle_path.read_bytes()).hexdigest()[:12]
                language = release["metadata"]["language"]
                track_name = f"Wanger {language} {digest}"
                list_request = self.client.captions().list(
                    part="snippet", videoId=video_id
                )
                tracks = _api_retry(
                    lambda request=list_request: request.execute(num_retries=0)
                )
                exists = any(
                    item.get("snippet", {}).get("name") == track_name
                    and item.get("snippet", {}).get("language") == language
                    for item in tracks.get("items", [])
                )
                if exists:
                    continue
                caption_media = MediaFileUpload(
                    str(subtitle_path),
                    mimetype="application/octet-stream",
                    resumable=False,
                )
                caption_request = self.client.captions().insert(
                    part="snippet",
                    body={
                        "snippet": {
                            "videoId": video_id,
                            "language": language,
                            "name": track_name,
                        }
                    },
                    media_body=caption_media,
                )
                _api_retry(
                    lambda request=caption_request: request.execute(num_retries=0)
                )

    def reconcile(self, release_digest: str) -> str | None:
        """Find a previously inserted video by its exact release-digest marker."""
        marker = f"[Wanger Release ID: {release_digest}]"
        channels_request = self.client.channels().list(
            part="contentDetails", mine=True, maxResults=1
        )
        channels = _api_retry(
            lambda request=channels_request: request.execute(num_retries=0)
        )
        items = channels.get("items", [])
        if not items:
            return None
        playlist_id = (
            items[0]
            .get("contentDetails", {})
            .get("relatedPlaylists", {})
            .get("uploads")
        )
        if not playlist_id:
            return None

        matches = []
        page_token = None
        for _page in range(10):
            page_request = self.client.playlistItems().list(
                part="snippet,contentDetails",
                playlistId=playlist_id,
                maxResults=50,
                pageToken=page_token,
            )
            page = _api_retry(
                lambda request=page_request: request.execute(num_retries=0)
            )
            video_ids = [
                item.get("contentDetails", {}).get("videoId")
                for item in page.get("items", [])
            ]
            video_ids = [video_id for video_id in video_ids if video_id]
            for start in range(0, len(video_ids), 50):
                batch = video_ids[start : start + 50]
                videos_request = self.client.videos().list(
                    part="snippet", id=",".join(batch)
                )
                videos = _api_retry(
                    lambda request=videos_request: request.execute(num_retries=0)
                )
                for video in videos.get("items", []):
                    description = video.get("snippet", {}).get("description", "")
                    if marker in description:
                        matches.append(video["id"])
            page_token = page.get("nextPageToken")
            if not page_token:
                break
        if len(matches) > 1:
            raise PublishingError(
                "multiple YouTube videos contain the same release marker; "
                "manual reconciliation is required"
            )
        return matches[0] if matches else None


def _load_release(package: Path) -> tuple[dict[str, Any], str]:
    manifest_path = package / "manifest.json"
    release_path = package / "release.json"
    try:
        release = json.loads(release_path.read_text(encoding="utf-8"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PublishingError(
            "release package is missing valid release/manifest JSON"
        ) from exc
    canonical_release = json.dumps(
        release,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    digest = hashlib.sha256(canonical_release).hexdigest()
    if manifest.get("release_sha256") != digest:
        raise PublishingError("release package metadata hash does not match manifest")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise PublishingError(
            "release manifest must contain a non-empty file inventory"
        )
    for name, info in files.items():
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise PublishingError(f"unsafe release path: {name}")
        candidate = package / relative
        try:
            candidate.resolve(strict=True).relative_to(package.resolve(strict=True))
        except (OSError, ValueError) as exc:
            raise PublishingError(
                f"release file escapes package directory: {name}"
            ) from exc
        if candidate.is_symlink() or not candidate.is_file():
            raise PublishingError(f"release file is missing or unsafe: {name}")
        if not isinstance(info, dict) or not isinstance(info.get("sha256"), str):
            raise PublishingError(f"invalid release file record: {name}")
        with candidate.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != info.get("sha256"):
            raise PublishingError(f"release file hash mismatch: {name}")
    return release, digest


def upload_state_database_path(database_path: str | Path) -> Path:
    """Return the default upload-state sidecar beside the domain database."""
    database = Path(database_path)
    return database.with_name(database.name + ".youtube.sqlite3")


def verify_release_package(package_path: str | Path) -> tuple[dict[str, Any], str]:
    """Verify every file in a release package and return its metadata and digest."""
    return _load_release(Path(package_path).resolve(strict=True))


def get_upload_state(
    package_path: str | Path, database_path: str | Path
) -> UploadState | None:
    """Read upload state for a verified package without contacting YouTube."""
    package = Path(package_path).resolve(strict=True)
    _release, digest = _load_release(package)
    store = UploadStateStore(database_path)
    return store.get(digest)


def start_upload(
    package_path: str | Path,
    database_path: str | Path,
    provider: ResumableProvider,
    *,
    approved: bool = False,
    visibility: str = "private",
    schedule_at: str | None = None,
) -> UploadState:
    if approved is not True:
        raise ApprovalRequiredError(
            "explicit approval for this release and visibility is required"
        )
    if visibility not in {"private", "unlisted", "public"}:
        raise PublishingError("visibility must be private, unlisted, or public")
    package = Path(package_path).resolve(strict=True)
    release, digest = _load_release(package)
    if (
        release.get("visibility") != "private"
        or release.get("approval_required") is not True
    ):
        raise PublishingError("release package is not a supported review-gated package")
    if schedule_at:
        parsed = datetime.fromisoformat(schedule_at)
        if parsed.tzinfo is None or parsed <= datetime.now(UTC):
            raise PublishingError(
                "schedule_at must be a future timezone-aware timestamp"
            )
        if visibility != "private":
            raise PublishingError(
                "YouTube scheduled publishing requires private visibility"
            )
    store = UploadStateStore(database_path)
    state = store.reserve(digest, package, visibility, schedule_at)
    if state.status == "uploaded":
        return state
    finalize_assets = getattr(provider, "finalize_assets", None)
    if state.video_id:
        if callable(finalize_assets):
            finalize_assets(package, state.video_id, release)
        store.update(digest, status="uploaded")
        return store.get(digest)  # type: ignore[return-value]
    # Reconcile before any retry after an interrupted or ambiguous operation.
    load_session = getattr(provider, "load_session", None)
    save_session = getattr(provider, "save_session", None)
    clear_session = getattr(provider, "clear_session", None)
    session = load_session(digest) if callable(load_session) else None
    if state.status in {"uploading", "needs_reconciliation"} and not session:
        remote_id = provider.reconcile(digest)
        if remote_id:
            if callable(finalize_assets):
                finalize_assets(package, remote_id, release)
            store.update(digest, status="uploaded", video_id=remote_id)
            return store.get(digest)  # type: ignore[return-value]
        raise PublishingError(
            "previous upload outcome is ambiguous; manual YouTube Studio "
            "reconciliation is required before retry"
        )
    store.update(digest, status="uploading")
    try:
        if not session:
            upload_metadata = dict(release["metadata"])
            marker = f"[Wanger Release ID: {digest}]"
            description = upload_metadata.get("description", "").rstrip()
            if marker not in description:
                if len(description) + len(marker) + 2 > 5000:
                    raise PublishingError(
                        "description leaves no room for the release "
                        "reconciliation marker"
                    )
                upload_metadata["description"] = description + "\n\n" + marker
            if schedule_at:
                upload_metadata["publish_at"] = parsed.astimezone(UTC).isoformat()
            begun = provider.begin(package, upload_metadata, visibility)
            if isinstance(begun, str):
                session, initial_offset = begun, 0
            else:
                session, initial_offset = begun
            if session.startswith("completed:"):
                video_size = (package / "video.mp4").stat().st_size
                video_id = session.split(":", 1)[1]
                store.update(
                    digest,
                    status="uploading",
                    video_id=video_id,
                    bytes_uploaded=video_size,
                )
                if callable(finalize_assets):
                    finalize_assets(package, video_id, release)
                store.update(digest, status="uploaded")
                if callable(clear_session):
                    clear_session(digest)
                return store.get(digest)  # type: ignore[return-value]
            if callable(save_session):
                save_session(digest, session)
            store.update(digest, status="uploading", bytes_uploaded=initial_offset)
        video_size = (package / "video.mp4").stat().st_size
        offset = state.bytes_uploaded if state.status != "pending" else initial_offset
        while offset < video_size:
            previous_offset = offset
            offset, video_id = provider.transfer(session, package, offset, visibility)
            if offset < previous_offset or offset > video_size:
                raise PublishingError("provider returned an invalid upload offset")
            store.update(digest, status="uploading", bytes_uploaded=offset)
            if video_id:
                store.update(
                    digest,
                    status="uploading",
                    video_id=video_id,
                    bytes_uploaded=video_size,
                )
                if callable(finalize_assets):
                    finalize_assets(package, video_id, release)
                store.update(digest, status="uploaded")
                if callable(clear_session):
                    clear_session(digest)
                return store.get(digest)  # type: ignore[return-value]
            if offset <= previous_offset:
                raise PublishingError("resumable upload made no forward progress")
            state = store.get(digest)  # type: ignore[assignment]
        raise PublishingError("upload ended without a confirmed YouTube video ID")
    except Exception as exc:
        response = getattr(exc, "resp", None)
        if getattr(response, "status", None) in {404, 410} and callable(clear_session):
            clear_session(digest)
        store.update(digest, status="needs_reconciliation", error=type(exc).__name__)
        raise
    return store.get(digest)  # type: ignore[return-value]
