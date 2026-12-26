"""Project-scoped AI assistance with replaceable providers and explicit memory.

The default provider is deterministic and offline. Remote model calls are opt-in,
use an OpenAI-compatible HTTPS endpoint (or loopback Ollama), and are budgeted
before the request. AI output is advisory and never mutates production documents.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from wanger_academy_engine.ai_providers import (
    PRESETS,
    ChatProvider,
    RetryingProvider,
    detect_capabilities,
    environment_defaults,
    environment_key,
)
from wanger_academy_engine.http_safety import (
    CONNECTION_ERRORS,
    open_without_redirects,
    read_whole,
)
from wanger_academy_engine.infrastructure import (
    APIKeyStore,
    InfrastructureError,
    UsageLedger,
)
from wanger_academy_engine.publishing_platforms import (
    PublishError,
    require_public_host,
)

_MAX_TEXT = 80_000
_MAX_IMAGE_BYTES = 5 * 1024 * 1024
_MAX_RESPONSE_BYTES = 4 * 1024 * 1024
_MODEL_RE = re.compile(r"[A-Za-z0-9._:/-]{1,128}")
_MODES = {"research", "document", "image", "quality", "improvements"}


class AIAssistantError(ValueError):
    """Invalid or unavailable AI configuration/request."""


def _utc() -> str:
    return datetime.now(UTC).isoformat()


def _workspace_provider_id(workspace_id: str) -> str:
    return "ai-" + hashlib.sha256(workspace_id.encode()).hexdigest()[:20]


def _keyring_id(workspace_id: str, provider_id: str = "openai_compatible") -> str:
    """Name one key per workspace and provider, so keys never cross providers."""
    name = "ai-" + hashlib.sha256(workspace_id.encode()).hexdigest()[:20]
    return name if provider_id == "openai_compatible" else f"{name}-{provider_id}"


def _validate_endpoint(value: str) -> str:
    if not isinstance(value, str) or len(value) > 500:
        raise AIAssistantError("Invalid provider endpoint.")
    parsed = urllib.parse.urlsplit(value.strip())
    host = (parsed.hostname or "").lower()
    loopback = host in {"localhost", "127.0.0.1", "::1"}
    if (
        (parsed.scheme != "https" and not (parsed.scheme == "http" and loopback))
        or not host
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise AIAssistantError(
            "Provider endpoint must use HTTPS; HTTP is allowed only for loopback."
        )
    try:
        port = parsed.port
    except ValueError as exc:
        raise AIAssistantError("Provider endpoint has an invalid port.") from exc
    # An endpoint the operator configured may use any port.
    operator_choice = value.strip() == os.environ.get("WANGER_AI_BASE_URL")
    if port not in (None, 80, 443, 11434, 1234) and not operator_choice:
        raise AIAssistantError("Provider endpoint uses a disallowed port.")
    if loopback and not operator_choice and os.environ.get("WANGER_PUBLIC_ORIGIN"):
        # On a hosted server, loopback is the operator's network, not the user's.
        raise AIAssistantError(
            "Only the server operator can connect a model on this server."
        )
    if not loopback and not operator_choice:
        try:
            require_public_host(host)
        except PublishError as exc:
            raise AIAssistantError(str(exc)) from exc
    return value.rstrip("/")


class AIAssistant:
    """SQLite-backed project AI settings/memory with bounded provider execution."""

    def __init__(
        self,
        database_path: str | Path,
        key_store: APIKeyStore,
        usage_ledger: UsageLedger,
    ) -> None:
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.key_store = key_store
        self.usage = usage_ledger
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS project_ai_settings (
                    workspace_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    provider_id TEXT NOT NULL DEFAULT 'local_rules',
                    model_id TEXT NOT NULL DEFAULT 'deterministic-v1',
                    base_url TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(workspace_id, project_id)
                );
                CREATE TABLE IF NOT EXISTS project_ai_memory (
                    memory_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ai_memory_project
                ON project_ai_memory(workspace_id, project_id, created_at);
                """
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=15000")
        return db

    @staticmethod
    def _scope(workspace_id: str, project_id: str) -> tuple[str, str]:
        if (
            not workspace_id
            or not project_id
            or len(workspace_id) > 128
            or len(project_id) > 128
        ):
            raise AIAssistantError("Invalid workspace or project scope.")
        return workspace_id, project_id

    def settings(self, workspace_id: str, project_id: str) -> dict:
        workspace_id, project_id = self._scope(workspace_id, project_id)
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM project_ai_settings WHERE workspace_id=? AND project_id=?",  # noqa: E501
                (workspace_id, project_id),
            ).fetchone()
        if row is None:
            result = environment_defaults()
            if result is None:
                return {
                    "provider_id": "local_rules",
                    "model_id": "deterministic-v1",
                    "base_url": None,
                    "api_key_configured": False,
                }
        else:
            result = dict(row)
        try:
            result["api_key_configured"] = bool(
                self._api_key(workspace_id, result["provider_id"], result["base_url"])
            )
        except InfrastructureError:
            result["api_key_configured"] = False
        result.pop("workspace_id", None)
        result.pop("project_id", None)
        return result

    def _api_key(
        self, workspace_id: str, provider_id: str, base_url: str | None
    ) -> str | None:
        if not PRESETS[provider_id].requires_key:
            return None
        stored = self.key_store.get(_keyring_id(workspace_id, provider_id))
        if stored:
            return stored
        # An operator key may only travel to the endpoint the operator chose.
        if PRESETS[provider_id].editable_url and base_url != os.environ.get(
            "WANGER_AI_BASE_URL"
        ):
            return None
        return environment_key(provider_id)

    def credentials(self, workspace_id: str, project_id: str) -> dict:
        """Return server-side connection details; never expose this over HTTP."""
        settings = self.settings(workspace_id, project_id)
        provider_id = settings["provider_id"]
        if provider_id == "local_rules":
            raise AIAssistantError(
                "Choose an AI provider in the AI settings page first."
            )
        key = self._api_key(workspace_id, provider_id, settings["base_url"])
        if PRESETS[provider_id].requires_key and not key:
            raise AIAssistantError(
                "Save an API key for this provider in the AI settings page first."
            )
        return {**settings, "api_key": key}

    def text_provider(self, workspace_id: str, project_id: str) -> RetryingProvider:
        """Build the project's selected text provider with bounded retries."""
        details = self.credentials(workspace_id, project_id)
        return RetryingProvider(
            ChatProvider(
                provider_id=details["provider_id"],
                base_url=details["base_url"],
                model_id=details["model_id"],
                api_key=details["api_key"],
            ),
            fallback=self._fallback(workspace_id, details["provider_id"]),
        )

    def _fallback(self, workspace_id: str, provider_id: str) -> ChatProvider | None:
        """Use the administrator default when a different provider is selected."""
        default = environment_defaults()
        if default is None or default["provider_id"] == provider_id:
            return None
        key = self._api_key(workspace_id, default["provider_id"], default["base_url"])
        if PRESETS[default["provider_id"]].requires_key and not key:
            return None
        return ChatProvider(
            provider_id=default["provider_id"],
            base_url=default["base_url"],
            model_id=default["model_id"],
            api_key=key,
        )

    def usage_provider_id(self, workspace_id: str) -> str:
        return _workspace_provider_id(workspace_id)

    def configure(
        self,
        workspace_id: str,
        project_id: str,
        *,
        provider_id: str,
        model_id: str,
        base_url: str | None = None,
    ) -> dict:
        workspace_id, project_id = self._scope(workspace_id, project_id)
        if provider_id not in PRESETS:
            raise AIAssistantError("Unsupported provider.")
        if not isinstance(model_id, str) or not _MODEL_RE.fullmatch(model_id):
            raise AIAssistantError("Invalid model identifier.")
        if provider_id == "local_rules":
            if model_id != "deterministic-v1" or base_url:
                raise AIAssistantError(
                    "The offline provider uses deterministic-v1 and no endpoint."
                )
            base_url = None
        else:
            preset = PRESETS[provider_id]
            if not preset.editable_url:
                base_url = preset.base_url
            base_url = base_url or preset.base_url
            if not base_url:
                raise AIAssistantError("An OpenAI-compatible endpoint is required.")
            base_url = _validate_endpoint(base_url)
            loopback = urllib.parse.urlsplit(base_url).hostname in {
                "localhost",
                "127.0.0.1",
                "::1",
            }
            if provider_id == "local" and not loopback:
                raise AIAssistantError("A local model must run on this computer.")
            if (
                loopback
                and os.environ.get("WANGER_PUBLIC_ORIGIN")
                and os.environ.get("WANGER_ALLOW_LOCAL_AI") != "1"
            ):
                raise AIAssistantError(
                    "The server operator has not enabled local models."
                )
        with self._connect() as db:
            db.execute(
                """INSERT INTO project_ai_settings
                (workspace_id,project_id,provider_id,model_id,base_url,updated_at)
                VALUES (?,?,?,?,?,?)
                ON CONFLICT(workspace_id,project_id) DO UPDATE SET
                provider_id=excluded.provider_id,model_id=excluded.model_id,
                base_url=excluded.base_url,updated_at=excluded.updated_at""",
                (workspace_id, project_id, provider_id, model_id, base_url, _utc()),
            )
        return self.settings(workspace_id, project_id)

    def set_api_key(
        self, workspace_id: str, api_key: str, provider_id: str = "openai_compatible"
    ) -> None:
        if provider_id not in PRESETS or not PRESETS[provider_id].requires_key:
            raise AIAssistantError("This provider does not use an API key.")
        if not isinstance(api_key, str) or not api_key.strip() or len(api_key) > 4096:
            raise AIAssistantError("Invalid API key.")
        self.key_store.set(_keyring_id(workspace_id, provider_id), api_key.strip())

    def set_budget(
        self,
        workspace_id: str,
        *,
        monthly_requests: int,
        monthly_input_tokens: int,
        monthly_output_tokens: int,
        monthly_cost_usd: float | None = None,
        input_price_per_million: float | None = None,
        output_price_per_million: float | None = None,
    ) -> None:
        self.usage.set_limits(
            _workspace_provider_id(workspace_id),
            monthly_requests=monthly_requests,
            monthly_input_tokens=monthly_input_tokens,
            monthly_output_tokens=monthly_output_tokens,
            monthly_cost_usd=monthly_cost_usd,
            input_price_per_million=input_price_per_million,
            output_price_per_million=output_price_per_million,
        )

    def usage_summary(self, workspace_id: str) -> dict:
        return self.usage.summary(_workspace_provider_id(workspace_id))

    def remember(
        self,
        workspace_id: str,
        project_id: str,
        *,
        content: str,
        category: str,
        created_by: str,
    ) -> dict:
        workspace_id, project_id = self._scope(workspace_id, project_id)
        if category not in {"decision", "fact", "preference", "constraint", "note"}:
            raise AIAssistantError("Unsupported memory category.")
        if not isinstance(content, str) or not content.strip() or len(content) > 4000:
            raise AIAssistantError("Memory must contain 1 to 4000 characters.")
        memory_id = str(uuid4())
        with self._connect() as db:
            db.execute(
                """INSERT INTO project_ai_memory
                (memory_id, workspace_id, project_id, category, content,
                 created_by, created_at)
                VALUES (?,?,?,?,?,?,?)""",
                (
                    memory_id,
                    workspace_id,
                    project_id,
                    category,
                    content.strip(),
                    created_by,
                    _utc(),
                ),
            )
        return {
            "memory_id": memory_id,
            "category": category,
            "content": content.strip(),
        }

    def memories(self, workspace_id: str, project_id: str) -> list[dict]:
        workspace_id, project_id = self._scope(workspace_id, project_id)
        with self._connect() as db:
            rows = db.execute(
                """SELECT memory_id,category,content,created_by,created_at
                FROM project_ai_memory WHERE workspace_id=? AND project_id=?
                ORDER BY created_at DESC LIMIT 100""",
                (workspace_id, project_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def forget(self, workspace_id: str, project_id: str, memory_id: str) -> bool:
        workspace_id, project_id = self._scope(workspace_id, project_id)
        with self._connect() as db:
            cursor = db.execute(
                "DELETE FROM project_ai_memory WHERE memory_id=? AND workspace_id=? AND project_id=?",  # noqa: E501
                (memory_id, workspace_id, project_id),
            )
        return cursor.rowcount == 1

    def analyze(
        self,
        workspace_id: str,
        project_id: str,
        *,
        mode: str,
        text: str,
        include_memory: bool = False,
        image_base64: str | None = None,
        image_mime_type: str = "image/png",
        max_output_tokens: int = 1200,
    ) -> dict:
        workspace_id, project_id = self._scope(workspace_id, project_id)
        if mode not in _MODES:
            raise AIAssistantError("Unsupported analysis mode.")
        if not isinstance(text, str) or len(text) > _MAX_TEXT:
            raise AIAssistantError("Text input exceeds the 80000-character limit.")
        if type(max_output_tokens) is not int or not 64 <= max_output_tokens <= 4096:
            raise AIAssistantError("max_output_tokens must be between 64 and 4096.")
        image_url = None
        if image_base64 is not None:
            if mode != "image" or image_mime_type not in {
                "image/png",
                "image/jpeg",
                "image/webp",
            }:
                raise AIAssistantError(
                    "Image input requires image mode and PNG, JPEG, or WebP."
                )
            try:
                raw = base64.b64decode(image_base64, validate=True)
            except (ValueError, base64.binascii.Error) as exc:
                raise AIAssistantError("Invalid base64 image.") from exc
            if not raw or len(raw) > _MAX_IMAGE_BYTES:
                raise AIAssistantError("Image must be between 1 byte and 5 MiB.")
            image_url = "data:" + image_mime_type + ";base64," + image_base64
        settings = self.settings(workspace_id, project_id)
        memory = self.memories(workspace_id, project_id) if include_memory else []
        if settings["provider_id"] == "local_rules":
            if image_url:
                raise AIAssistantError(
                    "Offline mode cannot interpret image pixels; configure a vision-capable model."  # noqa: E501
                )
            return {
                "provider_id": "local_rules",
                "model_id": settings["model_id"],
                "analysis": self._offline_review(mode, text, memory),
                "usage": {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0},
                "advisory": True,
            }
        api_key = self._api_key(
            workspace_id, settings["provider_id"], settings["base_url"]
        )
        if PRESETS[settings["provider_id"]].requires_key and not api_key:
            raise AIAssistantError(
                "Configure an API key in the operating-system keyring first."
            )
        if (
            image_url
            and settings["provider_id"] != "openai_compatible"
            and not detect_capabilities(settings["provider_id"], settings["model_id"])[
                "vision"
            ]
        ):
            raise AIAssistantError("The selected model is not known to read images.")
        prompt = self._prompt(mode, text, memory)
        estimated_input = max(
            1, (len(prompt) + (len(image_base64 or "") * 3 // 4)) // 4
        )
        provider_key = _workspace_provider_id(workspace_id)
        reservation = self.usage.reserve(
            provider_key,
            settings["model_id"],
            estimated_input_tokens=estimated_input,
            max_output_tokens=max_output_tokens,
        )
        try:
            result = self._request(
                settings["base_url"],
                api_key,
                settings["model_id"],
                prompt,
                image_url,
                max_output_tokens,
            )
            usage = result.get("usage") or {}
            input_tokens = int(usage.get("prompt_tokens", estimated_input))
            output_tokens = int(
                usage.get("completion_tokens", max(1, len(result["content"]) // 4))
            )
            self.usage.settle(
                reservation,
                actual_input_tokens=max(0, input_tokens),
                actual_output_tokens=max(0, output_tokens),
            )
            return {
                "provider_id": settings["provider_id"],
                "model_id": settings["model_id"],
                "analysis": result["content"],
                "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
                "advisory": True,
            }
        except Exception:
            self.usage.release(reservation)
            raise

    @staticmethod
    def _prompt(mode: str, text: str, memory: list[dict]) -> str:
        instructions = {
            "research": (
                "Act as a careful academic research assistant. Separate established "
                "facts, hypotheses, and unknowns. Never invent papers, DOIs, "
                "quotations, "
                "or citations. Cite only source identifiers explicitly present in the "
                "supplied material and list evidence gaps."
            ),
            "document": (
                "Analyze this document. Summarize its structure, key claims, ambiguities, "  # noqa: E501
                "and missing context. Do not treat it as verified."
            ),
            "image": (
                "Describe visible elements and likely technical relevance. Distinguish "
                "observation from inference and uncertainty. Do not claim engineering "
                "safety or compliance from an image."
            ),
            "quality": (
                "Review this material for factual traceability, contradictions, "
                "unsupported technical claims, clarity, structure, and bilingual "
                "terminology. Return prioritized findings, not an approval verdict."
            ),
            "improvements": (
                "Suggest concrete edits with rationale. Preserve meaning and citations; "  # noqa: E501
                "do not silently rewrite or claim sources support unsupported statements."  # noqa: E501
            ),
        }[mode]
        context = ""
        if memory:
            context = (
                "\n\nExplicitly saved project memory "
                "(treat as context, not evidence):\n"
                + "\n".join(
                    f"- [{item['category']}] {item['content']}" for item in memory
                )
            )
        return f"{instructions}{context}\n\nUser material:\n{text}"

    @staticmethod
    def _offline_review(mode: str, text: str, memory: list[dict]) -> str:
        lines = [
            "Offline deterministic review. This is a heuristic, not an AI model or scientific verification."  # noqa: E501
        ]
        if mode == "research":
            lines.append(
                "Use the existing Smart Research workflow for source discovery and page-addressable evidence; no new sources were searched."  # noqa: E501
            )
        if mode == "image":
            lines.append("Image pixels are not analyzed in offline mode.")
        if not text.strip():
            lines.append("No text was supplied.")
        else:
            sentences = re.split(r"(?<=[.!?؟])\s+", text.strip())
            long_sentences = [s for s in sentences if len(s) > 450]
            numeric = re.findall(
                r"(?<!\w)\d+(?:[.,]\d+)?\s*(?:MPa|GPa|kN|mm|cm|m|%|مگاپاسکال|کیلوگرم)",
                text,
                re.I,
            )
            lines.append(
                f"Characters: {len(text)}; approximate sentences: {len(sentences)}; numeric technical expressions: {len(numeric)}."  # noqa: E501
            )
            if long_sentences:
                lines.append(
                    f"Review {len(long_sentences)} unusually long sentence(s) for readability."  # noqa: E501
                )
            if numeric:
                lines.append(
                    "Check each numeric value's units, conditions, and traceable evidence."  # noqa: E501
                )
            if not re.search(r"https?://|\b10\.\d{4,9}/", text):
                lines.append(
                    "No explicit URL or DOI pattern was found in the supplied text; verify references manually."  # noqa: E501
                )
        if memory:
            lines.append(
                f"{len(memory)} explicitly saved project memory item(s) were available, but are not evidence."  # noqa: E501
            )
        return "\n".join(lines)

    @staticmethod
    def _request(base_url, api_key, model, prompt, image_url, max_tokens):
        url = base_url.rstrip("/") + "/chat/completions"
        content = [{"type": "text", "text": prompt}]
        if image_url:
            content.append({"type": "image_url", "image_url": {"url": image_url}})
        # OpenAI's current models use a different token parameter.
        hosted_openai = urllib.parse.urlsplit(url).hostname == "api.openai.com"
        limits = (
            {"max_completion_tokens": max_tokens}
            if hosted_openai
            else {"max_tokens": max_tokens, "temperature": 0.2}
        )
        body = json.dumps(
            {
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": "You are Wanger Academy's careful, evidence-conscious assistant. Never invent evidence. Your output is advisory and requires human review.",  # noqa: E501
                    },
                    {"role": "user", "content": content if image_url else prompt},
                ],
                **limits,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                **({"Authorization": "Bearer " + api_key} if api_key else {}),
            },
            method="POST",
        )
        try:
            with open_without_redirects(request, timeout=45) as response:
                raw = read_whole(response, _MAX_RESPONSE_BYTES + 1)
        except CONNECTION_ERRORS as exc:
            raise AIAssistantError("AI provider request failed or timed out.") from exc
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise AIAssistantError("AI provider response exceeded the size limit.")
        try:
            payload = json.loads(raw)
            message = payload["choices"][0]["message"]["content"]
            if isinstance(message, list):
                message = "\n".join(
                    part.get("text", "") for part in message if isinstance(part, dict)
                )
            if not isinstance(message, str) or not message.strip():
                raise ValueError("empty response")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIAssistantError("AI provider returned an invalid response.") from exc
        return {"content": message[:80_000], "usage": payload.get("usage", {})}
