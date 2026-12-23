"""CLI for importing, fetching, comparing, and reviewing YouTube analytics."""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from wanger_academy_engine.youtube_analytics import (
    AnalyticsError,
    GoogleAnalyticsProvider,
    compare_reports,
    fetch_video_report,
    get_report,
    import_csv_report,
    list_reports,
    summarize_report,
)
from wanger_academy_engine.youtube_audience import (
    AudienceAnalyticsError,
    GoogleAudienceAnalyticsProvider,
    fetch_audience_report,
    get_audience_report,
)


def _parse_iso_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD")
    return parsed


ANALYTICS_SCOPES = [
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def add_analytics_parser(commands: argparse._SubParsersAction) -> None:
    analytics = commands.add_parser(
        "analytics", help="collect and analyze YouTube performance data"
    )
    actions = analytics.add_subparsers(dest="analytics_command", required=True)

    imported = actions.add_parser("import", help="import a UTF-8 analytics CSV")
    imported.add_argument("csv_file", type=Path)
    imported.add_argument("--channel-id", required=True)
    imported.add_argument("--start-date", type=_parse_iso_date, required=True)
    imported.add_argument("--end-date", type=_parse_iso_date, required=True)
    imported.add_argument("--project-id")

    fetch = actions.add_parser(
        "fetch", help="fetch daily metrics for one video using read-only OAuth"
    )
    fetch.add_argument("--video-id", required=True)
    fetch.add_argument(
        "--channel-id",
        help="select one of the channels managed by the authenticated Google account",
    )
    fetch.add_argument("--start-date", type=_parse_iso_date, required=True)
    fetch.add_argument("--end-date", type=_parse_iso_date, required=True)
    fetch.add_argument("--client-secrets", type=Path, required=True)
    fetch.add_argument("--account-key", default="default")
    fetch.add_argument("--project-id")

    # fmt: off
    audience_fetch = actions.add_parser(
        "audience-fetch",
        help="fetch read-only traffic-source or audience-retention analytics",
    )
    audience_fetch.add_argument(
        "--kind", choices=("traffic_sources", "retention"), required=True
    )
    audience_fetch.add_argument(
        "--video-id", help="required for retention; optional for traffic sources"
    )
    audience_fetch.add_argument("--channel-id", help="select a managed channel")
    audience_fetch.add_argument("--start-date", type=_parse_iso_date, required=True)
    audience_fetch.add_argument("--end-date", type=_parse_iso_date, required=True)
    audience_fetch.add_argument("--client-secrets", type=Path, required=True)
    audience_fetch.add_argument("--account-key", default="default")
    audience_fetch.add_argument("--project-id")

    audience_report = actions.add_parser(
        "audience-report", help="verify and display an audience analytics snapshot"
    )
    audience_report.add_argument("report_id")
    # fmt: on

    report = actions.add_parser("report", help="summarize one immutable report")
    report.add_argument("report_id")

    compare = actions.add_parser("compare", help="compare two equal-length periods")
    compare.add_argument("earlier_report_id")
    compare.add_argument("later_report_id")

    listing = actions.add_parser("list", help="list stored analytics snapshots")
    listing.add_argument("--project-id")
    listing.add_argument("--limit", type=int, default=20)


def _authenticate(client_secrets: Path, account_key: str):
    if (
        client_secrets.is_symlink()
        or not client_secrets.is_file()
        or client_secrets.stat().st_size > 1024 * 1024
    ):
        raise AnalyticsError(
            "OAuth client secrets must be a regular file no larger than 1 MiB"
        )
    if not account_key or len(account_key) > 128:
        raise AnalyticsError("account key must contain 1 to 128 characters")
    try:
        import keyring
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise AnalyticsError("install the 'youtube' optional dependencies") from exc
    service = "wanger-academy-youtube-analytics"
    try:
        token = keyring.get_password(service, account_key)
    except Exception as exc:
        raise AnalyticsError(
            "OS keyring is unavailable for analytics credentials"
        ) from exc
    credentials = None
    if token:
        try:
            payload = json.loads(token)
            granted = set(payload.get("scopes", []))
            if set(ANALYTICS_SCOPES).issubset(granted):
                credentials = Credentials.from_authorized_user_info(
                    payload, ANALYTICS_SCOPES
                )
        except (AttributeError, ValueError, TypeError, KeyError):
            try:
                keyring.delete_password(service, account_key)
            except Exception:
                pass
    if credentials and credentials.expired and credentials.refresh_token:
        from google.auth.transport.requests import Request

        try:
            credentials.refresh(Request())
        except Exception:
            credentials = None
        else:
            try:
                keyring.set_password(service, account_key, credentials.to_json())
            except Exception as exc:
                raise AnalyticsError(
                    "OS keyring could not store refreshed analytics credentials"
                ) from exc
    if not credentials or not credentials.valid:
        try:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(client_secrets), ANALYTICS_SCOPES
            )
            credentials = flow.run_local_server(
                host="localhost",
                port=0,
                open_browser=True,
                access_type="offline",
                prompt="consent",
            )
        except Exception as exc:
            raise AnalyticsError(
                "Google OAuth failed; check the Desktop client and consent setup"
            ) from exc
        try:
            keyring.set_password(service, account_key, credentials.to_json())
        except Exception as exc:
            raise AnalyticsError(
                "OS keyring could not store analytics credentials"
            ) from exc
    return credentials


def _resolve_channel_id(youtube, requested_id: str | None) -> str:
    page_token = None
    channels = []
    for _ in range(10):
        parameters = {"part": "id,snippet", "mine": True, "maxResults": 50}
        if page_token:
            parameters["pageToken"] = page_token
        response = youtube.channels().list(**parameters).execute()
        page = response.get("items", [])
        channels.extend(page)
        if requested_id:
            selected = next(
                (item for item in page if item.get("id") == requested_id), None
            )
            if selected:
                return selected["id"]
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    if requested_id:
        raise AnalyticsError(
            "the selected channel is not managed by the authenticated Google account"
        )
    if len(channels) == 1 and not page_token:
        return channels[0]["id"]
    if not channels:
        raise AnalyticsError("the authenticated Google account has no YouTube channel")
    choices = [
        f"{item.get('snippet', {}).get('title', 'Untitled')} ({item.get('id', '?')})"
        for item in channels
    ]
    raise AnalyticsError(
        "multiple YouTube channels are managed by this account; rerun with "
        "--channel-id. Available channels: " + "; ".join(choices)
    )


def handle_analytics_command(args: argparse.Namespace) -> int:
    database_path = args.database
    try:
        if args.analytics_command == "import":
            report = import_csv_report(
                args.csv_file,
                database_path,
                channel_id=args.channel_id,
                start_date=args.start_date,
                end_date=args.end_date,
                project_id=args.project_id,
            )
            print(f"Analytics report saved: {report.report_id}")
            print(f"Rows: {report.row_count}")
            print(f"SHA-256: {report.data_sha256}")
            return 0
        if args.analytics_command == "fetch":
            credentials = _authenticate(args.client_secrets, args.account_key)
            try:
                from googleapiclient.discovery import build
            except ImportError as exc:
                raise AnalyticsError(
                    "install the 'youtube' optional dependencies"
                ) from exc

            try:
                youtube = build(
                    "youtube", "v3", credentials=credentials, cache_discovery=False
                )
            except Exception as exc:
                raise AnalyticsError(
                    "could not initialize the YouTube Data API client"
                ) from exc
            try:
                channel_id = _resolve_channel_id(youtube, args.channel_id)
            except Exception as exc:
                if isinstance(exc, AnalyticsError):
                    raise
                status = getattr(getattr(exc, "resp", None), "status", None)
                raise AnalyticsError(
                    "YouTube channel lookup failed "
                    f"(HTTP {status or 'unknown'}); check read-only OAuth access"
                ) from exc
            provider = GoogleAnalyticsProvider(credentials, channel_id=channel_id)
            report = fetch_video_report(
                provider,
                database_path,
                channel_id=channel_id,
                video_id=args.video_id,
                start_date=args.start_date,
                end_date=args.end_date,
                project_id=args.project_id,
            )
            print(f"Analytics report saved: {report.report_id}")
            print(f"Rows: {report.row_count}")
            print(f"SHA-256: {report.data_sha256}")
            print("Note: YouTube Analytics data is delayed and is not real-time.")
            return 0
        # fmt: off
        if args.analytics_command == "audience-fetch":
            if args.kind == "retention" and not args.video_id:
                raise AudienceAnalyticsError("retention reports require --video-id")
            credentials = _authenticate(args.client_secrets, args.account_key)
            try:
                from googleapiclient.discovery import build
                youtube = build(
                    "youtube", "v3", credentials=credentials, cache_discovery=False
                )
                channel_id = _resolve_channel_id(youtube, args.channel_id)
            except Exception as exc:
                if isinstance(exc, AnalyticsError):
                    raise
                status = getattr(getattr(exc, "resp", None), "status", None)
                raise AnalyticsError(
                    "YouTube channel lookup failed "
                    f"(HTTP {status or 'unknown'}); check read-only OAuth access"
                ) from exc
            provider = GoogleAudienceAnalyticsProvider(credentials, channel_id)
            report = fetch_audience_report(
                provider, database_path, channel_id=channel_id, kind=args.kind,
                start_date=args.start_date, end_date=args.end_date,
                video_id=args.video_id, project_id=args.project_id,
            )
            print(f"Audience analytics report saved: {report.report_id}")
            print(f"Kind: {report.kind}")
            print(f"Rows: {report.row_count}")
            print(f"SHA-256: {report.data_sha256}")
            print(
                "Note: YouTube Analytics data is delayed and may be "
                "privacy-thresholded."
            )
            return 0
        if args.analytics_command == "audience-report":
            print(json.dumps(
                get_audience_report(database_path, args.report_id),
                indent=2, sort_keys=True,
            ))
            return 0
        # fmt: on
        if args.analytics_command == "report":
            report = get_report(database_path, args.report_id)
            if report is None:
                raise AnalyticsError("analytics report not found")
            summary = summarize_report(database_path, args.report_id)
            print(f"Report: {report.report_id}")
            print(f"Requested period: {report.period_start} to {report.period_end}")
            print(f"Returned data: {report.coverage_start} to {report.coverage_end}")
            print(f"Video: {report.video_id or 'multiple'}")
            print(f"Source: {report.source}")
            print(f"Rows: {summary.row_count}")
            print(json.dumps(summary.metrics, indent=2, sort_keys=True))
            return 0
        if args.analytics_command == "compare":
            result = compare_reports(
                database_path, args.earlier_report_id, args.later_report_id
            )
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0
        if args.analytics_command == "list":
            reports = list_reports(
                database_path, project_id=args.project_id, limit=args.limit
            )
            if not reports:
                print("No analytics reports found.")
                return 0
            for report in reports:
                print(
                    f"{report.report_id} | {report.period_start}.."
                    f"{report.period_end} | data={report.coverage_start}.."
                    f"{report.coverage_end} | {report.video_id or 'multiple'} | "
                    f"{report.source} | rows={report.row_count}"
                )
            return 0
        return 2
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Analytics error: {exc}", file=sys.stderr)
        return 2
