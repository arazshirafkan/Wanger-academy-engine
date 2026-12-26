"""Optional malware scanning for uploads through a replaceable local scanner.

``WANGER_UPLOAD_SCANNER`` selects the adapter:

* empty: no scanner; uploads are checked for type and size only
* ``clamd://127.0.0.1:3310`` or ``clamd:///run/clamav/clamd.ctl``: ClamAV daemon
* any other value: a command that receives the file path as its last argument and
  exits with 0 for clean and 1 (or 2 for Microsoft Defender) for a detection

When a configured scanner cannot answer, uploads are refused. An operator may
choose ``WANGER_UPLOAD_SCAN_FAILURE=allow`` to accept them unscanned instead.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import socket
import struct
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

logger = logging.getLogger("wanger_academy.scanner")


class MalwareDetectedError(RuntimeError):
    """The scanner reported a threat; the file must not be stored."""


class ScannerUnavailableError(RuntimeError):
    """A scanner is configured but gave no usable answer."""


class UploadScanner:
    def __init__(self, target: str = "", *, allow_on_failure: bool = False):
        self.target = target.strip()
        self.allow_on_failure = allow_on_failure

    @classmethod
    def from_environment(cls) -> UploadScanner:
        policy = os.environ.get("WANGER_UPLOAD_SCAN_FAILURE", "block").strip().lower()
        if policy not in {"block", "allow"}:
            raise ValueError("WANGER_UPLOAD_SCAN_FAILURE must be 'block' or 'allow'")
        return cls(
            os.environ.get("WANGER_UPLOAD_SCANNER", ""),
            allow_on_failure=policy == "allow",
        )

    @property
    def configured(self) -> bool:
        return bool(self.target)

    def status(self) -> dict[str, object]:
        """Describe protection without implying it when no scanner answers."""
        if not self.configured:
            return {"configured": False, "working": False, "on_failure": None}
        try:
            self._ping()
            working = True
        except ScannerUnavailableError:
            working = False
        return {
            "configured": True,
            "working": working,
            "on_failure": "allow" if self.allow_on_failure else "block",
        }

    def check(self, path: str | Path) -> bool:
        """Return whether the file was scanned; raise when it must be refused."""
        if not self.configured:
            return False
        try:
            threat = (
                self._clamd(Path(path))
                if self.target.startswith("clamd://")
                else self._command(Path(path))
            )
        except ScannerUnavailableError:
            if not self.allow_on_failure:
                raise
            logger.warning("Upload accepted without a scan: the scanner is down")
            return False
        if threat:
            logger.warning("Upload refused by the malware scanner")
            raise MalwareDetectedError("The security scanner refused this file.")
        return True

    def _ping(self) -> None:
        if not self.target.startswith("clamd://"):
            if shutil.which(self._arguments()[0]) is None:
                raise ScannerUnavailableError("The scanner command was not found.")
            return
        with self._connect() as connection:
            if self._ask(connection, b"zPING\0") != "PONG":
                raise ScannerUnavailableError("The scanner gave no usable answer.")

    def _arguments(self) -> list[str]:
        # On Windows a quoted path such as "C:\Program Files\..." must survive.
        parts = shlex.split(self.target, posix=os.name != "nt")
        return [part.strip('"') for part in parts]

    def _command(self, path: Path) -> bool:
        arguments = self._arguments()
        try:
            result = subprocess.run(
                [*arguments, str(path)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=300,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ScannerUnavailableError("The scanner could not run.") from exc
        if result.returncode == 0:
            return False
        defender = Path(arguments[0]).stem.lower() == "mpcmdrun"
        if result.returncode == (2 if defender else 1):
            return True
        raise ScannerUnavailableError("The scanner reported an error.")

    def _connect(self) -> socket.socket:
        parts = urlsplit(self.target)
        try:
            if parts.hostname:
                return socket.create_connection(
                    (parts.hostname, parts.port or 3310), timeout=60
                )
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connection.settimeout(60)
            connection.connect(parts.path)
            return connection
        except (OSError, AttributeError) as exc:
            raise ScannerUnavailableError("The scanner is not reachable.") from exc

    @staticmethod
    def _ask(connection: socket.socket, last: bytes) -> str:
        try:
            connection.sendall(last)
            answer = b""
            while not answer.endswith(b"\0") and len(answer) < 4096:
                part = connection.recv(1024)
                if not part:
                    break
                answer += part
        except OSError as exc:
            raise ScannerUnavailableError("The scanner stopped answering.") from exc
        return answer.rstrip(b"\0").decode("utf-8", "replace").strip()

    def _clamd(self, path: Path) -> bool:
        with self._connect() as connection, path.open("rb") as stream:
            try:
                connection.sendall(b"zINSTREAM\0")
                while chunk := stream.read(256 * 1024):
                    connection.sendall(struct.pack("!I", len(chunk)) + chunk)
            except OSError as exc:
                # clamd closes the stream when its own size limit is reached.
                raise ScannerUnavailableError("The scanner refused the file.") from exc
            answer = self._ask(connection, struct.pack("!I", 0))
        if answer.endswith(" FOUND"):
            return True
        if answer.endswith(" OK") or answer == "OK":
            return False
        raise ScannerUnavailableError("The scanner reported an error.")
