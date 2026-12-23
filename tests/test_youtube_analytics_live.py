"""Opt-in read-only YouTube Analytics API smoke test."""

import os
from datetime import date
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("WANGER_YOUTUBE_ANALYTICS_LIVE") != "1",
    reason="set explicit read-only YouTube Analytics live-test environment variables",
)


def test_live_youtube_analytics_read_only_fetch():
    client_secrets = os.environ.get("WANGER_YOUTUBE_ANALYTICS_CLIENT_SECRETS")
    video_id = os.environ.get("WANGER_YOUTUBE_ANALYTICS_VIDEO_ID")
    channel_id = os.environ.get("WANGER_YOUTUBE_ANALYTICS_CHANNEL_ID")
    start_value = os.environ.get("WANGER_YOUTUBE_ANALYTICS_START_DATE")
    end_value = os.environ.get("WANGER_YOUTUBE_ANALYTICS_END_DATE")
    if not all((client_secrets, video_id, channel_id, start_value, end_value)):
        pytest.fail(
            "live Analytics test requires client secrets, channel ID, video ID, "
            "and dates"
        )
    path = Path(client_secrets)
    if path.is_symlink() or not path.is_file():
        pytest.fail("live Analytics client secrets must be a regular non-symlink file")

    from google_auth_oauthlib.flow import InstalledAppFlow

    from wanger_academy_engine.youtube_analytics import (
        GoogleAnalyticsProvider,
    )
    from wanger_academy_engine.youtube_analytics_cli import ANALYTICS_SCOPES

    flow = InstalledAppFlow.from_client_secrets_file(
        str(path), ANALYTICS_SCOPES
    )
    credentials = flow.run_local_server(host="localhost", port=0, open_browser=True)
    provider = GoogleAnalyticsProvider(credentials, channel_id=channel_id)
    rows = provider.daily_video_report(
        video_id,
        date.fromisoformat(start_value),
        date.fromisoformat(end_value),
    )
    assert rows
    assert all(row.video_id == video_id for row in rows)
