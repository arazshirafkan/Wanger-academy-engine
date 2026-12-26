"""Offline text-to-speech adapters for bilingual narration.

The default adapter invokes the locally installed, open-source eSpeak NG
executable. No API key, network connection, or hosted speech service is needed.
"""

import math
import os
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


class TTSUnavailableError(RuntimeError):
    """The selected speech provider or its local executable is unavailable."""


class TTSSynthesisError(RuntimeError):
    """A provider failed to produce valid audio."""


@dataclass(frozen=True, slots=True)
class SpeechSynthesisRequest:
    track_id: UUID
    language: str
    text: str
    voice: str
    speed: float = 1.0
    tone: str = "neutral"
    words_per_minute: int = 130
    pitch: int = 0


@dataclass(frozen=True, slots=True)
class SpeechSynthesisResult:
    provider_id: str
    model_id: str
    audio_bytes: bytes
    media_type: str
    duration_ms: int


class SpeechSynthesisProvider(Protocol):
    """Replaceable adapter contract for a configured TTS provider."""

    def list_voices(self, language: str) -> tuple[dict[str, str], ...]:
        """Return real provider voices for the requested language."""
        ...

    def synthesize(self, request: SpeechSynthesisRequest) -> SpeechSynthesisResult:
        """Return generated audio and measured duration."""
        ...


def _mbrola_installed(voice_id: str) -> bool:
    """eSpeak lists MBROLA voices even when their separate data is missing."""
    name = voice_id.removeprefix("mb/mb-").split("-")[0]
    return shutil.which("mbrola") is not None and any(
        os.path.isfile(path)
        for path in (
            f"/usr/share/mbrola/{name}",
            f"/usr/share/mbrola/{name}/{name}",
            f"/usr/share/mbrola/voices/{name}",
        )
    )


class EspeakNGProvider:
    """Offline Persian/English TTS backed by the local eSpeak NG executable."""

    provider_id = "espeak-ng"

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary
        self._voice_cache: dict[str, tuple[dict[str, str], ...]] = {}

    def _executable(self) -> str:
        configured = self.binary or os.environ.get("WANGER_ESPEAK_NG_BINARY")
        executable = configured or shutil.which("espeak-ng") or shutil.which("espeak")
        if not executable:
            raise TTSUnavailableError(
                "eSpeak NG is not installed. Install the system package "
                "and ensure 'espeak-ng' is available on PATH."
            )
        return shutil.which(executable) or os.path.abspath(executable)

    def list_voices(self, language: str) -> tuple[dict[str, str], ...]:
        if language not in {"fa", "en"}:
            raise ValueError("language must be fa or en")
        if language in self._voice_cache:
            return self._voice_cache[language]
        try:
            completed = subprocess.run(
                [self._executable(), f"--voices={language}"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise TTSUnavailableError(
                f"Could not query local eSpeak NG voices: {type(exc).__name__}"
            ) from exc
        if completed.returncode != 0:
            raise TTSSynthesisError(
                f"eSpeak NG voice discovery failed: {completed.stderr[-400:]}"
            )
        voices = []
        for line in completed.stdout.splitlines():
            columns = line.split()
            if len(columns) < 5 or columns[0].lower() == "pty":
                continue
            locale = columns[1]
            if not locale.startswith("fa" if language == "fa" else "en"):
                continue
            voice_id = columns[4]
            if voice_id.startswith("mb/") and not _mbrola_installed(voice_id):
                continue
            voices.append(
                {
                    "id": voice_id,
                    "name": columns[3].replace("_", " "),
                    "locale": locale,
                    "gender": columns[2],
                }
            )
        available = tuple(
            sorted(
                voices,
                key=lambda item: (
                    item["locale"] not in {"fa", "en-us"},
                    item["locale"],
                    item["id"].startswith("mb/"),
                    item["id"],
                ),
            )
        )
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
        if (
            type(request.words_per_minute) is not int
            or not 60 <= request.words_per_minute <= 300
        ):
            raise ValueError("words per minute must be an integer from 60 to 300")
        if request.voice not in {
            item["id"] for item in self.list_voices(request.language)
        }:
            raise ValueError("selected voice is not available for this language")

        speed = max(80, min(450, round(request.words_per_minute * request.speed)))
        if type(request.pitch) is not int or not -30 <= request.pitch <= 30:
            raise ValueError("pitch must be an integer from -30 to 30")
        pitch = {"neutral": 50, "warm": 45, "energetic": 55}[request.tone]
        pitch += request.pitch
        executable = self._executable()
        with tempfile.TemporaryDirectory(prefix="wanger-espeak-") as directory:
            output = os.path.join(directory, "speech.wav")
            try:
                completed = subprocess.run(
                    [
                        executable,
                        "-v",
                        request.voice,
                        "-s",
                        str(speed),
                        "-p",
                        str(pitch),
                        "-w",
                        "speech.wav",
                        "--stdin",
                    ],
                    input=request.text.encode("utf-8"),
                    capture_output=True,
                    timeout=120,
                    check=False,
                    # A relative name also works below a non-ASCII user folder.
                    cwd=directory,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise TTSSynthesisError(
                    f"Local speech synthesis failed: {type(exc).__name__}"
                ) from exc
            if completed.returncode != 0 or not os.path.isfile(output):
                stderr = (
                    completed.stderr.decode("utf-8", errors="replace")
                    if completed.stderr
                    else ""
                )
                detail = (stderr or "eSpeak NG did not create a WAV file")[-500:]
                raise TTSSynthesisError(f"Local speech synthesis failed: {detail}")
            try:
                with wave.open(output, "rb") as audio:
                    frame_count = audio.getnframes()
                    sample_rate = audio.getframerate()
                    if frame_count <= 0 or sample_rate <= 0:
                        raise ValueError("empty WAV audio")
                    duration_ms = math.ceil(frame_count * 1000 / sample_rate)
                audio_bytes = open(output, "rb").read()
            except (OSError, wave.Error, ValueError) as exc:
                raise TTSSynthesisError(
                    "eSpeak NG produced an invalid WAV file."
                ) from exc

        return SpeechSynthesisResult(
            provider_id=self.provider_id,
            model_id=request.voice,
            audio_bytes=audio_bytes,
            media_type="audio/wav",
            duration_ms=duration_ms,
        )
