"""Replaceable text-generation provider contracts and HTTP adapter.

The adapter speaks the OpenAI chat-completions wire format without requiring
an SDK. It can target hosted providers or a local OpenAI-compatible endpoint.
"""

import json
from dataclasses import dataclass
from typing import Protocol
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request

from wanger_academy_engine.http_safety import (
    CONNECTION_ERRORS,
    open_without_redirects,
    read_whole,
)


class ProviderConfigurationError(ValueError):
    """Provider configuration is incomplete or unsafe."""


class ProviderRequestError(RuntimeError):
    """A provider request failed or returned an invalid response."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class TextGenerationRequest:
    system_prompt: str
    user_prompt: str
    model_id: str
    max_output_tokens: int = 1200
    temperature: float = 0.2

    def __post_init__(self) -> None:
        for name in ("system_prompt", "user_prompt", "model_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if (
            type(self.max_output_tokens) is not int
            or not 1 <= self.max_output_tokens <= 8192
        ):
            raise ValueError("max_output_tokens must be between 1 and 8192")
        if (
            isinstance(self.temperature, bool)
            or not isinstance(self.temperature, (int, float))
            or not 0 <= self.temperature <= 2
        ):
            raise ValueError("temperature must be between 0 and 2")


@dataclass(frozen=True, slots=True)
class TextGenerationResult:
    text: str
    provider_request_id: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("text must be a non-empty string")
        if self.provider_request_id is not None and not isinstance(
            self.provider_request_id, str
        ):
            raise TypeError("provider_request_id must be a string or None")
        for name in ("input_tokens", "output_tokens"):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"{name} must be a non-negative integer or None")


class TextGenerationProvider(Protocol):
    """Narrow provider contract used by script generation."""

    provider_id: str
    model_id: str
    endpoint_url: str

    def generate(self, request: TextGenerationRequest) -> TextGenerationResult:
        """Generate one text completion."""


class OpenAICompatibleProvider:
    """Call an OpenAI-compatible /chat/completions endpoint using stdlib HTTP."""

    def __init__(
        self,
        *,
        provider_id: str,
        base_url: str,
        model_id: str,
        api_key: str | None = None,
        timeout_seconds: float = 120,
    ) -> None:
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ProviderConfigurationError("provider_id must not be empty")
        if not isinstance(model_id, str) or not model_id.strip():
            raise ProviderConfigurationError("model_id must not be empty")
        if not isinstance(base_url, str) or not base_url.strip():
            raise ProviderConfigurationError("base_url must not be empty")
        if api_key is not None and (
            not isinstance(api_key, str)
            or not api_key.strip()
            or chr(13) in api_key
            or chr(10) in api_key
        ):
            raise ProviderConfigurationError(
                "api_key must be non-empty and contain no line breaks"
            )
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not 1 <= timeout_seconds <= 600
        ):
            raise ProviderConfigurationError(
                "timeout_seconds must be between 1 and 600"
            )

        normalized = base_url.strip().rstrip("/")
        parsed = urlsplit(normalized)
        local_hosts = {"localhost", "127.0.0.1", "::1"}
        if parsed.scheme != "https" and not (
            parsed.scheme == "http" and parsed.hostname in local_hosts
        ):
            raise ProviderConfigurationError(
                "base_url must use HTTPS; HTTP is allowed only for localhost"
            )
        if (
            not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ProviderConfigurationError(
                "base_url must not contain credentials, query parameters, or fragments"
            )

        self.provider_id = provider_id.strip()
        self.model_id = model_id.strip()
        self.endpoint_url = f"{normalized}/chat/completions"
        self._api_key = api_key.strip() if api_key else None
        self._timeout_seconds = float(timeout_seconds)

    def _payload(self, request: TextGenerationRequest) -> dict[str, object]:
        return {
            "model": self.model_id,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
        }

    def generate(self, request: TextGenerationRequest) -> TextGenerationResult:
        if request.model_id != self.model_id:
            raise ProviderConfigurationError(
                "request model_id must match the configured provider model"
            )
        payload = self._payload(request)
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        http_request = Request(
            self.endpoint_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with open_without_redirects(
                http_request, timeout=self._timeout_seconds
            ) as response:
                raw = read_whole(response, 2_000_001)
        except HTTPError as exc:
            code = "rate_limited" if exc.code == 429 else "http_error"
            raise ProviderRequestError(
                code,
                f"provider returned HTTP {exc.code}",
                status_code=exc.code,
            ) from None
        except CONNECTION_ERRORS:
            raise ProviderRequestError(
                "network_error", "provider request could not be completed"
            ) from None

        if len(raw) > 2_000_000:
            raise ProviderRequestError(
                "response_too_large", "provider response exceeded the 2 MB limit"
            )
        try:
            body = json.loads(raw.decode("utf-8"))
            text = body["choices"][0]["message"]["content"]
        except (
            UnicodeDecodeError,
            json.JSONDecodeError,
            KeyError,
            IndexError,
            TypeError,
        ):
            raise ProviderRequestError(
                "invalid_response",
                "provider returned an invalid chat-completions response",
            ) from None
        if not isinstance(text, str) or not text.strip():
            raise ProviderRequestError(
                "empty_response", "provider returned empty narration text"
            )
        if len(text) > 30_000:
            raise ProviderRequestError(
                "output_too_large",
                "provider output exceeded the 30,000 character limit",
            )

        usage = body.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        return TextGenerationResult(
            text=text.strip(),
            provider_request_id=(
                str(body["id"]) if body.get("id") is not None else None
            ),
            input_tokens=(
                prompt_tokens
                if type(prompt_tokens) is int and prompt_tokens >= 0
                else None
            ),
            output_tokens=(
                completion_tokens
                if type(completion_tokens) is int and completion_tokens >= 0
                else None
            ),
        )
