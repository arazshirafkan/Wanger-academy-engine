"""Track-level offline TTS orchestration, managed audio storage, and cue alignment."""

import io
import json
import re
import wave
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


def _concat_wav(parts: list[bytes]) -> bytes:
    """Join PCM WAV segments without an external media tool."""
    if not parts:
        raise TTSSynthesisError("Narration contains no audio segments.")
    frames = []
    audio_params = None
    for content in parts:
        try:
            with wave.open(io.BytesIO(content), "rb") as source:
                params = source.getparams()
                if params.comptype != "NONE":
                    raise TTSSynthesisError("Only uncompressed PCM WAV is supported.")
                current = (
                    params.nchannels,
                    params.sampwidth,
                    params.framerate,
                    params.comptype,
                    params.compname,
                )
                if audio_params is None:
                    audio_params = current
                elif current != audio_params:
                    raise TTSSynthesisError(
                        "Generated WAV segments have incompatible audio formats."
                    )
                frames.append(source.readframes(source.getnframes()))
        except (wave.Error, OSError) as exc:
            raise TTSSynthesisError(
                "A generated narration segment is not valid WAV."
            ) from exc
    output = io.BytesIO()
    try:
        with wave.open(output, "wb") as destination:
            destination.setnchannels(audio_params[0])
            destination.setsampwidth(audio_params[1])
            destination.setframerate(audio_params[2])
            destination.setcomptype(audio_params[3], audio_params[4])
            for chunk in frames:
                destination.writeframesraw(chunk)
    except (wave.Error, OSError) as exc:
        raise TTSSynthesisError("Could not assemble the narration WAV track.") from exc
    return output.getvalue()


def _append_silence(content: bytes, milliseconds: int) -> bytes:
    """Add a natural pause to the end of one PCM WAV segment."""
    with wave.open(io.BytesIO(content), "rb") as source:
        params = source.getparams()
        frames = source.readframes(source.getnframes())
    count = params.framerate * milliseconds // 1000
    # Eight-bit WAV audio is unsigned, so its silence is 128 rather than zero.
    silent = b"\x80" if params.sampwidth == 1 else b"\0"
    frames += silent * (count * params.nchannels * params.sampwidth)
    output = io.BytesIO()
    with wave.open(output, "wb") as target:
        target.setparams(params)
        target.writeframes(frames)
    return output.getvalue()


def _wav_duration_ms(content: bytes) -> int:
    with wave.open(io.BytesIO(content), "rb") as source:
        return -(-source.getnframes() * 1000 // source.getframerate())


def spoken_text(narration: NarrationService, track_id: UUID, text: str) -> str:
    """Apply reviewed respellings to speech without changing captions or script."""
    for entry in narration.list_track_pronunciations(track_id):
        if entry.notation.value == "respelling" and (
            entry.review_status.value == "reviewed"
        ):
            pattern = r"(?<!\w)" + re.escape(entry.term) + r"(?!\w)"
            text = re.sub(
                pattern,
                lambda _match, value=entry.pronunciation: value,
                text,
                flags=re.IGNORECASE,
            )
    return text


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
    pitch: int = 0,
    pause_ms: int = 0,
) -> dict:
    if not 0 <= pause_ms <= 3000:
        raise ValueError("pause must be between 0 and 3000 milliseconds")
    track = narration.get_track(track_id)
    if track is None:
        raise LookupError("Narration track not found")
    if track.status.value == "approved":
        raise ValueError("Approved narration is immutable; create a new revision.")
    segments = narration.list_segments(track_id)
    if not segments:
        raise ValueError("Narration track has no segments")
    if sum(len(item.text) for item in segments) > 50_000:
        raise ValueError("Narration exceeds the 50000-character synthesis limit")
    if segment_id is not None and not any(
        item.segment_id == segment_id for item in segments
    ):
        raise LookupError("Narration segment not found")

    previous = _latest_segment_audio(narration, track_id)
    if segment_id is not None:
        for key, metadata in previous.items():
            if key == str(segment_id):
                continue
            if (
                metadata.get("voice") != voice
                or float(metadata.get("speed", 1.0)) != speed
                or metadata.get("tone") != tone
                or metadata.get("pitch", 0) != pitch
                or metadata.get("pause_ms", 0) != pause_ms
            ):
                raise ValueError(
                    "A partial regeneration must keep the existing voice, speed, "
                    "tone, pitch, and pause. Regenerate the full track to change "
                    "these settings."
                )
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
                    text=spoken_text(narration, track_id, segment.text),
                    voice=voice,
                    speed=speed,
                    tone=tone,
                    words_per_minute=track.words_per_minute,
                    pitch=pitch,
                )
            )
            if result.media_type != "audio/wav":
                raise TTSSynthesisError(
                    f"Unsupported TTS media type: {result.media_type}"
                )
            audio_bytes, duration_ms = result.audio_bytes, result.duration_ms
            if pause_ms:
                audio_bytes = _append_silence(audio_bytes, pause_ms)
                duration_ms = _wav_duration_ms(audio_bytes)
            generated[key] = {
                "audio_bytes": audio_bytes,
                "duration_ms": duration_ms,
                "provider_id": result.provider_id,
                "model_id": result.model_id,
            }
            ordered_audio.append(audio_bytes)
            ordered_durations.append(duration_ms)
        else:
            metadata = previous.get(key)
            if metadata is None:
                raise ValueError(
                    "Generate the complete narration once before regenerating "
                    "an individual segment."
                )
            ordered_audio.append(files.read(metadata["path"]))
            ordered_durations.append(int(metadata["duration_ms"]))

    combined_audio = _concat_wav(ordered_audio)
    if len(combined_audio) > 100 * 1024 * 1024:
        raise TTSSynthesisError("Generated narration exceeds the 100 MB file limit.")

    segment_metadata = []
    cursor = 0
    for segment, duration in zip(segments, ordered_durations, strict=True):
        end = cursor + duration
        key = str(segment.segment_id)
        if key in generated or segment.start_ms != cursor or segment.end_ms != end:
            narration.set_timing(
                segment.segment_id,
                cursor,
                end,
                note="Aligned to the measured duration of the generated WAV segment.",
                timing_source="tts",
            )
        if key in generated:
            generated_item = generated[key]
            relative_path = (
                f"projects/{track.project_id}/narration/{track_id}/"
                f"segments/{segment.segment_id}-{uuid4().hex}.wav"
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
                "pitch": pitch,
                "pause_ms": pause_ms,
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

    provider_id = (
        next(iter(generated.values()))["provider_id"]
        if generated
        else previous[str(segments[0].segment_id)]["provider"]
    )
    relative_path = (
        f"projects/{track.project_id}/narration/{track_id}/track-{uuid4().hex}.wav"
    )
    stored_track = files.put(relative_path, combined_audio)
    asset_notes = {
        "wanger_tts": {
            "kind": "track",
            "track_id": str(track_id),
            "provider": provider_id,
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
        "provider": provider_id,
        "voice": voice,
        "speed": speed,
        "tone": tone,
        "pitch": pitch,
        "pause_ms": pause_ms,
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
        "provider": provider_id,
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
        "provider": latest_event["provider"],
        "duration_ms": int(latest_event["duration_ms"]),
        "voice": latest_event["voice"],
        "speed": latest_event["speed"],
        "tone": latest_event["tone"],
        "rights_status": asset.rights_status.value,
    }


def latest_segment_audio(narration: NarrationService, track_id: UUID):
    return _latest_segment_audio(narration, track_id)
