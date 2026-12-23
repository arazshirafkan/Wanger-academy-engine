"""Track-level TTS orchestration, managed audio storage, and subtitle alignment."""

import json
import shutil
import subprocess
import tempfile
from uuid import UUID, uuid4

from wanger_academy_engine.narration_providers import (
    SpeechSynthesisProvider,
    SpeechSynthesisRequest,
    TTSSynthesisError,
)
from wanger_academy_engine.narration_services import NarrationService
from wanger_academy_engine.visual_models import RightsStatus, VisualAssetType


def _latest_segment_audio(narration: NarrationService, track_id: UUID):
    latest = {}
    for event in narration.history(track_id):
        if event["event_type"] != "audio_segment_generated":
            continue
        try:
            metadata = json.loads(str(event["note"]))
            segment_id = metadata["segment_id"]
            if metadata.get("track_id") == str(track_id):
                latest[segment_id] = metadata
        except (KeyError, TypeError, json.JSONDecodeError):
            continue
    return latest


def _concat_mp3(parts: list[bytes]) -> bytes:
    """Concatenate independently synthesized MP3 segments without re-encoding."""
    executable = shutil.which("ffmpeg")
    if not executable:
        raise TTSSynthesisError(
            "FFmpeg is required to assemble the generated narration track. "
            "Install FFmpeg and retry; no partial track was published."
        )
    with tempfile.TemporaryDirectory(prefix="wanger-tts-") as directory:
        root = Path(directory)
        lines = []
        for index, content in enumerate(parts):
            if not content:
                raise TTSSynthesisError("A narration segment contains empty audio.")
            path = root / f"segment-{index:05d}.mp3"
            path.write_bytes(content)
            lines.append(f"file '{path.as_posix()}'")
        concat_list = root / "concat.txt"
        concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
        output = root / "track.mp3"
        completed = subprocess.run(
            [
                executable,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-map",
                "0:a:0",
                "-c",
                "copy",
                "-map_metadata",
                "-1",
                "-y",
                str(output),
            ],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if completed.returncode != 0 or not output.is_file():
            detail = (completed.stderr or "FFmpeg did not create an output file")[-800:]
            raise TTSSynthesisError(f"Could not assemble narration audio: {detail}")
        result = output.read_bytes()
        if not result:
            raise TTSSynthesisError("FFmpeg created an empty narration track.")
        return result


def synthesize_narration_track(
    *,
    narration: NarrationService,
    provider: SpeechSynthesisProvider,
    files,
    visual_service,
    track_id: UUID,
    voice: str,
    speed: float,
    tone: str,
    segment_id: UUID | None = None,
) -> dict:
    track = narration.get_track(track_id)
    if track is None:
        raise LookupError("Narration track not found")
    if track.status.value == "approved":
        raise ValueError("Approved narration is immutable; create a new revision.")
    segments = narration.list_segments(track_id)
    if not segments:
        raise ValueError("Narration track has no segments")
    if segment_id is not None and not any(
        item.segment_id == segment_id for item in segments
    ):
        raise LookupError("Narration segment not found")

    previous = _latest_segment_audio(narration, track_id)
    generated: dict[str, dict] = {}
    ordered_audio: list[bytes] = []
    ordered_durations: list[int] = []
    for segment in segments:
        key = str(segment.segment_id)
        should_generate = segment_id is None or segment.segment_id == segment_id
        if should_generate:
            result = provider.synthesize(
                SpeechSynthesisRequest(
                    track_id=track_id,
                    language=track.language,
                    text=segment.text,
                    voice=voice,
                    speed=speed,
                    tone=tone,
                )
            )
            if result.media_type != "audio/mpeg":
                raise TTSSynthesisError(
                    f"Unsupported TTS media type: {result.media_type}"
                )
            generated[key] = {
                "audio_bytes": result.audio_bytes,
                "duration_ms": result.duration_ms,
                "provider_id": result.provider_id,
                "model_id": result.model_id,
            }
            ordered_audio.append(result.audio_bytes)
            ordered_durations.append(result.duration_ms)
        else:
            metadata = previous.get(key)
            if metadata is None:
                raise ValueError(
                    "Generate the complete narration once before regenerating "
                    "an individual segment."
                )
            ordered_audio.append(files.read(metadata["path"]))
            ordered_durations.append(int(metadata["duration_ms"]))

    combined_audio = _concat_mp3(ordered_audio)
    if len(combined_audio) > 100 * 1024 * 1024:
        raise TTSSynthesisError("Generated narration exceeds the 100 MB file limit.")

    segment_metadata = []
    cursor = 0
    for segment, duration in zip(segments, ordered_durations, strict=True):
        end = cursor + duration
        key = str(segment.segment_id)
        if (
            key in generated
            or segment.start_ms != cursor
            or segment.end_ms != end
        ):
            narration.set_timing(
                segment.segment_id,
                cursor,
                end,
                note="Aligned from TTS word-boundary metadata.",
                timing_source="tts",
            )
        if key in generated:
            generated_item = generated[key]
            relative_path = (
                f"projects/{track.project_id}/narration/{track_id}/"
                f"segments/{segment.segment_id}-{uuid4().hex}.mp3"
            )
            stored = files.put(relative_path, generated_item["audio_bytes"])
            metadata = {
                "track_id": str(track_id),
                "segment_id": key,
                "path": stored["path"],
                "sha256": stored["sha256"],
                "duration_ms": duration,
                "provider": generated_item["provider_id"],
                "voice": voice,
                "speed": speed,
                "tone": tone,
            }
            narration.record_audio_event(
                track_id,
                event_type="audio_segment_generated",
                note=json.dumps(metadata, ensure_ascii=False, sort_keys=True),
            )
        else:
            metadata = previous[key]
        segment_metadata.append(
            {
                "id": key,
                "duration_ms": duration,
                "start_ms": cursor,
                "end_ms": end,
                "audio_url": f"/api/narration/{track_id}/segments/{key}/audio",
            }
        )
        cursor = end

    relative_path = (
        f"projects/{track.project_id}/narration/{track_id}/"
        f"track-{uuid4().hex}.mp3"
    )
    stored_track = files.put(relative_path, combined_audio)
    asset_notes = {
        "wanger_tts": {
            "kind": "track",
            "track_id": str(track_id),
            "provider": "edge-tts",
            "voice": voice,
            "speed": speed,
            "tone": tone,
            "duration_ms": sum(ordered_durations),
            "segment_count": len(segments),
        }
    }
    asset = visual_service.register_asset(
        track.project_id,
        title=f"{track.title} narration audio",
        asset_type=VisualAssetType.AUDIO,
        local_path=str((files.root / stored_track["path"]).resolve()),
        sha256=stored_track["sha256"],
        creator="Wanger Academy TTS",
        rights_status=RightsStatus.PENDING,
        notes=json.dumps(asset_notes, ensure_ascii=False, sort_keys=True),
    )
    track_metadata = {
        "track_id": str(track_id),
        "asset_id": str(asset.asset_id),
        "path": stored_track["path"],
        "sha256": stored_track["sha256"],
        "duration_ms": sum(ordered_durations),
        "provider": "edge-tts",
        "voice": voice,
        "speed": speed,
        "tone": tone,
    }
    narration.record_audio_event(
        track_id,
        event_type="audio_track_generated",
        note=json.dumps(track_metadata, ensure_ascii=False, sort_keys=True),
    )
    return {
        "track_id": str(track_id),
        "asset_id": str(asset.asset_id),
        "audio_url": f"/api/narration/{track_id}/audio/{asset.asset_id}",
        "duration_ms": sum(ordered_durations),
        "provider": "edge-tts",
        "voice": voice,
        "speed": speed,
        "tone": tone,
        "rights_status": asset.rights_status.value,
        "segments": segment_metadata,
    }


def latest_track_audio(narration: NarrationService, visual_service, track):
    latest_event = None
    for event in narration.history(track.track_id):
        if event["event_type"] != "audio_track_generated":
            continue
        try:
            metadata = json.loads(str(event["note"]))
        except (TypeError, json.JSONDecodeError):
            continue
        if metadata.get("track_id") == str(track.track_id):
            latest_event = metadata
    if latest_event is None:
        return None
    asset_id = UUID(latest_event["asset_id"])
    asset = next(
        (
            item
            for item in visual_service.list_assets(track.project_id)
            if item.asset_id == asset_id
        ),
        None,
    )
    if asset is None:
        return None
    return {
        "asset_id": str(asset.asset_id),
        "title": asset.title,
        "audio_url": f"/api/narration/{track.track_id}/audio/{asset.asset_id}",
        "duration_ms": int(latest_event["duration_ms"]),
        "voice": latest_event["voice"],
        "speed": latest_event["speed"],
        "tone": latest_event["tone"],
        "rights_status": asset.rights_status.value,
    }


def latest_segment_audio(narration: NarrationService, track_id: UUID):
    return _latest_segment_audio(narration, track_id)
