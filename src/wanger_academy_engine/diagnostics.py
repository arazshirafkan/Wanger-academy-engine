"""Check that this computer can run every advertised part of the application."""

from __future__ import annotations

import importlib.util
import platform
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from wanger_academy_engine.media_tools import extend_tool_path, ffmpeg_problems

WEB_PACKAGES = ("fastapi", "uvicorn", "keyring", "cryptography", "pypdf", "docx")


@dataclass(frozen=True, slots=True)
class Check:
    """One result; ``required`` checks must pass before the application starts."""

    key: str
    label: str
    ok: bool
    required: bool
    detail: str = ""
    fix: str = ""


def _install_hint(tool: str) -> str:
    system = platform.system()
    if system == "Windows":
        package = {"ffmpeg": "Gyan.FFmpeg", "espeak": "eSpeak-NG.eSpeak-NG"}[tool]
        return f"winget install {package}"
    if system == "Darwin":
        package = {"ffmpeg": "ffmpeg-full", "espeak": "espeak-ng"}[tool]
        return f"brew install {package}"
    return {
        "ffmpeg": "sudo apt install ffmpeg",
        "espeak": "sudo apt install espeak-ng",
    }[tool]


def _writable(folder: Path) -> str:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            return ""
    except OSError as exc:
        return exc.strerror or type(exc).__name__


def run_checks(database: str | Path) -> list[Check]:
    """Inspect Python, packages, storage, media tools, voices, and the keyring."""
    extend_tool_path()
    folder = Path(database).expanduser().resolve().parent
    version = platform.python_version()
    checks = [
        Check(
            "python",
            f"Python {version}",
            sys.version_info >= (3, 11),
            True,
            fix="Install Python 3.11 or newer from python.org",
        )
    ]
    missing = [name for name in WEB_PACKAGES if not importlib.util.find_spec(name)]
    checks.append(
        Check(
            "packages",
            "Application packages",
            not missing,
            True,
            ", ".join(missing),
            'pip install "wanger-academy-engine[web]"',
        )
    )
    problem = _writable(folder)
    checks.append(
        Check(
            "storage",
            f"Data folder {folder}",
            not problem,
            True,
            problem,
            "Move the program to a folder you can write to",
        )
    )
    if not problem:
        free = shutil.disk_usage(folder).free
        checks.append(
            Check(
                "disk",
                f"Free disk space {free / 1024**3:.1f} GB",
                free > 2 * 1024**3,
                False,
                fix="Keep at least 2 GB free for video files",
            )
        )
    problems = ffmpeg_problems()
    checks.append(
        Check(
            "ffmpeg",
            "FFmpeg (making videos)",
            not problems,
            False,
            ", ".join(problems),
            _install_hint("ffmpeg"),
        )
    )
    checks.append(
        Check(
            "ffprobe",
            "FFprobe (reading media)",
            shutil.which("ffprobe") is not None,
            False,
            fix=_install_hint("ffmpeg"),
        )
    )
    from wanger_academy_engine.narration_providers import EspeakNGProvider

    for language, name in (("fa", "Persian"), ("en", "English")):
        try:
            found = len(EspeakNGProvider().list_voices(language))
            detail = ""
        except Exception as exc:  # noqa: BLE001 - reported, not hidden
            found, detail = 0, str(exc)[:200]
        checks.append(
            Check(
                f"voice_{language}",
                f"eSpeak NG {name} voice (offline narration)",
                found > 0,
                False,
                detail,
                _install_hint("espeak"),
            )
        )
    if not missing:
        from wanger_academy_engine.secret_vault import SecretVault

        with tempfile.TemporaryDirectory() as temporary:
            usable, reason = SecretVault(Path(temporary, "v.sqlite3")).available()
        checks.append(
            Check(
                "keyring",
                "Secure storage for API keys and accounts",
                usable,
                False,
                reason or "",
                "Set WANGER_SECRETS_KEY (see the deployment guide)",
            )
        )
    return checks


def print_checks(checks: list[Check]) -> int:
    """Print a plain report. Return 0 ready, 1 cannot start, 3 limited features."""
    for check in checks:
        mark = "OK     " if check.ok else ("MISSING" if check.required else "LIMITED")
        print(f"[{mark}] {check.label}" + (f": {check.detail}" if check.detail else ""))
        if not check.ok and check.fix:
            print(f"          Fix: {check.fix}")
    if any(not check.ok and check.required for check in checks):
        print("Wanger Academy cannot start until the MISSING items are fixed.")
        return 1
    if any(not check.ok for check in checks):
        print("Wanger Academy starts, but the LIMITED features will not work yet.")
        return 3
    print("Everything is ready.")
    return 0


def safe_console() -> None:
    """Never fail because a console cannot show a non-ASCII path."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="backslashreplace")
            except (OSError, ValueError):
                continue
