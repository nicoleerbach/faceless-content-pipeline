"""LLM providers with fallback across API keys.

The pipeline uses an LLM for topic ranking, script writing and the frame
review. Each provider account can run out of credit, so several keys can be
configured and the pipeline tries them in order:

- ``LLM_API_KEY`` (with ``LLM_BASE_URL`` / ``LLM_MODEL``): the original
  OpenAI-compatible key, for example Grok (xAI).
- ``ANTHROPIC_API_KEY`` (optional ``ANTHROPIC_MODEL``): Claude.
- ``OPENAI_API_KEY`` (optional ``OPENAI_BASE_URL`` / ``OPENAI_MODEL``): OpenAI.

``LLM_PROVIDER_ORDER`` changes the order, for example ``claude,openai,main``.

When a call fails, the next provider gets the same request. A provider whose
key is out of credit, refused or pointed at a missing model is skipped for the
rest of the run; one that was only rate limited or briefly down is tried again
on the next call. Keys are never logged.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

logger = logging.getLogger(__name__)

DEFAULT_CLAUDE_MODEL = "claude-opus-5-6"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_ORDER = ("main", "claude", "openai")
_ALIASES = {
    "main": "main",
    "llm": "main",
    "grok": "main",
    "xai": "main",
    "claude": "claude",
    "anthropic": "claude",
    "openai": "openai",
    "gpt": "openai",
}
_CREDIT_WORDS = (
    "credit",
    "billing",
    "balance",
    "quota",
    "payment",
    "insufficient",
    "exhausted",
    "spending limit",
    "spend limit",
)

Message = dict[str, Any]


class LlmProviderError(RuntimeError):
    """One provider failed. ``skip_for_run`` means don't try it again this run."""

    def __init__(self, provider: str, reason: str, *, skip_for_run: bool, status: int | None = None) -> None:
        super().__init__(f"{provider}: {reason}" + (f" (HTTP {status})" if status else ""))
        self.provider = provider
        self.reason = reason
        self.skip_for_run = skip_for_run
        self.status = status


class AllLlmProvidersFailed(RuntimeError):
    def __init__(self, failures: list[LlmProviderError]) -> None:
        summary = "; ".join(str(item) for item in failures) or "no LLM provider is configured"
        super().__init__(f"Every LLM provider failed: {summary}")
        self.failures = failures


class ChatClient(Protocol):
    name: str
    model: str

    def chat(self, messages: list[Message], *, json_schema: dict | None = None, temperature: float = 0.4) -> str: ...

    def complete_json(self, prompt: str, schema: dict[str, Any] | None = None) -> dict[str, Any]: ...


def classify_failure(status: int | None, body: str) -> tuple[str, bool]:
    """Return (reason, skip_for_run) for a failed provider call."""

    text = (body or "").lower()
    mentions_credit = any(word in text for word in _CREDIT_WORDS)
    if status == 402 or (mentions_credit and status in {400, 401, 403, 429}):
        return "out of credit", True
    if status in {401, 403}:
        return "key refused", True
    if status == 404:
        return "model or endpoint not found", True
    if status == 429:
        return "rate limited", False
    if status is None:
        return "could not reach the provider", False
    if status >= 500 or status in {408, 409}:
        return "provider error", False
    return "request rejected", False


class OpenAICompatibleClient:
    """Chat completions on any OpenAI-compatible API (OpenAI, xAI Grok, ...)."""

    def __init__(self, api_key: str, base_url: str, model: str, name: str = "main") -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.name = name

    def chat(self, messages: list[Message], *, json_schema: dict | None = None, temperature: float = 0.4) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": messages,
        }
        if json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "script_payload", "schema": json_schema, "strict": False},
            }
        try:
            response = self._post(payload)
            if json_schema is not None and 400 <= response.status_code < 500 and response.status_code not in {
                401,
                402,
                403,
                404,
                429,
            }:
                # Some OpenAI-compatible APIs reject json_schema; plain JSON mode still works.
                payload["response_format"] = {"type": "json_object"}
                response = self._post(payload)
        except httpx.HTTPError as exc:
            reason, skip = classify_failure(None, str(exc))
            raise LlmProviderError(self.name, reason, skip_for_run=skip) from exc
        if response.status_code >= 400:
            reason, skip = classify_failure(response.status_code, response.text)
            raise LlmProviderError(self.name, reason, skip_for_run=skip, status=response.status_code)
        try:
            return str(response.json()["choices"][0]["message"]["content"] or "")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LlmProviderError(self.name, "unreadable response", skip_for_run=False) from exc

    def complete_json(self, prompt: str, schema: dict[str, Any] | None = None) -> dict[str, Any]:
        return complete_json(self, prompt, schema)

    def _post(self, payload: dict[str, Any]) -> httpx.Response:
        return httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=payload,
            timeout=60.0,
        )


class AnthropicClient:
    """Claude through the official Anthropic SDK (Messages API).

    Takes the same OpenAI-style messages as the other clients: system messages
    become the system prompt, and ``image_url`` data URLs become image blocks.
    Claude's server-side refusal fallback is on, so a declined request is
    re-run on a fallback Claude model inside the same call.
    """

    def __init__(self, api_key: str, model: str = DEFAULT_CLAUDE_MODEL, name: str = "claude", sdk_client=None) -> None:
        self.api_key = api_key
        self.model = model
        self.name = name
        self._sdk_client = sdk_client

    def _client(self):
        if self._sdk_client is None:
            import anthropic

            self._sdk_client = anthropic.Anthropic(api_key=self.api_key, timeout=180.0)
        return self._sdk_client

    def chat(self, messages: list[Message], *, json_schema: dict | None = None, temperature: float = 0.4) -> str:
        del temperature  # current Claude models don't take sampling settings
        import anthropic

        system_parts = [_text_of(item.get("content")) for item in messages if item.get("role") == "system"]
        system_parts.append("Reply with one valid JSON object and nothing else: no prose, no code fences.")
        if json_schema is not None:
            system_parts.append("The JSON must follow this schema:\n" + json.dumps(json_schema))
        converted = [
            {"role": item.get("role", "user"), "content": _anthropic_content(item.get("content"))}
            for item in messages
            if item.get("role") in {"user", "assistant"}
        ]
        try:
            response = self._client().beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system="\n\n".join(part for part in system_parts if part),
                messages=converted,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIStatusError as exc:
            reason, skip = classify_failure(exc.status_code, f"{exc.message} {exc.body}")
            raise LlmProviderError(self.name, reason, skip_for_run=skip, status=exc.status_code) from exc
        except anthropic.APIConnectionError as exc:
            raise LlmProviderError(self.name, "could not reach the provider", skip_for_run=False) from exc
        if response.stop_reason == "refusal":
            raise LlmProviderError(self.name, "declined the request", skip_for_run=False)
        if response.stop_reason == "max_tokens":
            raise LlmProviderError(self.name, "reply was cut off", skip_for_run=False)
        text = "".join(block.text for block in response.content if getattr(block, "type", "") == "text")
        if not text.strip():
            raise LlmProviderError(self.name, "empty reply", skip_for_run=False)
        return text

    def complete_json(self, prompt: str, schema: dict[str, Any] | None = None) -> dict[str, Any]:
        return complete_json(self, prompt, schema)


@dataclass
class FallbackLlmClient:
    """Try each configured provider in order until one answers."""

    clients: list[ChatClient]
    skipped: set[str] = field(default_factory=set)
    events: list[dict[str, Any]] = field(default_factory=list)
    last_provider: str = ""

    @property
    def name(self) -> str:
        return self.last_provider or (self.clients[0].name if self.clients else "")

    @property
    def model(self) -> str:
        for client in self.clients:
            if client.name == self.name:
                return client.model
        return ""

    @property
    def provider_names(self) -> list[str]:
        return [client.name for client in self.clients]

    def chat(self, messages: list[Message], *, json_schema: dict | None = None, temperature: float = 0.4) -> str:
        failures: list[LlmProviderError] = []
        for client in self.clients:
            if client.name in self.skipped:
                continue
            try:
                text = client.chat(messages, json_schema=json_schema, temperature=temperature)
            except LlmProviderError as exc:
                failures.append(exc)
                self.events.append(
                    {"provider": client.name, "ok": False, "reason": exc.reason, "status": exc.status}
                )
                if exc.skip_for_run:
                    self.skipped.add(client.name)
                logger.warning(
                    "LLM provider %s failed (%s%s); %s",
                    client.name,
                    exc.reason,
                    f", HTTP {exc.status}" if exc.status else "",
                    "skipping it for the rest of this run" if exc.skip_for_run else "trying the next one",
                )
                continue
            if failures:
                logger.warning("LLM provider %s answered after %d failed", client.name, len(failures))
            self.events.append({"provider": client.name, "ok": True, "model": client.model})
            self.last_provider = client.name
            return text
        raise AllLlmProvidersFailed(failures)

    def complete_json(self, prompt: str, schema: dict[str, Any] | None = None) -> dict[str, Any]:
        return complete_json(self, prompt, schema)

    def usage_summary(self) -> dict[str, Any]:
        answered: dict[str, int] = {}
        failed: dict[str, list[str]] = {}
        for event in self.events:
            if event["ok"]:
                answered[event["provider"]] = answered.get(event["provider"], 0) + 1
            else:
                failed.setdefault(event["provider"], []).append(event["reason"])
        return {
            "order": self.provider_names,
            "answered": answered,
            "failed": failed,
            "skipped_for_run": sorted(self.skipped),
        }


def complete_json(client: ChatClient, prompt: str, schema: dict[str, Any] | None = None) -> dict[str, Any]:
    from faceless_pipeline.infrastructure.llm import _parse_json_object

    text = client.chat(
        [
            {"role": "system", "content": "Return valid JSON only."},
            {"role": "user", "content": prompt},
        ],
        json_schema=schema,
    )
    return _parse_json_object(text)


def configured_llm_keys() -> list[str]:
    return [name for name in ("LLM_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY") if os.getenv(name, "").strip()]


def llm_configured() -> bool:
    return bool(configured_llm_keys())


def provider_order() -> list[str]:
    raw = os.getenv("LLM_PROVIDER_ORDER", "").strip()
    if not raw:
        return list(DEFAULT_ORDER)
    order: list[str] = []
    for part in raw.replace(";", ",").split(","):
        name = _ALIASES.get(part.strip().lower())
        if name and name not in order:
            order.append(name)
    for name in DEFAULT_ORDER:  # anything left out still goes last, so a key is never silently ignored
        if name not in order:
            order.append(name)
    return order


def llm_client_from_env(default_base_url: str, default_model: str) -> FallbackLlmClient | None:
    builders = {
        "main": lambda: _main_client(default_base_url, default_model),
        "claude": _claude_client,
        "openai": lambda: _openai_client(default_model),
    }
    clients: list[ChatClient] = []
    seen_keys: set[str] = set()
    for name in provider_order():
        client = builders[name]()
        if client is None or client.api_key in seen_keys:
            continue
        seen_keys.add(client.api_key)
        clients.append(client)
    if not clients:
        return None
    logger.info("LLM providers in order: %s", ", ".join(client.name for client in clients))
    return FallbackLlmClient(clients)


def _main_client(default_base_url: str, default_model: str) -> OpenAICompatibleClient | None:
    key = os.getenv("LLM_API_KEY", "").strip()
    if not key:
        return None
    base_url = os.getenv("LLM_BASE_URL", "").strip() or default_base_url
    model = os.getenv("LLM_MODEL", "").strip() or default_model
    return OpenAICompatibleClient(key, base_url, model, name=_label_for(base_url))


def _claude_client() -> AnthropicClient | None:
    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not key:
        return None
    return AnthropicClient(key, os.getenv("ANTHROPIC_MODEL", "").strip() or DEFAULT_CLAUDE_MODEL)


def _openai_client(default_model: str) -> OpenAICompatibleClient | None:
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        return None
    return OpenAICompatibleClient(
        key,
        os.getenv("OPENAI_BASE_URL", "").strip() or DEFAULT_OPENAI_BASE_URL,
        os.getenv("OPENAI_MODEL", "").strip() or default_model,
        name="openai",
    )


def _label_for(base_url: str) -> str:
    host = base_url.lower()
    if "x.ai" in host:
        return "grok"
    if "openai.com" in host:
        return "main"
    return "main"


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return str(content or "")


def _anthropic_content(content: Any) -> Any:
    if isinstance(content, str):
        return content
    blocks: list[dict[str, Any]] = []
    for part in content or []:
        kind = part.get("type")
        if kind == "text":
            blocks.append({"type": "text", "text": str(part.get("text") or "")})
        elif kind == "image_url":
            url = str((part.get("image_url") or {}).get("url") or "")
            if url.startswith("data:") and ";base64," in url:
                media_type, data = url[5:].split(";base64,", 1)
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}})
            elif url:
                blocks.append({"type": "image", "source": {"type": "url", "url": url}})
    return blocks
