"""Publishing tests use a simulated transport; no real platform is contacted."""

import json
import urllib.parse
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("cryptography")

from cryptography.fernet import Fernet

from wanger_academy_engine.infrastructure import FileStore
from wanger_academy_engine.publishing_center import PublishingCenter, PublishingError
from wanger_academy_engine.publishing_platforms import (
    ADAPTERS,
    HttpResponse,
    HttpTransport,
    PublishError,
)
from wanger_academy_engine.secret_vault import SecretVault

PROBE = {"duration_ms": 20_000, "width": 1080, "height": 1920}
VIDEO = b"\0\0\0\x18ftypmp42" + b"v" * 2000


class FakeHttp:
    """Scripted platform responses, with a record of every request."""

    def __init__(self):
        self.calls = []
        self.rules = []

    def on(self, method, fragment, *responses):
        self.rules.insert(0, [method, fragment, list(responses)])

    def request(self, method, url, *, headers=None, body=None):
        self.calls.append((method, url, headers or {}, body))
        for rule in self.rules:
            if rule[0] == method and rule[1] in url:
                item = rule[2].pop(0) if len(rule[2]) > 1 else rule[2][0]
                if isinstance(item, Exception):
                    raise item
                status, data, *extra = item
                payload = data if isinstance(data, bytes) else json.dumps(data).encode()
                return HttpResponse(status, extra[0] if extra else {}, payload)
        raise AssertionError(f"unexpected request {method} {url}")

    def count(self, fragment):
        return sum(fragment in url for _m, url, _h, _b in self.calls)


@pytest.fixture
def center(tmp_path, monkeypatch):
    http = FakeHttp()
    http.on(
        "POST",
        "oauth2.googleapis.com/token",
        (200, {"access_token": "AT", "refresh_token": "RT", "expires_in": 3600}),
    )
    http.on(
        "GET",
        "/channels?",
        (200, {"items": [{"id": "UC1", "snippet": {"title": "My channel"}}]}),
    )
    files = FileStore(tmp_path / "files")
    files.put("projects/p1/renders/a.mp4", VIDEO)
    vault = SecretVault(
        tmp_path / "s.sqlite3", master_key=Fernet.generate_key().decode()
    )
    value = PublishingCenter(
        tmp_path / "p.sqlite3", vault, files, http=http, sleep=lambda _s: None
    )
    value.set_policy("w1", require_approval=False, max_attempts=3, actor="u")
    return value


def _connect(center, platform="youtube"):
    center.set_app("w1", platform, "client", "secret-value", "u")
    started = center.begin_oauth("w1", "u", platform, "https://app/cb")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started["url"]).query))
    center.finish_oauth(query["state"], started["browser"], "code", 10)
    return center.accounts("w1")[0]["id"]


def _post(center, account, **changes):
    values = {
        "project_id": "p1",
        "account_id": account,
        "media_path": "projects/p1/renders/a.mp4",
        "title": "Lesson",
        "description": "What you learn",
        "tags": ["bridge"],
        "options": {"privacy": "private"},
        "probe": lambda _path: PROBE,
        **changes,
    }
    return center.create_post("w1", "u", **values)


def _wake(center):
    with center._db() as db:
        db.execute("UPDATE posts SET next_attempt_at=NULL")


def _youtube_upload(http, *final):
    http.on("POST", "/videos?uploadType", (200, {}, {"location": "https://up/session"}))
    http.on("PUT", "https://up/session", *final)


def test_oauth_state_is_single_use_browser_bound_and_tokens_are_encrypted(
    center, tmp_path
):
    center.set_app("w1", "youtube", "client", "secret-value", "u")
    started = center.begin_oauth("w1", "u", "youtube", "https://app/cb")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started["url"]).query))
    assert query["code_challenge_method"] == "S256"
    with pytest.raises(PublishingError):
        center.finish_oauth(query["state"], "another-browser", "code", 10)
    center.finish_oauth(query["state"], started["browser"], "code", 10)
    with pytest.raises(PublishingError):
        center.finish_oauth(query["state"], started["browser"], "code", 10)
    raw = (tmp_path / "s.sqlite3").read_bytes() + (tmp_path / "p.sqlite3").read_bytes()
    assert b"secret-value" not in raw and b'"AT"' not in raw
    assert center.accounts("other-workspace") == []


def test_youtube_is_published_only_after_confirmation(center):
    account = _connect(center)
    _youtube_upload(center.http, (200, {"id": "vid1"}))
    post = _post(center, account)
    center.send("w1", post["id"], "u")
    assert center.process_next()
    assert center.get("w1", post["id"])["status"] == "processing"
    center.http.on(
        "GET",
        "/videos?part=status",
        (200, {"items": [{"status": {"uploadStatus": "uploaded"}}]}),
        (
            200,
            {
                "items": [
                    {
                        "status": {
                            "uploadStatus": "processed",
                            "privacyStatus": "private",
                        }
                    }
                ]
            },
        ),
    )
    _wake(center)
    center.process_next()
    assert center.get("w1", post["id"])["status"] == "processing"
    _wake(center)
    center.process_next()
    done = center.get("w1", post["id"])
    assert done["status"] == "published" and done["remote_id"] == "vid1"
    assert "private" in done["detail"]
    center.http.on(
        "GET", "part=statistics", (200, {"items": [{"statistics": {"viewCount": "7"}}]})
    )
    assert center.refresh_metrics("w1", post["id"])["metrics"] == {"views": 7}


def test_youtube_network_loss_resumes_the_same_session(center):
    account = _connect(center)
    lost = PublishError("offline", code="network", retryable=True)
    _youtube_upload(
        center.http, lost, (308, {}, {"range": "bytes=0-999"}), (200, {"id": "vid2"})
    )
    post = _post(center, account)
    center.send("w1", post["id"], "u")
    center.process_next()
    waiting = center.get("w1", post["id"])
    assert waiting["status"] == "queued" and waiting["next_attempt_at"]
    assert not center.process_next()  # Backoff is respected.
    _wake(center)
    center.process_next()
    assert center.get("w1", post["id"])["remote_id"] == "vid2"
    assert center.http.count("uploadType=resumable") == 1
    last = [c for c in center.http.calls if c[1] == "https://up/session"][-1]
    assert last[2]["Content-Range"].startswith("bytes 1000-")


def test_quota_is_reported_and_retries_are_bounded(center):
    account = _connect(center)
    center.http.on(
        "POST",
        "/videos?uploadType",
        (403, {"error": {"message": "x", "errors": [{"reason": "quotaExceeded"}]}}),
    )
    post = _post(center, account)
    center.send("w1", post["id"], "u")
    for _ in range(3):
        _wake(center)
        center.process_next()
    failed = center.get("w1", post["id"])
    assert failed["status"] == "failed" and "quota" in failed["error"]
    assert not failed["needs_check"]
    assert center.notifications("w1")["unread"] == 1


def test_ambiguous_final_call_is_never_retried_automatically(center):
    center.http.on("POST", "api.x.com/2/oauth2/token", (200, {"access_token": "T"}))
    center.http.on(
        "GET", "/users/me", (200, {"data": {"id": "1", "username": "wanger"}})
    )
    center.set_app("w1", "x", "client", "secret-value", "u")
    account = _connect(center, "x")
    center.http.on("POST", "/initialize", (200, {"data": {"id": "m1"}}))
    center.http.on("POST", "/append", (204, b""))
    center.http.on("POST", "/finalize", (200, {"data": {"id": "m1"}}))
    center.http.on("GET", "command=STATUS", (200, {"data": {}}))
    center.http.on(
        "POST", "/2/tweets", PublishError("offline", code="network", retryable=True)
    )
    post = _post(center, account)
    center.send("w1", post["id"], "u")
    center.process_next()
    failed = center.get("w1", post["id"])
    assert failed["status"] == "failed" and failed["needs_check"]
    _wake(center)
    assert not center.process_next()
    with pytest.raises(PublishingError):
        center.retry("w1", post["id"], "u")
    center.http.on("POST", "/2/tweets", (201, {"data": {"id": "99"}}))
    center.retry("w1", post["id"], "u", confirmed=True)
    center.process_next()
    assert center.get("w1", post["id"])["remote_url"] == "https://x.com/i/status/99"


def test_crash_during_final_step_needs_a_manual_check(center):
    account = _connect(center)
    post = _post(center, account)
    with center._db() as db:
        db.execute(
            "UPDATE posts SET status='uploading', committing=1, "
            "lease_until='2000-01-01T00:00:00+00:00'"
        )
    assert not center.process_next()
    assert center.get("w1", post["id"])["needs_check"]


def test_approval_duplicates_edits_and_workspace_isolation(center):
    account = _connect(center)
    center.set_policy("w1", require_approval=True, max_attempts=3, actor="u")
    post = _post(center, account)
    with pytest.raises(PublishingError, match="already has a post"):
        _post(center, account)
    assert _post(center, account, allow_duplicate=True)["id"] != post["id"]
    with pytest.raises(PublishingError, match="approve"):
        center.send("w1", post["id"], "u")
    center.approve("w1", post["id"], "boss")
    edited = center.edit("w1", post["id"], {"title": "New"}, "u")
    assert edited["approval"] == "pending" and edited["approved_by"] is None
    for call in (center.get, center.history):
        with pytest.raises(LookupError):
            call("w2", post["id"])
    with pytest.raises(LookupError):
        center.cancel("w2", post["id"], "u")


def test_ai_material_needs_approval_even_when_the_policy_is_off(center):
    account = _connect(center)
    assert _post(center, account, ai_generated=True)["approval"] == "pending"


def test_schedule_time_zones_slots_and_due_claim(center):
    account = _connect(center)
    post = _post(center, account)
    parsed = center.parse_local_time("2027-01-10T09:00", "Asia/Tehran")
    assert parsed == datetime(2027, 1, 10, 5, 30, tzinfo=UTC)
    with pytest.raises(PublishingError, match="does not exist"):
        center.parse_local_time("2027-03-28T02:30", "Europe/Berlin")
    with pytest.raises(PublishingError, match="future"):
        center.send("w1", post["id"], "u", when="2020-01-01T00:00")
    center.add_slot("w1", 2, "18:30", "Asia/Tehran")
    first = center.send("w1", post["id"], "u", next_slot=True)
    other = _post(center, account, allow_duplicate=True)
    second = center.send("w1", other["id"], "u", next_slot=True)
    gap = datetime.fromisoformat(second["scheduled_at"]) - datetime.fromisoformat(
        first["scheduled_at"]
    )
    assert gap == timedelta(days=7)
    assert not center.process_next()
    center.cancel("w1", other["id"], "u")
    with center._db() as db:
        db.execute("UPDATE posts SET scheduled_at='2000-01-01T00:00:00+00:00'")
    _youtube_upload(center.http, (200, {"id": "v"}))
    assert center.process_next()
    assert center.get("w1", post["id"])["status"] == "processing"


def test_changed_video_is_rejected_and_disconnect_cancels(center):
    account = _connect(center)
    post = _post(center, account)
    center.send("w1", post["id"], "u")
    center.files.put("projects/p1/renders/a.mp4", VIDEO + b"changed")
    center.process_next()
    assert "changed" in center.get("w1", post["id"])["error"]
    other = _post(center, account, allow_duplicate=True)
    center.http.on("POST", "oauth2.googleapis.com/revoke", (200, {}))
    center.disconnect("w1", account, "u")
    assert center.get("w1", other["id"])["status"] == "cancelled"
    assert center.accounts("w1") == []


def test_expired_sign_in_marks_the_account_for_reconnection(center):
    account = _connect(center)
    name = f"oauth:{account}"
    token = json.loads(center.vault.get(name))
    center.vault.set(name, json.dumps({**token, "expires_at": 1}))
    center.http.on("POST", "oauth2.googleapis.com/token", (400, {"error": "invalid"}))
    post = _post(center, account)
    center.send("w1", post["id"], "u")
    center.process_next()
    assert center.accounts("w1")[0]["status"] == "needs_reconnect"


def test_tiktok_inbox_is_delivered_but_not_called_published(center):
    ok = {"error": {"code": "ok"}}
    http = center.http
    http.on("POST", "/oauth/token/", (200, {"access_token": "T", "open_id": "o"}))
    http.on(
        "GET",
        "/user/info/",
        (200, {"data": {"user": {"open_id": "o", "display_name": "Me"}}, **ok}),
    )
    account = _connect(center, "tiktok")
    http.on(
        "POST",
        "/inbox/video/init/",
        (200, {"data": {"publish_id": "p", "upload_url": "https://up/t"}, **ok}),
    )
    http.on("PUT", "https://up/t", (201, b""))
    http.on(
        "POST",
        "/status/fetch/",
        (200, {"data": {"status": "SEND_TO_USER_INBOX"}, **ok}),
    )
    with pytest.raises(PublishingError, match="who can see"):
        _post(center, account, options={})
    post = _post(center, account, options={"draft": True})
    center.send("w1", post["id"], "u")
    center.process_next()
    _wake(center)
    center.process_next()
    assert center.get("w1", post["id"])["status"] == "delivered"


def test_instagram_linkedin_facebook_pinterest_and_wordpress_flows(center):
    http = center.http
    http.on("POST", "/oauth/access_token", (200, {"access_token": "T"}))
    page = {
        "id": "pg",
        "name": "Page",
        "access_token": "PT",
        "instagram_business_account": {"id": "ig", "username": "w"},
    }
    http.on("GET", "/me/accounts", (200, {"data": [page]}))
    http.on("POST", "/ig/media", (200, {"id": "c1"}))
    http.on("POST", "rupload.facebook.com", (200, {"success": True}))
    http.on("GET", "/c1?fields", (200, {"status_code": "FINISHED"}))
    http.on("POST", "/ig/media_publish", (200, {"id": "media1"}))
    http.on("GET", "/media1?", (200, {"id": "media1", "permalink": "https://ig/x"}))
    size = len(VIDEO)
    http.on(
        "POST",
        "graph-video.facebook.com",
        (
            200,
            {
                "upload_session_id": "s",
                "video_id": "fb1",
                "start_offset": "0",
                "end_offset": str(size),
            },
        ),
        (200, {"start_offset": str(size), "end_offset": str(size)}),
        (200, {"success": True}),
    )
    http.on(
        "GET",
        "/fb1?",
        (200, {"status": {"video_status": "ready"}, "published": True}),
    )
    http.on("POST", "/oauth/v2/accessToken", (200, {"access_token": "T"}))
    http.on("GET", "/v2/userinfo", (200, {"sub": "7", "name": "Me"}))
    http.on(
        "POST",
        "action=initializeUpload",
        (
            200,
            {
                "value": {
                    "video": "urn:li:video:1",
                    "uploadToken": "",
                    "uploadInstructions": [
                        {
                            "uploadUrl": "https://up/li",
                            "firstByte": 0,
                            "lastByte": size - 1,
                        }
                    ],
                }
            },
        ),
    )
    http.on("PUT", "https://up/li", (200, b"", {"etag": '"e1"'}))
    http.on("POST", "action=finalizeUpload", (200, {}))
    http.on("GET", "/rest/videos/", (200, {"status": "AVAILABLE"}))
    http.on("POST", "/rest/posts", (201, {}, {"x-restli-id": "urn:li:share:1"}))
    http.on("POST", "/v5/oauth/token", (200, {"access_token": "T"}))
    http.on("GET", "/v5/boards", (200, {"items": [{"id": "b", "name": "Board"}]}))
    http.on(
        "POST",
        "/v5/media",
        (
            201,
            {
                "media_id": "9",
                "upload_url": "https://up/pin",
                "upload_parameters": {"key": "k"},
            },
        ),
    )
    http.on("POST", "https://up/pin", (204, b""))
    http.on("GET", "/v5/media/9", (200, {"status": "succeeded"}))
    http.on("POST", "/v5/pins", (201, {"id": "pin1"}))
    http.on("GET", "/wp/v2/users/me", (200, {"id": 1}))
    http.on("POST", "/wp/v2/media", (201, {"id": 5, "source_url": "https://s/v.mp4"}))
    http.on(
        "POST", "/wp/v2/posts", (201, {"id": 6, "status": "draft", "link": "https://s"})
    )
    for platform in ("instagram", "facebook", "linkedin", "pinterest"):
        center.set_app("w1", platform, "client", "secret-value", "u")
        started = center.begin_oauth("w1", "u", platform, "https://app/cb")
        query = dict(
            urllib.parse.parse_qsl(urllib.parse.urlsplit(started["url"]).query)
        )
        center.finish_oauth(query["state"], started["browser"], "code", 10)
    center.connect_credentials(
        "w1",
        "u",
        "wordpress",
        {"url": "https://s", "username": "a", "password": "b"},
        10,
    )
    center.files.put("projects/p1/cover.jpg", b"\xff\xd8\xffcover")
    for account in center.accounts("w1"):
        post = _post(center, account["id"], thumbnail_path="projects/p1/cover.jpg")
        center.send("w1", post["id"], "u")
    for _ in range(12):
        _wake(center)
        center.process_next()
    result = {item["platform"]: item for item in center.posts("w1")}
    assert {name: item["status"] for name, item in result.items()} == {
        "instagram": "published",
        "facebook": "published",
        "linkedin": "published",
        "pinterest": "published",
        "wordpress": "delivered",
    }, {name: item["error"] for name, item in result.items()}
    assert result["instagram"]["remote_url"] == "https://ig/x"
    # Page tokens, not the personal token, publish to Meta destinations.
    call = next(c for c in http.calls if "media_publish" in c[1])
    assert call[2]["Authorization"] == "Bearer PT"


def test_every_adapter_documents_limits_and_rejects_unsuitable_media():
    for adapter in ADAPTERS.values():
        data = adapter.describe()
        assert data["notes"] and data["label"]
    problems = ADAPTERS["x"].validate(
        {"size_bytes": 600 * 1024**2, "duration_ms": 200_000}, {"title": "t"}
    )
    assert len(problems) == 2


def test_transport_refuses_plain_http():
    with pytest.raises(PublishError):
        HttpTransport().request("GET", "http://example.com/")


def test_large_videos_are_streamed_and_signed_like_small_ones(tmp_path, monkeypatch):
    """A real local server checks the length, content, and signature."""
    import hashlib
    import hmac
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from wanger_academy_engine import publishing_platforms as platforms

    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            seen.update(body=body, headers=dict(self.headers))
            answer = b'{"id": "1"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    video = tmp_path / "v.mp4"
    video.write_bytes(bytes(range(256)) * 9000)
    secret = "a-long-signing-secret"
    context = platforms.PublishContext(
        token={
            "access_token": secret,
            "site": f"http://127.0.0.1:{server.server_port}/hook",
        },
        account={},
        media_path=video,
        media={"size_bytes": video.stat().st_size},
        title="پل",
        description="",
        tags=[],
        options={},
        http=platforms.HttpTransport(),
    )
    try:
        for limit in (10, 32 * 1024 * 1024):
            monkeypatch.setattr(platforms, "_IN_MEMORY", limit)
            result = platforms.ADAPTERS["webhook"].publish(context)
            assert result.status == "published"
            stamp = seen["headers"]["X-Wanger-Timestamp"].encode()
            expected = hmac.new(
                secret.encode(), stamp + b"." + seen["body"], hashlib.sha256
            ).hexdigest()
            assert seen["headers"]["X-Wanger-Signature"] == "sha256=" + expected
            assert video.read_bytes() in seen["body"]
    finally:
        server.shutdown()
        server.server_close()


def test_hosted_servers_recheck_destinations_when_publishing(monkeypatch):
    from types import SimpleNamespace

    from wanger_academy_engine.publishing_platforms import ADAPTERS, PublishError

    monkeypatch.setenv("WANGER_PUBLIC_ORIGIN", "https://studio.example.com")
    context = SimpleNamespace(
        token={"site": "https://127.0.0.1/hook", "access_token": "x"},
        checkpoint={},
        title="t",
        description="",
        tags=[],
        options={},
    )
    for platform in ("wordpress", "webhook"):
        with pytest.raises(PublishError, match="not a public"):
            ADAPTERS[platform].publish(context)


def test_x_counts_emoji_double_and_persian_single():
    from types import SimpleNamespace

    from wanger_academy_engine.publishing_platforms import ADAPTERS, x_length

    assert x_length("پل") == 2 and x_length("🌉") == 2
    context = SimpleNamespace(description="🌉" * 200, title="", tags=[])
    assert x_length(ADAPTERS["x"]._text(context)) <= 280


def _x(center):
    http = center.http
    http.on(
        "POST",
        "api.x.com/2/oauth2/token",
        (200, {"access_token": "A1", "refresh_token": "R1", "expires_in": 7200}),
    )
    http.on(
        "GET", "/2/users/me", (200, {"data": {"id": "42", "username": "wanger_test"}})
    )
    http.on("POST", "/media/upload/initialize", (200, {"data": {"id": "m1"}}))
    http.on("POST", "/media/upload/m1/append", (200, {}))
    http.on("POST", "/media/upload/m1/finalize", (200, {}))
    http.on(
        "GET",
        "command=STATUS&media_id=m1",
        (200, {"data": {"processing_info": {"state": "in_progress"}}}),
        (200, {"data": {"processing_info": {"state": "succeeded"}}}),
    )
    http.on("POST", "/2/tweets", (201, {"data": {"id": "777"}}))
    return _connect(center, "x")


def test_x_uploads_in_parts_waits_and_then_posts_once(center):
    """Simulated platform: scripted answers in the documented shape."""
    account = _x(center)
    post = _post(center, account)
    center.send("w1", post["id"], "u")
    center.process_next()
    done = center.get("w1", post["id"])
    assert (done["status"], done["remote_id"]) == ("published", "777"), done["error"]
    assert done["remote_url"] == "https://x.com/i/status/777"
    assert center.http.count("/2/tweets") == 1
    sent = next(c for c in center.http.calls if c[1].endswith("/2/tweets"))
    assert json.loads(sent[3])["media"] == {"media_ids": ["m1"]}
    parts = [c for c in center.http.calls if c[1].endswith("/append")]
    assert VIDEO in b"".join(call[3] for call in parts)


def test_one_time_refresh_tokens_are_renewed_by_one_caller_only(center):
    from concurrent.futures import ThreadPoolExecutor

    account_id = _x(center)
    name = f"oauth:{account_id}"
    token = json.loads(center.vault.get(name))
    center.vault.set(name, json.dumps({**token, "expires_at": 1}))
    center.http.on(
        "POST",
        "api.x.com/2/oauth2/token",
        (200, {"access_token": "A2", "refresh_token": "R2", "expires_in": 7200}),
        (400, {"error": "invalid_grant"}),
    )
    before = center.http.count("oauth2/token")
    account = center._account("w1", account_id)
    with ThreadPoolExecutor(4) as pool:
        tokens = list(pool.map(lambda _n: center._token(account), range(4)))
    assert {item["access_token"] for item in tokens} == {"A2"}
    assert center.http.count("oauth2/token") == before + 1
    assert json.loads(center.vault.get(name))["refresh_token"] == "R2"


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        ((200, {"id": "9", "url": "https://site/9"}), "published"),
        ((200, {}), "failed"),
        ((401, {"message": "bad signature"}), "failed"),
    ],
)
def test_signed_webhook_reports_what_the_endpoint_confirmed(center, answer, status):
    center.http.on("POST", "https://hook.example.com/in", answer)
    center.connect_credentials(
        "w1",
        "u",
        "webhook",
        {"url": "https://hook.example.com/in", "password": "a-long-signing-secret"},
        10,
    )
    post = _post(center, center.accounts("w1")[0]["id"])
    center.send("w1", post["id"], "u")
    center.process_next()
    done = center.get("w1", post["id"])
    assert done["status"] == status
    call = next(c for c in center.http.calls if c[1] == "https://hook.example.com/in")
    assert call[2]["Idempotency-Key"]
    assert b"a-long-signing-secret" not in call[3]
    if status == "failed":
        _wake(center)
        center.process_next()
        assert center.http.count("hook.example.com") == 1  # Never sent twice by itself.
