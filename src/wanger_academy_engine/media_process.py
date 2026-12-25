"""FFmpeg execution with real progress, cooperative cancellation, and timeouts."""

from __future__ import annotations

import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path


class MediaProcessError(RuntimeError):
    """FFmpeg could not finish the requested work."""


class MediaProcessCancelled(MediaProcessError):
    """The user cancelled a running media job."""


def run_ffmpeg(
    command: list[str],
    *,
    duration_ms: int,
    timeout_seconds: int = 3600,
    on_progress: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    cwd: str | Path | None = None,
) -> None:
    """Run FFmpeg and report percentages from its own ``-progress`` output."""
    full = [command[0], "-nostats", "-progress", "pipe:1", *command[1:]]
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(
                full,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=cwd,
            )
        except OSError as exc:
            raise MediaProcessError(f"could not start FFmpeg: {exc}") from exc
        position = [0]

        def read_progress() -> None:
            for line in process.stdout:
                key, _, value = line.strip().partition("=")
                if key == "out_time_us" and value.lstrip("-").isdigit():
                    position[0] = max(0, int(value) // 1000)

        reader = threading.Thread(target=read_progress, daemon=True)
        reader.start()
        deadline = time.monotonic() + timeout_seconds
        reported = -1
        try:
            while True:
                try:
                    process.wait(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if should_cancel is not None and should_cancel():
                    raise MediaProcessCancelled("cancelled by user")
                if time.monotonic() > deadline:
                    raise MediaProcessError(
                        f"FFmpeg exceeded the {timeout_seconds}-second timeout"
                    )
                percent = min(99, position[0] * 100 // max(1, duration_ms))
                if on_progress is not None and percent != reported:
                    reported = percent
                    on_progress(percent)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            reader.join(timeout=5)
            process.stdout.close()
        if process.returncode != 0:
            errors.seek(0)
            detail = errors.read().decode("utf-8", "replace").strip()
            raise MediaProcessError(
                f"FFmpeg failed with exit code {process.returncode}: "
                f"{(detail or 'no diagnostic output')[-4000:]}"
            )
    if on_progress is not None:
        on_progress(100)
