from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from faceless_pipeline.infrastructure import llm_providers
from faceless_pipeline.infrastructure.llm_providers import (
    AllLlmProvidersFailed,
    AnthropicClient,
    FallbackLlmClient,
    LlmProviderError,
    OpenAICompatibleClient,
    classify_failure,
    llm_client_from_env,
    llm_configured,
)
from faceless_pipeline.infrastructure.vision import LlmVisionReviewer

KEY_NAMES = (
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_MODEL",
    "LLM_PROVIDER_ORDER",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in KEY_NAMES:
        monkeypatch.delenv(name, raising=False)


class FakeProvider:
    def __init__(self, name: str, outcomes: list) -> None:
        self.name = name
        self.model = f"{name}-model"
        self.api_key = f"{name}-key"
        self.outcomes = list(outcomes)
        self.calls = 0

    def chat(self, messages, *, json_schema=None, temperature=0.4):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.mark.parametrize(
    ("status", "body", "reason", "skip"),
    [
        (402, "Payment Required", "out of credit", True),
        (429, "You exceeded your current quota, please check your plan and billing details", "out of credit", True),
        (400, "Your credit balance is too low to access the Anthropic API", "out of credit", True),
        (403, "Your team has no remaining credits", "out of credit", True),
        (401, "invalid api key", "key refused", True),
        (404, "model not found", "model or endpoint not found", True),
        (429, "Too many requests", "rate limited", False),
        (529, "Overloaded", "provider error", False),
        (None, "connection reset", "could not reach the provider", False),
        (400, "messages must not be empty", "request rejected", False),
    ],
)
def test_classify_failure(status, body, reason, skip):
    assert classify_failure(status, body) == (reason, skip)


def test_credit_error_moves_to_next_key_and_skips_the_empty_one_for_the_run():
    grok = FakeProvider("grok", [LlmProviderError("grok", "out of credit", skip_for_run=True, status=402)])
    claude = FakeProvider("claude", ['{"ok": 1}', '{"ok": 2}'])
    client = FallbackLlmClient([grok, claude])

    assert client.complete_json("first") == {"ok": 1}
    assert client.complete_json("second") == {"ok": 2}

    assert grok.calls == 1  # not tried again after it ran out of credit
    assert claude.calls == 2
    assert client.last_provider == "claude"
    summary = client.usage_summary()
    assert summary["answered"] == {"claude": 2}
    assert summary["failed"] == {"grok": ["out of credit"]}
    assert summary["skipped_for_run"] == ["grok"]


def test_rate_limited_key_is_tried_again_next_call():
    grok = FakeProvider("grok", [LlmProviderError("grok", "rate limited", skip_for_run=False, status=429), "{}"])
    openai = FakeProvider("openai", ['{"a": 1}'])
    client = FallbackLlmClient([grok, openai])

    assert client.complete_json("one") == {"a": 1}
    assert client.complete_json("two") == {}
    assert grok.calls == 2


def test_every_key_failing_raises_one_clear_error():
    grok = FakeProvider("grok", [LlmProviderError("grok", "out of credit", skip_for_run=True, status=402)])
    claude = FakeProvider("claude", [LlmProviderError("claude", "out of credit", skip_for_run=True, status=400)])
    client = FallbackLlmClient([grok, claude])

    with pytest.raises(AllLlmProvidersFailed) as excinfo:
        client.complete_json("x")
    assert "grok: out of credit (HTTP 402)" in str(excinfo.value)
    assert "claude: out of credit (HTTP 400)" in str(excinfo.value)


def test_env_builds_keys_in_order_and_skips_duplicates(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "xai-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.x.ai/v1")
    monkeypatch.setenv("LLM_MODEL", "grok-4")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "claude-key")
    monkeypatch.setenv("OPENAI_API_KEY", "xai-key")  # same key twice is used once

    client = llm_client_from_env("https://api.openai.com/v1", "gpt-4o-mini")

    assert client is not None
    assert client.provider_names == ["grok", "claude"]
    assert client.clients[1].model == llm_providers.DEFAULT_CLAUDE_MODEL
    assert llm_configured()


def test_provider_order_can_be_changed(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "main-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "claude-key")
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-test")
    monkeypatch.setenv("LLM_PROVIDER_ORDER", "openai, claude")

    client = llm_client_from_env("https://api.openai.com/v1", "gpt-4o-mini")

    assert client.provider_names == ["openai", "claude", "main"]
    assert client.clients[0].model == "gpt-test"


def test_no_keys_means_no_client():
    assert llm_client_from_env("https://api.openai.com/v1", "gpt-4o-mini") is None
    assert not llm_configured()


class _Response:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or json.dumps(self._payload)

    def json(self):
        return self._payload


def test_openai_compatible_client_reports_402_as_out_of_credit(monkeypatch):
    monkeypatch.setattr(
        llm_providers.httpx, "post", lambda *args, **kwargs: _Response(402, text='{"error":"Payment Required"}')
    )
    client = OpenAICompatibleClient("key", "https://api.x.ai/v1", "grok-4", name="grok")

    with pytest.raises(LlmProviderError) as excinfo:
        client.chat([{"role": "user", "content": "hi"}], json_schema={"type": "object"})
    assert excinfo.value.reason == "out of credit"
    assert excinfo.value.skip_for_run
    assert excinfo.value.status == 402


def test_openai_compatible_client_falls_back_to_json_mode_when_schema_rejected(monkeypatch):
    calls: list[dict] = []

    def fake_post(url, headers, json, timeout):
        calls.append(json["response_format"])
        if json["response_format"]["type"] == "json_schema":
            return _Response(400, text='{"error":"json_schema not supported"}')
        return _Response(200, {"choices": [{"message": {"content": '{"title": "ok"}'}}]})

    monkeypatch.setattr(llm_providers.httpx, "post", fake_post)
    client = OpenAICompatibleClient("key", "https://api.x.ai/v1", "grok-4")

    assert client.complete_json("prompt", schema={"type": "object"}) == {"title": "ok"}
    assert [item["type"] for item in calls] == ["json_schema", "json_object"]


class FakeMessages:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.kwargs: dict = {}

    def create(self, **kwargs):
        self.kwargs = kwargs
        if self.error is not None:
            raise self.error
        return self.response


def _claude(messages: FakeMessages) -> AnthropicClient:
    sdk = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    return AnthropicClient("claude-key", sdk_client=sdk)


def test_anthropic_client_converts_system_text_and_images():
    response = SimpleNamespace(
        stop_reason="end_turn",
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text='{"score": 0.9}'),
        ],
    )
    messages = FakeMessages(response)
    client = _claude(messages)

    text = client.chat(
        [
            {"role": "system", "content": "Return valid JSON only."},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Score this frame"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
                ],
            },
        ],
        json_schema={"type": "object"},
    )

    assert text == '{"score": 0.9}'
    sent = messages.kwargs
    assert sent["model"] == llm_providers.DEFAULT_CLAUDE_MODEL
    assert "Return valid JSON only." in sent["system"]
    assert '"type": "object"' in sent["system"]
    assert sent["fallbacks"] == "default"
    assert "temperature" not in sent
    assert sent["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Score this frame"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}},
            ],
        }
    ]


def test_anthropic_credit_error_is_out_of_credit():
    import anthropic
    import httpx2

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    error = anthropic.BadRequestError(
        "Your credit balance is too low to access the Anthropic API.",
        response=httpx2.Response(400, request=request),
        body={"error": {"message": "Your credit balance is too low to access the Anthropic API."}},
    )
    client = _claude(FakeMessages(error=error))

    with pytest.raises(LlmProviderError) as excinfo:
        client.chat([{"role": "user", "content": "hi"}])
    assert excinfo.value.reason == "out of credit"
    assert excinfo.value.skip_for_run


def test_anthropic_refusal_moves_on_without_skipping():
    response = SimpleNamespace(stop_reason="refusal", content=[])
    client = _claude(FakeMessages(response))

    with pytest.raises(LlmProviderError) as excinfo:
        client.chat([{"role": "user", "content": "hi"}])
    assert not excinfo.value.skip_for_run


def test_vision_review_uses_the_fallback_chain(tmp_path):
    frame = tmp_path / "frame.png"
    frame.write_bytes(b"\x89PNG fake")
    grok = FakeProvider("grok", [LlmProviderError("grok", "out of credit", skip_for_run=True, status=402)])
    claude = FakeProvider(
        "claude",
        [
            json.dumps(
                {
                    "subject_score": 0.9,
                    "text_score": 0.8,
                    "overall_score": 0.85,
                    "photoreal_subject": True,
                    "text_readable": True,
                    "detail": "clean",
                }
            )
        ],
    )
    reviewer = LlmVisionReviewer(FallbackLlmClient([grok, claude]))

    review = reviewer.review_frame(image_path=frame, beat_text="It starts as graphite", topic_title="Pencil")

    assert review["overall_score"] == 0.85
    assert claude.calls == 1


def test_weak_frames_are_advice_in_review_mode():
    from faceless_pipeline.orchestration.orchestrator import _advisory_vision_gate
    from faceless_pipeline.quality.domain.visual_gates import VisionReviewPolicy

    reviews = [
        {"subject_score": 0.9, "text_score": 0.9, "overall_score": 0.9, "style_score": 0.8},
        {"subject_score": 0.4, "text_score": 0.9, "overall_score": 0.5, "style_score": 0.6, "detail": "small lump"},
    ]
    gate = VisionReviewPolicy().evaluate(
        reviews=reviews, min_subject=0.7, min_text=0.7, min_overall=0.7, min_style=0.6
    )
    assert not gate.passed
    advice = _advisory_vision_gate(gate, reviews, min_subject=0.7, min_text=0.7, min_overall=0.7, min_style=0.6)
    assert advice.passed
    assert "frames 2 of 2" in advice.detail
    assert "small lump" in advice.detail
