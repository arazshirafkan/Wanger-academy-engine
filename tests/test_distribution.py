import hashlib
import json
import zipfile
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest

from wanger_academy_engine.distribution import DistributionError, DistributionStore


def make_store(tmp_path):
    return DistributionStore(tmp_path / "distribution.sqlite3")


def add_channel(store, *, platform="youtube", workspace="w1", project="p1"):
    return store.add_channel(
        workspace,
        project,
        platform=platform,
        name="Main channel",
        settings={"language": "en", "default_visibility": "private"},
    )


def add_version(store, channel, *, key="episode-1", title="Bridge documentary"):
    return store.create_version(
        "w1",
        "p1",
        channel["channel_id"],
        content_key=key,
        title=title,
        body="# Bridge\n\nA reviewed documentary.",
        description="A bridge documentary.",
        metadata={"tags": ["bridge"]},
        created_by="editor-1",
    )


def test_channel_catalogue_is_workspace_and_project_scoped(tmp_path):
    store = make_store(tmp_path)
    channel = add_channel(store)
    assert store.channels("w1", "p1")[0]["channel_id"] == channel["channel_id"]
    assert store.channels("w2", "p1") == []
    assert store.channels("w1", "p2") == []
    with pytest.raises(DistributionError, match="credentials"):
        store.add_channel(
            "w1",
            "p1",
            platform="website",
            name="Unsafe",
            settings={"api_key": "must-not-be-stored"},
        )


def test_content_versions_are_immutable_and_increment_per_channel_key(tmp_path):
    store = make_store(tmp_path)
    channel = add_channel(store)
    first = add_version(store, channel)
    second = add_version(store, channel, title="Revised bridge documentary")
    other = add_version(store, channel, key="short-clip")
    assert [first["version"], second["version"], other["version"]] == [1, 2, 1]
    assert first["title"] == "Bridge documentary"
    assert second["title"] == "Revised bridge documentary"
    assert len(store.versions("w1", "p1", channel["channel_id"])) == 3


def test_schedule_requires_future_local_time_and_same_channel_version(tmp_path):
    store = make_store(tmp_path)
    youtube = add_channel(store)
    website = add_channel(store, platform="website")
    video = add_version(store, youtube)
    website_version = add_version(store, website, key="site")
    future = (
        datetime.now(UTC) + timedelta(days=2)
    ).astimezone().replace(tzinfo=None)
    local = future.isoformat(timespec="minutes")
    item = store.schedule(
        "w1",
        "p1",
        youtube["channel_id"],
        video["version_id"],
        local_datetime=local,
        timezone="UTC",
        approved_by="reviewer-1",
    )
    assert item["status"] == "scheduled"
    with pytest.raises(DistributionError, match="different channel"):
        store.schedule(
            "w1",
            "p1",
            youtube["channel_id"],
            website_version["version_id"],
            local_datetime=local,
            timezone="UTC",
            approved_by="reviewer-1",
        )
    with pytest.raises(DistributionError, match="future"):
        store.schedule(
            "w1",
            "p1",
            youtube["channel_id"],
            video["version_id"],
            local_datetime="2020-01-01T10:00",
            timezone="UTC",
            approved_by="reviewer-1",
        )


def test_schedule_cancel_publish_and_due_queue(tmp_path):
    store = make_store(tmp_path)
    channel = add_channel(store)
    version = add_version(store, channel)
    now = datetime.now(UTC)
    scheduled = store.schedule(
        "w1",
        "p1",
        channel["channel_id"],
        version["version_id"],
        local_datetime=(now + timedelta(minutes=5))
        .replace(tzinfo=None)
        .isoformat(timespec="minutes"),
        timezone="UTC",
        approved_by="reviewer-1",
    )
    due = store.due(now=(now + timedelta(minutes=6)).isoformat())
    assert due[0]["schedule_id"] == scheduled["schedule_id"]
    cancelled = store.cancel("w1", "p1", scheduled["schedule_id"])
    assert cancelled["status"] == "cancelled"
    with pytest.raises(DistributionError, match="pending schedule"):
        store.record_published(
            "w1",
            "p1",
            scheduled["schedule_id"],
            external_url="https://example.com/post",
        )
    second = store.schedule(
        "w1",
        "p1",
        channel["channel_id"],
        version["version_id"],
        local_datetime=(now + timedelta(minutes=10))
        .replace(tzinfo=None)
        .isoformat(timespec="minutes"),
        timezone="UTC",
        approved_by="reviewer-1",
    )
    published = store.record_published(
        "w1",
        "p1",
        second["schedule_id"],
        external_url="https://youtube.com/watch?v=abc",
    )
    assert published["status"] == "published"
    assert published["external_url"].startswith("https://")


def test_distribution_bundle_is_deterministic_except_generated_timestamp(tmp_path):
    store = make_store(tmp_path)
    channel = add_channel(store, platform="website")
    version = add_version(store, channel, title="<Bridge documentary>")
    package = store.export_bundle("w1", "p1", version["version_id"])
    assert package.startswith(b"PK")
    with zipfile.ZipFile(BytesIO(package)) as archive:
        names = set(archive.namelist())
        assert {
            "content.md",
            "metadata.json",
            "platform-post.json",
            "index.html",
            "manifest.json",
        } <= names
        page = archive.read("index.html").decode("utf-8")
        assert "&lt;Bridge documentary&gt;" in page
        manifest = json.loads(archive.read("manifest.json"))
        for name, digest in manifest["files"].items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == digest
    with pytest.raises(DistributionError, match="not found"):
        store.export_bundle("w2", "p1", version["version_id"])


def test_dst_ambiguous_time_is_rejected(tmp_path):
    store = make_store(tmp_path)
    channel = add_channel(store)
    version = add_version(store, channel)
    with pytest.raises(DistributionError, match="ambiguous"):
        store.schedule(
            "w1",
            "p1",
            channel["channel_id"],
            version["version_id"],
            local_datetime="2027-10-31T02:30",
            timezone="Europe/Berlin",
            approved_by="reviewer-1",
        )
