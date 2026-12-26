"""Optional outgoing email behind one small, replaceable interface.

``WANGER_EMAIL`` selects a backend: empty (off), ``file`` (messages are written to
a local folder for development), or ``smtp``. Nothing is sent unless an operator
configured a mail server, and "accepted" only means that server took the message.
"""

from __future__ import annotations

import logging
import os
import queue
import smtplib
import ssl
import threading
import time
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit
from uuid import uuid4

logger = logging.getLogger("wanger_academy.email")

_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class EmailError(RuntimeError):
    """The configured provider did not accept a message."""


class EmailBackend(Protocol):
    """Replaceable transport for one finished message."""

    name: str
    delivers: bool

    def send(self, message: EmailMessage) -> None:
        """Hand over one message or raise EmailError."""
        ...


class FileBackend:
    """Write messages to a folder. For development and tests, not delivery."""

    name = "file"
    delivers = False

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)

    def send(self, message: EmailMessage) -> None:
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.folder / f"{time.time_ns()}-{uuid4().hex[:6]}.eml"
        path.write_bytes(bytes(message))
        if os.name == "posix":
            os.chmod(path, 0o600)


class SMTPBackend:
    """Send through the operator's own mail server with TLS."""

    name = "smtp"
    delivers = True

    def __init__(self, url: str, user: str = "", password: str = ""):
        parts = urlsplit(url)
        if parts.scheme not in {"smtp", "smtps"} or not parts.hostname:
            raise ValueError("WANGER_SMTP_URL must look like smtps://mail.example:465")
        if parts.username or parts.password:
            raise ValueError("put the mail login in WANGER_SMTP_USER and _PASSWORD")
        self._implicit_tls = parts.scheme == "smtps"
        self._host = parts.hostname
        self._port = parts.port or (465 if self._implicit_tls else 587)
        self._user, self._password = user, password

    def send(self, message: EmailMessage) -> None:
        context = ssl.create_default_context()
        try:
            if self._implicit_tls:
                client = smtplib.SMTP_SSL(
                    self._host, self._port, timeout=20, context=context
                )
            else:
                client = smtplib.SMTP(self._host, self._port, timeout=20)
            with client:
                if not self._implicit_tls and self._host not in _LOOPBACK:
                    # Never send a login or a recovery link in plain text.
                    client.starttls(context=context)
                if self._user:
                    client.login(self._user, self._password)
                client.send_message(message)
        except (smtplib.SMTPException, OSError, ValueError) as exc:
            code = getattr(exc, "smtp_code", "")
            raise EmailError(f"{type(exc).__name__} {code}".strip()) from exc


class Mailer:
    """Queue messages in the background, retry briefly, and report honestly."""

    def __init__(
        self,
        backend: EmailBackend | None = None,
        sender: str = "",
        *,
        problem: str = "",
        retry_delays: tuple[float, ...] = (5, 30),
    ):
        self.backend = backend
        self.sender = sender
        self.problem = problem
        self._delays = retry_delays
        self._queue: queue.Queue = queue.Queue(maxsize=500)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._state = {"accepted": 0, "failed": 0, "last_success": None}
        self._last_error: str | None = None

    @classmethod
    def from_environment(cls, outbox: str | Path) -> Mailer:
        kind = os.environ.get("WANGER_EMAIL", "").strip().lower()
        if not kind:
            return cls()
        sender = os.environ.get("WANGER_EMAIL_FROM", "").strip()
        if kind == "file":
            return cls(FileBackend(outbox), sender or "wanger@localhost")
        if kind != "smtp":
            return cls(problem="WANGER_EMAIL must be smtp or file")
        if "@" not in parseaddr(sender)[1]:
            return cls(problem="WANGER_EMAIL_FROM must be the sender address")
        try:
            backend = SMTPBackend(
                os.environ.get("WANGER_SMTP_URL", "").strip(),
                os.environ.get("WANGER_SMTP_USER", ""),
                os.environ.get("WANGER_SMTP_PASSWORD", ""),
            )
        except ValueError as exc:
            return cls(problem=str(exc))
        return cls(backend, sender)

    @property
    def enabled(self) -> bool:
        return self.backend is not None

    def status(self) -> dict:
        return {
            "backend": self.backend.name if self.backend else None,
            "configured": self.enabled,
            "delivers": bool(self.backend and self.backend.delivers),
            "problem": self.problem or None,
            "waiting": self._queue.qsize(),
            "last_error": self._last_error,
            **self._state,
        }

    def compose(self, to: str, subject: str, body: str) -> EmailMessage:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = to  # EmailMessage refuses line breaks in headers.
        message["Subject"] = " ".join(subject.split())[:200]
        message["Date"] = formatdate(localtime=False)
        message["Message-ID"] = make_msgid(domain="wanger-academy.invalid")
        message["Auto-Submitted"] = "auto-generated"
        message.set_content(body, cte="base64")
        return message

    def send_now(self, to: str, subject: str, body: str) -> None:
        """Send once and raise EmailError on failure."""
        if self.backend is None:
            raise EmailError("Email is not configured.")
        try:
            message = self.compose(to, subject, body)
            self.backend.send(message)
        except (EmailError, OSError, ValueError) as exc:
            with self._lock:
                self._state["failed"] += 1
                self._last_error = str(exc)[:200]
            raise EmailError(str(exc)[:200]) from exc
        with self._lock:
            self._state["accepted"] += 1
            self._state["last_success"] = datetime.now(UTC).isoformat()
            self._last_error = None

    def send(self, to: str, subject: str, body: str) -> bool:
        """Queue a message without blocking. Return False when email is off."""
        if self.backend is None:
            return False
        try:
            self._queue.put_nowait((to, subject, body))
        except queue.Full:
            self._last_error = "too many waiting messages"
            return False
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, daemon=True, name="email"
                )
                self._thread.start()
        return True

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            try:
                for delay in (*self._delays, None):
                    try:
                        self.send_now(*item)
                        break
                    except EmailError as exc:
                        # The address and body may be private; log only the cause.
                        logger.warning("Email was not accepted: %s", exc)
                        if delay is not None:
                            time.sleep(delay)
            finally:
                self._queue.task_done()

    def wait(self) -> None:
        """Block until queued messages were handled (used by tests)."""
        self._queue.join()


# Messages: Persian first, then English, as plain text for every mail program. ----


def _two(fa: str, en: str) -> str:
    return f"{fa}\n\n----------\n\n{en}\n"


def recovery_message(link: str) -> tuple[str, str]:
    return "بازیابی گذرواژه / Reset your password", _two(
        "برای انتخاب گذرواژهٔ تازهٔ وانگر آکادمی این نشانی را باز کنید. یک‌بارمصرف است "
        f"و ۶۰ دقیقه اعتبار دارد:\n{link}\n"
        "اگر شما درخواست نکرده‌اید، این پیام را نادیده بگیرید.",
        "Open this address to choose a new Wanger Academy password. It works once "
        f"and expires in 60 minutes:\n{link}\n"
        "If you did not ask for this, ignore this message.",
    )


def verification_message(link: str) -> tuple[str, str]:
    return "تأیید ایمیل / Confirm your email", _two(
        f"برای ساخته‌شدن حساب وانگر آکادمی این نشانی را باز کنید (۲۴ ساعت):\n{link}",
        f"Open this address to create your Wanger Academy account (24 hours):\n{link}",
    )


def existing_account_message(link: str) -> tuple[str, str]:
    return "این ایمیل حساب دارد / You already have an account", _two(
        "کسی خواست با این ایمیل حساب بسازد، ولی این حساب از قبل هست. اگر شما بودید، "
        f"از اینجا وارد شوید:\n{link}",
        "Someone tried to create an account with this address, but one already "
        f"exists. If it was you, sign in here:\n{link}",
    )


def invitation_message(team: str, link: str) -> tuple[str, str]:
    team = " ".join(team.split())[:120]
    return "دعوت به وانگر آکادمی / Team invitation", _two(
        f"به گروه «{team}» دعوت شده‌اید. تا ۷ روز می‌توانید بپذیرید:\n{link}",
        f"You were invited to the team “{team}”. Accept within 7 days:\n{link}",
    )


_EVENTS = {
    "render_ready": ("ویدیوی شما آماده است.", "Your video is ready."),
    "render_failed": ("ساخت ویدیو متوقف شد.", "A video export stopped."),
    "backup_failed": ("پشتیبان‌گیری ناموفق بود.", "A backup failed."),
    "published": ("ویدیو منتشر شد.", "A post was published."),
    "failed": ("انتشار ناموفق بود.", "A post could not be published."),
}


def event_message(kind: str, detail: str, link: str) -> tuple[str, str]:
    fa, en = _EVENTS.get(kind, ("خبر تازه دارید.", "You have a new notification."))
    return f"{fa} / {en}", _two(f"{fa}\n{detail}\n{link}", f"{en}\n{detail}\n{link}")
