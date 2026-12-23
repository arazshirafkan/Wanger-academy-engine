"""Tests for approval gates, durable upload state, and schedule validation."""

import hashlib
import json

import pytest

from wanger_academy_engine.youtube_packaging import build_release_package
from wanger_academy_engine.youtube_publishing import (
    ApprovalRequiredError,
    PublishingError,
    UploadStateStore,
    parse_schedule,
    start_upload,
)


def make_package(tmp_path, *, thumbnail_path=None, subtitle_path=None):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypisomfake")
    render = {
        "manifest_version": 1,
        "project_id": "p1",
        "script_document_id": "d1",
        "script_revision_id": "r1",
        "narration_track_id": "n1",
        "language": "en",
        "output_path": str(video),
    }
    render["manifest_sha256"] = hashlib.sha256(
        json.dumps(render, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    manifest_path = tmp_path / "render.json"
    manifest_path.write_text(json.dumps(render))
    return build_release_package(
        manifest_path,
        video,
        {"title": "Test", "description": "Test release", "language": "en"},
        tmp_path / "package",
        thumbnail_path=thumbnail_path,
        subtitle_path=subtitle_path,
    )


class CompletedProvider:
    def __init__(self):
        self.calls = 0

    def begin(self, package, metadata, visibility):
        self.calls += 1
        assert visibility == "private"
        return "completed:video-123"

    def transfer(self, session_uri, package, offset):
        raise AssertionError("completed upload must not transfer again")

    def reconcile(self, release_digest):
        return None


def test_upload_requires_explicit_approval(tmp_path):
    package = make_package(tmp_path)
    with pytest.raises(ApprovalRequiredError):
        start_upload(package, tmp_path / "state.db", CompletedProvider())


def test_completed_upload_is_idempotent(tmp_path):
    package = make_package(tmp_path)
    provider = CompletedProvider()
    db = tmp_path / "state.db"
    first = start_upload(package, db, provider, approved=True)
    second = start_upload(package, db, provider, approved=True)
    assert first.status == "uploaded"
    assert first.video_id == "video-123"
    assert second.video_id == "video-123"
    assert provider.calls == 1


def test_state_store_rejects_reusing_digest_with_different_visibility(tmp_path):
    store = UploadStateStore(tmp_path / "state.db")
    package = tmp_path / "release"
    package.mkdir()
    store.reserve("a" * 64, package, "private", None)
    with pytest.raises(PublishingError, match="different settings"):
        store.reserve("a" * 64, package, "public", None)


def test_schedule_requires_future_and_timezone_aware_conversion():
    utc = parse_schedule("2030-01-02T12:00:00", "Europe/London")
    assert utc.endswith("+00:00")
    with pytest.raises(PublishingError):
        parse_schedule("2030-03-31T01:30:00", "Europe/London")


class ChunkedProvider:
    def __init__(self):
        self.offset = 4
        self.session = None
        self.transfers = []

    def begin(self, package, metadata, visibility):
        return "session://fake", self.offset

    def save_session(self, digest, uri):
        self.session = uri

    def load_session(self, digest):
        return self.session

    def clear_session(self, digest):
        self.session = None

    def transfer(self, session_uri, package, offset, visibility):
        self.transfers.append(offset)
        size = (package / "video.mp4").stat().st_size
        next_offset = min(offset + 4, size)
        video_id = "chunked-video" if next_offset == size else None
        return next_offset, video_id

    def reconcile(self, release_digest):
        return None


def test_resumable_upload_uses_acknowledged_initial_offset(tmp_path):
    package = make_package(tmp_path)
    provider = ChunkedProvider()
    state = start_upload(package, tmp_path / "chunked.db", provider, approved=True)
    assert state.status == "uploaded"
    assert state.video_id == "chunked-video"
    assert provider.transfers[0] == 4
    assert provider.session is None


def test_upload_rejects_non_advancing_chunk_offset(tmp_path):
    package = make_package(tmp_path)

    class StalledProvider(ChunkedProvider):
        def begin(self, package, metadata, visibility):
            return "session://stalled", 0

        def transfer(self, session_uri, package, offset, visibility):
            return offset, None

    with pytest.raises(PublishingError, match="no forward progress"):
        start_upload(
            package,
            tmp_path / "stalled.db",
            StalledProvider(),
            approved=True,
        )


def test_schedule_is_sent_to_provider_as_private_publish_at(tmp_path):
    package = make_package(tmp_path)

    class ScheduledProvider(CompletedProvider):
        def begin(self, package, metadata, visibility):
            assert visibility == "private"
            assert metadata["publish_at"] == "2030-01-02T12:00:00+00:00"
            return "completed:scheduled-video"

    state = start_upload(
        package,
        tmp_path / "scheduled.db",
        ScheduledProvider(),
        approved=True,
        visibility="private",
        schedule_at="2030-01-02T12:00:00+00:00",
    )
    assert state.status == "uploaded"
    assert state.scheduled_at == "2030-01-02T12:00:00+00:00"


def test_schedule_rejects_non_private_visibility(tmp_path):
    package = make_package(tmp_path)
    with pytest.raises(PublishingError, match="requires private visibility"):
        start_upload(
            package,
            tmp_path / "public-schedule.db",
            CompletedProvider(),
            approved=True,
            visibility="public",
            schedule_at="2030-01-02T12:00:00+00:00",
        )


def test_provider_finalizes_thumbnail_and_optional_caption_assets(tmp_path):
    thumbnail = tmp_path / "thumbnail.jpg"
    thumbnail.write_bytes(b"\xff\xd8\xfffake-jpeg")
    subtitle = tmp_path / "captions.srt"
    subtitle.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nHello\n",
        encoding="utf-8",
    )
    package = make_package(tmp_path, thumbnail_path=thumbnail, subtitle_path=subtitle)

    class AssetProvider(CompletedProvider):
        def __init__(self):
            super().__init__()
            self.finalized = []

        def finalize_assets(self, package, video_id, release):
            self.finalized.append((video_id, sorted(release["files"])))

    provider = AssetProvider()
    state = start_upload(package, tmp_path / "assets.db", provider, approved=True)
    assert state.status == "uploaded"
    assert provider.finalized[0][0] == "video-123"
    assert "thumbnail.jpg" in provider.finalized[0][1]
    assert "subtitles.srt" in provider.finalized[0][1]


def test_interrupted_upload_resumes_existing_session_without_restarting(tmp_path):
    package = make_package(tmp_path)

    class InterruptedProvider(ChunkedProvider):
        def __init__(self):
            super().__init__()
            self.interrupt = True

        def transfer(self, session_uri, package, offset, visibility):
            self.transfers.append(offset)
            if self.interrupt:
                self.interrupt = False
                raise OSError("simulated network interruption")
            size = (package / "video.mp4").stat().st_size
            return size, "resumed-video"

    provider = InterruptedProvider()
    database = tmp_path / "resume.db"
    with pytest.raises(OSError, match="simulated network interruption"):
        start_upload(package, database, provider, approved=True)

    state = start_upload(package, database, provider, approved=True)
    assert state.status == "uploaded"
    assert state.video_id == "resumed-video"
    assert provider.transfers == [4, 4]


def test_upload_manifest_rejects_path_traversal(tmp_path):
    from wanger_academy_engine.youtube_publishing import _load_release

    package = make_package(tmp_path)
    manifest_path = package / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"]["../outside.txt"] = {
        "sha256": "0" * 64,
        "size_bytes": 1,
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(PublishingError, match="unsafe release path"):
        _load_release(package)


def test_api_retry_honors_retry_after(monkeypatch):
    from wanger_academy_engine import youtube_publishing

    class Response(dict):
        status = 429

    class RateLimitError(Exception):
        resp = Response({"retry-after": "0"})
        content = b'{"error":{"errors":[{"reason":"rateLimitExceeded"}]}}'

    calls = []
    sleeps = []
    monkeypatch.setattr(youtube_publishing.time, "sleep", sleeps.append)

    def operation():
        calls.append(True)
        if len(calls) == 1:
            raise RateLimitError()
        return "ok"

    assert youtube_publishing._api_retry(operation) == "ok"
    assert len(calls) == 2
    assert sleeps == [0.0]


def test_api_retry_does_not_retry_hard_quota_exhaustion(monkeypatch):
    from wanger_academy_engine import youtube_publishing

    class Response(dict):
        status = 403

    class QuotaError(Exception):
        resp = Response({})
        content = b'{"error":{"errors":[{"reason":"quotaExceeded"}]}}'

    calls = []

    def operation():
        calls.append(True)
        raise QuotaError()

    monkeypatch.setattr(youtube_publishing.time, "sleep", lambda _delay: None)
    with pytest.raises(QuotaError):
        youtube_publishing._api_retry(operation)
    assert len(calls) == 1


def test_google_provider_resumable_and_asset_calls_are_fakeable(tmp_path, monkeypatch):
    pytest.importorskip("googleapiclient")
    from googleapiclient import discovery, http

    from wanger_academy_engine.youtube_publishing import GoogleYouTubeProvider

    thumbnail = tmp_path / "thumbnail.jpg"
    thumbnail.write_bytes(b"\xff\xd8\xfffake-jpeg")
    subtitle = tmp_path / "captions.srt"
    subtitle.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nHello\n",
        encoding="utf-8",
    )
    package = make_package(tmp_path, thumbnail_path=thumbnail, subtitle_path=subtitle)
    release = json.loads((package / "release.json").read_text(encoding="utf-8"))

    calls = []

    class FakeRequest:
        def __init__(self, response=None):
            self.resumable_uri = None
            self.resumable_progress = 0
            self.response = response or {}

        def next_chunk(self, num_retries):
            assert num_retries == 0
            if self.resumable_uri is None:
                self.resumable_uri = "https://upload.example/session"
                self.resumable_progress = 4096
            else:
                self.resumable_progress += 4096
            return None, None

        def execute(self, num_retries):
            assert num_retries == 0
            return self.response

    class FakeResource:
        def insert(self, **kwargs):
            calls.append(("insert", kwargs))
            return FakeRequest()

        def set(self, **kwargs):
            calls.append(("thumbnail", kwargs))
            return FakeRequest({"ok": True})

        def list(self, **kwargs):
            calls.append(("list", kwargs))
            return FakeRequest({"items": []})

    fake_client = type(
        "FakeClient",
        (),
        {
            "videos": lambda self: FakeResource(),
            "thumbnails": lambda self: FakeResource(),
            "captions": lambda self: FakeResource(),
        },
    )()
    monkeypatch.setattr(discovery, "build", lambda *args, **kwargs: fake_client)
    monkeypatch.setattr(http, "MediaFileUpload", lambda *args, **kwargs: args[0])

    provider = GoogleYouTubeProvider(object(), upload_captions=True)
    session, initial_offset = provider.begin(package, release["metadata"], "private")
    assert session == "https://upload.example/session"
    assert initial_offset == 4096

    next_offset, video_id = provider.transfer(
        session, package, initial_offset, "private"
    )
    assert next_offset == 8192
    assert video_id is None

    provider.finalize_assets(package, "video-123", release)
    assert any(call[0] == "thumbnail" for call in calls)
    assert any(call[0] == "list" for call in calls)
    assert any(call[0] == "insert" for call in calls)


def test_google_provider_reconciles_exact_release_marker(monkeypatch):
    pytest.importorskip("googleapiclient")
    from googleapiclient import discovery

    from wanger_academy_engine.youtube_publishing import GoogleYouTubeProvider

    release_digest = "a" * 64
    marker = f"[Wanger Release ID: {release_digest}]"

    class FakeRequest:
        def __init__(self, response):
            self.response = response

        def execute(self, num_retries):
            assert num_retries == 0
            return self.response

    class Channels:
        def list(self, **kwargs):
            assert kwargs["mine"] is True
            return FakeRequest(
                {
                    "items": [
                        {
                            "contentDetails": {
                                "relatedPlaylists": {"uploads": "uploads-1"}
                            }
                        }
                    ]
                }
            )

    class PlaylistItems:
        def list(self, **kwargs):
            assert kwargs["playlistId"] == "uploads-1"
            return FakeRequest(
                {"items": [{"contentDetails": {"videoId": "video-123"}}]}
            )

    class Videos:
        def list(self, **kwargs):
            return FakeRequest(
                {
                    "items": [
                        {
                            "id": "video-123",
                            "snippet": {"description": f"Title\n{marker}"},
                        }
                    ]
                }
            )

    fake_client = type(
        "FakeClient",
        (),
        {
            "channels": lambda self: Channels(),
            "playlistItems": lambda self: PlaylistItems(),
            "videos": lambda self: Videos(),
        },
    )()
    monkeypatch.setattr(discovery, "build", lambda *args, **kwargs: fake_client)

    provider = GoogleYouTubeProvider(object())
    assert provider.reconcile(release_digest) == "video-123"
    assert provider.reconcile("b" * 64) is None


def test_start_upload_reconciles_exact_remote_result_before_duplicate_creation(
    tmp_path,
):
    package = make_package(tmp_path)

    class Response:
        status = 410

    class SessionExpiredError(Exception):
        resp = Response()

    class ReconciledProvider(ChunkedProvider):
        def __init__(self):
            super().__init__()
            self.interrupt = True

        def transfer(self, session_uri, package, offset, visibility):
            if self.interrupt:
                self.interrupt = False
                raise SessionExpiredError("resumable session expired")
            return (package / "video.mp4").stat().st_size, "unexpected-new-video"

        def reconcile(self, release_digest):
            return "already-created-video"

    provider = ReconciledProvider()
    database = tmp_path / "reconcile.db"
    with pytest.raises(SessionExpiredError):
        start_upload(package, database, provider, approved=True)
    assert provider.session is None

    state = start_upload(package, database, provider, approved=True)
    assert state.status == "uploaded"
    assert state.video_id == "already-created-video"


def test_api_retry_does_not_retry_permission_denied(monkeypatch):
    from wanger_academy_engine import youtube_publishing

    class Response(dict):
        status = 403

    class PermissionError(Exception):
        resp = Response({})
        content = b'{"error":{"errors":[{"reason":"insufficientPermissions"}]}}'

    calls = []

    def operation():
        calls.append(True)
        raise PermissionError()

    monkeypatch.setattr(youtube_publishing.time, "sleep", lambda _delay: None)
    with pytest.raises(PermissionError):
        youtube_publishing._api_retry(operation)
    assert len(calls) == 1


def test_authentication_refreshes_expired_keyring_token(monkeypatch):
    pytest.importorskip("googleapiclient")
    import keyring
    from google.auth.transport import requests as auth_requests
    from google.oauth2.credentials import Credentials

    from wanger_academy_engine.youtube_publishing import (
        SCOPE,
        GoogleYouTubeProvider,
    )

    class FakeCredentials:
        expired = True
        refresh_token = "refresh-token"
        valid = False

        def refresh(self, request):
            assert request is not None
            self.valid = True

        def to_json(self):
            return "refreshed-token-json"

    credentials = FakeCredentials()
    stored = []

    monkeypatch.setattr(
        keyring,
        "get_password",
        lambda service, account: json.dumps({"scopes": SCOPE}),
    )
    monkeypatch.setattr(
        keyring,
        "set_password",
        lambda service, account, value: stored.append((service, account, value)),
    )
    monkeypatch.setattr(
        Credentials,
        "from_authorized_user_info",
        classmethod(lambda cls, payload, scopes: credentials),
    )
    monkeypatch.setattr(auth_requests, "Request", lambda: object())

    result = GoogleYouTubeProvider.authenticate("unused-client-secrets.json")
    assert result is credentials
    assert credentials.valid is True
    assert stored[0][2] == "refreshed-token-json"


def test_new_upload_embeds_exact_release_marker_in_description(tmp_path):
    package = make_package(tmp_path)
    from wanger_academy_engine.youtube_publishing import _load_release

    _release, digest = _load_release(package)

    class MarkerProvider(CompletedProvider):
        def begin(self, package, metadata, visibility):
            assert f"[Wanger Release ID: {digest}]" in metadata["description"]
            return "completed:marked-video"

    state = start_upload(
        package, tmp_path / "marker.db", MarkerProvider(), approved=True
    )
    assert state.video_id == "marked-video"



def test_local_upload_status_reads_state_without_provider(tmp_path):
    from wanger_academy_engine.youtube_publishing import get_upload_state

    package = make_package(tmp_path)
    database = tmp_path / "status.db"
    assert get_upload_state(package, database) is None

    state = start_upload(
        package, database, CompletedProvider(), approved=True
    )
    stored = get_upload_state(package, database)
    assert stored is not None
    assert stored.status == state.status
    assert stored.video_id == state.video_id
