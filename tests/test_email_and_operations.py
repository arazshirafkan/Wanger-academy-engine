"""Email, recovery, verification, monitoring, and honest status reports."""

import email
import json
import re
import socketserver
import threading
from email import policy

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from test_web_studio_flow import ORIGIN, PASSWORD, bootstrap, call, new_project

from wanger_academy_engine.email_delivery import (
    EmailError,
    FileBackend,
    Mailer,
    SMTPBackend,
)
from wanger_academy_engine.infrastructure import configure_logging
from wanger_academy_engine.web import create_app

NEW = "another safe password"


class _SMTPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 test\r\n")
        data = False
        lines = []
        for raw in self.rfile:
            line = raw.decode().rstrip("\r\n")
            if data:
                if line == ".":
                    data = False
                    self.server.messages.append("\r\n".join(lines))
                    self.wfile.write(b"250 ok\r\n")
                else:
                    lines.append(line)
            elif line.upper().startswith("RCPT") and self.server.refuse:
                self.wfile.write(b"550 no such user\r\n")
            elif line.upper() == "DATA":
                data = True
                self.wfile.write(b"354 go\r\n")
            elif line.upper() == "QUIT":
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"250 ok\r\n")


@pytest.fixture
def smtp_server():
    """A loopback test server; it proves the protocol, not real delivery."""
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _SMTPHandler)
    server.daemon_threads = True
    server.messages, server.refuse = [], False
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def mail_app(tmp_path, monkeypatch):
    monkeypatch.setenv("WANGER_EMAIL", "file")
    monkeypatch.setenv("WANGER_ALLOW_SIGNUP", "1")
    app = create_app(tmp_path / "w.db")
    with TestClient(app, headers=ORIGIN) as client:
        bootstrap(client)
        yield client


def outbox(client):
    client.app.state.mailer.wait()
    return [
        email.message_from_bytes(path.read_bytes(), policy=policy.default)
        for path in sorted(client.app.state.mailer.backend.folder.glob("*.eml"))
    ]


def link_token(message, name):
    return re.search(rf"\?{name}=([\w-]+)", message.get_content())[1]


def test_smtp_sends_and_reports_refusals(smtp_server):
    url = f"smtp://127.0.0.1:{smtp_server.server_address[1]}"
    mailer = Mailer(SMTPBackend(url), "a@example.com", retry_delays=(0,))
    assert mailer.send("b@example.com", "سلام", "متن فارسی")
    mailer.wait()
    message = email.message_from_string(smtp_server.messages[0], policy=policy.default)
    assert message["Subject"] == "سلام" and "متن فارسی" in message.get_content()
    assert mailer.status()["accepted"] == 1 and mailer.status()["delivers"]
    smtp_server.refuse = True
    with pytest.raises(EmailError):
        mailer.send_now("b@example.com", "x", "y")
    assert mailer.status()["last_error"]
    with pytest.raises(EmailError):
        mailer.send_now("b@example.com\r\nBcc: c@example.com", "x", "y")


def test_remote_mail_servers_must_offer_encryption(smtp_server, monkeypatch):
    port = smtp_server.server_address[1]
    backend = SMTPBackend(f"smtp://127.0.0.1:{port}", "user", "password")
    monkeypatch.setattr("wanger_academy_engine.email_delivery._LOOPBACK", set())
    with pytest.raises(EmailError):
        Mailer(backend, "a@example.com").send_now("b@example.com", "x", "y")
    assert smtp_server.messages == []


@pytest.mark.parametrize(
    "settings",
    [
        {"WANGER_EMAIL": "pigeon"},
        {"WANGER_EMAIL": "smtp"},
        {"WANGER_EMAIL": "smtp", "WANGER_EMAIL_FROM": "a@example.com"},
        {
            "WANGER_EMAIL": "smtp",
            "WANGER_EMAIL_FROM": "a@example.com",
            "WANGER_SMTP_URL": "smtps://user:secret@mail.example",
        },
    ],
)
def test_wrong_settings_disable_email_and_say_why(tmp_path, monkeypatch, settings):
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    status = Mailer.from_environment(tmp_path).status()
    assert not status["configured"] and status["problem"]
    assert "secret" not in json.dumps(status)


def test_forgotten_password_by_email(mail_app):
    visitor = TestClient(mail_app.app, headers=ORIGIN)
    known = call(
        visitor, "POST", "/api/auth/forgot", {"email": "owner@example.com"}, status=202
    )
    unknown = call(
        visitor, "POST", "/api/auth/forgot", {"email": "no@example.com"}, status=202
    )
    assert known.json() == unknown.json()
    (message,) = outbox(mail_app)
    assert message["To"] == "owner@example.com"
    token = link_token(message, "reset")
    body = {"token": token, "new_password": NEW}
    call(visitor, "POST", "/api/auth/reset", body, status=204)
    call(visitor, "POST", "/api/auth/reset", body, status=400)
    login = {"email": "owner@example.com", "password": NEW}
    call(visitor, "POST", "/api/auth/login", login)
    # Asking again and again does not flood the mailbox.
    for _ in range(5):
        call(
            visitor,
            "POST",
            "/api/auth/forgot",
            {"email": "owner@example.com"},
            status=202,
        )
    assert len(outbox(mail_app)) == 3


def test_signup_needs_a_confirmed_address(mail_app):
    visitor = TestClient(mail_app.app, headers=ORIGIN)
    new = {"email": "new@example.com", "password": PASSWORD}
    result = call(visitor, "POST", "/api/auth/signup", new, status=202)
    assert result.json() == {"status": "check_email"}
    call(visitor, "POST", "/api/auth/login", new, status=401)
    # An address that already has an account gets the same visible answer.
    taken = {"email": "owner@example.com", "password": PASSWORD}
    repeated = call(visitor, "POST", "/api/auth/signup", taken, status=202)
    assert repeated.json() == result.json()
    first, second = outbox(mail_app)
    assert "verify=" not in second.get_content()
    token = {"token": link_token(first, "verify")}
    call(visitor, "POST", "/api/auth/verify", {"token": "x" * 40}, status=400)
    call(visitor, "POST", "/api/auth/verify", token, status=201)
    assert call(visitor, "GET", "/api/settings")["account"]["role"] == "editor"
    call(visitor, "POST", "/api/auth/verify", token, status=400)


def test_email_off_is_stated_and_never_pretended(tmp_path, monkeypatch):
    monkeypatch.delenv("WANGER_EMAIL", raising=False)
    with TestClient(create_app(tmp_path / "w.db"), headers=ORIGIN) as client:
        bootstrap(client)
        assert call(client, "GET", "/api/auth/options") == {
            "signup": False,
            "email": False,
        }
        owner = {"email": "owner@example.com"}
        call(client, "POST", "/api/auth/forgot", owner, status=409)
        call(client, "POST", "/api/admin/email/test", status=502)


def test_invitations_and_events_are_emailed_on_request(mail_app, monkeypatch):
    monkeypatch.setenv("WANGER_DEFAULT_PLAN", "studio")
    invited = call(
        mail_app,
        "POST",
        "/api/team/invitations",
        {"email": "guest@example.com", "role": "editor"},
        status=201,
    )
    # The file backend does not deliver, so nobody is told that it did.
    assert invited["emailed"] is False
    assert link_token(outbox(mail_app)[0], "invite") == invited["token"]
    workspace = call(mail_app, "GET", "/api/settings")["account"]["workspace_id"]
    center = mail_app.app.state.publishing_center
    center.notify(workspace, "render_ready", "Your video is ready.", "render")
    assert len(outbox(mail_app)) == 1
    call(mail_app, "PUT", "/api/settings/email", {"enabled": True}, status=204)
    center.notify(workspace, "render_ready", "Your video is ready.", "render")
    messages = outbox(mail_app)
    assert len(messages) == 2 and "ویدیوی شما آماده است" in messages[1]["Subject"]
    status = call(mail_app, "POST", "/api/admin/email/test")
    assert status["accepted"] == 3 and status["delivers"] is False


def test_made_up_invitations_create_no_account(mail_app):
    visitor = TestClient(mail_app.app, headers=ORIGIN)
    stranger = {"email": "stranger@example.com", "password": PASSWORD}
    url = f"/api/team/invitations/{'x' * 43}/accept"
    call(visitor, "POST", url, {"token": "x" * 43, **stranger}, status=422)
    call(visitor, "POST", "/api/auth/login", stranger, status=401)


def test_health_metrics_and_diagnostics(mail_app, monkeypatch):
    visitor = TestClient(mail_app.app, headers=ORIGIN)
    assert call(visitor, "GET", "/api/health/ready") == {"status": "ready"}
    call(visitor, "GET", "/api/metrics", status=404)
    monkeypatch.setenv("WANGER_METRICS_TOKEN", "m" * 20)
    call(visitor, "GET", "/api/metrics", status=404)
    text = visitor.get("/api/metrics", headers={"authorization": "Bearer " + "m" * 20})
    assert 'wanger_ready{part="databases"} 1' in text.text
    call(visitor, "GET", "/api/admin/diagnostics", status=401)
    new_project(mail_app, "Private title")
    report = call(mail_app, "GET", "/api/admin/diagnostics")
    assert report["schema_version"] and report["email"]["backend"] == "file"
    assert not re.search("Private title|owner@example|" + "m" * 20, json.dumps(report))
    monkeypatch.setattr(
        type(mail_app.app.state.workers), "healthy", property(lambda _s: False)
    )
    assert visitor.get("/api/health/ready").status_code == 503


def test_json_logs_hide_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("WANGER_LOG_FORMAT", "json")
    logger = configure_logging(tmp_path / "a.log", logger_name="test.json.log")
    try:
        raise RuntimeError("api_key=abc123")
    except RuntimeError:
        logger.exception("failed password=%s", "hunter2")
    line = json.loads((tmp_path / "a.log").read_text(encoding="utf-8"))
    assert line["level"] == "ERROR" and "RuntimeError" in line["exception"]
    assert "abc123" not in str(line) and "hunter2" not in str(line)


def test_file_backend_is_private(tmp_path):
    mailer = Mailer(FileBackend(tmp_path / "out"), "a@example.com")
    mailer.send_now("b@example.com", "x", "y")
    assert len(list((tmp_path / "out").iterdir())) == 1
