"""Install Wanger Academy beside this file when needed, then open it.

Only the Python standard library is used, because nothing is installed yet.
``start-windows.bat`` and ``start.sh`` find a suitable Python and run this file.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
READY = VENV / "wanger-ready"
MINIMUM = (3, 11)
IMPORTS = "import fastapi, uvicorn, keyring, cryptography, pypdf, docx, tzdata"


class SetupError(Exception):
    """A problem that the person can fix, already explained in plain words."""


def say(message: str = "") -> None:
    print(message, flush=True)


def venv_python() -> Path:
    if os.name == "nt":
        return VENV / "Scripts" / "python.exe"
    return VENV / "bin" / "python"


def fingerprint() -> str:
    """Change when the program was updated, moved, or runs on another Python."""
    parts = [
        (ROOT / "pyproject.toml").read_bytes(),
        os.fsencode(str(ROOT)),
        sys.version.encode(),
        Path(__file__).read_bytes(),
    ]
    return hashlib.sha256(b"\0".join(parts)).hexdigest()


def run(*arguments: str, **options) -> subprocess.CompletedProcess:
    environment = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    }
    # Settings of another activated environment must not leak into this one.
    environment.pop("PYTHONHOME", None)
    environment.pop("PYTHONPATH", None)
    return subprocess.run(
        [str(argument) for argument in arguments],
        env=environment,
        check=False,
        **options,
    )


def works(*arguments: str) -> bool:
    try:
        return run(*arguments, capture_output=True, timeout=120).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def installed() -> bool:
    """Trust the marker only when it matches and the packages really import."""
    try:
        recorded = json.loads(READY.read_text(encoding="utf-8"))["fingerprint"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return recorded == fingerprint() and imports_work()


def create_environment() -> None:
    current = tuple(sys.version_info[:2])
    if VENV.exists() and not (
        venv_python().is_file()
        and works(
            venv_python(),
            "-c",
            f"import sys, pip; sys.exit(sys.version_info[:2] != {current})",
        )
    ):
        say("The earlier installation is incomplete or uses another Python.")
        say("Building it again. Your projects are not affected.")
        remove_environment()
    if not VENV.exists():
        result = run(
            sys.executable,
            "-m",
            "venv",
            VENV,
            capture_output=True,
            text=True,
            errors="replace",
        )
        if result.returncode:
            shutil.rmtree(VENV, ignore_errors=True)
            detail = (result.stdout + result.stderr).strip()[-1500:]
            hint = "Reinstall Python from python.org with its default options."
            if sys.platform.startswith("linux"):
                hint = "Install the missing part with: sudo apt install python3-venv"
            raise SetupError(
                f"Python could not prepare its environment.\n{detail}\n{hint}"
            )


def install() -> None:
    try:
        probe = ROOT / ".wanger-write-test"
        probe.write_text("", encoding="ascii")
        probe.unlink()
    except OSError as exc:
        raise SetupError(
            f"This folder cannot be written to: {ROOT}\n"
            "Move the program to a folder of your own, such as Documents."
        ) from exc
    say("Preparing Wanger Academy. This needs the internet and a few minutes...")
    install_packages()
    if not imports_work():
        # pip trusts its own records, so damaged files need a new environment.
        say("Some installed files are damaged. Installing everything again...")
        remove_environment()
        install_packages()
    if not imports_work():
        raise SetupError(
            "The packages were installed but do not work on this computer.\n"
            f"Delete the folder {VENV} and start again."
        )
    READY.write_text(json.dumps({"fingerprint": fingerprint()}), encoding="utf-8")
    say("Installation finished.")


def imports_work() -> bool:
    return works(venv_python(), "-c", IMPORTS + ", wanger_academy_engine.web")


def remove_environment() -> None:
    try:
        shutil.rmtree(VENV)
    except OSError as exc:
        raise SetupError(
            f"The folder {VENV} is in use. Close other Wanger Academy windows "
            "and try again."
        ) from exc


def install_packages() -> None:
    create_environment()
    READY.unlink(missing_ok=True)
    # The web extra holds everything the browser application uses, including
    # every publishing platform. Google's client libraries are only for the
    # separate command-line YouTube uploader.
    result = run(venv_python(), "-m", "pip", "install", "--quiet", "-e", f"{ROOT}[web]")
    if result.returncode:
        raise SetupError(
            "The required packages could not be installed (details above).\n"
            "Check the internet connection, then start again. Nothing was lost."
        )


USAGE = """Start Wanger Academy. The first start installs it.

  --check        install or repair, report what works, and stop
  --no-browser   do not open the browser
  --port NUMBER  use this port instead of the first free one from 8765"""


def main(arguments: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    if {"-h", "--help"} & set(arguments):
        say(USAGE)
        return 0
    only_check = "--check" in arguments
    arguments = [item for item in arguments if item != "--check"]
    if sys.version_info < MINIMUM:
        say(
            f"Python {sys.version.split()[0]} is too old. Install Python 3.11 or newer."
        )
        return 1
    try:
        if not installed():
            install()
    except SetupError as exc:
        say()
        say(str(exc))
        return 1
    say()
    status = run(
        venv_python(), "-m", "wanger_academy_engine", "doctor", cwd=ROOT
    ).returncode
    if only_check or status:
        return status
    say()
    say("Wanger Academy opens in your browser. Keep this window open while you work.")
    command = [venv_python(), "-m", "wanger_academy_engine", "web", *arguments]
    if "--no-browser" in command:
        command.remove("--no-browser")
    else:
        command.append("--open-browser")
    try:
        return run(*command, cwd=ROOT).returncode
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
