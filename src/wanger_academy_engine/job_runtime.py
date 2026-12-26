"""Shared background workers for the CLI and the embedded web runtime."""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from wanger_academy_engine.economy import EconomyStore
from wanger_academy_engine.infrastructure import (
    JobQueue,
    JobWorker,
    ResourceGovernor,
    ResourceLimits,
    open_file_store,
)

logger = logging.getLogger("wanger_academy.worker")


def sidecar(database: Path, name: str) -> Path:
    return database.with_name(f"{database.name}.{name}.sqlite3")


def build_media_worker(database: Path, *, notifier=None) -> JobWorker:
    """Create one worker that renders storyboards and editor timelines."""
    from wanger_academy_engine.rendering import execute_render_manifest
    from wanger_academy_engine.timeline_editor import render_timeline

    queue = JobQueue(sidecar(database, "runtime"))
    economy = EconomyStore(sidecar(database, "economy"))
    media_store = open_file_store(database)
    governor = ResourceGovernor(
        ResourceLimits(max_parallel_jobs=1, max_output_bytes=8 * 1024 * 1024 * 1024)
    )

    def render(payload, job_id):
        manifest = Path(payload["manifest_path"])
        governor.validate_input(manifest)
        timeout = payload.get("timeout_seconds", 3600)
        governor.validate_duration(timeout)
        if not governor.acquire():
            raise RuntimeError("render worker resource slot is unavailable")
        run = render_timeline if payload.get("kind") == "timeline" else None
        try:
            output = (run or execute_render_manifest)(
                manifest,
                timeout_seconds=timeout,
                threads=payload.get("threads", 2),
                media_store=media_store,
                on_progress=lambda value: queue.set_progress(job_id, value),
                should_cancel=lambda: queue.cancel_requested(job_id),
            )
            try:
                governor.validate_output(output.stat().st_size)
            except ValueError:
                output.unlink(missing_ok=True)
                raise
        finally:
            governor.release()

    def settle(payload):
        if payload.get("economy_reservation_id"):
            economy.complete_render_minutes(payload["economy_reservation_id"])
        if notifier is not None:
            notifier(payload, True)

    def release(payload):
        if payload.get("economy_reservation_id"):
            economy.release_render_minutes(payload["economy_reservation_id"])
        if notifier is not None:
            notifier(payload, False)

    return JobWorker(
        queue,
        {"render": render},
        on_success=settle,
        on_terminal_failure=release,
        pass_context=True,
    )


class EmbeddedWorkers:
    """Background threads so a local installation needs no second terminal."""

    def __init__(
        self,
        database: Path,
        *,
        publisher=None,
        notifier=None,
        backups=None,
        backup_failed=None,
        cleanup=None,
    ):
        self._cleanup = cleanup
        self._backups = backups
        self._backup_failed = backup_failed
        self._database = database
        self._publisher = publisher
        self._notifier = notifier
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    @property
    def running(self) -> bool:
        return any(thread.is_alive() for thread in self._threads)

    @property
    def healthy(self) -> bool:
        """False only when a worker that should run in this process has died."""
        return all(thread.is_alive() for thread in self._threads)

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        targets = [self._media_loop]
        if self._publisher is not None:
            targets.append(self._publishing_loop)
        if self._backups is not None:
            targets.append(self._backup_loop)
        if self._cleanup is not None:
            targets.append(self._cleanup_loop)
        self._threads = [
            threading.Thread(target=target, daemon=True, name=target.__name__)
            for target in targets
        ]
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=2)
        self._threads = []

    def _media_loop(self) -> None:
        worker = build_media_worker(self._database, notifier=self._notifier)
        while not self._stop.is_set():
            try:
                busy = worker.run_once(queue_name="render", lease_seconds=90)
            except Exception:
                logger.exception("Media worker iteration failed")
                busy = False
            if not busy:
                self._stop.wait(1.0)

    def _cleanup_loop(self) -> None:
        wait = 30.0
        while not self._stop.wait(wait):
            wait = 6 * 3600.0
            try:
                self._cleanup()
            except Exception:
                logger.exception("Cleaning up unfinished files failed")

    def _backup_loop(self) -> None:
        while not self._stop.wait(60.0):
            try:
                if self._backups.due():
                    self._backups.create()
            except Exception as exc:
                logger.exception("Scheduled backup failed")
                if self._backup_failed is not None:
                    self._backup_failed(f"The scheduled backup failed: {exc}"[:300])

    def _publishing_loop(self) -> None:
        while not self._stop.is_set():
            try:
                busy = self._publisher.process_next()
            except Exception:
                logger.exception("Publishing worker iteration failed")
                busy = False
            if not busy:
                self._stop.wait(5.0)
