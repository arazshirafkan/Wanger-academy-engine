from __future__ import annotations

import csv
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from wanger_academy_engine.models import DocumentaryProject
from wanger_academy_engine.repositories import ProjectRepository
from wanger_academy_engine.storage import (
    database_connection,
    initialize_database,
)
from wanger_academy_engine.youtube_analytics import (
    AnalyticsError,
    AnalyticsRow,
    GoogleAnalyticsProvider,
    compare_reports,
    fetch_video_report,
    get_report,
    import_csv_report,
    list_reports,
    save_report,
    summarize_report,
)


def _drop_v17_analytics(connection):
    for table in (
        "youtube_analytics_daily_metrics",
        "youtube_analytics_snapshots",
    ):
        connection.execute(f"DROP TRIGGER IF EXISTS {table}_no_update")
        connection.execute(f"DROP TRIGGER IF EXISTS {table}_no_delete")
        connection.execute(f"DROP TABLE IF EXISTS {table}")


def _write_csv(path: Path, rows: list[dict[str, str]]) -> Path:
    fields = [
        "date",
        "video_id",
        "video_title",
        "views",
        "estimated_minutes_watched",
        "average_view_duration",
        "average_view_percentage",
        "likes",
        "comments",
        "shares",
        "subscribers_gained",
        "subscribers_lost",
        "impressions",
        "impression_click_through_rate",
    ]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _row(day: str, video: str, views: int, **overrides) -> AnalyticsRow:
    metrics = {
        "views": views,
        "estimatedMinutesWatched": float(views),
        "averageViewDuration": 30.0,
        "averageViewPercentage": 50.0,
        "likes": 5,
        "comments": 1,
        "shares": 1,
        "subscribersGained": 1,
        "subscribersLost": 0,
        "impressions": 1000,
        "impressionClickThroughRate": 5.0,
    }
    metrics.update(overrides)
    return AnalyticsRow(date.fromisoformat(day), video, "Test documentary", metrics)


def test_csv_import_persists_immutable_provenance_and_metrics(tmp_path):
    database = tmp_path / "analytics.sqlite3"
    csv_path = _write_csv(
        tmp_path / "metrics.csv",
        [
            {
                "date": "2026-01-01",
                "video_id": "video-123",
                "video_title": "Bridge documentary",
                "views": "120",
                "estimated_minutes_watched": "60",
                "average_view_duration": "30",
                "average_view_percentage": "42.5",
                "likes": "8",
                "impressions": "2400",
                "impression_click_through_rate": "4.2",
            }
        ],
    )

    report = import_csv_report(
        csv_path,
        database,
        channel_id="channel-1",
        start_date="2026-01-01",
        end_date="2026-01-07",
    )

    stored = get_report(database, report.report_id)
    summary = summarize_report(database, report.report_id)
    assert stored == report
    assert report.source == "csv_import"
    assert report.video_id == "video-123"
    assert report.coverage_start == date(2026, 1, 1)
    assert report.coverage_end == date(2026, 1, 1)
    assert report.row_count == 1
    assert len(report.data_sha256) == 64
    assert summary.metrics["views"] == 120
    assert summary.metrics["averageViewPercentage"] == 42.5
    assert summary.metrics["comments"] is None
    assert list_reports(database)[0] == report

    with pytest.raises(sqlite3.IntegrityError, match="immutable snapshots"):
        with database_connection(database) as connection:
            connection.execute(
                "UPDATE youtube_analytics_snapshots SET channel_id='other' "
                "WHERE report_id=?",
                (report.report_id,),
            )


def test_csv_import_rejects_duplicate_days_and_video_ids(tmp_path):
    csv_path = _write_csv(
        tmp_path / "duplicates.csv",
        [
            {"date": "2026-01-01", "video_id": "v1", "views": "1"},
            {"date": "2026-01-01", "video_id": "v1", "views": "2"},
        ],
    )
    with pytest.raises(AnalyticsError, match="duplicate"):
        import_csv_report(
            csv_path,
            tmp_path / "analytics.db",
            channel_id="channel",
            start_date="2026-01-01",
            end_date="2026-01-01",
        )


@pytest.mark.parametrize(
    ("views", "ctr", "expected"),
    [
        ("-1", "2", "finite and non-negative"),
        ("1.5", "2", "whole number"),
        ("2", "101", "between 0 and 100"),
        ("NaN", "2", "finite and non-negative"),
    ],
)
def test_csv_import_rejects_invalid_metric_values(tmp_path, views, ctr, expected):
    csv_path = _write_csv(
        tmp_path / "invalid.csv",
        [
            {
                "date": "2026-01-01",
                "video_id": "v1",
                "views": views,
                "impression_click_through_rate": ctr,
            }
        ],
    )
    with pytest.raises(AnalyticsError, match=expected):
        import_csv_report(
            csv_path,
            tmp_path / "analytics.db",
            channel_id="channel",
            start_date="2026-01-01",
            end_date="2026-01-01",
        )


def test_summary_uses_weighted_averages_and_weighted_ctr(tmp_path):
    database = tmp_path / "weighted.db"
    report = save_report(
        database,
        channel_id="channel",
        start_date="2026-01-01",
        end_date="2026-01-02",
        source="csv_import",
        rows=[
            _row(
                "2026-01-01",
                "v1",
                100,
                averageViewDuration=10.0,
                averageViewPercentage=20.0,
                impressions=100,
                impressionClickThroughRate=2.0,
            ),
            _row(
                "2026-01-02",
                "v1",
                300,
                averageViewDuration=30.0,
                averageViewPercentage=60.0,
                impressions=900,
                impressionClickThroughRate=6.0,
            ),
        ],
    )
    summary = summarize_report(database, report.report_id)
    assert summary.metrics["views"] == 400
    assert summary.metrics["averageViewDuration"] == 25.0
    assert summary.metrics["averageViewPercentage"] == 50.0
    assert summary.metrics["impressionClickThroughRate"] == 5.6


def test_comparison_generates_cautious_improvement_diagnostics(tmp_path):
    database = tmp_path / "compare.db"
    earlier = save_report(
        database,
        channel_id="channel",
        start_date="2026-01-01",
        end_date="2026-01-07",
        source="csv_import",
        rows=[
            _row(
                f"2026-01-0{day}",
                "v1",
                200,
                impressions=2000,
                impressionClickThroughRate=6.0,
                averageViewPercentage=60.0,
            )
            for day in range(1, 8)
        ],
    )
    later = save_report(
        database,
        channel_id="channel",
        start_date="2026-01-08",
        end_date="2026-01-14",
        source="csv_import",
        rows=[
            _row(
                f"2026-01-{day:02d}",
                "v1",
                100,
                impressions=2000,
                impressionClickThroughRate=4.0,
                averageViewPercentage=50.0,
            )
            for day in range(8, 15)
        ],
    )
    result = compare_reports(database, earlier.report_id, later.report_id)
    advice = " ".join(result["recommendations"])
    assert result["deltas"]["views"]["percentage_change"] == -50.0
    assert "title/thumbnail" in advice
    assert "opening" in advice
    assert "Never weaken claim evidence" in advice


def test_comparison_rejects_different_videos_and_period_lengths(tmp_path):
    database = tmp_path / "unsafe-compare.db"
    first = save_report(
        database,
        channel_id="channel",
        start_date="2026-01-01",
        end_date="2026-01-07",
        source="csv_import",
        rows=[_row("2026-01-01", "v1", 10)],
    )
    second = save_report(
        database,
        channel_id="channel",
        start_date="2026-01-08",
        end_date="2026-01-09",
        source="csv_import",
        rows=[_row("2026-01-08", "v2", 10)],
    )
    with pytest.raises(AnalyticsError, match="same video or channel-wide scope"):
        compare_reports(database, first.report_id, second.report_id)


def test_fetch_provider_maps_rows_and_saves_api_snapshot(tmp_path):
    class FakeProvider:
        def daily_video_report(self, video_id, start_date, end_date):
            assert video_id == "v-api"
            return [_row("2026-02-01", video_id, 77)]

    report = fetch_video_report(
        FakeProvider(),
        tmp_path / "api.db",
        channel_id="channel",
        video_id="v-api",
        start_date="2026-02-01",
        end_date="2026-02-02",
    )
    assert report.source == "youtube_analytics_api"
    assert report.video_id == "v-api"
    summary = summarize_report(tmp_path / "api.db", report.report_id)
    assert summary.metrics["views"] == 77


def test_v16_database_migrates_to_v19_without_project_data_loss(tmp_path):
    database = tmp_path / "migration.db"
    initialize_database(database)
    project = DocumentaryProject(title="Analytics migration")
    ProjectRepository(database).save(project)
    with database_connection(database) as connection:
        _drop_v17_analytics(connection)
                for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")

        connection.execute("PRAGMA user_version=16")

    initialize_database(database)
    with database_connection(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        stored = ProjectRepository(database).get_by_id(project.project_id)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    assert version == 19
    assert stored == project
    assert violations == []


def test_v16_to_v17_migration_rolls_back_atomically(tmp_path, monkeypatch):
    from wanger_academy_engine import storage

    database = tmp_path / "rollback.db"
    initialize_database(database)
    with database_connection(database) as connection:
        _drop_v17_analytics(connection)
                for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")

        connection.execute("PRAGMA user_version=16")

    original = storage._migrate_v16_to_v17

    def fail_after_schema_creation(connection):
        original(connection)
        raise RuntimeError("forced analytics migration failure")

    monkeypatch.setattr(storage, "_migrate_v16_to_v17", fail_after_schema_creation)
    with pytest.raises(RuntimeError, match="forced analytics migration failure"):
        initialize_database(database)

    with database_connection(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='youtube_analytics_snapshots'"
        ).fetchone()
    assert version == 16
    assert table is None


def test_analytics_snapshot_and_daily_rows_are_append_only(tmp_path):
    database = tmp_path / "append-only.db"
    report = save_report(
        database,
        channel_id="channel",
        start_date="2026-03-01",
        end_date="2026-03-01",
        source="csv_import",
        rows=[_row("2026-03-01", "v1", 1)],
    )
    with pytest.raises(sqlite3.IntegrityError, match="immutable snapshots"):
        with database_connection(database) as connection:
            connection.execute(
                "DELETE FROM youtube_analytics_daily_metrics WHERE report_id=?",
                (report.report_id,),
            )


def test_google_analytics_adapter_uses_response_header_order(monkeypatch):
    import sys
    import types

    class FakeRequest:
        def execute(self):
            return {
                "columnHeaders": [
                    {"name": "views"},
                    {"name": "day"},
                    {"name": "likes"},
                ],
                "rows": [[321, "2026-04-03", 17]],
            }

    class FakeReports:
        def query(self, **kwargs):
            assert kwargs["ids"] == "channel==MINE"
            assert kwargs["dimensions"] == "day"
            assert kwargs["filters"] == "video==video-9"
            assert kwargs["metrics"] == ",".join(
                __import__(
                    "wanger_academy_engine.youtube_analytics",
                    fromlist=["API_METRICS"],
                ).API_METRICS
            )
            return FakeRequest()

    class FakeClient:
        def reports(self):
            return FakeReports()

    discovery = types.ModuleType("googleapiclient.discovery")
    discovery.build = lambda *args, **kwargs: FakeClient()
    package = types.ModuleType("googleapiclient")
    package.discovery = discovery
    monkeypatch.setitem(sys.modules, "googleapiclient", package)
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", discovery)

    provider = GoogleAnalyticsProvider(object())
    rows = provider.daily_video_report("video-9", date(2026, 4, 1), date(2026, 4, 5))
    assert len(rows) == 1
    assert rows[0].day == date(2026, 4, 3)
    assert rows[0].metrics["views"] == 321
    assert rows[0].metrics["likes"] == 17


def test_analytics_cli_import_list_and_report(tmp_path, capsys):
    from wanger_academy_engine.cli import main

    csv_path = _write_csv(
        tmp_path / "cli.csv",
        [
            {
                "date": "2026-05-01",
                "video_id": "cli-video",
                "views": "44",
            }
        ],
    )
    database = tmp_path / "cli.db"
    result = main(
        [
            "--database",
            str(database),
            "analytics",
            "import",
            str(csv_path),
            "--channel-id",
            "channel",
            "--start-date",
            "2026-05-01",
            "--end-date",
            "2026-05-01",
        ]
    )
    output = capsys.readouterr().out
    assert result == 0
    report_id = next(
        line.removeprefix("Analytics report saved: ")
        for line in output.splitlines()
        if line.startswith("Analytics report saved:")
    )

    assert main(["--database", str(database), "analytics", "list"]) == 0
    assert report_id in capsys.readouterr().out
    assert main(["--database", str(database), "analytics", "report", report_id]) == 0
    report_output = capsys.readouterr().out
    assert '"views": 44' in report_output
    assert "Returned data: 2026-05-01 to 2026-05-01" in report_output


def test_google_analytics_adapter_paginates_without_truncating_long_ranges(
    monkeypatch,
):
    import sys
    import types

    start = date(2026, 1, 1)
    calls = []

    class FakeRequest:
        def __init__(self, offset):
            self.offset = offset

        def execute(self):
            count = 200 if self.offset == 1 else 1
            rows = [
                [(start + timedelta(days=self.offset - 1 + index)).isoformat(), 1]
                for index in range(count)
            ]
            return {
                "columnHeaders": [
                    {"name": "day"},
                    {"name": "views"},
                ],
                "rows": rows,
            }

    class FakeReports:
        def query(self, **kwargs):
            calls.append(kwargs["startIndex"])
            return FakeRequest(kwargs["startIndex"])

    class FakeClient:
        def reports(self):
            return FakeReports()

    discovery = types.ModuleType("googleapiclient.discovery")
    discovery.build = lambda *args, **kwargs: FakeClient()
    package = types.ModuleType("googleapiclient")
    package.__path__ = []
    package.discovery = discovery
    monkeypatch.setitem(sys.modules, "googleapiclient", package)
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", discovery)

    provider = GoogleAnalyticsProvider(object())
    rows = provider.daily_video_report(
        "video-paged", start, start + timedelta(days=200)
    )
    assert calls == [1, 201]
    assert len(rows) == 201
    assert rows[-1].day == start + timedelta(days=200)


def test_summary_detects_manual_analytics_database_tampering(tmp_path):
    database = tmp_path / "tampered.db"
    report = save_report(
        database,
        channel_id="channel",
        start_date="2026-06-01",
        end_date="2026-06-01",
        source="csv_import",
        rows=[_row("2026-06-01", "v1", 10)],
    )
    with database_connection(database) as connection:
        connection.execute("DROP TRIGGER youtube_analytics_daily_metrics_no_update")
        connection.execute(
            "UPDATE youtube_analytics_daily_metrics SET metrics_json=? "
            "WHERE report_id=?",
            ('{"views":999}', report.report_id),
        )
    with pytest.raises(AnalyticsError, match="SHA-256 integrity"):
        summarize_report(database, report.report_id)


def test_comparison_supports_channel_wide_snapshots(tmp_path):
    database = tmp_path / "channel-compare.db"
    earlier = save_report(
        database,
        channel_id="channel",
        start_date="2026-07-01",
        end_date="2026-07-07",
        source="csv_import",
        rows=[
            _row("2026-07-01", "video-a", 100),
            _row("2026-07-01", "video-b", 200),
        ],
    )
    later = save_report(
        database,
        channel_id="channel",
        start_date="2026-07-08",
        end_date="2026-07-14",
        source="csv_import",
        rows=[
            _row("2026-07-08", "video-a", 150),
            _row("2026-07-08", "video-b", 250),
        ],
    )
    assert earlier.video_id is None
    assert later.video_id is None
    result = compare_reports(database, earlier.report_id, later.report_id)
    assert result["deltas"]["views"]["earlier"] == 300
    assert result["deltas"]["views"]["later"] == 400
    assert len(result["coverage_warnings"]) == 2


def test_analytics_cli_rejects_noncanonical_dates(tmp_path):
    from wanger_academy_engine.cli import main

    database = tmp_path / "must-not-exist.db"
    with pytest.raises(SystemExit) as result:
        main(
            [
                "--database",
                str(database),
                "analytics",
                "import",
                str(tmp_path / "missing.csv"),
                "--channel-id",
                "channel",
                "--start-date",
                "20260101",
                "--end-date",
                "2026-01-02",
            ]
        )
    assert result.value.code == 2
    assert not database.exists()


def test_channel_resolution_requires_selection_when_account_has_multiple_channels():
    from wanger_academy_engine.youtube_analytics_cli import (
        _resolve_channel_id,
    )

    class FakeRequest:
        def execute(self):
            return {
                "items": [
                    {"id": "channel-one", "snippet": {"title": "First"}},
                    {"id": "channel-two", "snippet": {"title": "Second"}},
                ]
            }

    class FakeChannels:
        def list(self, **kwargs):
            assert kwargs["mine"] is True
            return FakeRequest()

    class FakeYouTube:
        def channels(self):
            return FakeChannels()

    with pytest.raises(AnalyticsError, match="multiple YouTube channels"):
        _resolve_channel_id(FakeYouTube(), None)
    assert _resolve_channel_id(FakeYouTube(), "channel-two") == "channel-two"


def test_channel_resolution_accepts_single_managed_channel():
    from wanger_academy_engine.youtube_analytics_cli import (
        _resolve_channel_id,
    )

    class FakeRequest:
        def execute(self):
            return {"items": [{"id": "only-channel"}]}

    class FakeChannels:
        def list(self, **kwargs):
            return FakeRequest()

    class FakeYouTube:
        def channels(self):
            return FakeChannels()

    assert _resolve_channel_id(FakeYouTube(), None) == "only-channel"


def test_project_with_analytics_history_cannot_be_deleted(tmp_path):
    database = tmp_path / "project-retention.db"
    project = DocumentaryProject(title="Analytics retention")
    ProjectRepository(database).save(project)
    save_report(
        database,
        channel_id="channel",
        project_id=str(project.project_id),
        start_date="2026-08-01",
        end_date="2026-08-01",
        source="csv_import",
        rows=[_row("2026-08-01", "v1", 1)],
    )
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with database_connection(database) as connection:
            connection.execute(
                "DELETE FROM projects WHERE project_id=?",
                (str(project.project_id),),
            )


def test_google_analytics_adapter_queries_selected_channel_id(monkeypatch):
    import sys
    import types

    class FakeRequest:
        def execute(self):
            return {
                "columnHeaders": [{"name": "day"}, {"name": "views"}],
                "rows": [["2026-09-01", 5]],
            }

    class FakeReports:
        def query(self, **kwargs):
            assert kwargs["ids"] == "channel==selected-channel"
            return FakeRequest()

    class FakeClient:
        def reports(self):
            return FakeReports()

    discovery = types.ModuleType("googleapiclient.discovery")
    discovery.build = lambda *args, **kwargs: FakeClient()
    package = types.ModuleType("googleapiclient")
    package.__path__ = []
    package.discovery = discovery
    monkeypatch.setitem(sys.modules, "googleapiclient", package)
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", discovery)

    provider = GoogleAnalyticsProvider(object(), channel_id="selected-channel")
    rows = provider.daily_video_report(
        "video-selected", date(2026, 9, 1), date(2026, 9, 2)
    )
    assert rows[0].metrics["views"] == 5


def test_analytics_oauth_requests_read_only_scopes_only():
    from wanger_academy_engine.youtube_analytics_cli import ANALYTICS_SCOPES

    assert set(ANALYTICS_SCOPES) == {
        "https://www.googleapis.com/auth/yt-analytics.readonly",
        "https://www.googleapis.com/auth/youtube.readonly",
    }
