"""Tests for the initial command-line entry point."""

import subprocess
import sys

from wanger_academy_engine.cli import main


def test_main_prints_name_and_version(capsys) -> None:
    assert main() == 0
    assert capsys.readouterr().out == "Wanger Academy Engine 0.1.0\n"


def test_module_entry_point_runs_successfully() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "wanger_academy_engine"],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    assert result.stdout == "Wanger Academy Engine 0.1.0\n"
