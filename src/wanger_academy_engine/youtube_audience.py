"""Audience and traffic-source analytics for Phase 11.

Reports are explicit, read-only API snapshots. They are stored independently
from daily performance totals because their dimensions and aggregation rules
are not interchangeable with per-video/day analytics.
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from wanger_academy_engine.storage import database_connection, initialize_database

# fmt: off

TRAFFIC_METRICS = ("engagedViews", "views", "estimatedMinutesWatched")
RETENTION_METRICS = (
    "audienceWatchRatio",
    "relativeRetentionPerformance",
    "startedWatching",
    "stoppedWatching",
)


class AudienceAnalyticsError(ValueError):
    """Invalid audience analytics input, snapshot, or provider response."""


@dataclass(frozen=True)
class AudienceReport:
    report_id: str
    channel_id: str
    video_id: str | None
    kind: str
    period_start: date
    period_end: date
    fetched_at: str
    row_count: int
    data_sha256: str
    project_id: str | None


def _identifier(value: str, label: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 128
        or not value.isascii()
        or any(not (c.isalnum() or c in "_-") for c in value)
    ):
        raise AudienceAnalyticsError(f"{label} must contain ASCII letters, digits, _ or -")  # noqa: E501
    return value


def _period(start: date, end: date) -> tuple[date, date]:
    if isinstance(start, datetime) or isinstance(end, datetime):
        raise AudienceAnalyticsError("report boundaries must be dates")
    if not isinstance(start, date) or not isinstance(end, date) or start > end:
        raise AudienceAnalyticsError("invalid report date range")
    if (end - start).days > 730:
        raise AudienceAnalyticsError("date range cannot exceed 731 calendar days")
    return start, end


def _number(value: Any, label: str) -> float | int | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise AudienceAnalyticsError(f"{label} must be numeric") from exc
    if not math.isfinite(number) or number < 0:
        raise AudienceAnalyticsError(f"{label} must be finite and non-negative")
    return int(number) if number.is_integer() else number


def _normalize_rows(kind: str, headers: list[str], rows: list[list[Any]]) -> list[dict[str, Any]]:  # noqa: E501
    dimension = "insightTrafficSourceType" if kind == "traffic_sources" else "elapsedVideoTimeRatio"  # noqa: E501
    metrics = TRAFFIC_METRICS if kind == "traffic_sources" else RETENTION_METRICS
    if not headers or dimension not in headers or not set(metrics).intersection(headers):  # noqa: E501
        raise AudienceAnalyticsError("API returned missing or unsupported report columns")  # noqa: E501
    if len(set(headers)) != len(headers):
        raise AudienceAnalyticsError("API returned duplicate report columns")
    normalized = []
    seen = set()
    for raw in rows:
        if len(raw) != len(headers):
            raise AudienceAnalyticsError("API row length does not match response headers")  # noqa: E501
        record = dict(zip(headers, raw, strict=True))
        key = record.get(dimension)
        if kind == "traffic_sources":
            if not isinstance(key, str) or not key or len(key) > 100:
                raise AudienceAnalyticsError("invalid traffic-source dimension")
        else:
            key = _number(key, dimension)
            if key is None or key > 1:
                raise AudienceAnalyticsError("elapsedVideoTimeRatio must be between 0 and 1")  # noqa: E501
        if key in seen:
            raise AudienceAnalyticsError("API returned duplicate dimension rows")
        seen.add(key)
        item: dict[str, Any] = {dimension: key}
        for metric in metrics:
            item[metric] = _number(record.get(metric), metric)
        relative = item.get("relativeRetentionPerformance")
        if relative is not None and relative > 1:
            raise AudienceAnalyticsError(
                "relativeRetentionPerformance must be between 0 and 1"
            )
        if not any(item[name] is not None for name in metrics):
            raise AudienceAnalyticsError("each API row must contain at least one metric")  # noqa: E501
        normalized.append(item)
    if not normalized:
        raise AudienceAnalyticsError("YouTube returned no audience analytics rows")
    return sorted(normalized, key=lambda item: str(item[dimension]))


class GoogleAudienceAnalyticsProvider:
    """Narrow read-only adapter for official YouTube Analytics channel reports."""

    def __init__(self, credentials: Any, channel_id: str):
        try:
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise AudienceAnalyticsError("install the 'youtube' optional dependencies") from exc  # noqa: E501
        self.channel_id = _identifier(channel_id, "channel ID")
        try:
            self.client = build("youtubeAnalytics", "v2", credentials=credentials, cache_discovery=False)  # noqa: E501
        except Exception as exc:
            raise AudienceAnalyticsError("could not initialize YouTube Analytics API") from exc  # noqa: E501

    def report(self, kind: str, start: date, end: date, video_id: str | None = None) -> tuple[list[str], list[list[Any]]]:  # noqa: E501
        start, end = _period(start, end)
        if kind not in {"traffic_sources", "retention"}:
            raise AudienceAnalyticsError("kind must be traffic_sources or retention")
        if kind == "retention" and not video_id:
            raise AudienceAnalyticsError("audience retention requires --video-id")
        if video_id:
            video_id = _identifier(video_id, "video ID")
        dimension = "insightTrafficSourceType" if kind == "traffic_sources" else "elapsedVideoTimeRatio"  # noqa: E501
        metrics = TRAFFIC_METRICS if kind == "traffic_sources" else RETENTION_METRICS
        headers: list[str] | None = None
        rows: list[list[Any]] = []
        start_index = 1
        page_size = 200
        while start_index <= 10000:
            params: dict[str, Any] = {
                "ids": f"channel=={self.channel_id}",
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
                "metrics": ",".join(metrics),
                "dimensions": dimension,
                "maxResults": page_size,
                "startIndex": start_index,
            }
            if video_id:
                params["filters"] = f"video=={video_id}"
            try:
                response = self.client.reports().query(**params).execute()
            except Exception as exc:
                status = getattr(getattr(exc, "resp", None), "status", None)
                raise AudienceAnalyticsError(
                    f"YouTube Analytics API {kind} query failed (HTTP {status or 'unknown'}); "  # noqa: E501
                    "check API enablement, read-only consent, channel eligibility, and date range"  # noqa: E501
                ) from exc
            page_headers = [column.get("name") for column in response.get("columnHeaders", [])]  # noqa: E501
            if headers is None:
                headers = page_headers
            elif page_headers != headers:
                raise AudienceAnalyticsError("API changed report columns between pages")
            page = response.get("rows", [])
            rows.extend(page)
            if len(page) < page_size:
                break
            start_index += len(page)
        if start_index > 10000 and len(rows) >= 10000:
            raise AudienceAnalyticsError("audience report exceeds the 10,000-row safety limit")  # noqa: E501
        return headers or [], rows


def save_audience_report(
    database_path: str | Path,
    *,
    channel_id: str,
    kind: str,
    start_date: date,
    end_date: date,
    headers: list[str],
    rows: list[list[Any]],
    video_id: str | None = None,
    project_id: str | None = None,
) -> AudienceReport:
    initialize_database(database_path)
    start, end = _period(start_date, end_date)
    channel_id = _identifier(channel_id, "channel ID")
    if kind not in {"traffic_sources", "retention"}:
        raise AudienceAnalyticsError("kind must be traffic_sources or retention")
    if kind == "retention" and not video_id:
        raise AudienceAnalyticsError("retention reports require a video ID")
    if video_id:
        video_id = _identifier(video_id, "video ID")
    normalized = _normalize_rows(kind, headers, rows)
    payload = {
        "kind": kind,
        "headers": headers,
        "rows": normalized,
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)  # noqa: E501
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    report = AudienceReport(
        str(uuid.uuid4()), channel_id, video_id, kind, start, end,
        datetime.now(UTC).isoformat(), len(normalized), digest, project_id
    )
    with database_connection(database_path, immediate=True) as connection:
        if project_id is not None and connection.execute(
            "SELECT 1 FROM projects WHERE project_id=?", (project_id,)
        ).fetchone() is None:
            raise AudienceAnalyticsError("project ID does not exist")
        connection.execute(
            """INSERT INTO youtube_audience_snapshots
            (report_id, channel_id, video_id, kind, period_start, period_end,
             fetched_at, row_count, data_sha256, project_id, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (report.report_id, channel_id, video_id, kind, start.isoformat(),
             end.isoformat(), report.fetched_at, report.row_count, digest,
             project_id, serialized),
        )
    return report


def fetch_audience_report(
    provider: GoogleAudienceAnalyticsProvider,
    database_path: str | Path,
    *,
    channel_id: str,
    kind: str,
    start_date: date,
    end_date: date,
    video_id: str | None = None,
    project_id: str | None = None,
) -> AudienceReport:
    headers, rows = provider.report(kind, start_date, end_date, video_id)
    return save_audience_report(
        database_path, channel_id=channel_id, kind=kind, start_date=start_date,
        end_date=end_date, headers=headers, rows=rows, video_id=video_id,
        project_id=project_id,
    )


def list_audience_reports(
    database_path: str | Path, *, project_id: str, limit: int = 100
) -> tuple[AudienceReport, ...]:
    """List a project's stored audience snapshots, newest first."""
    if not 1 <= limit <= 100:
        raise AudienceAnalyticsError("report limit must be between 1 and 100")
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        rows = connection.execute(
            """SELECT report_id, channel_id, video_id, kind, period_start,
                      period_end, fetched_at, row_count, data_sha256, project_id
               FROM youtube_audience_snapshots WHERE project_id=?
               ORDER BY fetched_at DESC, report_id DESC LIMIT ?""",
            (project_id, limit),
        ).fetchall()
    return tuple(
        AudienceReport(
            *row[:4], date.fromisoformat(row[4]), date.fromisoformat(row[5]), *row[6:]
        )
        for row in rows
    )


def get_audience_report(database_path: str | Path, report_id: str) -> dict[str, Any]:
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        row = connection.execute(
            """SELECT channel_id, video_id, kind, period_start, period_end,
                      fetched_at, row_count, data_sha256, project_id, payload_json
               FROM youtube_audience_snapshots WHERE report_id=?""",
            (report_id,),
        ).fetchone()
    if row is None:
        raise AudienceAnalyticsError("audience analytics report not found")
    payload = json.loads(row[9])
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)  # noqa: E501
    if hashlib.sha256(canonical.encode("utf-8")).hexdigest() != row[7]:
        raise AudienceAnalyticsError("audience snapshot SHA-256 integrity check failed")
    if len(payload.get("rows", [])) != row[6]:
        raise AudienceAnalyticsError("audience snapshot row count does not match provenance")  # noqa: E501
    recommendations = []
    if row[2] == "traffic_sources":
        values = payload["rows"]
        total = sum(item.get("views") or 0 for item in values)
        if total:
            ranked = sorted(values, key=lambda item: item.get("views") or 0, reverse=True)  # noqa: E501
            top = ranked[0]
            share = (top.get("views") or 0) / total * 100
            if share >= 70 and top["insightTrafficSourceType"] in {"EXT_URL", "NOTIFICATION", "ADVERTISING"}:  # noqa: E501
                recommendations.append(
                    "One acquisition source dominates this snapshot. Review whether the "  # noqa: E501
                    "audience is diversified before changing distribution; this is descriptive, not causal."  # noqa: E501
                )
            if any(item["insightTrafficSourceType"] == "YT_SEARCH" and (item.get("views") or 0) > 0 for item in values):  # noqa: E501
                recommendations.append(
                    "YouTube Search contributes views. Review whether the title and opening "  # noqa: E501
                    "deliver the search intent, without keyword-stuffing or weakening accuracy."  # noqa: E501
                )
            if any(item["insightTrafficSourceType"] == "SUGGESTED_VIDEO" and (item.get("views") or 0) > 0 for item in values):  # noqa: E501
                recommendations.append(
                    "Suggested-video traffic is present. Compare topic, audience promise, and "  # noqa: E501
                    "editorial continuity with adjacent videos before inferring why it occurred."  # noqa: E501
                )
    else:
        values = sorted(payload["rows"], key=lambda item: item["elapsedVideoTimeRatio"])
        weak = [item for item in values if item.get("audienceWatchRatio") is not None and item["audienceWatchRatio"] < 0.5]  # noqa: E501
        if weak:
            first = weak[0]["elapsedVideoTimeRatio"]
            recommendations.append(
                f"Retention is below 0.5 at one or more sampled points; first observed at "  # noqa: E501
                f"{first:.3f} of runtime. Inspect the corresponding segment and its promise, "  # noqa: E501
                "but do not treat this curve as proof of a specific cause."
            )
        peaks = [item for item in values if item.get("relativeRetentionPerformance") is not None and item["relativeRetentionPerformance"] > 0.5]  # noqa: E501
        if peaks:
            recommendations.append(
                "Some segments outperform YouTube's relative-retention baseline. Review their "  # noqa: E501
                "clarity and explanatory structure as candidates for future editorial learning."  # noqa: E501
            )
    if not recommendations:
        recommendations.append(
            "No conservative editorial signal was triggered. Preserve evidence quality, rights "  # noqa: E501
            "clearance, and human editorial approval."
        )
    recommendations.append(
        "Audience metrics describe observed behavior; they do not establish factual quality, "  # noqa: E501
        "viewer intent, causation, or scientific validity."
    )
    return {
        "report_id": report_id, "channel_id": row[0], "video_id": row[1],
        "kind": row[2], "period": {"start": row[3], "end": row[4]},
        "fetched_at": row[5], "row_count": row[6], "data_sha256": row[7],
        "project_id": row[8], "headers": payload["headers"], "rows": payload["rows"],
        "recommendations": recommendations,
    }

# fmt: on
