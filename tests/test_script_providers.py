"""Tests for the standard-library OpenAI-compatible provider adapter."""

import json
from urllib.error import HTTPError

import pytest

import wanger_academy_engine.script_providers as providers
from wanger_academy_engine.script_providers import (
    OpenAICompatibleProvider,
    ProviderConfigurationError,
    ProviderRequestError,
    TextGenerationRequest,
    TextGenerationResult,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            return self.payload
        return self.payload[:size]


def test_provider_sends_auth_and_parses_usage(monkeypatch):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return FakeResponse(
            {
                "id": "request-123",
                "choices": [{"message": {"content": "  Draft narration.  "}}],
                "usage": {"prompt_tokens": 25, "completion_tokens": 12},
            }
        )

    monkeypatch.setattr(providers, "open_without_redirects", fake_urlopen)
    provider = OpenAICompatibleProvider(
        provider_id="test-provider",
        base_url="https://api.example.test/v1/",
        model_id="test-model",
        api_key="secret-token",
        timeout_seconds=30,
    )
    result = provider.generate(
        TextGenerationRequest("System prompt", "User prompt", "test-model")
    )

    assert result.text == "Draft narration."
    assert result.provider_request_id == "request-123"
    assert result.input_tokens == 25
    assert result.output_tokens == 12
    assert captured["request"].full_url == (
        "https://api.example.test/v1/chat/completions"
    )
    assert captured["request"].get_header("Authorization") == "Bearer secret-token"
    payload = json.loads(captured["request"].data)
    assert payload["model"] == "test-model"
    assert payload["messages"][0]["content"] == "System prompt"
    assert captured["timeout"] == 30


def test_local_http_endpoint_is_allowed_without_api_key(monkeypatch):
    monkeypatch.setattr(
        providers,
        "open_without_redirects",
        lambda request, timeout: FakeResponse(
            {"choices": [{"message": {"content": "Local draft"}}]}
        ),
    )
    provider = OpenAICompatibleProvider(
        provider_id="ollama",
        base_url="http://localhost:11434/v1",
        model_id="local-model",
    )
    result = provider.generate(TextGenerationRequest("System", "User", "local-model"))
    assert result.text == "Local draft"


@pytest.mark.parametrize(
    "base_url",
    (
        "http://api.example.test/v1",
        "https://user:password@example.test/v1",
        "https://api.example.test/v1?token=secret",
        "https://api.example.test/v1#fragment",
    ),
)
def test_unsafe_provider_base_urls_are_rejected(base_url):
    with pytest.raises(ProviderConfigurationError):
        OpenAICompatibleProvider(
            provider_id="provider",
            base_url=base_url,
            model_id="model",
        )


def test_provider_maps_rate_limit_errors_without_leaking_response(monkeypatch):
    def fail(*args, **kwargs):
        raise HTTPError("https://api.example.test", 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(providers, "open_without_redirects", fail)
    provider = OpenAICompatibleProvider(
        provider_id="provider",
        base_url="https://api.example.test/v1",
        model_id="model",
        api_key="secret-token",
    )
    with pytest.raises(ProviderRequestError) as caught:
        provider.generate(TextGenerationRequest("System", "User", "model"))
    assert caught.value.code == "rate_limited"
    assert caught.value.status_code == 429
    assert "secret-token" not in str(caught.value)


def test_provider_rejects_malformed_and_empty_responses(monkeypatch):
    provider = OpenAICompatibleProvider(
        provider_id="provider",
        base_url="https://api.example.test/v1",
        model_id="model",
    )
    monkeypatch.setattr(
        providers, "open_without_redirects", lambda *args, **kwargs: FakeResponse({})
    )
    with pytest.raises(ProviderRequestError, match="invalid"):
        provider.generate(TextGenerationRequest("System", "User", "model"))

    monkeypatch.setattr(
        providers,
        "open_without_redirects",
        lambda *args, **kwargs: FakeResponse(
            {"choices": [{"message": {"content": "  "}}]}
        ),
    )
    with pytest.raises(ProviderRequestError, match="empty"):
        provider.generate(TextGenerationRequest("System", "User", "model"))


def test_provider_rejects_mismatched_model_and_invalid_limits():
    provider = OpenAICompatibleProvider(
        provider_id="provider",
        base_url="https://api.example.test/v1",
        model_id="model",
    )
    with pytest.raises(ProviderConfigurationError, match="match"):
        provider.generate(TextGenerationRequest("System", "User", "other"))
    with pytest.raises(ValueError, match="max_output_tokens"):
        TextGenerationRequest("System", "User", "model", max_output_tokens=0)
    with pytest.raises(ValueError, match="non-negative"):
        TextGenerationResult("draft", input_tokens=-1)


def test_provider_rejects_api_key_header_injection():
    with pytest.raises(ProviderConfigurationError, match="line breaks"):
        OpenAICompatibleProvider(
            provider_id="provider",
            base_url="https://api.example.test/v1",
            model_id="model",
            api_key="token" + chr(10) + "Injected: value",
        )
