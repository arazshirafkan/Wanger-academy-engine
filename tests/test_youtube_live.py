"""Opt-in live YouTube smoke test; private uploads only."""

import os
from pathlib import Path

import pytest

from wanger_academy_engine.youtube_publishing import (
    GoogleYouTubeProvider,
    start_upload,
)

_REQUIRED = (
    "WANGER_YOUTUBE_LIVE_TEST_APPROVED",
    "WANGER_YOUTUBE_CLIENT_SECRETS",
    "WANGER_YOUTUBE_PACKAGE",
    "WANGER_YOUTUBE_STATE_DB",
)
_ENABLED = all(os.environ.get(name) for name in _REQUIRED) and (
    os.environ.get("WANGER_YOUTUBE_LIVE_TEST_APPROVED") == "1"
)


@pytest.mark.skipif(
    not _ENABLED,
    reason="set explicit private-only YouTube live-test environment variables",
)
def test_live_youtube_upload_is_private_only():
    secrets = Path(os.environ["WANGER_YOUTUBE_CLIENT_SECRETS"])
    package = Path(os.environ["WANGER_YOUTUBE_PACKAGE"])
    state_db = Path(os.environ["WANGER_YOUTUBE_STATE_DB"])
    credentials = GoogleYouTubeProvider.authenticate(str(secrets))
    provider = GoogleYouTubeProvider(credentials)
    state = start_upload(
        package,
        state_db,
        provider,
        approved=True,
        visibility="private",
    )
    assert state.status == "uploaded"
    assert state.video_id
    assert state.visibility == "private"
