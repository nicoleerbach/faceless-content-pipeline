"""A dry run is built from offline adapters only, whatever the environment or an earlier plan says.

Every key is a fake. Each network adapter fails the test when it is built or used, and the
offline fixture refuses and counts every outbound connection.
"""

import json
from dataclasses import replace

import httpx
import pytest

from faceless_pipeline.assets.domain.model import VisualNeed
from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.infrastructure import composition, provider_choices, tts
from faceless_pipeline.infrastructure.cinematic_visuals import (
    GrokImagineVisualProvider,
    HiggsfieldCinematicProvider,
    KenBurnsVisualProvider,
)
from faceless_pipeline.infrastructure.composition import build_services
from faceless_pipeline.infrastructure.plan_store import JsonPlanStore
from faceless_pipeline.infrastructure.provider_choices import DRY_RUN_VISUALS, speech_route, visual_chain
from faceless_pipeline.infrastructure.visuals import PexelsVisualProvider, PixabayVisualProvider
from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration.handoff import HandoffStore
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.planning.domain.resolved import PlanReference, SpeechStep
from faceless_pipeline.shared_kernel.errors import ProvidersFailed, RunPaused
from faceless_pipeline.shared_kernel.media import Duration, FrameSize
from test_run_plans import edit

KEYS = (
    "LLM_API_KEY",
    "YOUTUBE_API_KEY",
    "PEXELS_API_KEY",
    "PIXABAY_API_KEY", "XAI_API_KEY", "ELEVENLABS_API_KEY", "HIGGSFIELD_API_KEY")
KEYS += tuple(
    f"{prefix}_{name}"
    for prefix in ("YOUTUBE", "YOUTUBE_FORGED_STORY", "YOUTUBE_CURIOUS_DESK")
    for name in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")
)
FAKE = "fixture-key"
FORCED = (None, "edge_tts", "piper", "xai_tts", "elevenlabs", "mock")
NETWORK_VISUALS = (
    PexelsVisualProvider,
    PixabayVisualProvider,
    GrokImagineVisualProvider,
    HiggsfieldCinematicProvider,
    KenBurnsVisualProvider,
)


@pytest.fixture
def no_keys(workspace, monkeypatch):
    """Poisons the network adapters. Attempts are recorded too, because a fallback would hide the error."""
    touched = []

    def poison(name):
        def touch(*_, **__):
            touched.append(name)
            raise AssertionError(f"{name} was used in a dry run")

        return touch

    monkeypatch.delenv("FACELESS_TTS")
    for name in ("get", "post", "put"):
        monkeypatch.setattr(httpx, name, poison(f"httpx.{name}"))
    for adapter in (tts.EdgeTtsSynthesizer, tts.XaiTtsSynthesizer, tts.ElevenLabsSynthesizer, tts.PiperSynthesizer):
        monkeypatch.setattr(adapter, "__init__", poison(adapter.__name__))
    for adapter in NETWORK_VISUALS:
        monkeypatch.setattr(adapter, "acquire", poison(adapter.__name__))
        monkeypatch.setattr(composition, adapter.__name__, poison(adapter.__name__))
    for name in ("YoutubePublisher", "llm_client_from_env", "LlmVisionReviewer", "RedditHarvester"):
        monkeypatch.setattr(composition, name, poison(name))
    yield workspace
    assert touched == []


def add_keys(monkeypatch):
    for key in KEYS:
        monkeypatch.setenv(key, FAKE)


def rewind(store, status, **change):
    """Puts a run back to an earlier stage, as if it had been interrupted there."""
    payload = json.loads(store.path.read_text(encoding="utf-8"))
    payload.update(status=status, assets=None, errors=[], **change)
    store.path.write_text(json.dumps(payload), encoding="utf-8")
    (store.run_dir / "assets" / "pack.json").unlink()


def voice_used(store):
    return json.loads((store.run_dir / "assets" / "pack.json").read_text(encoding="utf-8"))["voiceover"]["provider"]


def assert_no_key_saved(root):
    """Looks at the bytes of every file the run left, including its plan and handoff."""
    files = [path for path in (root / "runs").rglob("*") if path.is_file()]
    assert {"handoff.json"} < {path.name for path in files}
    assert [str(path) for path in files if FAKE.encode() in path.read_bytes()] == []


@pytest.fixture
def poisoned(no_keys, monkeypatch):
    add_keys(monkeypatch)
    return no_keys


def force(monkeypatch, value):
    if value:
        monkeypatch.setenv("FACELESS_TTS", value)


@pytest.mark.parametrize("forced", FORCED)
def test_every_voice_is_the_mock_in_a_dry_run(poisoned, monkeypatch, forced):
    force(monkeypatch, forced)
    model = poisoned / "voice.onnx"
    model.write_bytes(b"model")
    monkeypatch.setenv("PIPER_MODEL", str(model))
    monkeypatch.setattr(provider_choices.shutil, "which", lambda name: f"/bin/{name}")
    for voice in load_catalog(poisoned).voices.values():
        assert speech_route(voice, root=poisoned, dry_run=True) == (SpeechStep("mock"),)


def test_every_style_has_only_local_visuals_in_a_dry_run(poisoned):
    for style in load_catalog(poisoned).styles.values():
        for mode in ("stock", "cinematic", "labeled_diagram"):
            chain = visual_chain(style.model_copy(update={"visual_mode": mode}), allow_ai_generation=True, dry_run=True)
            assert set(chain) <= set(DRY_RUN_VISUALS)
            assert (chain[0], chain[-1]) == ("library", "procedural")


def test_live_routes_still_follow_the_keys_and_the_environment(workspace, monkeypatch):
    catalog = load_catalog(workspace)
    voice = catalog.voice("narrator_calm").model_copy(update={"piper_model": None})
    style = next(iter(catalog.styles.values())).model_copy(
        update={"visual_fallback_chain": ["library", "pexels", "pixabay", "procedural"]}
    )

    def routes():
        speech = speech_route(voice, root=workspace, dry_run=False)
        return [step.provider for step in speech], visual_chain(style, allow_ai_generation=True, dry_run=False)

    assert routes() == (["mock"], ("library", "procedural"))
    monkeypatch.delenv("FACELESS_TTS")
    monkeypatch.setenv("PEXELS_API_KEY", "fixture-key")
    monkeypatch.setenv("PIXABAY_API_KEY", "fixture-key")
    assert routes() == (["edge_tts", "mock"], ("library", "pexels", "pixabay", "procedural"))


def dry_run(root, channel, *options):
    with pytest.raises(RunPaused, match="assets are made"):
        cli.main(["--channel", channel, "--dry-run", "--root", str(root), "--target-length", "6", *options])
    (path,) = (root / "runs").glob("*/handoff.json")
    return HandoffStore(path.parent)


@pytest.fixture
def stop_after_assets(monkeypatch):
    def stop(*_):
        raise RunPaused("assets are made")

    monkeypatch.setattr(PipelineOrchestrator, "_production", stop)


@pytest.mark.parametrize("forced", [None, "edge_tts", "xai_tts"])
@pytest.mark.parametrize("channel", ["forged_story", "curious_desk"])
def test_a_dry_run_makes_its_assets_without_the_network(poisoned, stop_after_assets, monkeypatch, channel, forced):
    force(monkeypatch, forced)
    store = dry_run(poisoned, channel)
    pack = json.loads((store.run_dir / "assets" / "pack.json").read_text(encoding="utf-8"))
    assert pack["voiceover"]["provider"] == "mock"
    assert pack["clips"]


@pytest.mark.parametrize("keys", [False, True])
def test_a_whole_dry_run_makes_no_request_with_or_without_keys(no_keys, monkeypatch, keys):
    if keys:
        add_keys(monkeypatch)
    edit(no_keys, "evaluation", {"defaults": {"technical": {"max_silence_sec": 60}, "judge": {"min_score": 0.1}}})
    command = ["--channel", "curious_desk", "--dry-run", "--root", str(no_keys), "--target-length", "6"]
    assert cli.main(command) == 0
    (path,) = (no_keys / "runs").glob("*/publishing/receipts.json")
    assert all(row["dry_run"] for row in json.loads(path.read_text(encoding="utf-8")))
    assert list(path.parents[1].glob("plans/*.json"))
    assert_no_key_saved(no_keys)


@pytest.mark.parametrize("planned", [True, False])
@pytest.mark.parametrize("channel", ["forged_story", "curious_desk"])
def test_keys_added_before_a_resume_change_nothing(no_keys, monkeypatch, stop_after_assets, channel, planned):
    store = dry_run(no_keys, channel)
    rewind(store, "created" if planned else "script_complete", **({} if planned else {"plan": None}))
    if not planned:
        for plan in (store.run_dir / "plans").iterdir():
            plan.unlink()
    add_keys(monkeypatch)
    monkeypatch.setenv("FACELESS_TTS", "edge_tts")
    dry_run(no_keys, channel, "--resume", store.run_dir.name)
    assert voice_used(store) == "mock"
    assert (store.read().plan is not None) == planned
    assert_no_key_saved(no_keys)


def test_a_failing_local_adapter_has_no_network_to_fall_back_to(poisoned, tmp_path, monkeypatch):
    """The routes ask for the network by name, as if choosing providers had gone wrong."""
    services = build_services(poisoned, dry_run=True, niche_id="curious_facts", channel_id="curious_desk")
    assert set(services.source_assets.providers) == set(DRY_RUN_VISUALS) - {"library"}

    def broken(*_, **__):
        raise OSError("local adapter broke")

    monkeypatch.setattr(tts.MockSpeechSynthesizer, "synthesize", broken)
    for adapter in services.source_assets.providers.values():
        monkeypatch.setattr(type(adapter), "acquire", broken)
    voice = services.catalog.voice("narrator_calm")
    route = tuple(SpeechStep(name) for name in ("xai_tts", "elevenlabs", "edge_tts", "mock"))
    speaker = services.synthesizer(voice, route, journal=services.journal, budget=services.cost_budget)
    with pytest.raises(ProvidersFailed, match=r"\['mock: OSError'\]"):
        speaker.synthesize(text="a", voice_id="v", destination=tmp_path / "v.wav", target_duration=Duration(3))
    chain = ["pexels", "pixabay", "grok_imagine", "higgsfield", "ken_burns", "procedural"]
    with pytest.raises(ProvidersFailed, match=r"\['procedural: OSError'\]"):
        services.source_assets._acquire_new(
            VisualNeed(query="a ball", duration=Duration(3), tags=()), tmp_path, FrameSize(1080, 1920), chain, 0
        )


def test_live_still_builds_every_adapter(workspace):
    services = build_services(workspace, dry_run=False, niche_id="curious_facts", channel_id="curious_desk")
    assert set(services.source_assets.providers) == {
        "pexels", "pixabay", "higgsfield", "grok_imagine", "ken_burns", "cinematic_placeholder", "procedural", "diagram"
    }
    assert services.synthesizer is tts.synthesizer_for_route


@pytest.mark.parametrize("status", ["created", "script_complete"])
@pytest.mark.parametrize("keys", [False, True])
def test_an_earlier_dry_run_plan_with_network_providers_resumes_locally(
    no_keys, monkeypatch, stop_after_assets, keys, status
):
    store = dry_run(no_keys, "curious_desk")
    handoff = store.read()
    plans = JsonPlanStore(store.run_dir)
    plan = plans.load(PlanReference(path=handoff.plan.path, sha256=handoff.plan.sha256))
    saved = plans.save(
        replace(
            plan,
            providers=replace(
                plan.providers,
                visuals=("library", "pexels", "pixabay", "procedural"),
                research=("reddit", "youtube"),
            ),
            destinations=tuple(
                replace(item, speech=(SpeechStep("edge_tts"), SpeechStep("mock"))) for item in plan.destinations
            ),
        )
    )
    rewind(store, status, plan={"path": saved.path, "sha256": saved.sha256})
    if keys:
        add_keys(monkeypatch)
    dry_run(no_keys, "curious_desk", "--resume", store.run_dir.name)
    assert voice_used(store) == "mock"
