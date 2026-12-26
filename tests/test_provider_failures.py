"""AI and speech providers against simulated servers on this computer.

These servers copy the documented request and answer shapes. They prove how the
program behaves; they do not prove that a real account or service works.
"""

from __future__ import annotations

import http.server
import io
import json
import math
import os
import struct
import sys
import threading
import time
import wave
from uuid import uuid4

import pytest

from wanger_academy_engine.ai_providers import (
    ChatProvider,
    RetryingProvider,
    check_provider,
)
from wanger_academy_engine.narration_providers import (
    SpeechSynthesisRequest,
    TTSSynthesisError,
)
from wanger_academy_engine.script_providers import (
    ProviderRequestError,
    TextGenerationRequest,
)
from wanger_academy_engine.speech_providers import (
    CompatibleSpeechProvider,
    PiperProvider,
)


def _wav(seconds: float = 0.5, rate: int = 22_050) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(
            b"".join(
                struct.pack("<h", int(9000 * math.sin(n / 8)))
                for n in range(int(seconds * rate))
            )
        )
    return buffer.getvalue()


ANSWER = {
    "choices": [{"message": {"role": "assistant", "content": "A draft"}}],
    "usage": {"prompt_tokens": 40, "completion_tokens": 10},
}


@pytest.fixture
def service():
    """Answers with the prepared replies in order; the last one repeats."""

    class Handler(http.server.BaseHTTPRequestHandler):
        replies: list = []
        seen: list = []

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(size) or b"{}")
            self.seen.append((self.path, self.headers.get("Authorization"), body))
            reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
            if reply == "slow":
                time.sleep(1.6)
                reply = (200, ANSWER)
            if reply == "broken":
                self.send_response(200)
                self.send_header("Content-Length", "5000")
                self.end_headers()
                self.wfile.write(b'{"choices": [')
                return
            status, data = reply
            if status == "cut":
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data[: len(data) // 2])
                return
            raw = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{server.server_port}/v1"
    yield Handler
    server.shutdown()
    server.server_close()


def _provider(service, provider_id="local", key=None, model="tiny", timeout=5):
    return ChatProvider(
        provider_id=provider_id,
        model_id=model,
        base_url=service.url,
        api_key=key,
        timeout_seconds=timeout,
    )


def _ask(model="tiny"):
    return TextGenerationRequest("Rules", "پل چیست؟", model, 500)


@pytest.mark.parametrize(
    ("provider_id", "key", "limit"),
    [
        ("gemini", "key", "max_tokens"),
        ("openai", "key", "max_completion_tokens"),
        ("openai_compatible", "key", "max_tokens"),
        ("local", None, "max_tokens"),
    ],
)
def test_each_provider_kind_gets_its_own_request_shape(
    service, provider_id, key, limit
):
    service.replies = [(200, ANSWER)]
    result = _provider(service, provider_id, key).generate(_ask())
    path, sign_in, body = service.seen[-1]
    assert result.text == "A draft"
    assert path == "/v1/chat/completions" and body[limit] == 500
    assert sign_in == (f"Bearer {key}" if key else None)
    assert body["messages"][1]["content"] == "پل چیست؟"


def test_rate_limits_are_waited_out_and_bad_keys_are_not_repeated(service):
    waits = []
    service.seen.clear()
    service.replies = [(429, {}), (503, {}), (200, ANSWER)]
    retrying = RetryingProvider(_provider(service), sleep=waits.append)
    assert retrying.generate(_ask()).text == "A draft"
    assert len(service.seen) == 3 and waits == sorted(waits) and len(waits) == 2

    service.seen.clear()
    service.replies = [(401, {"error": {"message": "key sk-secret is wrong"}})]
    with pytest.raises(ProviderRequestError) as caught:
        retrying.generate(_ask())
    assert len(service.seen) == 1 and "sk-secret" not in str(caught.value)


@pytest.mark.parametrize("problem", ["slow", "broken", (500, {})])
def test_unusable_providers_hand_over_to_the_chosen_fallback(service, problem):
    service.replies = [problem]
    first = _provider(service, timeout=1)

    class Backup:
        provider_id, model_id, endpoint_url = "local", "backup", "http://localhost"

        def generate(self, request):
            assert request.model_id == "backup"
            return "from the backup"

    provider = RetryingProvider(
        first, fallback=Backup(), attempts=1, sleep=lambda _s: None
    )
    assert provider.generate(_ask()) == "from the backup"
    assert provider.answered_by == "local / backup"
    with pytest.raises(ProviderRequestError):
        RetryingProvider(first, attempts=1).generate(_ask())


def test_health_check_survives_a_broken_answer(service):
    service.replies = ["broken"]
    assert check_provider(service.url, None)["ok"] is False


def _speech(text="Hello", voice="alloy", language="en"):
    return SpeechSynthesisRequest(
        track_id=uuid4(), language=language, voice=voice, text=text
    )


def test_cloud_speech_accepts_only_real_audio(service):
    provider = CompatibleSpeechProvider("openai", service.url, "key")
    service.replies = [(200, _wav())]
    result = provider.synthesize(_speech())
    assert result.duration_ms == 500
    path, sign_in, body = service.seen[-1]
    assert (path, sign_in) == ("/v1/audio/speech", "Bearer key")
    assert body["response_format"] == "wav" and body["voice"] == "alloy"
    whole = _wav(2)
    service.replies = [("cut", whole)]
    with pytest.raises(TTSSynthesisError):  # Half a narration is not a narration.
        provider.synthesize(_speech())
    for problem in ((200, b"not audio"), (200, _wav(0)), (429, {}), "broken"):
        service.replies = [problem]
        with pytest.raises(TTSSynthesisError):
            provider.synthesize(_speech())


@pytest.mark.skipif(os.name == "nt", reason="uses a script file as the program")
def test_piper_is_called_with_its_voice_file(tmp_path):
    """A stand-in program records how Piper would be called."""
    voices = tmp_path / "صداها"
    voices.mkdir()
    (voices / "fa_IR-test-medium.onnx").write_bytes(b"model")
    (tmp_path / "sound.wav").write_bytes(_wav())
    program = tmp_path / "piper"
    program.write_text(
        f"#!{sys.executable}\n"
        "import json, shutil, sys\n"
        "values = sys.argv[1:]\n"
        "text = sys.stdin.buffer.read().decode('utf-8')\n"
        f"open({str(tmp_path / 'call.json')!r}, 'w').write("
        "json.dumps([values, text]))\n"
        f"shutil.copy({str(tmp_path / 'sound.wav')!r}, "
        "values[values.index('--output_file') + 1])\n",
        encoding="utf-8",
    )
    program.chmod(0o755)
    piper = PiperProvider(str(voices), str(program))
    assert [item["id"] for item in piper.list_voices("fa")] == ["fa_IR-test-medium"]
    assert piper.list_voices("en") == ()
    result = piper.synthesize(_speech("سلام\nدنیا", "fa_IR-test-medium", "fa"))
    assert result.duration_ms == 500
    values, text = json.loads((tmp_path / "call.json").read_text())
    assert values[values.index("--model") + 1].endswith("fa_IR-test-medium.onnx")
    assert text == "سلام دنیا"
