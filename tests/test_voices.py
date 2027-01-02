import pytest

from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.infrastructure.provider_choices import speech_route
from faceless_pipeline.infrastructure.tts import XaiTtsSynthesizer, voice_cost_bound
from faceless_pipeline.planning.domain.model import PlanRejected


def test_default_voices_use_free_edge_tts(repo_root):
    catalog = load_catalog(repo_root)
    assert catalog.voice("narrator_calm").provider == "edge_tts"
    assert catalog.voice("narrator_energetic").provider == "edge_tts"
    assert catalog.voice("narrator_premium").provider == "elevenlabs"
    assert catalog.pipeline.providers.tts.default_adapter == "edge_tts"


def test_synthesizer_falls_back_without_elevenlabs_key(repo_root, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("FACELESS_TTS", raising=False)
    catalog = load_catalog(repo_root)
    route = speech_route(catalog.voice("narrator_premium"), root=repo_root, dry_run=False)
    assert [step.provider for step in route] == ["edge_tts", "mock"]


def test_a_voice_without_a_price_bound_is_refused_live_and_free_in_a_dry_run(repo_root, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "fixture-key")
    monkeypatch.delenv("FACELESS_TTS", raising=False)
    voice = load_catalog(repo_root).voice("narrator_premium")
    with pytest.raises(PlanRejected, match="cannot be bounded"):
        speech_route(voice, root=repo_root, dry_run=False)
    assert [step.provider for step in speech_route(voice, root=repo_root, dry_run=True)] == ["mock"]


def test_the_voice_bound_covers_everything_that_is_sent():
    paid = XaiTtsSynthesizer("fixture-key")
    assert voice_cost_bound(paid, "a" * 1000) == 0.03
    assert voice_cost_bound(paid, "é" * 1000) == 0.06
    assert voice_cost_bound(paid, "One. " * 200) > voice_cost_bound(paid, "One, " * 200)
    assert voice_cost_bound(paid, "a") > 0
