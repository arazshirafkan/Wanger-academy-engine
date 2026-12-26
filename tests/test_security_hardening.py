"""Negative tests for isolation, uploads, passwords, and first-run ownership."""

import os
import socket
import sqlite3
import struct
import sys
import threading
import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from test_web_studio_flow import (  # noqa: F401
    ORIGIN,
    PASSWORD,
    PNG,
    bootstrap,
    call,
    client,
    new_project,
)

from wanger_academy_engine.infrastructure import IdentityStore, JobQueue, JobWorker
from wanger_academy_engine.upload_scanner import (
    MalwareDetectedError,
    ScannerUnavailableError,
    UploadScanner,
)
from wanger_academy_engine.web import _canonical_path, create_app


@pytest.fixture
def outsider(client, monkeypatch):  # noqa: F811
    bootstrap(client)
    monkeypatch.setenv("WANGER_ALLOW_SIGNUP", "1")
    other = TestClient(client.app, headers=ORIGIN)
    call(
        other,
        "POST",
        "/api/auth/signup",
        {"email": "second@example.com", "password": PASSWORD},
    )
    return other


def test_managed_files_have_one_spelling_and_stay_in_their_workspace(
    client,  # noqa: F811
    outsider,
):
    project = new_project(client)
    path = f"projects/{project}/media/private.txt"
    assert client.put(f"/api/files/{path}", content=b"private").status_code == 200
    spellings = [
        path,
        "%2E/" + path,
        "%2E%2F" + path,
        path.replace("projects/", "projects/%2E/"),
        path.replace("/", "%5C"),
        path.replace("projects", "PROJECTS"),
        path.replace("projects", "projects%20"),
        path + "%00",
        "%3F/" + path,
    ]
    for spelling in spellings:
        response = outsider.get("/api/files/" + spelling)
        assert response.status_code in {400, 404}, spelling
        assert b"private" not in response.content
    # Ordinary accounts cannot place files outside a project, least of all plans.
    for target in ("loose.txt", ".render-manifests/x.json", ".timeline-jobs/x.json"):
        assert outsider.put(f"/api/files/{target}", content=b"{}").status_code == 404
        assert client.put(f"/api/files/.{target}", content=b"{}").status_code == 404
    assert (
        client.put(
            f"/api/files/projects/{project}/renders/fake.mp4", content=b"x"
        ).status_code
        == 403
    )


def test_forged_render_plans_and_foreign_assets_are_refused(
    client,  # noqa: F811
    outsider,
):
    victim, own = new_project(client), new_project(outsider, "Mine")
    client.put(f"/api/files/projects/{victim}/media/a.png", content=PNG)
    forged = f"projects/{own}/media/plan.json"
    outsider.put(
        f"/api/files/{forged}",
        json={"project_id": own, "duration_ms": 1000, "output_path": "/tmp/x.mp4"},
    )
    call(outsider, "POST", "/api/render/jobs", {"manifest_path": forged}, status=404)
    for stolen in (
        f"projects/{victim}/media/a.png",
        f"projects/{own}/../{victim}/media/a.png",
    ):
        call(
            outsider,
            "POST",
            f"/api/projects/{own}/assets",
            {"title": "x", "asset_type": "image", "storage_path": stolen},
            status=400,
        )


def test_canonical_path_rules():
    assert _canonical_path("projects/a/پل معلق.png")
    for value in ("", "/a", "a//b", "./a", "a/..", "a\\b", "c:x", "a./b", "a /b"):
        assert not _canonical_path(value), value


def test_public_installation_needs_the_setup_code(tmp_path, monkeypatch):
    monkeypatch.setenv("WANGER_PUBLIC_ORIGIN", "https://studio.example.com")
    app = create_app(tmp_path / "p.db")
    account = {"email": "owner@example.com", "password": PASSWORD}
    with TestClient(
        app,
        base_url="https://studio.example.com",
        headers={"origin": "https://studio.example.com"},
    ) as session:
        assert call(session, "GET", "/api/auth/bootstrap/status")["code_required"]
        call(session, "POST", "/api/auth/bootstrap", account, status=403)
        account["setup_code"] = app.state.setup_code
        call(session, "POST", "/api/auth/bootstrap", account, status=201)


def test_older_password_hashes_still_work_and_are_strengthened(tmp_path):
    store = IdentityStore(tmp_path / "i.sqlite3")
    owner = store.create_account("owner@example.com", PASSWORD)
    from wanger_academy_engine.infrastructure import (
        AuthenticationError,
        _password_digest,
    )

    legacy = _password_digest(PASSWORD, b"s" * 16, parallelism=1)
    with sqlite3.connect(store.path) as db:
        db.execute(
            "UPDATE accounts SET password_salt=?,password_hash=?", (b"s" * 16, legacy)
        )
    db.close()
    with pytest.raises(AuthenticationError):
        store.authenticate("owner@example.com", "not the password")
    assert store.authenticate("owner@example.com", PASSWORD) == owner
    with sqlite3.connect(store.path) as db:
        stored = db.execute("SELECT password_hash FROM accounts").fetchone()[0]
    db.close()
    assert stored.startswith(b"v2:") and stored != legacy
    assert store.authenticate("owner@example.com", PASSWORD) == owner


def _clamd(answer):
    """A loopback server that speaks the clamd INSTREAM protocol."""
    server = socket.create_server(("127.0.0.1", 0))

    def serve():
        while True:
            try:
                connection, _ = server.accept()
            except OSError:
                return
            with connection, connection.makefile("rb") as stream:
                command = b""
                while not command.endswith(b"\0"):
                    command += stream.read(1)
                if command == b"zPING\0":
                    connection.sendall(b"PONG\0")
                    continue
                content = b""
                while size := struct.unpack("!I", stream.read(4))[0]:
                    content += stream.read(size)
                connection.sendall(answer(content))

    threading.Thread(target=serve, daemon=True).start()
    return f"clamd://127.0.0.1:{server.getsockname()[1]}"


def test_clamd_protocol_blocks_threats_and_fails_closed(tmp_path):
    file = tmp_path / "a.bin"
    target = _clamd(
        lambda content: (
            b"stream: Test.Threat FOUND\0" if b"EVIL" in content else b"stream: OK\0"
        )
    )
    scanner = UploadScanner(target)
    assert scanner.status()["working"]
    file.write_bytes(b"fine" * 200_000)
    assert scanner.check(file) is True
    file.write_bytes(b"xEVILx")
    with pytest.raises(MalwareDetectedError):
        scanner.check(file)
    with socket.create_server(("127.0.0.1", 0)) as closed:
        target = f"clamd://127.0.0.1:{closed.getsockname()[1]}"
    scanner = UploadScanner(target)
    with pytest.raises(ScannerUnavailableError):
        scanner.check(file)
    assert not scanner.status()["working"]
    assert UploadScanner(target, allow_on_failure=True).check(file) is False
    assert UploadScanner("").status() == {
        "configured": False,
        "working": False,
        "on_failure": None,
    }


def test_scanner_command_guards_every_upload_route(tmp_path, monkeypatch):
    script = tmp_path / "scan.py"
    script.write_text(
        "import sys; data = open(sys.argv[-1], 'rb').read()\n"
        "sys.exit(1 if b'EVIL' in data else 3 if b'BROKEN' in data else 0)\n"
    )
    monkeypatch.setenv("WANGER_UPLOAD_SCANNER", f'"{sys.executable}" "{script}"')
    monkeypatch.setenv("WANGER_DEFAULT_PLAN", "studio")
    with TestClient(create_app(tmp_path / "s.db"), headers=ORIGIN) as session:
        bootstrap(session)
        project = new_project(session)
        base = f"/api/projects/{project}"
        media = {"filename": "a.png", "own_work": True}
        targets = (
            ("POST", base + "/media", media, PNG),
            ("POST", base + "/documents/files", {"filename": "a.txt"}, b"text "),
            ("PUT", f"/api/files/projects/{project}/a.txt", {}, b"text "),
        )
        headers = {"content-type": "text/plain"}
        for method, url, params, content in targets:
            for extra, status in ((b"EVIL", 422), (b"BROKEN", 503), (b"", 0)):
                response = session.request(
                    method, url, params=params, content=content + extra, headers=headers
                )
                if status:
                    assert response.status_code == status, (url, response.text)
                else:
                    assert response.status_code < 300, (url, response.text)
        root = session.app.state.file_store.root
        assert list((root / ".incoming").iterdir()) == []


def test_interrupted_render_is_noticed_quickly_and_returns_its_quota(tmp_path):
    queue = JobQueue(tmp_path / "r.sqlite3")
    queue.enqueue("render", {"n": 1}, max_attempts=1)
    queue.claim("crashed-worker", queue_name="render", lease_seconds=10)
    with sqlite3.connect(queue.path) as db:
        db.execute("UPDATE jobs SET lease_until=?", (time.time() - 1,))
    db.close()
    released = []
    worker = JobWorker(
        queue, {"render": lambda _p: None}, on_terminal_failure=released.append
    )
    worker.run_once(queue_name="render")
    worker.run_once(queue_name="render")
    assert released == [{"n": 1}]
    job = queue.recent()[0]
    assert job["status"] == "failed" and "stopped" in job["last_error"]


def test_long_job_keeps_its_lease(tmp_path, monkeypatch):
    queue = JobQueue(tmp_path / "r.sqlite3")
    job = queue.enqueue("render", {})
    seen = []
    original = queue.renew
    monkeypatch.setattr(
        queue, "renew", lambda *a: seen.append(a) or original(*a), raising=True
    )

    def slow(_payload):
        deadline = time.monotonic() + 15
        while not seen and time.monotonic() < deadline:
            time.sleep(0.05)

    JobWorker(queue, {"render": slow}).run_once(queue_name="render", lease_seconds=10)
    assert seen and queue.get(job)["status"] == "done"


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_streamed_uploads_are_private(client):  # noqa: F811
    bootstrap(client)
    project = new_project(client)
    client.post(
        f"/api/projects/{project}/media", params={"filename": "a.png"}, content=PNG
    )
    root = client.app.state.file_store.root
    stored = next((root / "projects" / project / "media").iterdir())
    assert stored.stat().st_mode & 0o777 == 0o600 and stored.read_bytes() == PNG
