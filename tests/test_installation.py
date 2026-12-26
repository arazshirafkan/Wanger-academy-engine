"""The launcher, readiness report, ports, and bundled resources."""

import importlib.util
import json
import socket
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from wanger_academy_engine import diagnostics, media_tools, storage
from wanger_academy_engine.cli import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("launcher", ROOT / "start.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tmp_path / "پوشهٔ من (1)"
    root.mkdir()
    (root / "pyproject.toml").write_text("one")
    monkeypatch.setattr(module, "ROOT", root)
    monkeypatch.setattr(module, "VENV", root / ".venv")
    monkeypatch.setattr(module, "READY", root / ".venv" / "wanger-ready")
    return module


def _result(code=0, text=""):
    return subprocess.CompletedProcess([], code, text, text)


def test_a_failed_installation_is_never_marked_ready(launcher, monkeypatch, capsys):
    def run(*arguments, **_options):
        if "venv" in arguments:
            launcher.venv_python().parent.mkdir(parents=True)
            launcher.venv_python().write_text("")
            return _result()
        return _result(1 if "pip" in arguments else 0)

    monkeypatch.setattr(launcher, "run", run)
    assert launcher.main(["--check"]) == 1
    assert not launcher.READY.exists()
    assert "could not be installed" in capsys.readouterr().out


def test_packages_that_do_not_import_are_never_marked_ready(launcher, monkeypatch):
    def run(*arguments, **_options):
        if "venv" in arguments:
            launcher.venv_python().parent.mkdir(parents=True)
            launcher.venv_python().write_text("")
        return _result(1 if any("import fastapi" in str(a) for a in arguments) else 0)

    monkeypatch.setattr(launcher, "run", run)
    assert launcher.main([]) == 1
    assert not launcher.READY.exists()


def test_updates_moves_and_broken_environments_install_again(launcher, monkeypatch):
    calls = []

    def run(*arguments, **_options):
        calls.append(arguments)
        if arguments[0] == launcher.venv_python() and not arguments[0].is_file():
            raise FileNotFoundError(arguments[0])
        if "venv" in arguments:
            launcher.venv_python().parent.mkdir(parents=True)
            launcher.venv_python().write_text("")
        return _result()

    monkeypatch.setattr(launcher, "run", run)
    installs = lambda: sum("pip" in c for c in calls)  # noqa: E731
    assert launcher.main(["--check"]) == 0 and installs() == 1
    assert launcher.main(["--check"]) == 0 and installs() == 1
    (launcher.ROOT / "pyproject.toml").write_text("two")
    assert launcher.main(["--check"]) == 0 and installs() == 2
    launcher.READY.write_text("ready")  # The marker of the earlier launcher.
    assert launcher.main(["--check"]) == 0 and installs() == 3
    launcher.venv_python().unlink()  # Python itself was removed or replaced.
    assert launcher.main(["--check"]) == 0 and installs() == 4
    assert launcher.main(["--port", "9000"]) == 0
    assert calls[-1][-3:] == ("--port", "9000", "--open-browser")


def test_help_installs_nothing(launcher, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "run", lambda *_a, **_k: pytest.fail("must not run"))
    assert launcher.main(["--help"]) == 0
    assert "--check" in capsys.readouterr().out


def test_missing_venv_support_is_explained(launcher, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "run", lambda *a, **k: _result(1, "ensurepip"))
    assert launcher.main([]) == 1
    assert "ensurepip" in capsys.readouterr().out
    assert not launcher.VENV.exists()


def test_launchers_use_the_right_line_endings():
    batch = (ROOT / "start-windows.bat").read_bytes()
    assert batch.isascii()
    assert b"\r\n" not in (ROOT / "start.sh").read_bytes()
    assert "*.bat text eol=crlf" in (ROOT / ".gitattributes").read_text()


def test_the_browser_application_never_needs_google_libraries():
    """The installer uses only the web extra, so publishing must work with it."""
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["optional-dependencies"]
    assert not any("google" in item for item in extras["web"])
    script = (
        "import sys\n"
        "class Block:\n"
        "    def find_spec(self, name, *_):\n"
        "        if name.split('.')[0] in ('google', 'googleapiclient',"
        " 'google_auth_oauthlib'):\n"
        "            raise ImportError(name)\n"
        "sys.meta_path.insert(0, Block())\n"
        "import wanger_academy_engine.web\n"
        "from wanger_academy_engine.publishing_center import ADAPTERS\n"
        "print(len(ADAPTERS))\n"
    )
    pytest.importorskip("fastapi")
    done = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    assert int(done.stdout) == 9


def test_doctor_reports_missing_tools_honestly(tmp_path, monkeypatch, capsys):
    pytest.importorskip("fastapi")
    monkeypatch.setattr(diagnostics, "extend_tool_path", lambda: None)
    monkeypatch.setattr("wanger_academy_engine.cli.extend_tool_path", lambda: None)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("WANGER_ESPEAK_NG_BINARY", raising=False)
    arguments = ["--database", str(tmp_path / "w.db"), "doctor"]
    assert main(arguments) == 0
    assert main([*arguments, "--strict"]) == 3
    output = capsys.readouterr().out
    assert "[LIMITED] FFmpeg" in output and "Everything is ready" not in output
    blocked = tmp_path / "file"
    blocked.write_text("")
    assert main(["--database", str(blocked / "w.db"), "doctor"]) == 1
    assert "[MISSING] Data folder" in capsys.readouterr().out


def test_tool_folders_are_added_once(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    media_tools.extend_tool_path()
    first = media_tools.os.environ["PATH"]
    media_tools.extend_tool_path()
    assert media_tools.os.environ["PATH"] == first
    assert str(tmp_path) in first.split(media_tools.os.pathsep)


def test_data_lives_outside_an_installed_package(tmp_path, monkeypatch):
    package = tmp_path / "lib" / "python" / "site-packages" / "wanger_academy_engine"
    monkeypatch.setattr(storage, "__file__", str(package / "storage.py"))
    path = storage.default_database_path()
    assert not path.is_relative_to(tmp_path)
    assert path.parent.name == "WangerAcademy"
    older = package.parents[1] / "data" / "wanger_academy.db"
    older.parent.mkdir(parents=True)
    older.write_text("")
    assert storage.default_database_path() == older


def test_busy_ports_are_skipped_or_explained():
    pytest.importorskip("fastapi")
    from wanger_academy_engine.web import _choose_port

    with socket.create_server(("127.0.0.1", 0)) as server:
        busy = server.getsockname()[1]
        server.settimeout(0.01)
        with pytest.raises(ValueError, match="used by another program"):
            _choose_port("127.0.0.1", busy, "x")
    port, running = _choose_port("127.0.0.1", None, "x")
    assert 8765 <= port <= 8775 and not running


def test_running_copy_is_recognised_by_its_own_data(monkeypatch):
    pytest.importorskip("fastapi")
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from wanger_academy_engine import web

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"instance": "mine"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_port
        assert web._choose_port("127.0.0.1", port, "mine") == (port, True)
        with pytest.raises(ValueError):
            web._choose_port("127.0.0.1", port, "another folder")
    finally:
        server.shutdown()
        server.server_close()


def test_fonts_are_shipped_with_their_license():
    names = {path.name for path in media_tools.FONTS.iterdir()}
    assert {"Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf"} <= names
    assert "Vazirmatn-OFL.txt" in names
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert (
        "fonts/*" in data["tool"]["setuptools"]["package-data"]["wanger_academy_engine"]
    )
