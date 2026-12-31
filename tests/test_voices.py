from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.infrastructure.tts import synthesizer_for_voice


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
    synth = synthesizer_for_voice(catalog.voice("narrator_premium"))
    names = [name for name, _adapter in synth.adapters]
    assert names[0] == "edge_tts"
    assert "elevenlabs" not in names
