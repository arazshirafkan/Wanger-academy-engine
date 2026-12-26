"""Full browser-API production flow from a fresh account to a finished package."""

import base64
import io
import json
import re
import shutil
import subprocess
import zipfile

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from test_platform_services import model_server  # noqa: F401

from wanger_academy_engine.job_runtime import build_media_worker
from wanger_academy_engine.web import create_app

ORIGIN = {"origin": "http://testserver"}
PASSWORD = "correct horse battery"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9"
    "awAAAABJRU5ErkJggg=="
)
SECTION = (
    "A bridge deck carries traffic and passes its load to the girders below. "
    "The girders bend slightly and send the load to the piers. "
    "Each pier leads the force into the foundation and the ground."
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet

    monkeypatch.setenv("WANGER_SECRETS_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("WANGER_PUBLIC_ORIGIN", raising=False)
    monkeypatch.setenv("WANGER_DEFAULT_PLAN", "studio")
    app = create_app(tmp_path / "studio.sqlite3")
    with TestClient(app, headers=ORIGIN) as session:
        session.database = tmp_path / "studio.sqlite3"
        yield session


def call(client, method, url, body=None, status=None, **kwargs):
    response = client.request(method, url, json=body, **kwargs)
    if status is None:
        assert response.status_code < 300, (url, response.status_code, response.text)
    else:
        assert response.status_code == status, (url, response.text)
    return response.json() if response.content and status in {None, 201} else response


def bootstrap(client, email="owner@example.com"):
    return call(
        client,
        "POST",
        "/api/auth/bootstrap",
        {"email": email, "password": PASSWORD},
    )


def new_project(client, title="Bridges"):
    return call(
        client,
        "POST",
        "/api/projects",
        {"title": title, "topic": "Bridges", "languages": ["en"]},
    )["id"]


def approved_script(client, project):
    base = f"/api/projects/{project}"
    source = call(
        client,
        "POST",
        base + "/research/sources",
        {
            "title": "Bridge Engineering Handbook",
            "type": "book",
            "isbn": "978-0-306-40615-7",
            "reliability": "high",
            "rationale": "Reviewed reference work",
        },
    )["id"]
    claim = call(
        client,
        "POST",
        base + "/research/claims",
        {"statement": "Piers transfer load to the ground."},
    )["id"]
    call(
        client,
        "POST",
        f"{base}/research/claims/{claim}/evidence",
        {
            "source_id": source,
            "relationship": "supports",
            "location": "p. 12",
            "excerpt": "Piers transfer the load to the ground.",
        },
    )
    research = call(client, "GET", base + "/research")
    assert research["coverage"]["percent"] == 100
    plan = call(
        client,
        "POST",
        base + "/plans",
        {
            "title": "How bridges stand",
            "audience_profile": "Students",
            "prior_knowledge": "Basic physics",
            "scope_in": "Beam bridges",
            "scope_out": "Suspension bridges",
            "language": "en",
            "target_duration_minutes": 2,
        },
    )["id"]
    call(client, "POST", f"/api/plans/{plan}/objectives", {"statement": "Follow load"})
    chapter = call(
        client,
        "POST",
        f"/api/plans/{plan}/chapters",
        {"title": "The load path", "summary": "Deck to ground", "minutes": 2},
    )["id"]
    call(
        client,
        "POST",
        f"/api/plans/{plan}/chapters/{chapter}/claims",
        {"claim_id": claim},
    )
    for status in ("in_review", "approved"):
        call(client, "PATCH", f"/api/plans/{plan}/status", {"status": status})
    script = call(client, "POST", base + "/scripts", {"plan_id": plan})
    script = call(client, "GET", base + "/scripts")[0]
    document = call(client, "GET", f"/api/documents/{script['document_id']}")
    for section in document["sections"]:
        call(client, "PATCH", f"/api/sections/{section['id']}", {"body": SECTION})
    return script


def approve_script(client, project, script):
    for status in ("in_review", "approved"):
        call(
            client,
            "PATCH",
            f"/api/projects/{project}/scripts/{script['id']}",
            {"status": status, "note": "Checked"},
        )


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="FFmpeg is required",
)
@pytest.mark.skipif(not shutil.which("espeak-ng"), reason="eSpeak NG is required")
def test_fresh_account_produces_edits_and_packages_a_real_video(client):
    bootstrap(client)
    project = new_project(client)
    base = f"/api/projects/{project}"
    script = approved_script(client, project)
    approve_script(client, project, script)

    # Narration with a reviewed respelling, pitch, and pauses.
    word = call(
        client,
        "POST",
        base + "/pronunciations",
        {"language": "en", "term": "piers", "pronunciation": "peers"},
    )["id"]
    call(client, "POST", f"{base}/pronunciations/{word}/approvals", {"note": "ok"})
    revision = call(
        client, "POST", f"/api/documents/{script['document_id']}/revisions", {}
    )["id"]
    track = call(client, "POST", base + "/narration", {"revision_id": revision})["id"]
    entries = call(client, "GET", f"/api/narration/{track}/pronunciations")["entries"]
    if entries and not entries[0]["reviewed"]:
        call(
            client,
            "POST",
            f"/api/narration/{track}/pronunciations/{word}/approvals",
            {"note": "ok"},
        )
    voices = call(client, "GET", f"/api/narration/{track}/voices")["voices"]
    audio = call(
        client,
        "POST",
        f"/api/narration/{track}/synthesize",
        {"voice": voices[0]["id"], "speed": 1.1, "pitch": 5, "pause_ms": 300},
    )
    # Generated timing stays blocked until a person confirms every segment.
    for item in call(client, "GET", f"/api/narration/{track}")["segments"]:
        call(
            client,
            "PATCH",
            f"/api/narration/{track}/segments/{item['id']}/timing",
            {"start_ms": item["start_ms"], "end_ms": item["end_ms"], "note": "Heard"},
        )
    narration = call(client, "GET", f"/api/narration/{track}")
    assert not [i for i in narration["readiness"] if i["severity"] == "blocker"]
    for status in ("in_review", "approved"):
        call(client, "PATCH", f"/api/narration/{track}/status", {"status": status})
    audio_id = narration["audio"]["asset_id"]
    call(
        client,
        "PATCH",
        f"/api/assets/{audio_id}/rights",
        {"status": "cleared", "note": "Generated locally"},
    )
    assert audio

    # Storyboard scenes come from the approved script; cards fill missing media.
    board = call(
        client, "POST", base + "/storyboards", {"script_id": script["id"], "title": "B"}
    )["id"]
    made = call(client, "POST", f"/api/storyboards/{board}/generate")
    assert made["created"] >= 1
    assert call(client, "POST", f"/api/storyboards/{board}/cards")["created"]

    # Import into the editor, change it, and export through the real worker.
    edit = call(
        client,
        "POST",
        base + "/timelines",
        {
            "title": "Main edit",
            "format": "landscape_fhd",
            "language": "en",
            "storyboard_id": board,
            "narration_track_id": track,
            "audio_asset_id": audio_id,
        },
    )
    document = edit["document"]
    titles = next(item for item in document["tracks"] if item["id"] == "titles")
    titles["clips"].append(
        {
            "id": "t1",
            "text": "Load path",
            "start_ms": 0,
            "duration_ms": 1500,
            "animation": "fade",
            "x": 0.5,
            "y": 0.2,
            "size": 0.06,
            "color": "#ffffff",
        }
    )
    url = f"{base}/timelines/{edit['id']}"
    saved = call(
        client, "PUT", url, {"expected_version": edit["version"], "document": document}
    )
    stale = {"expected_version": edit["version"], "document": document}
    call(client, "PUT", url, stale, status=409)
    job = call(client, "POST", url + "/export", {"quality": "draft"})
    assert build_media_worker(client.database).run_once(
        queue_name="render", lease_seconds=600
    )
    jobs = call(client, "GET", "/api/render/jobs")["jobs"]
    assert jobs[0]["status"] == "done", jobs[0]
    renders = call(client, "GET", base + "/renders")["renders"]
    assert [item["path"] for item in renders] == [job["output_path"]]
    assert saved["version"] == edit["version"] + 1

    video = client.get(f"/api/render/preview/{job['output_path']}")
    assert video.status_code == 200
    path = client.app.state.file_store.root / job["output_path"]
    streams = json.loads(
        subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                path,
            ],
            check=True,
            capture_output=True,
        ).stdout
    )
    kinds = {item["codec_type"]: item for item in streams["streams"]}
    assert set(kinds) == {"video", "audio", "subtitle"}
    expected = narration["segments"][-1]["end_ms"] / 1000
    assert float(kinds["video"]["duration"]) == pytest.approx(expected, abs=0.2)
    assert float(kinds["audio"]["duration"]) == pytest.approx(expected, abs=0.2)

    # Repurposing: clip, thumbnail, drafts, and website package.
    found = call(
        client,
        "GET",
        base + "/renders/highlights",
        params={"path": job["output_path"]},
    )
    assert "highlights" in found
    call(
        client,
        "POST",
        base + "/clips",
        {
            "render_path": job["output_path"],
            "start_ms": 0,
            "end_ms": 4000,
            "title": "Short",
        },
    )
    thumbnail = call(
        client,
        "POST",
        base + "/thumbnails",
        {"render_path": job["output_path"], "at_ms": 1000, "text": "Bridges"},
    )["id"]
    draft = call(
        client, "POST", base + "/drafts", {"kind": "blog", "script_id": script["id"]}
    )
    package = {
        "render_path": job["output_path"],
        "draft_id": draft["id"],
        "title": "Bridges",
        "thumbnail_asset_id": thumbnail,
    }
    call(client, "POST", base + "/website-package", package, status=409)
    call(client, "POST", f"{base}/drafts/{draft['id']}/approvals")
    archive = client.post(base + "/website-package", json=package)
    assert archive.status_code == 200, archive.text
    with zipfile.ZipFile(io.BytesIO(archive.content)) as bundle:
        assert any(name.endswith("index.html") for name in bundle.namelist())

    # Publishing to a user's own endpoint; only the remote server is simulated.
    center = client.app.state.publishing_center
    from test_publishing_center import FakeHttp

    center.http = FakeHttp()
    center.http.on(
        "POST", "hooks.example.com", (200, {"id": "v1", "url": "https://example.com/v"})
    )
    center.http.on("GET", "hooks.example.com", (200, {}))
    call(
        client,
        "POST",
        "/api/publishing/platforms/webhook/credentials",
        {"url": "https://hooks.example.com/video", "password": "shared-secret-value"},
    )
    account_id = call(client, "GET", "/api/publishing")["accounts"][0]["id"]
    post = call(
        client,
        "POST",
        "/api/publishing/posts",
        {
            "project_id": project,
            "account_id": account_id,
            "media_path": job["output_path"],
            "title": "Bridges",
            "include_captions": True,
        },
    )
    sent = f"/api/publishing/posts/{post['id']}/send"
    call(client, "POST", sent, {}, status=409)
    call(client, "POST", f"/api/publishing/posts/{post['id']}/approvals")
    call(client, "POST", sent, {})
    assert center.process_next()
    final = call(client, "GET", "/api/publishing/posts")["posts"][0]
    assert final["status"] == "published", final
    overview = call(client, "GET", "/api/publishing")
    assert "shared-secret-value" not in json.dumps(overview)


def test_new_routes_respect_projects_roles_and_workspaces(client, monkeypatch):
    bootstrap(client)
    project, other = new_project(client), new_project(client, "Other")
    script = approved_script(client, project)
    base = f"/api/projects/{project}"
    # An upload, not a generated card: this test must also run without FFmpeg.
    uploaded = client.post(
        base + "/media", params={"filename": "a.png", "own_work": True}, content=PNG
    )
    assert uploaded.status_code == 201, uploaded.text
    asset = uploaded.json()["id"]
    content = client.get(f"{base}/media/{asset}/content")
    assert content.headers["content-type"] == "image/png"
    assert "script-src" not in content.headers["content-security-policy"]
    assert content.headers["x-content-type-options"] == "nosniff"

    # A resource never leaks through another project's address.
    wrong = f"/api/projects/{other}"
    for method, url, body in (
        ("GET", f"{wrong}/media/{asset}/content", None),
        ("GET", f"{wrong}/scripts/{script['id']}/ai-review", None),
        ("POST", f"{wrong}/scripts/{script['id']}/generate", {}),
        ("POST", f"{wrong}/drafts", {"kind": "blog", "script_id": script["id"]}),
        (
            "GET",
            f"{wrong}/renders/download?path=projects/{project}/renders/a.mp4",
            None,
        ),
    ):
        call(client, method, url, body, status=404)
    timeline = call(client, "POST", base + "/timelines", {"title": "T"})["id"]
    call(client, "GET", f"{wrong}/timelines/{timeline}", status=404)

    # A second person in another workspace sees none of it.
    monkeypatch.setenv("WANGER_ALLOW_SIGNUP", "1")
    outsider = TestClient(client.app, headers=ORIGIN)
    account = {"email": "second@example.com", "password": PASSWORD}
    call(outsider, "POST", "/api/auth/signup", account)
    for url in ("/research", "/media", "/timelines", "/drafts", "/renders"):
        call(outsider, "GET", base + url, status=404)
    assert call(outsider, "GET", "/api/research/sources") == []
    assert call(outsider, "GET", "/api/publishing/posts")["posts"] == []
    call(outsider, "GET", "/api/admin/workspaces", status=403)
    call(outsider, "GET", "/api/admin/backups", status=403)


def test_every_resource_route_is_closed_to_other_workspaces(client, monkeypatch):
    """Call each route that takes a resource id with the owner's real ids."""
    bootstrap(client)
    project = new_project(client)
    script = approved_script(client, project)
    approve_script(client, project, script)
    base = f"/api/projects/{project}"
    document = call(client, "GET", f"/api/documents/{script['document_id']}")
    revision = call(
        client,
        "POST",
        f"/api/documents/{script['document_id']}/revisions",
        {"change_note": "one"},
    )
    storyboard = call(
        client,
        "POST",
        base + "/storyboards",
        {"script_id": script["id"], "title": "Board"},
    )
    ids = {
        "project_id": project,
        "plan_id": script["plan_id"],
        "script_id": script["id"],
        "document_id": script["document_id"],
        "section_id": document["sections"][0]["id"],
        "revision_id": revision["id"],
        "storyboard_id": storyboard["id"],
        "timeline_id": call(client, "POST", base + "/timelines", {"title": "T"})["id"],
    }
    monkeypatch.setenv("WANGER_ALLOW_SIGNUP", "1")
    outsider = TestClient(client.app, headers=ORIGIN)
    account = {"email": "second@example.com", "password": PASSWORD}
    call(outsider, "POST", "/api/auth/signup", account)
    unknown = "00000000-0000-4000-8000-000000000000"
    checked = 0
    for path, operations in client.app.openapi()["paths"].items():
        names = re.findall(r"{(\w+)}", path)
        if not names or names[0] not in ids:
            continue
        url = path
        for name in names:
            url = url.replace("{" + name + "}", ids.get(name, unknown))
        for method in operations:
            response = outsider.request(method.upper(), url, json={})
            assert response.status_code in {403, 404}, (method, path, response.text)
            checked += 1
    assert checked > 80


def test_script_citations_references_and_revisions(client):
    bootstrap(client)
    project = new_project(client)
    script = approved_script(client, project)
    document = call(client, "GET", f"/api/documents/{script['document_id']}")
    base = f"/api/projects/{project}"
    claim = call(client, "GET", base + "/research")["claims"][0]["id"]
    section = document["sections"][0]
    citation = {"claim_id": claim, "locator": "p. 12"}
    url = f"/api/sections/{section['id']}/citations"
    document_url = f"/api/documents/{script['document_id']}"
    call(client, "POST", url, citation, status=201)
    cited = call(client, "GET", document_url)["sections"][0]["citations"]
    added = next(item for item in cited if item["locator"] == "p. 12")
    call(client, "DELETE", f"{url}/{added['id']}", status=204)
    left = call(client, "GET", document_url)["sections"][0]["citations"]
    assert left == section["citations"]
    references = call(client, "GET", document_url + "/references")
    assert references["sources"][0]["title"] == "Bridge Engineering Handbook"
    revisions = f"/api/documents/{script['document_id']}/revisions"
    first = call(client, "POST", revisions, {"change_note": "one"})
    second = call(client, "POST", revisions, {"change_note": "two"})
    shown = call(client, "GET", f"/api/revisions/{second['id']}")
    assert (
        shown["number"]
        == call(client, "GET", f"/api/revisions/{first['id']}")["number"] + 1
    )
    assert [item["title"] for item in shown["sections"]] == [
        item["title"] for item in document["sections"]
    ]
    missing = "00000000-0000-4000-8000-000000000000"
    call(client, "GET", f"/api/revisions/{missing}", status=404)
    approve_script(client, project, script)
    # Any change to an approved script sends it back to draft for a new review.
    call(client, "POST", url, citation, status=201)
    assert call(client, "GET", f"/api/projects/{project}/scripts")[0]["status"] == (
        "draft"
    )


def test_accounts_recovery_plans_and_system_pages(client):
    bootstrap(client)
    assert call(client, "GET", "/api/auth/options") == {
        "signup": False,
        "email": False,
    }
    account = {"email": "x@example.com", "password": PASSWORD}
    call(client, "POST", "/api/auth/signup", account, status=403)
    changed = {"current_password": PASSWORD, "new_password": "a new long password"}
    call(client, "POST", "/api/auth/password", changed)
    me = call(client, "GET", "/api/auth/me")

    link = call(client, "POST", f"/api/admin/users/{me['user_id']}/recovery-link")
    token = link["path"].split("=", 1)[1]
    fresh = TestClient(client.app, headers=ORIGIN)
    reset = {"token": token, "new_password": "yet another password"}
    call(fresh, "POST", "/api/auth/reset", reset)
    call(fresh, "POST", "/api/auth/reset", reset, status=400)
    call(client, "GET", "/api/auth/me", status=401)
    call(
        client,
        "POST",
        "/api/auth/login",
        {"email": "owner@example.com", "password": "yet another password"},
    )

    workspace = call(client, "GET", "/api/admin/workspaces")["workspaces"][0]
    plan = f"/api/admin/workspaces/{workspace['workspace_id']}/plan"
    result = call(client, "PUT", plan, {"plan_id": "free", "status": "active"})
    assert result["plan_id"] == "free"
    project = new_project(client)
    clip = {"render_path": "a", "start_ms": 0, "end_ms": 2000}
    call(client, "POST", f"/api/projects/{project}/clips", clip, status=402)
    status = call(client, "GET", "/api/system/status")
    assert status["secure_storage"] is True and status["worker_running"] is False
    created = call(client, "POST", "/api/admin/backups")
    backup = client.get("/api/admin/backups/" + created["name"])
    with zipfile.ZipFile(io.BytesIO(backup.content)) as bundle:
        assert bundle.testzip() is None


def test_ai_drafts_a_script_through_a_local_model_and_waits_for_review(
    client,
    monkeypatch,
    model_server,  # noqa: F811
):
    url, seen = model_server
    monkeypatch.setenv("WANGER_AI_BASE_URL", url)
    bootstrap(client)
    project = new_project(client)
    script = approved_script(client, project)
    base = f"/api/projects/{project}"
    generate = f"{base}/scripts/{script['id']}/generate"
    call(client, "POST", generate, {"overwrite": True}, status=422)
    call(
        client,
        "PUT",
        base + "/ai/provider",
        {"provider_id": "local", "model_id": "tiny", "base_url": url},
    )
    check = call(client, "POST", base + "/ai/check")
    assert check["ok"] and check["model_available"]
    task = {"task": "rewrite", "text": "Hello", "language": "en"}
    answer = call(client, "POST", base + "/ai/tasks", task)
    assert answer["text"] == "A draft" and "Check every fact" in answer["notice"]

    call(client, "POST", generate, {}, status=409)
    result = call(client, "POST", generate, {"overwrite": True})
    assert result["generations"][0]["pending"] == result["sections"] == len(seen) - 1
    review = f"{base}/scripts/{script['id']}/ai-review"
    states = call(client, "GET", review)["sections"]
    assert set(states.values()) == {"pending"}
    call(
        client,
        "PATCH",
        f"{base}/scripts/{script['id']}",
        {"status": "in_review", "note": "x"},
    )
    for section in states:
        call(
            client,
            "POST",
            f"{review}/{section}/approvals",
            {"decision": "accepted", "note": "Checked"},
        )
    assert set(call(client, "GET", review)["sections"].values()) == {"accepted"}


def test_oauth_callback_requires_the_browser_that_started_it(client):
    bootstrap(client)
    app = "/api/publishing/platforms/youtube/app"
    call(client, "PUT", app, {"client_id": "id", "client_secret": "secret-value"})
    started = call(client, "POST", "/api/publishing/platforms/youtube/connect")
    state = started["url"].split("state=")[1].split("&")[0]
    assert "secret-value" not in started["url"]

    stranger = TestClient(client.app, follow_redirects=False)
    answer = stranger.get(
        "/api/publishing/oauth/callback", params={"state": state, "code": "c"}
    )
    assert answer.status_code == 303
    assert "connect_error" in answer.headers["location"]
    assert call(client, "GET", "/api/publishing")["accounts"] == []
