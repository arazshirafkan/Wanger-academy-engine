"""Several workers, users, and unfinished files on one computer."""

from __future__ import annotations

import multiprocessing
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from wanger_academy_engine.infrastructure import FileStore, JobQueue


def _drain(path: str, worker: str) -> list[str]:
    queue, done = JobQueue(path), []
    while job := queue.claim(worker, queue_name="render", lease_seconds=60):
        done.append(job["job_id"])
        queue.complete(job["job_id"], worker)
    return done


def test_separate_worker_processes_never_share_a_job(tmp_path):
    path = str(tmp_path / "jobs.sqlite3")
    queue = JobQueue(path)
    expected = {queue.enqueue("render", {"n": n}) for n in range(60)}
    context = multiprocessing.get_context("spawn")
    with context.Pool(4) as pool:
        batches = pool.starmap(_drain, [(path, f"worker-{n}") for n in range(4)])
    finished = [job for batch in batches for job in batch]
    assert len(finished) == len(set(finished)) == 60
    assert set(finished) == expected


def test_the_same_request_sent_at_once_creates_one_job(tmp_path):
    queue = JobQueue(tmp_path / "jobs.sqlite3")
    with ThreadPoolExecutor(8) as pool:
        ids = set(
            pool.map(
                lambda _n: queue.enqueue("render", {}, idempotency_key="same"),
                range(40),
            )
        )
    assert len(ids) == 1


def test_people_working_at_once_lose_nothing(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    app = create_app(tmp_path / "w.db")
    client = TestClient(app, base_url="http://localhost")
    owner = {"email": "owner@example.org", "password": "a-long-password-1"}
    assert client.post("/api/auth/bootstrap", json=owner).status_code == 201

    def create(number: int) -> int:
        return client.post(
            "/api/projects", json={"title": f"Project {number}"}
        ).status_code

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(create, range(40))) == {201}
    titles = {item["title"] for item in client.get("/api/projects").json()}
    assert titles == {f"Project {number}" for number in range(40)}


def test_only_old_unfinished_files_are_removed(tmp_path):
    store = FileStore(tmp_path / "files")
    names = {
        ".incoming/tmpabc": True,
        "p/renders/.film.0123.partial.mp4": True,
        "p/.wanger-xyz": True,
        "p/renders/film.mp4": False,
        "p/partial.mp4": False,
        "p/my.partial.mp4": False,
    }
    two_days_ago = time.time() - 2 * 86400
    for name in names:
        path = store.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        os.utime(path, (two_days_ago, two_days_ago))
    fresh = store.temporary_file()
    assert store.remove_leftovers() == 3
    assert fresh.exists()
    for name, unfinished in names.items():
        assert Path(store.root / name).exists() is not unfinished, name


def test_managed_downloads_support_ranges(tmp_path):
    """Large files are sent from disk, so players and browsers can seek."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    app = create_app(tmp_path / "w.db")
    client = TestClient(app, base_url="http://localhost")
    owner = {"email": "owner@example.org", "password": "a-long-password-1"}
    client.post("/api/auth/bootstrap", json=owner)
    project = client.post("/api/projects", json={"title": "P"}).json()["id"]
    folder = app.state.file_store.root / project
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a.bin").write_bytes(b"0123456789")
    answer = client.get(f"/api/files/{project}/a.bin", headers={"Range": "bytes=2-4"})
    assert (answer.status_code, answer.content) == (206, b"234")
