"""Replaceable text-to-speech adapters for bilingual narration.

The optional Edge TTS adapter uses Microsoft's publicly reachable neural speech
endpoint without an API key. It is an online dependency, not an offline model.
"""

import asyncio
import math
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


class TTSUnavailableError(RuntimeError):
    """The selected speech provider or its optional dependency is unavailable."""


class TTSSynthesisError(RuntimeError):
    """A provider failed to produce valid, synchronized audio."""


@dataclass(frozen=True, slots=True)
class SpeechSynthesisRequest:
    track_id: UUID
    language: str
    text: str
    voice: str
    speed: float = 1.0
    tone: str = "neutral"


@dataclass(frozen=True, slots=True)
class SpeechWordBoundary:
    text: str
    offset_ms: int
    duration_ms: int


@dataclass(frozen=True, slots=True)
class SpeechSynthesisResult:
    provider_id: str
    model_id: str
    audio_bytes: bytes
    media_type: str
    duration_ms: int
    word_boundaries: tuple[SpeechWordBoundary, ...]


class SpeechSynthesisProvider(Protocol):
    """Replaceable adapter contract for an explicitly configured TTS provider."""

    def list_voices(self, language: str) -> tuple[dict[str, str], ...]:
        """Return real provider voices for the requested language."""
        ...

    def synthesize(self, request: SpeechSynthesisRequest) -> SpeechSynthesisResult:
        """Return generated audio and word-level timing metadata."""
        ...


class EdgeTTSProvider:
    """No-key online neural TTS adapter with word-boundary timing metadata."""

    provider_id = "edge-tts"

    def __init__(self) -> None:
        self._voice_cache: dict[str, tuple[dict[str, str], ...]] = {}

    @staticmethod
    def _module():
        try:
            import edge_tts
        except ImportError as exc:
            raise TTSUnavailableError(
                "Install the optional 'tts' extra to enable Edge TTS."
            ) from exc
        return edge_tts

    def list_voices(self, language: str) -> tuple[dict[str, str], ...]:
        if language not in {"fa", "en"}:
            raise ValueError("language must be fa or en")
        if language in self._voice_cache:
            return self._voice_cache[language]
        edge_tts = self._module()
        try:
            voices = asyncio.run(edge_tts.list_voices())
        except Exception as exc:
            raise TTSSynthesisError(
                f"Could not retrieve live TTS voices: {type(exc).__name__}"
            ) from exc
        prefix = "fa-" if language == "fa" else "en-"
        result = []
        for voice in voices:
            locale = str(voice.get("Locale", ""))
            name = str(voice.get("ShortName", ""))
            if locale.startswith(prefix) and name:
                result.append(
                    {
                        "id": name,
                        "name": str(voice.get("FriendlyName") or name),
                        "locale": locale,
                        "gender": str(voice.get("Gender", "Unknown")),
                    }
                )
        available = tuple(sorted(result, key=lambda item: (item["locale"], item["id"])))
        self._voice_cache[language] = available
        return available

    def synthesize(self, request: SpeechSynthesisRequest) -> SpeechSynthesisResult:
        if request.language not in {"fa", "en"}:
            raise ValueError("language must be fa or en")
        if not request.text.strip() or len(request.text) > 12000:
            raise ValueError("narration text must contain 1 to 12000 characters")
        if not 0.75 <= request.speed <= 1.25:
            raise ValueError("speed must be between 0.75 and 1.25")
        if request.tone not in {"neutral", "warm", "energetic"}:
            raise ValueError("tone must be neutral, warm, or energetic")
        voices = self.list_voices(request.language)
        if request.voice not in {item["id"] for item in voices}:
            raise ValueError("selected voice is not available for this language")

        rate_percent = round((request.speed - 1.0) * 100)
        rate = f"{rate_percent:+d}%"
        pitch_hz = {"neutral": 0, "warm": -5, "energetic": 5}[request.tone]
        pitch = f"{pitch_hz:+d}Hz"
        edge_tts = self._module()

        async def collect():
            communicate = edge_tts.Communicate(
                request.text,
                request.voice,
                rate=rate,
                pitch=pitch,
            )
            audio = bytearray()
            boundaries = []
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio":
                    audio.extend(chunk.get("data", b""))
                elif chunk.get("type") == "WordBoundary":
                    offset = int(chunk.get("offset", 0))
                    duration = int(chunk.get("duration", 0))
                    word = str(chunk.get("text", "")).strip()
                    if word and duration > 0:
                        boundaries.append(
                            SpeechWordBoundary(
                                text=word,
                                offset_ms=offset // 10_000,
                                duration_ms=max(1, math.ceil(duration / 10_000)),
                            )
                        )
            return bytes(audio), tuple(boundaries)

        try:
            audio_bytes, word_boundaries = asyncio.run(collect())
        except Exception as exc:
            raise TTSSynthesisError(
                f"Speech provider failed: {type(exc).__name__}"
            ) from exc
        if not audio_bytes:
            raise TTSSynthesisError("Speech provider returned an empty audio stream.")
        if not word_boundaries:
            raise TTSSynthesisError(
                "Speech provider returned no word timing metadata; "
                "synchronized subtitles cannot be generated."
            )
        duration_ms = max(
            item.offset_ms + item.duration_ms for item in word_boundaries
        ) + 180
        return SpeechSynthesisResult(
            provider_id=self.provider_id,
            model_id=request.voice,
            audio_bytes=audio_bytes,
            media_type="audio/mpeg",
            duration_ms=duration_ms,
            word_boundaries=word_boundaries,
        )
