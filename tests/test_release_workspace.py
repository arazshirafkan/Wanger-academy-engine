"""Encrypted rendering, release packaging, analytics, and cancellation workflows."""

import hashlib
import shutil
import sqlite3
import struct
import wave
import zlib
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from test_video_rendering import _approved_production

from wanger_academy_engine.infrastructure import (
    DatabaseBackup,
    JobQueue,
    open_file_store,
)
from wanger_academy_engine.rendering import (
    RenderExecutionError,
    build_render_manifest,
    execute_render_manifest,
    save_render_manifest,
)
from wanger_academy_engine.storage import database_connection
from wanger_academy_engine.youtube_audience import (
    list_audience_reports,
    save_audience_report,
)
from wanger_academy_engine.youtube_publishing import (
    UploadStateStore,
    upload_state_database_path,
)

ORIGIN = {"origin": "http://testserver"}


def _png() -> bytes:
    def chunk(kind, payload):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload))
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\x50\x82\xb4"))
        + chunk(b"IEND", b"")
    )


def _move_media_into_store(tmp_path, database, store, project_id):
    """Store real media in managed storage under relative registered paths."""
    wav = tmp_path / "source.wav"
    with wave.open(str(wav), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\x00\x00" * 8000 * 4)
    for kind, name, content in (
        ("image", "still.png", _png()),
        ("audio", "voice.wav", wav.read_bytes()),
    ):
        stored = store.put(f"projects/{project_id}/media/{name}", content)
        with database_connection(database) as connection:
            connection.execute(
                "UPDATE visual_assets SET local_path=?, sha256=? WHERE asset_type=?",
                (stored["path"], hashlib.sha256(content).hexdigest(), kind),
            )


def _client(database):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    client = TestClient(create_app(database))
    created = client.post(
        "/api/auth/bootstrap",
        headers=ORIGIN,
        json={"email": "owner@example.test", "password": "correct horse battery"},
    )
    assert created.status_code == 201
    return client


@pytest.fixture(params=[False, True], ids=["plain", "encrypted"])
def production(request, tmp_path, monkeypatch):
    monkeypatch.delenv("WANGER_FILE_STORAGE_ROOT", raising=False)
    monkeypatch.delenv("WANGER_FILE_ENCRYPTION_KEY", raising=False)
    if request.param:
        fernet = pytest.importorskip("cryptography.fernet")
        monkeypatch.setenv(
            "WANGER_FILE_ENCRYPTION_KEY", fernet.Fernet.generate_key().decode()
        )
    database, board, track, audio, _, _ = _approved_production(tmp_path)
    store = open_file_store(database)
    _move_media_into_store(tmp_path, database, store, board.project_id)
    return database, board, track, audio, store


def _manifest(production, output):
    database, board, track, audio, store = production
    return build_render_manifest(
        database,
        board.storyboard_id,
        track.track_id,
        audio.asset_id,
        output,
        width=640,
        height=360,
        fps=10,
        media_store=store,
    )


def test_managed_media_is_readable_by_ffmpeg_and_plaintext_is_removed(
    production, tmp_path, monkeypatch
):
    path = save_render_manifest(
        _manifest(production, tmp_path / "video.mp4"), tmp_path / "video.json"
    )
    monkeypatch.setattr(
        "wanger_academy_engine.rendering.shutil.which", lambda _: "/usr/bin/ffmpeg"
    )
    inputs = []

    def fake_run(command, **kwargs):
        paths = [command[i + 1] for i, item in enumerate(command) if item == "-i"]
        inputs.extend(Path(item) for item in paths)
        assert inputs[0].read_bytes() == _png()
        assert inputs[1].read_bytes().startswith(b"RIFF")
        Path(command[-1]).write_bytes(b"video")

    monkeypatch.setattr("wanger_academy_engine.rendering.run_ffmpeg", fake_run)
    monkeypatch.setattr("wanger_academy_engine.rendering.verify_video", lambda *_: None)
    execute_render_manifest(path, media_store=production[4])
    root = production[4].root
    for item in inputs[:2]:
        assert item.is_relative_to(root) or not item.exists()


def test_tampered_or_undecryptable_media_is_rejected(production, tmp_path, monkeypatch):
    manifest = _manifest(production, tmp_path / "video.mp4")
    path = save_render_manifest(manifest, tmp_path / "video.json")
    source = Path(manifest["scenes"][0]["asset"]["path"])
    source.write_bytes(source.read_bytes()[:-4] + b"AAAA")
    monkeypatch.setattr(
        "wanger_academy_engine.rendering.shutil.which", lambda _: "/usr/bin/ffmpeg"
    )
    with pytest.raises(RenderExecutionError, match="scene media"):
        execute_render_manifest(path, media_store=production[4])
    assert not (tmp_path / "video.mp4").exists()


def test_web_render_to_release_package_flow(production, tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is not installed on this runner")
    database, board, track, audio, store = production
    client = _client(database)
    base = f"/api/projects/{board.project_id}"
    created = client.post(
        base + "/render-manifests",
        headers=ORIGIN,
        json={
            "storyboard_id": str(board.storyboard_id),
            "narration_track_id": str(track.track_id),
            "audio_asset_id": str(audio.asset_id),
            "output_path": f"projects/{board.project_id}/renders/bridge.mp4",
            "width": 640,
            "height": 360,
            "fps": 10,
        },
    )
    assert created.status_code == 201, created.text
    assert client.get(base + "/releases").json() == {"renders": [], "releases": []}

    from wanger_academy_engine.cli import main

    queued = client.post(
        "/api/render/jobs",
        headers=ORIGIN,
        json={"manifest_path": created.json()["manifest_path"]},
    )
    assert queued.status_code == 202, queued.text
    assert main(["--database", str(database), "infra", "worker", "--once"]) == 0
    jobs = client.get("/api/render/jobs").json()["jobs"]
    assert jobs[0]["status"] == "done", jobs[0]["last_error"]

    renders = client.get(base + "/releases").json()["renders"]
    assert len(renders) == 1
    with database_connection(database) as connection:
        image_id = connection.execute(
            "SELECT asset_id FROM visual_assets WHERE asset_type='image'"
        ).fetchone()[0]
    payload = {
        "manifest_id": renders[0]["id"],
        "title": "How bridges carry load",
        "language": "en",
        "tags": ["bridge"],
        "thumbnail_asset_id": image_id,
    }
    release = client.post(base + "/releases", headers=ORIGIN, json=payload)
    assert release.status_code == 201, release.text
    body = release.json()
    assert body["verified"] is True
    assert body["upload"]["status"] == "not_started"
    assert {"video.mp4", "subtitles.srt", "thumbnail.png"} <= set(body["files"])
    package = Path(body["package_path"])
    assert (package / "thumbnail.png").read_bytes() == _png()

    state_path = upload_state_database_path(database)
    assert Path(body["state_database"]) == state_path
    UploadStateStore(state_path).reserve(
        body["release_sha256"], package, "private", None
    )
    detail = client.get(f"{base}/releases/{body['id']}").json()
    assert detail["upload"]["status"] != "not_started"
    assert detail["upload"]["visibility"] == "private"

    (package / "video.mp4").write_bytes(b"tampered")
    detail = client.get(f"{base}/releases/{body['id']}").json()
    assert detail["verified"] is False
    assert client.get(base + "/releases").json()["releases"][0]["id"] == body["id"]

    other = client.post(
        "/api/projects", headers=ORIGIN, json={"title": "Other"}
    ).json()["id"]
    foreign = f"/api/projects/{other}/releases"
    assert client.get(foreign).json() == {"renders": [], "releases": []}
    assert client.get(f"{foreign}/{body['id']}").status_code == 404
    assert client.post(foreign, headers=ORIGIN, json=payload).status_code == 404

    with database_connection(database) as connection:
        connection.execute(
            "UPDATE visual_assets SET rights_status='pending' WHERE asset_id=?",
            (image_id,),
        )
    rejected = client.post(base + "/releases", headers=ORIGIN, json=payload)
    assert rejected.status_code == 422
    assert "rights" in rejected.json()["detail"]


def _import(client, project_id, start, end, csv_text):
    return client.post(
        f"/api/projects/{project_id}/analytics/import",
        headers=ORIGIN,
        json={
            "channel_id": "UC-test",
            "start_date": start,
            "end_date": end,
            "csv_text": csv_text,
        },
    )


def test_web_analytics_import_report_compare_and_isolation(tmp_path):
    database = tmp_path / "analytics.sqlite3"
    client = _client(database)
    first, second = (
        client.post("/api/projects", headers=ORIGIN, json={"title": title}).json()["id"]
        for title in ("First", "Second")
    )
    old = _import(
        client, first, "2026-01-01", "2026-01-01", "day,video_id,views\n2026-01-01,v,10"
    )
    new = _import(
        client, first, "2026-01-02", "2026-01-02", "day,video_id,views\n2026-01-02,v,15"
    )
    assert old.status_code == new.status_code == 201, old.text
    invalid = _import(client, first, "2026-01-01", "2026-01-01", "title\nmissing")
    assert invalid.status_code == 422

    base = f"/api/projects/{first}/analytics"
    old_id, new_id = old.json()["report_id"], new.json()["report_id"]
    assert len(client.get(base).json()["reports"]) == 2
    detail = client.get(f"{base}/{old_id}").json()
    assert detail["summary"]["metrics"]["views"] == 10
    compared = client.get(f"{base}/compare?earlier={old_id}&later={new_id}")
    assert compared.json()["deltas"]["views"]["percentage_change"] == 50
    reversed_order = client.get(f"{base}/compare?earlier={new_id}&later={old_id}")
    assert reversed_order.status_code == 422

    audience = save_audience_report(
        database,
        channel_id="UC-test",
        kind="traffic_sources",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 2),
        headers=["insightTrafficSourceType", "views"],
        rows=[["YT_SEARCH", 7]],
        project_id=first,
    )
    assert list_audience_reports(database, project_id=first) == (audience,)
    assert client.get(base).json()["audience_reports"][0]["kind"] == "traffic_sources"
    loaded = client.get(f"{base}/audience/{audience.report_id}")
    assert loaded.json()["rows"][0]["views"] == 7

    foreign = f"/api/projects/{second}/analytics"
    assert client.get(foreign).json() == {"reports": [], "audience_reports": []}
    for path in (
        f"/{old_id}",
        f"/audience/{audience.report_id}",
        f"/compare?earlier={old_id}&later={new_id}",
    ):
        assert client.get(foreign + path).status_code == 404


def test_queued_render_can_be_cancelled_and_releases_quota(production):
    database, board, track, audio, _ = production
    client = _client(database)
    manifest = client.post(
        f"/api/projects/{board.project_id}/render-manifests",
        headers=ORIGIN,
        json={
            "storyboard_id": str(board.storyboard_id),
            "narration_track_id": str(track.track_id),
            "audio_asset_id": str(audio.asset_id),
            "output_path": f"projects/{board.project_id}/renders/cancel.mp4",
        },
    ).json()
    request = {
        "manifest_path": manifest["manifest_path"],
        "idempotency_key": manifest["manifest_sha256"],
    }

    def remaining():
        return client.get("/api/economy").json()["usage"]["render_minutes_remaining"]

    before = remaining()
    job = client.post("/api/render/jobs", headers=ORIGIN, json=request).json()
    assert remaining() < before
    url = f"/api/render/jobs/{job['job_id']}/cancel"
    assert client.post(url, headers=ORIGIN).status_code == 200
    assert remaining() == before
    assert client.post(url, headers=ORIGIN).status_code == 409
    unknown = client.post(f"/api/render/jobs/{uuid4()}/cancel", headers=ORIGIN)
    assert unknown.status_code == 404
    again = client.post("/api/render/jobs", headers=ORIGIN, json=request).json()
    assert again["job_id"] != job["job_id"]


def test_running_job_cannot_be_cancelled(tmp_path):
    queue = JobQueue(tmp_path / "jobs.sqlite")
    job_id = queue.enqueue("render", {})
    assert queue.cancel(job_id, queue_name="other") is False
    queue.claim("worker", queue_name="render")
    assert queue.cancel(job_id, queue_name="render") is False
    queue.complete(job_id, "worker")


def test_backup_bundle_restores_upload_state_over_uncheckpointed_wal(tmp_path):
    source = tmp_path / "academy.sqlite3"
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE projects(value TEXT)")
        db.commit()
    state_path = upload_state_database_path(source)
    UploadStateStore(state_path).reserve("a" * 64, tmp_path, "private", None)
    bundle = tmp_path / "bundle.zip"
    metadata = DatabaseBackup.backup_bundle(source, bundle)
    assert state_path.name in metadata["databases"]

    # Reproduce a crash: copy the files while a write is only in the WAL.
    wal_path = state_path.with_name(state_path.name + "-wal")
    with closing(sqlite3.connect(state_path)) as db:
        db.execute("UPDATE youtube_uploads SET status='uploaded'")
        db.commit()
        saved_database, saved_wal = state_path.read_bytes(), wal_path.read_bytes()
    assert saved_wal
    state_path.write_bytes(saved_database)
    wal_path.write_bytes(saved_wal)

    DatabaseBackup.restore_bundle(
        bundle, source, safety_backup_path=tmp_path / "safety.zip"
    )
    restored = UploadStateStore(state_path).get("a" * 64)
    assert restored is not None
    assert restored.status != "uploaded"


def test_upload_status_defaults_to_database_sidecar(tmp_path, capsys):
    from wanger_academy_engine.cli import main

    missing = tmp_path / "missing"
    database = tmp_path / "academy.sqlite3"
    arguments = ["--database", str(database), "youtube", "upload", "status"]
    assert main([*arguments, str(missing)]) == 2
    assert "error" in capsys.readouterr().err
