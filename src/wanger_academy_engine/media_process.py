"""FFmpeg execution with real progress, cooperative cancellation, and timeouts."""

from __future__ import annotations

import json
import os
import re
import shutil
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


_LOUDNESS_TARGET = -16.0

# Pictures are RGB. Players read HD video as BT.709, so convert with that matrix
# and say so in the stream; otherwise reds and greens shift visibly.
STILL_TO_VIDEO = "scale=out_color_matrix=bt709:out_range=tv,format=yuva444p"
COLOR_TAGS = (
    "-bsf:v",
    "h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1",
)


def verify_video(path: Path, duration_ms: int) -> None:
    """Refuse a file that is truncated or lacks a playable stream."""
    executable = shutil.which("ffprobe")
    if executable is None:
        return
    try:
        result = subprocess.run(
            [
                executable,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type:format=duration",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
        data = json.loads(result.stdout)
        kinds = {stream["codec_type"] for stream in data["streams"]}
        length = float(data["format"]["duration"]) * 1000
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        raise MediaProcessError("the finished video could not be read back") from exc
    if not {"video", "audio"} <= kinds or abs(length - duration_ms) > max(
        500, duration_ms * 0.01
    ):
        raise MediaProcessError("the finished video is incomplete")
    # The index at the front survives truncation, so decode the last moment too.
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return
    start = max(0.0, length / 1000 - 1)
    ending = subprocess.run(
        [ffmpeg, "-nostdin", "-v", "error", "-ss", f"{start:.3f}", "-i", str(path)]
        + ["-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"],
        capture_output=True,
        timeout=600,
        check=False,
    )
    if ending.returncode or ending.stderr.strip():
        raise MediaProcessError("the finished video is damaged")


def measure_loudness(executable: str, path: str | Path) -> float | None:
    """Return integrated loudness in LUFS, or None for silence or failure."""
    try:
        result = subprocess.run(
            [
                executable,
                "-nostdin",
                "-hide_banner",
                "-nostats",
                "-i",
                str(path),
                "-map",
                "0:a:0",
                "-af",
                "ebur128=framelog=verbose",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1800,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.findall(r"^\s+I:\s+(-?\d+(?:\.\d+)?) LUFS", result.stderr, re.MULTILINE)
    # The gate reports -70 LUFS when there is nothing audible.
    if result.returncode or not found or float(found[-1]) <= -60:
        return None
    return float(found[-1])


def level_loudness(
    executable: str,
    path: Path,
    *,
    should_cancel: Callable[[], bool] | None = None,
) -> None:
    """Bring a finished MP4 to an even speaking level without touching the picture.

    One constant gain keeps the mix the user made; a limiter prevents clipping.
    ``WANGER_LOUDNESS_LUFS`` changes the target and ``off`` disables this step.
    """
    configured = os.environ.get("WANGER_LOUDNESS_LUFS", "").strip().lower()
    if configured == "off":
        return
    try:
        target = float(configured) if configured else _LOUDNESS_TARGET
    except ValueError:
        target = _LOUDNESS_TARGET
    target = max(-30.0, min(-9.0, target))
    measured = measure_loudness(executable, path)
    if measured is None or abs(target - measured) < 1:
        return
    gain = max(-24.0, min(24.0, target - measured))
    levelled = path.with_name(path.name.removesuffix(".mp4") + ".level.partial.mp4")
    try:
        run_ffmpeg(
            [
                executable,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(path),
                "-map",
                "0",
                "-c",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-af",
                f"volume={gain:.2f}dB,alimiter=limit=0.89:level=0",
                "-movflags",
                "+faststart",
                str(levelled),
            ],
            duration_ms=1,
            should_cancel=should_cancel,
        )
        os.replace(levelled, path)
    finally:
        levelled.unlink(missing_ok=True)
