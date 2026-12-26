"""Additional replaceable speech adapters: local Piper and compatible cloud APIs."""

from __future__ import annotations

import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import wave
from pathlib import Path

from wanger_academy_engine.http_safety import (
    CONNECTION_ERRORS,
    open_without_redirects,
    read_whole,
)
from wanger_academy_engine.narration_providers import (
    SpeechSynthesisProvider,
    SpeechSynthesisRequest,
    SpeechSynthesisResult,
    TTSSynthesisError,
    TTSUnavailableError,
)

OPENAI_VOICES = ("alloy", "ash", "coral", "echo", "fable", "nova", "onyx", "sage")


def normalize_wav(content: bytes) -> bytes:
    """Repair the unknown lengths that streaming services write in WAV headers."""
    marker = content.find(b"data", 12)
    if not content.startswith(b"RIFF") or marker < 0:
        raise TTSSynthesisError("The speech service did not return WAV audio.")
    size = len(content) - marker - 8
    declared = int.from_bytes(content[marker + 4 : marker + 8], "little")
    if declared > size:
        content = (
            content[:4]
            + (len(content) - 8).to_bytes(4, "little")
            + content[8 : marker + 4]
            + size.to_bytes(4, "little")
            + content[marker + 8 :]
        )
    return content


def _result(provider: str, model: str, content: bytes) -> SpeechSynthesisResult:
    content = normalize_wav(content)
    try:
        with wave.open(io.BytesIO(content), "rb") as audio:
            frames, rate = audio.getnframes(), audio.getframerate()
    except (wave.Error, EOFError) as exc:
        raise TTSSynthesisError("The speech audio is not valid WAV.") from exc
    if frames <= 0:
        raise TTSSynthesisError("The speech audio is empty.")
    return SpeechSynthesisResult(
        provider, model, content, "audio/wav", math.ceil(frames * 1000 / rate)
    )


class PiperProvider:
    """Local neural voices from ``*.onnx`` files in ``WANGER_PIPER_VOICES``."""

    provider_id = "piper"

    def __init__(self, directory: str | None = None, binary: str | None = None):
        self._directory = directory or os.environ.get("WANGER_PIPER_VOICES")
        self._binary = binary or os.environ.get("WANGER_PIPER_BINARY") or "piper"

    def _models(self, language: str) -> dict[str, Path]:
        if not self._directory or not shutil.which(self._binary):
            return {}
        root = Path(self._directory)
        return {
            path.stem: path
            for path in sorted(root.glob(f"{language}*.onnx"))
            if path.is_file()
        }

    def list_voices(self, language: str) -> tuple[dict[str, str], ...]:
        return tuple(
            {"id": name, "name": name.replace("_", " "), "locale": language}
            for name in self._models(language)
        )

    def synthesize(self, request: SpeechSynthesisRequest) -> SpeechSynthesisResult:
        model = self._models(request.language).get(request.voice)
        if model is None:
            raise TTSUnavailableError("This Piper voice is not installed.")
        with tempfile.TemporaryDirectory(prefix="wanger-piper-") as directory:
            output = Path(directory, "speech.wav")
            try:
                completed = subprocess.run(
                    [
                        os.path.abspath(shutil.which(self._binary)),
                        "--model",
                        str(model.resolve()),
                        "--length_scale",
                        f"{1 / request.speed:.3f}",
                        "--output_file",
                        output.name,
                    ],
                    cwd=directory,
                    # Piper reads one utterance per line.
                    input=re.sub(r"\s+", " ", request.text).encode("utf-8"),
                    capture_output=True,
                    timeout=300,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise TTSSynthesisError("Piper could not create speech.") from exc
            if completed.returncode != 0 or not output.is_file():
                raise TTSSynthesisError("Piper could not create speech.")
            return _result(self.provider_id, request.voice, output.read_bytes())


class CompatibleSpeechProvider:
    """OpenAI-style ``/audio/speech`` endpoint using the user's own key."""

    def __init__(self, provider_id: str, base_url: str, api_key: str | None):
        self.provider_id = provider_id
        self._url = base_url.rstrip("/") + "/audio/speech"
        self._key = api_key
        self._model = os.environ.get("WANGER_SPEECH_MODEL", "gpt-4o-mini-tts")

    def list_voices(self, language: str) -> tuple[dict[str, str], ...]:
        return tuple(
            {"id": name, "name": name.capitalize(), "locale": language}
            for name in OPENAI_VOICES
        )

    def synthesize(self, request: SpeechSynthesisRequest) -> SpeechSynthesisResult:
        if len(request.text) > 4000:
            raise ValueError("Cloud speech accepts at most 4,000 characters a section.")
        body = json.dumps(
            {
                "model": self._model,
                "voice": request.voice,
                "input": request.text,
                "speed": request.speed,
                "response_format": "wav",
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = "Bearer " + self._key
        call = urllib.request.Request(self._url, data=body, headers=headers)
        try:
            with open_without_redirects(call, timeout=180) as response:
                content = read_whole(response, 100 * 1024 * 1024)
        except urllib.error.HTTPError as exc:
            raise TTSSynthesisError(
                f"The speech service returned HTTP {exc.code}."
            ) from exc
        except CONNECTION_ERRORS as exc:
            raise TTSSynthesisError("The speech service is unreachable.") from exc
        return _result(self.provider_id, request.voice, content)


class SpeechRouter:
    """Offer several providers at once; remote voices are named ``provider:id``."""

    provider_id = "router"

    def __init__(
        self,
        default: SpeechSynthesisProvider,
        others: dict[str, SpeechSynthesisProvider],
    ):
        self._default, self._others = default, others
        self.provider_id = getattr(default, "provider_id", "router")

    def list_voices(self, language: str) -> tuple[dict[str, str], ...]:
        voices: list[dict[str, str]] = []
        failure: Exception | None = None
        try:
            voices += self._default.list_voices(language)
        except TTSUnavailableError as exc:
            failure = exc
        for name, provider in self._others.items():
            voices += [
                {**item, "id": f"{name}:{item['id']}", "provider": name}
                for item in provider.list_voices(language)
            ]
        if not voices and failure is not None:
            raise failure
        return tuple(voices)

    def synthesize(self, request: SpeechSynthesisRequest) -> SpeechSynthesisResult:
        name, separator, voice = request.voice.partition(":")
        if separator and name in self._others:
            from dataclasses import replace

            return self._others[name].synthesize(replace(request, voice=voice))
        return self._default.synthesize(request)
