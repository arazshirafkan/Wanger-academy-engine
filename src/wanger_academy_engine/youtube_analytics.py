"""Immutable YouTube analytics ingestion, comparison, and editorial guidance."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Protocol

from wanger_academy_engine.storage import database_connection, initialize_database

METRICS = (
    "views",
    "estimatedMinutesWatched",
    "averageViewDuration",
    "averageViewPercentage",
    "likes",
    "comments",
    "shares",
    "subscribersGained",
    "subscribersLost",
    "impressions",
    "impressionClickThroughRate",
)
API_METRICS = (
    "views",
    "estimatedMinutesWatched",
    "averageViewDuration",
    "averageViewPercentage",
    "likes",
    "comments",
    "shares",
    "subscribersGained",
    "subscribersLost",
)
INTEGER_METRICS = {
    "views",
    "likes",
    "comments",
    "shares",
    "subscribersGained",
    "subscribersLost",
    "impressions",
}
CSV_ALIASES = {
    "date": "day",
    "day": "day",
    "video_id": "video_id",
    "videoId": "video_id",
    "video_title": "video_title",
    "videoTitle": "video_title",
    **{name: name for name in METRICS},
    **{
        "".join(("_" + char.lower()) if char.isupper() else char for char in name): name
        for name in METRICS
    },
}


class AnalyticsError(ValueError):
    """Analytics input, persistence, or provider operation is invalid."""


@dataclass(frozen=True)
class AnalyticsRow:
    day: date
    video_id: str
    video_title: str | None
    metrics: dict[str, int | float | None]


@dataclass(frozen=True)
class AnalyticsReport:
    report_id: str
    project_id: str | None
    channel_id: str
    video_id: str | None
    period_start: date
    period_end: date
    coverage_start: date
    coverage_end: date
    source: str
    fetched_at: str
    data_sha256: str
    row_count: int


@dataclass(frozen=True)
class AnalyticsSummary:
    row_count: int
    metrics: dict[str, int | float | None]


class AnalyticsProvider(Protocol):
    def daily_video_report(
        self, video_id: str, start_date: date, end_date: date
    ) -> list[AnalyticsRow]: ...


def _validate_date(value: str | date, label: str) -> date:
    if isinstance(value, datetime):
        raise AnalyticsError(f"{label} must be a date, not a datetime")
    try:
        parsed = value if isinstance(value, date) else date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise AnalyticsError(f"{label} must use YYYY-MM-DD") from exc
    if parsed.isoformat() != str(value):
        raise AnalyticsError(f"{label} must use YYYY-MM-DD")
    return parsed


def _validate_identifier(value: Any, label: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 128
        or not value.isascii()
        or any(not (character.isalnum() or character in "_-") for character in value)
    ):
        raise AnalyticsError(f"{label} must contain only ASCII letters, digits, _ or -")
    return value


def _number(value: Any, metric: str) -> int | float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise AnalyticsError(f"{metric} must be numeric") from exc
    if not math.isfinite(number) or number < 0:
        raise AnalyticsError(f"{metric} must be finite and non-negative")
    if metric in INTEGER_METRICS:
        if not number.is_integer():
            raise AnalyticsError(f"{metric} must be a whole number")
        return int(number)
    if metric in {"averageViewPercentage", "impressionClickThroughRate"}:
        if number > 100:
            raise AnalyticsError(f"{metric} must be between 0 and 100")
    return number


def _normalize_rows(
    rows: list[AnalyticsRow], start: date, end: date
) -> list[AnalyticsRow]:
    if not rows:
        raise AnalyticsError("analytics report contains no daily rows")
    seen: set[tuple[date, str]] = set()
    normalized = []
    for row in rows:
        day = _validate_date(row.day, "row day")
        video_id = _validate_identifier(row.video_id, "video ID")
        if row.video_title and (
            len(row.video_title) > 500 or "\\x00" in row.video_title
        ):
            raise AnalyticsError("video title exceeds the 500-character limit")
        if not start <= day <= end:
            raise AnalyticsError("analytics row day is outside the report period")
        key = (day, video_id)
        if key in seen:
            raise AnalyticsError("duplicate day/video row in analytics report")
        seen.add(key)
        metrics = {
            metric: _number(row.metrics.get(metric), metric) for metric in METRICS
        }
        if not any(value is not None for value in metrics.values()):
            raise AnalyticsError("each row must contain at least one metric")
        title = row.video_title.strip() if row.video_title else None
        normalized.append(AnalyticsRow(day, video_id, title or None, metrics))
    return sorted(normalized, key=lambda item: (item.day, item.video_id))


def import_csv_report(
    csv_path: str | Path,
    database_path: str | Path,
    *,
    channel_id: str,
    start_date: str | date,
    end_date: str | date,
    project_id: str | None = None,
) -> AnalyticsReport:
    """Import a YouTube Studio/API CSV export without making network requests."""
    path = Path(csv_path)
    if path.is_symlink() or not path.is_file():
        raise AnalyticsError("CSV input must be an existing regular non-symlink file")
    if path.stat().st_size > 20 * 1024 * 1024:
        raise AnalyticsError("CSV input exceeds the 20 MiB limit")
    start = _validate_date(start_date, "start date")
    end = _validate_date(end_date, "end date")
    if start > end:
        raise AnalyticsError("start date must not be after end date")
    if not channel_id.strip() or len(channel_id) > 128:
        raise AnalyticsError("channel ID is required")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not reader.fieldnames:
                raise AnalyticsError("CSV file must include a header row")
            mapped = [CSV_ALIASES.get(name.strip()) for name in reader.fieldnames]
            if "day" not in mapped or "video_id" not in mapped:
                raise AnalyticsError("CSV must include date/day and video_id columns")
            if len(set(mapped)) != len([item for item in mapped if item is not None]):
                raise AnalyticsError("CSV contains duplicate recognized columns")
            rows = []
            for raw in reader:
                values = {
                    mapped[index]: value
                    for index, value in enumerate(raw.values())
                    if index < len(mapped) and mapped[index] is not None
                }
                rows.append(
                    AnalyticsRow(
                        _validate_date(values["day"], "CSV day"),
                        values["video_id"],
                        values.get("video_title"),
                        {metric: values.get(metric) for metric in METRICS},
                    )
                )
    except UnicodeDecodeError as exc:
        raise AnalyticsError("CSV must be UTF-8 encoded") from exc
    except csv.Error as exc:
        raise AnalyticsError("CSV file is malformed") from exc
    except OSError as exc:
        raise AnalyticsError(f"cannot read analytics CSV: {exc}") from exc
    return save_report(
        database_path,
        channel_id=channel_id,
        start_date=start,
        end_date=end,
        rows=rows,
        source="csv_import",
        project_id=project_id,
    )


def save_report(
    database_path: str | Path,
    *,
    channel_id: str,
    start_date: str | date,
    end_date: str | date,
    rows: list[AnalyticsRow],
    source: str,
    project_id: str | None = None,
) -> AnalyticsReport:
    """Persist a new immutable analytics snapshot with canonical content hash."""
    initialize_database(database_path)
    start = _validate_date(start_date, "start date")
    end = _validate_date(end_date, "end date")
    if start > end or not channel_id.strip() or len(channel_id.strip()) > 128:
        raise AnalyticsError("invalid report period or channel ID")
    if source not in {"csv_import", "youtube_analytics_api"}:
        raise AnalyticsError("unsupported analytics source")
    normalized = _normalize_rows(rows, start, end)
    video_ids = {row.video_id for row in normalized}
    video_id = next(iter(video_ids)) if len(video_ids) == 1 else None
    canonical_rows = [
        {
            "day": row.day.isoformat(),
            "video_id": row.video_id,
            "video_title": row.video_title,
            "metrics": row.metrics,
        }
        for row in normalized
    ]
    serialized = json.dumps(
        canonical_rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    report = AnalyticsReport(
        str(uuid.uuid4()),
        project_id,
        channel_id.strip(),
        video_id,
        start,
        end,
        normalized[0].day,
        normalized[-1].day,
        source,
        datetime.now(UTC).isoformat(),
        digest,
        len(normalized),
    )
    with database_connection(database_path, immediate=True) as connection:
        if (
            project_id is not None
            and connection.execute(
                "SELECT 1 FROM projects WHERE project_id=?", (project_id,)
            ).fetchone()
            is None
        ):
            raise AnalyticsError("project ID does not exist")
        connection.execute(
            """
            INSERT INTO youtube_analytics_snapshots (
                report_id, project_id, channel_id, video_id, period_start,
                period_end, coverage_start, coverage_end, source, fetched_at,
                data_sha256, row_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report.report_id,
                report.project_id,
                report.channel_id,
                report.video_id,
                report.period_start.isoformat(),
                report.period_end.isoformat(),
                report.coverage_start.isoformat(),
                report.coverage_end.isoformat(),
                report.source,
                report.fetched_at,
                report.data_sha256,
                report.row_count,
            ),
        )
        for row in normalized:
            connection.execute(
                """
                INSERT INTO youtube_analytics_daily_metrics (
                    row_id, report_id, day, video_id, video_title, metrics_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    report.report_id,
                    row.day.isoformat(),
                    row.video_id,
                    row.video_title,
                    json.dumps(row.metrics, sort_keys=True, separators=(",", ":")),
                ),
            )
    return report


def get_report(database_path: str | Path, report_id: str) -> AnalyticsReport | None:
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        row = connection.execute(
            """
            SELECT report_id, project_id, channel_id, video_id, period_start,
                   period_end, coverage_start, coverage_end, source, fetched_at,
                   data_sha256, row_count
            FROM youtube_analytics_snapshots WHERE report_id=?
            """,
            (report_id,),
        ).fetchone()
    if row is None:
        return None
    return AnalyticsReport(
        row[0],
        row[1],
        row[2],
        row[3],
        date.fromisoformat(row[4]),
        date.fromisoformat(row[5]),
        date.fromisoformat(row[6]),
        date.fromisoformat(row[7]),
        row[8],
        row[9],
        row[10],
        row[11],
    )


def list_reports(
    database_path: str | Path, *, project_id: str | None = None, limit: int = 20
) -> tuple[AnalyticsReport, ...]:
    initialize_database(database_path)
    if not 1 <= limit <= 100:
        raise AnalyticsError("report limit must be between 1 and 100")
    query = """
        SELECT report_id, project_id, channel_id, video_id, period_start,
               period_end, coverage_start, coverage_end, source, fetched_at,
               data_sha256, row_count
        FROM youtube_analytics_snapshots
    """
    parameters: tuple[Any, ...] = ()
    if project_id:
        query += " WHERE project_id=?"
        parameters = (project_id,)
    query += " ORDER BY fetched_at DESC, report_id DESC LIMIT ?"
    with database_connection(database_path) as connection:
        rows = connection.execute(query, (*parameters, limit)).fetchall()
    return tuple(
        AnalyticsReport(
            row[0],
            row[1],
            row[2],
            row[3],
            date.fromisoformat(row[4]),
            date.fromisoformat(row[5]),
            date.fromisoformat(row[6]),
            date.fromisoformat(row[7]),
            row[8],
            row[9],
            row[10],
            row[11],
        )
        for row in rows
    )


def summarize_report(database_path: str | Path, report_id: str) -> AnalyticsSummary:
    report = get_report(database_path, report_id)
    if report is None:
        raise AnalyticsError("analytics report not found")
    with database_connection(database_path) as connection:
        rows = connection.execute(
            """
            SELECT day, video_id, video_title, metrics_json
            FROM youtube_analytics_daily_metrics
            WHERE report_id=? ORDER BY day, video_id
            """,
            (report_id,),
        ).fetchall()
    if not rows or len(rows) != report.row_count:
        raise AnalyticsError("analytics snapshot row count does not match provenance")
    values = []
    canonical_rows = []
    for day, video_id, video_title, metrics_json in rows:
        metrics = json.loads(metrics_json)
        values.append(metrics)
        canonical_rows.append(
            {
                "day": day,
                "video_id": video_id,
                "video_title": video_title,
                "metrics": metrics,
            }
        )
    serialized = json.dumps(
        canonical_rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    if hashlib.sha256(serialized.encode("utf-8")).hexdigest() != report.data_sha256:
        raise AnalyticsError("analytics snapshot SHA-256 integrity check failed")
    totals: dict[str, int | float | None] = {}
    for metric in METRICS:
        present = [item[metric] for item in values if item.get(metric) is not None]
        totals[metric] = sum(present) if len(present) == len(values) else None
    views = totals["views"]
    impressions = totals["impressions"]
    # Averages and rates are weighted; summing daily percentages is invalid.
    if views and all(item.get("averageViewDuration") is not None for item in values):
        weighted = sum(
            item["averageViewDuration"] * (item.get("views") or 0) for item in values
        )
        totals["averageViewDuration"] = weighted / views
    else:
        totals["averageViewDuration"] = None
    if views and all(item.get("averageViewPercentage") is not None for item in values):
        weighted = sum(
            item["averageViewPercentage"] * (item.get("views") or 0) for item in values
        )
        totals["averageViewPercentage"] = weighted / views
    else:
        totals["averageViewPercentage"] = None
    if impressions and all(
        item.get("impressionClickThroughRate") is not None for item in values
    ):
        clicked = sum(
            item["impressionClickThroughRate"] * (item.get("impressions") or 0)
            for item in values
        )
        totals["impressionClickThroughRate"] = clicked / impressions
    else:
        totals["impressionClickThroughRate"] = None
    return AnalyticsSummary(len(rows), totals)


def compare_reports(
    database_path: str | Path, earlier_id: str, later_id: str
) -> dict[str, Any]:
    earlier = get_report(database_path, earlier_id)
    later = get_report(database_path, later_id)
    if earlier is None or later is None:
        raise AnalyticsError("both analytics report IDs must exist")
    if earlier.channel_id != later.channel_id:
        raise AnalyticsError("cannot compare reports from different channels")
    if earlier.video_id != later.video_id:
        raise AnalyticsError(
            "compare reports must cover the same video or channel-wide scope"
        )
    if earlier.project_id != later.project_id:
        raise AnalyticsError("cannot compare reports from different projects")
    if (earlier.period_end - earlier.period_start).days != (
        later.period_end - later.period_start
    ).days:
        raise AnalyticsError("comparison periods must have equal duration")
    if later.period_start <= earlier.period_end:
        raise AnalyticsError("comparison periods must not overlap")
    old = summarize_report(database_path, earlier_id).metrics
    new = summarize_report(database_path, later_id).metrics
    deltas = {}
    for metric in METRICS:
        before, after = old[metric], new[metric]
        if before is None or after is None:
            deltas[metric] = None
        else:
            deltas[metric] = {
                "earlier": before,
                "later": after,
                "absolute_change": after - before,
                "percentage_change": (
                    ((after - before) / before * 100) if before else None
                ),
            }
    coverage_warnings = []
    for label, report in (("earlier", earlier), ("later", later)):
        if (
            report.coverage_start > report.period_start
            or report.coverage_end < report.period_end
        ):
            coverage_warnings.append(
                f"{label} report has incomplete returned-date coverage "
                f"({report.coverage_start} to {report.coverage_end})"
            )
    if (
        (earlier.coverage_end - earlier.coverage_start).days
        != (later.coverage_end - later.coverage_start).days
    ):
        coverage_warnings.append(
            "returned data coverage durations differ; interpret period deltas "
            "cautiously"
        )
    return {
        "earlier_report": earlier_id,
        "later_report": later_id,
        "earlier_period": {
            "requested_start": earlier.period_start.isoformat(),
            "requested_end": earlier.period_end.isoformat(),
            "data_start": earlier.coverage_start.isoformat(),
            "data_end": earlier.coverage_end.isoformat(),
        },
        "later_period": {
            "requested_start": later.period_start.isoformat(),
            "requested_end": later.period_end.isoformat(),
            "data_start": later.coverage_start.isoformat(),
            "data_end": later.coverage_end.isoformat(),
        },
        "coverage_warnings": coverage_warnings,
        "deltas": deltas,
        "recommendations": improvement_recommendations(old, new),
    }


def improvement_recommendations(
    earlier: dict[str, Any], later: dict[str, Any]
) -> tuple[str, ...]:
    """Offer cautious diagnostics, never automated content/quality decisions."""
    advice = []
    old_views, new_views = earlier.get("views"), later.get("views")
    old_ctr = earlier.get("impressionClickThroughRate")
    new_ctr = later.get("impressionClickThroughRate")
    old_impressions = earlier.get("impressions")
    new_impressions = later.get("impressions")
    old_retention = earlier.get("averageViewPercentage")
    new_retention = later.get("averageViewPercentage")
    if (
        old_impressions is not None
        and new_impressions is not None
        and old_impressions >= 100
        and new_impressions >= 100
        and old_ctr is not None
        and new_ctr is not None
        and new_ctr <= old_ctr - 1.0
    ):
        advice.append(
            "Impression CTR fell by at least 1 percentage point; review "
            "title/thumbnail clarity and audience promise. This is a diagnostic, "
            "not proof of cause."
        )
    if (
        old_retention is not None
        and new_retention is not None
        and old_views is not None
        and new_views is not None
        and old_views >= 100
        and new_views >= 100
        and new_retention <= old_retention - 5.0
    ):
        advice.append(
            "Average view percentage fell by at least 5 points; inspect the opening, "
            "pacing, and chapter-to-promise match before changing the subject."
        )
    if (
        old_views is not None
        and new_views is not None
        and old_views >= 100
        and new_views >= 100
        and new_views < old_views * 0.7
    ):
        advice.append(
            "Views fell by more than 30%; check publication age, impressions, traffic "
            "sources, and seasonality before drawing conclusions."
        )
    if not advice:
        advice.append(
            "No high-confidence threshold signal. Keep collecting comparable periods "
            "and prioritize evidence quality, accuracy, and audience learning."
        )
    advice.append(
        "Never weaken claim evidence, source standards, rights clearance, or editorial "
        "approval to improve engagement metrics."
    )
    return tuple(advice)


class GoogleAnalyticsProvider:
    """Read-only YouTube Analytics API v2 adapter."""

    def __init__(self, credentials: Any, channel_id: str | None = None):
        try:
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise AnalyticsError("install the 'youtube' optional dependencies") from exc
        self.channel_id = (
            _validate_identifier(channel_id, "channel ID") if channel_id else None
        )
        try:
            self.client = build(
                "youtubeAnalytics", "v2", credentials=credentials, cache_discovery=False
            )
        except Exception as exc:
            raise AnalyticsError(
                "could not initialize the YouTube Analytics API client"
            ) from exc

    def daily_video_report(
        self, video_id: str, start_date: date, end_date: date
    ) -> list[AnalyticsRow]:
        video_id = _validate_identifier(video_id, "video ID")
        start_date = _validate_date(start_date, "start date")
        end_date = _validate_date(end_date, "end date")
        if start_date > end_date:
            raise AnalyticsError("start date must not be after end date")
        headers: list[str] | None = None
        rows: list[list[Any]] = []
        start_index = 1
        page_size = 200
        while start_index <= 10000:
            try:
                response = (
                    self.client.reports()
                    .query(
                        ids=(
                            f"channel=={self.channel_id}"
                            if self.channel_id
                            else "channel==MINE"
                        ),
                        startDate=start_date.isoformat(),
                        endDate=end_date.isoformat(),
                        metrics=",".join(API_METRICS),
                        dimensions="day",
                        filters=f"video=={video_id}",
                        sort="day",
                        maxResults=page_size,
                        startIndex=start_index,
                    )
                    .execute()
                )
            except Exception as exc:
                status = getattr(getattr(exc, "resp", None), "status", None)
                raise AnalyticsError(
                    "YouTube Analytics API request failed "
                    f"(HTTP {status or 'unknown'}); check scopes, API access, "
                    "date range, and channel eligibility"
                ) from exc
            page_headers = [item["name"] for item in response.get("columnHeaders", [])]
            if not page_headers or "day" not in page_headers:
                raise AnalyticsError("YouTube Analytics API returned invalid headers")
            if headers is None:
                headers = page_headers
            elif page_headers != headers:
                raise AnalyticsError("YouTube Analytics API changed report columns")
            page_rows = response.get("rows", [])
            rows.extend(page_rows)
            if len(page_rows) < page_size:
                break
            start_index += len(page_rows)
        if start_index > 10000 and len(rows) >= 10000:
            raise AnalyticsError("analytics report exceeds the 10,000-row safety limit")
        result = []
        for raw in rows:
            record = dict(zip(headers or [], raw, strict=True))
            result.append(
                AnalyticsRow(
                    _validate_date(record["day"], "API day"),
                    video_id,
                    None,
                    {metric: record.get(metric) for metric in METRICS},
                )
            )
        return result


def fetch_video_report(
    provider: AnalyticsProvider,
    database_path: str | Path,
    *,
    channel_id: str,
    video_id: str,
    start_date: str | date,
    end_date: str | date,
    project_id: str | None = None,
) -> AnalyticsReport:
    start = _validate_date(start_date, "start date")
    end = _validate_date(end_date, "end date")
    if start > end:
        raise AnalyticsError("invalid report period")
    video_id = _validate_identifier(video_id, "video ID")
    rows = provider.daily_video_report(video_id, start, end)
    return save_report(
        database_path,
        channel_id=channel_id,
        start_date=start,
        end_date=end,
        rows=rows,
        source="youtube_analytics_api",
        project_id=project_id,
    )
