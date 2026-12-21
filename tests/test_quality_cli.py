from uuid import uuid4

from wanger_academy_engine.cli import main


def test_quality_cli_reports_missing_revision(tmp_path, capsys):
    result = main(
        [
            "--database",
            str(tmp_path / "quality-cli.sqlite3"),
            "quality",
            "check",
            str(uuid4()),
        ]
    )
    captured = capsys.readouterr()
    assert result == 2
    assert "was not found" in captured.out
