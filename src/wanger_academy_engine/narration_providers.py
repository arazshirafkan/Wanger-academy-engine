"""Optional text-to-speech adapter contracts; no provider is bundled."""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class SpeechSynthesisRequest:
    track_id: UUID
    language: str
    text: str
    pronunciation_hints: tuple[tuple[str, str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class SpeechSynthesisResult:
    provider_id: str
    model_id: str
    audio_bytes: bytes
    media_type: str


class SpeechSynthesisProvider(Protocol):
    """Replaceable adapter contract for an explicitly configured TTS provider."""

    def synthesize(
        self, request: SpeechSynthesisRequest
    ) -> SpeechSynthesisResult:
        """Return generated audio and truthful provider/model metadata."""
        ...
