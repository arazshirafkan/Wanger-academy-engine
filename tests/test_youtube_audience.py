# fmt: off
from __future__ import annotations

import sqlite3
from datetime import date

import pytest

from wanger_academy_engine.storage import database_connection, initialize_database
from wanger_academy_engine.youtube_audience import (
    AudienceAnalyticsError,
    GoogleAudienceAnalyticsProvider,
    fetch_audience_report,
    get_audience_report,
    save_audience_report,
)


def test_v17_database_migrates_to_v19_and_preserves_existing_data(tmp_path):
    database = tmp_path / "migration.db"
    initialize_database(database)
    with database_connection(database) as connection:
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

        connection.execute("PRAGMA user_version=17")
        connection.execute("DROP TRIGGER IF EXISTS youtube_audience_snapshots_no_update")  # noqa: E501
        connection.execute("DROP TRIGGER IF EXISTS youtube_audience_snapshots_no_delete")  # noqa: E501
        connection.execute("DROP TABLE IF EXISTS youtube_audience_snapshots")
    initialize_database(database)
    with database_connection(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 19
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='youtube_audience_snapshots'"  # noqa: E501
        ).fetchone()
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_audience_migration_rolls_back_atomically(tmp_path, monkeypatch):
    from wanger_academy_engine import storage

    database = tmp_path / "rollback.db"
    initialize_database(database)
    with database_connection(database) as connection:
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

        connection.execute("PRAGMA user_version=17")
        connection.execute("DROP TRIGGER youtube_audience_snapshots_no_update")
        connection.execute("DROP TRIGGER youtube_audience_snapshots_no_delete")
        connection.execute("DROP TABLE youtube_audience_snapshots")
    original = storage._migrate_v17_to_v18

    def fail(connection):
        original(connection)
        raise RuntimeError("forced v18 failure")

    monkeypatch.setattr(storage, "_migrate_v17_to_v18", fail)
    with pytest.raises(RuntimeError, match="forced v18 failure"):
        initialize_database(database)
    with database_connection(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 17
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='youtube_audience_snapshots'"  # noqa: E501
        ).fetchone() is None


def test_traffic_source_snapshot_is_immutable_and_integrity_checked(tmp_path):
    database = tmp_path / "traffic.db"
    report = save_audience_report(
        database,
        channel_id="UC123",
        kind="traffic_sources",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 31),
        headers=["views", "insightTrafficSourceType", "estimatedMinutesWatched"],
        rows=[[700, "SUGGESTED_VIDEO", 300], [300, "YT_SEARCH", 120]],
    )
    result = get_audience_report(database, report.report_id)
    assert result["row_count"] == 2
    assert result["rows"][0]["insightTrafficSourceType"] == "SUGGESTED_VIDEO"
    assert any("Suggested-video" in item for item in result["recommendations"])
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with database_connection(database) as connection:
            connection.execute(
                "UPDATE youtube_audience_snapshots SET channel_id='other' WHERE report_id=?",  # noqa: E501
                (report.report_id,),
            )


def test_retention_snapshot_reports_sampled_segments_without_causal_claims(tmp_path):
    report = save_audience_report(
        tmp_path / "retention.db",
        channel_id="UC123",
        video_id="video123",
        kind="retention",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 31),
        headers=["elapsedVideoTimeRatio", "audienceWatchRatio", "relativeRetentionPerformance"],  # noqa: E501
        rows=[[0.0, 1.0, 0.6], [0.25, 0.4, 0.4], [0.5, 0.3, 0.8]],
    )
    result = get_audience_report(tmp_path / "retention.db", report.report_id)
    assert result["rows"][1]["elapsedVideoTimeRatio"] == 0.25
    advice = " ".join(result["recommendations"])
    assert "first observed at 0.250" in advice
    assert "do not treat this curve as proof" in advice
    assert "scientific validity" in advice


@pytest.mark.parametrize(
    ("kind", "headers", "rows", "message"),
    [
        (
            "other",
            ["elapsedVideoTimeRatio", "audienceWatchRatio"],
            [[0.2, 0.5]],
            "kind",
        ),
        (
            "retention",
            ["elapsedVideoTimeRatio", "audienceWatchRatio"],
            [[1.1, 0.5]],
            "between 0 and 1",
        ),
        (
            "retention",
            ["elapsedVideoTimeRatio", "relativeRetentionPerformance"],
            [[0.2, 1.1]],
            "relativeRetentionPerformance",
        ),  # noqa: E501
        ("traffic_sources", ["insightTrafficSourceType", "views"], [["SEARCH", -1]], "non-negative"),  # noqa: E501
        ("traffic_sources", ["insightTrafficSourceType", "views"], [["SEARCH", 1], ["SEARCH", 2]], "duplicate"),  # noqa: E501
        ("traffic_sources", ["insightTrafficSourceType", "views"], [["SEARCH"]], "row length"),  # noqa: E501
    ],
)
def test_invalid_audience_data_is_rejected(tmp_path, kind, headers, rows, message):
    with pytest.raises(AudienceAnalyticsError, match=message):
        save_audience_report(
            tmp_path / "invalid.db",
            channel_id="UC123",
            video_id="v1" if kind == "retention" else None,
            kind=kind,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 2),
            headers=headers,
            rows=rows,
        )


def test_retention_requires_video_id(tmp_path):
    with pytest.raises(AudienceAnalyticsError, match="require a video ID"):
        save_audience_report(
            tmp_path / "missing-video.db",
            channel_id="UC123",
            kind="retention",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 2),
            headers=["elapsedVideoTimeRatio", "audienceWatchRatio"],
            rows=[[0.2, 0.5]],
        )


def test_provider_uses_official_dimension_and_header_order(monkeypatch):
    import sys
    import types

    calls = []

    class Request:
        def execute(self):
            return {
                "columnHeaders": [
                    {"name": "views"},
                    {"name": "insightTrafficSourceType"},
                    {"name": "estimatedMinutesWatched"},
                ],
                "rows": [[17, "YT_SEARCH", 9.5]],
            }

    class Reports:
        def query(self, **kwargs):
            calls.append(kwargs)
            return Request()

    class Client:
        def reports(self):
            return Reports()

    discovery = types.ModuleType("googleapiclient.discovery")
    discovery.build = lambda *args, **kwargs: Client()
    package = types.ModuleType("googleapiclient")
    package.discovery = discovery
    monkeypatch.setitem(sys.modules, "googleapiclient", package)
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", discovery)

    provider = GoogleAudienceAnalyticsProvider(object(), "UC123")
    headers, rows = provider.report("traffic_sources", date(2026, 1, 1), date(2026, 1, 7))  # noqa: E501
    assert headers == ["views", "insightTrafficSourceType", "estimatedMinutesWatched"]
    assert rows == [[17, "YT_SEARCH", 9.5]]
    assert calls[0]["ids"] == "channel==UC123"
    assert calls[0]["dimensions"] == "insightTrafficSourceType"
    assert calls[0]["metrics"] == "engagedViews,views,estimatedMinutesWatched"
    assert "filters" not in calls[0]


def test_provider_retention_is_video_filtered(monkeypatch, tmp_path):
    import sys
    import types

    calls = []

    class Request:
        def execute(self):
            return {
                "columnHeaders": [
                    {"name": "elapsedVideoTimeRatio"},
                    {"name": "audienceWatchRatio"},
                    {"name": "relativeRetentionPerformance"},
                    {"name": "startedWatching"},
                    {"name": "stoppedWatching"},
                ],
                "rows": [[0.5, 0.6, 0.6, 100, 40]],
            }

    class Reports:
        def query(self, **kwargs):
            calls.append(kwargs)
            return Request()

    class Client:
        def reports(self):
            return Reports()

    discovery = types.ModuleType("googleapiclient.discovery")
    discovery.build = lambda *args, **kwargs: Client()
    package = types.ModuleType("googleapiclient")
    package.discovery = discovery
    monkeypatch.setitem(sys.modules, "googleapiclient", package)
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", discovery)

    provider = GoogleAudienceAnalyticsProvider(object(), "UC123")
    report = fetch_audience_report(
        provider,
        tmp_path / "retention.db",
        channel_id="UC123",
        kind="retention",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 7),
        video_id="v123",
    )
    assert report.video_id == "v123"
    assert calls[0]["dimensions"] == "elapsedVideoTimeRatio"
    assert calls[0]["filters"] == "video==v123"
