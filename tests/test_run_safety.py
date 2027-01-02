"""C2b3: pinned providers, rules checked again before every external action, bounded voices, previews.

Nothing here reaches a network. Provider keys are fixtures and every send is a double.
"""

import json
from types import SimpleNamespace

import httpx
import pytest

from faceless_pipeline.assets.domain.cost import CostBudget
from faceless_pipeline.infrastructure import provider_choices, tts
from faceless_pipeline.infrastructure.eval_judge import LlmJudge
from faceless_pipeline.infrastructure.operation_journal import OperationJournal
from faceless_pipeline.infrastructure.plan_store import JsonPlanStore
from faceless_pipeline.infrastructure.youtube import UPLOAD
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.planning.domain.resolved import PlanReference, SpeechStep
from faceless_pipeline.quality.domain.model import GateResult, QualityReport
from faceless_pipeline.shared_kernel.errors import ResumeRefused, RunPaused
from faceless_pipeline.shared_kernel.media import Duration
from test_run_baseline import ORIGINAL, _only_run, _reset_status
from test_run_baseline import calls as calls  # noqa: PLC0414 - shared fixture
from test_run_resume import (
    REQUEST,
    begin,
    edit,
    edit_channel,
    make_legacy,
    orchestrator,
    refused,
    resume,
    room_for_61_seconds,
)
from test_run_resume import length as length  # noqa: PLC0414 - shared fixture


@pytest.fixture
def xai(monkeypatch):
    """A live setup whose planned voice is paid."""
    monkeypatch.delenv("FACELESS_TTS")
    monkeypatch.setenv("XAI_API_KEY", "fixture-key")


def plan_of(store):
    handoff = store.read()
    return JsonPlanStore(store.run_dir).load(PlanReference(handoff.plan.path, handoff.plan.sha256))


def providers(steps):
    return [step.provider for step in steps]


def assets_request(monkeypatch, root, store):
    """What the real asset stage would work with on resume, stopped before it makes anything."""
    monkeypatch.setattr(PipelineOrchestrator, "_assets", ORIGINAL["_assets"])
    run, seen = orchestrator(root, False), {}

    def stop(**request):
        seen.update(request)
        raise RunPaused("stop")

    run.services.source_assets.execute = stop
    with pytest.raises(RunPaused, match="stop"):
        run.run(**REQUEST, resume_run_id=store.run_dir.name)
    return seen


# Pinned providers


def test_a_resumed_run_keeps_its_voice_and_visual_providers(workspace, calls, length, xai, monkeypatch):
    store = begin(workspace, calls, "script_complete", dry_run=False)
    plan = plan_of(store)
    assert providers(plan.destinations[0].speech) == ["xai_tts", "edge_tts", "mock"]
    assert plan.providers.visuals == ("library", "grok_imagine", "ken_burns")
    assert "fixture-key" not in (store.run_dir / store.read().plan.path).read_text(encoding="utf-8")
    monkeypatch.setenv("FACELESS_TTS", "mock")
    monkeypatch.setenv("PEXELS_API_KEY", "new-key")
    monkeypatch.setenv("HIGGSFIELD_API_KEY", "new-key")
    edit(workspace, "styles", "styles", "forged_story", higgsfield_upgrade=True)
    seen = assets_request(monkeypatch, workspace, store)
    assert [name for name, _ in seen["synthesizer"].adapters] == ["xai_tts", "edge_tts", "mock"]
    assert seen["fallback_chain"] == ["library", "grok_imagine", "ken_burns"]


def test_a_forced_voice_stays_forced_and_later_keys_are_not_used(workspace, calls, length, monkeypatch):
    store = begin(workspace, calls, "script_complete", dry_run=False)
    monkeypatch.delenv("FACELESS_TTS")
    monkeypatch.setenv("XAI_API_KEY", "new-key")
    seen = assets_request(monkeypatch, workspace, store)
    assert [name for name, _ in seen["synthesizer"].adapters] == ["mock"]
    assert seen["fallback_chain"] == ["library", "cinematic_placeholder"]


def test_a_planned_provider_without_its_key_is_refused(workspace, calls, length, xai, monkeypatch):
    store = begin(workspace, calls, "script_complete", dry_run=False)
    monkeypatch.delenv("XAI_API_KEY")
    refused(workspace, calls, store, ResumeRefused, "grok_imagine, ken_burns, xai_tts", dry_run=False)
    # Once the voice and visuals exist, their key no longer matters.
    _reset_status(store, "evaluation_complete")
    assert resume(workspace, store, dry_run=False).status == "held_for_review"


def test_another_language_model_address_is_refused(workspace, calls, length, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "fixture-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://one.example/v1")
    monkeypatch.setattr(PipelineOrchestrator, "_research", lambda *_: (_ for _ in ()).throw(RunPaused("stop")))
    with pytest.raises(RunPaused):
        orchestrator(workspace, False).run(**REQUEST)
    store = _only_run(workspace)
    assert "one.example" not in (store.run_dir / store.read().plan.path).read_text(encoding="utf-8")
    monkeypatch.setenv("LLM_BASE_URL", "https://two.example/v1")
    refused(workspace, calls, store, ResumeRefused, "language model address", dry_run=False)


def test_another_higgsfield_address_is_refused(workspace, calls, length, monkeypatch):
    edit(workspace, "styles", "styles", "forged_story", higgsfield_upgrade=True)
    monkeypatch.setenv("HIGGSFIELD_API_KEY", "fixture-key")
    store = begin(workspace, calls, "script_complete", dry_run=False)
    monkeypatch.setenv("HIGGSFIELD_BASE_URL", "https://other.example")
    refused(workspace, calls, store, ResumeRefused, "Higgsfield address", dry_run=False)


def test_a_local_voice_model_is_pinned_by_content(workspace, calls, length, monkeypatch, tmp_path):
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"first")
    monkeypatch.setenv("FACELESS_TTS", "piper")
    monkeypatch.setenv("PIPER_MODEL", str(model))
    monkeypatch.setattr(provider_choices.shutil, "which", lambda name: f"/bin/{name}")
    store = begin(workspace, calls, "script_complete", dry_run=False)
    assert providers(plan_of(store).destinations[0].speech) == ["piper", "edge_tts", "mock"]
    assert str(tmp_path) not in (store.run_dir / store.read().plan.path).read_text(encoding="utf-8")
    model.write_bytes(b"second")
    refused(workspace, calls, store, ResumeRefused, "local voice model", dry_run=False)


# Paid voices


def test_a_dry_run_never_plans_a_paid_provider(workspace, calls, xai):
    plan = plan_of(begin(workspace, calls, "script_complete"))
    assert providers(plan.destinations[0].speech) == ["mock"]
    assert plan.providers.visuals == ("library", "cinematic_placeholder", "procedural")


def voice(journal, budget, monkeypatch, tmp_path):
    """The planned xAI voice, whose recording is a local tone."""
    sent = []

    def synthesize(self, **request):
        sent.append(request["text"])
        return tts.MockSpeechSynthesizer().synthesize(**request)

    monkeypatch.setattr(tts.XaiTtsSynthesizer, "synthesize", synthesize)
    config = SimpleNamespace(speaking_rate=1.0, mock=SimpleNamespace(words_per_minute=145, tone_hz=196))
    route = (SpeechStep("xai_tts"), SpeechStep("mock"))
    speaker = tts.synthesizer_for_route(config, route, journal=journal, budget=budget)
    speak = lambda: speaker.synthesize(  # noqa: E731
        text="word " * 400, voice_id="rex", destination=tmp_path / "voice.wav", target_duration=Duration(1.0)
    )
    return speak, sent


def test_a_paid_voice_counts_against_the_cap_once(tmp_path, offline, xai, monkeypatch):
    journal, budget = OperationJournal(), CostBudget(1.5)
    journal.bind(tmp_path)
    speak, sent = voice(journal, budget, monkeypatch, tmp_path)
    speak()
    assert (budget.spent_usd, journal.spent_usd, len(sent)) == (0.06, 0.06, 1)
    journal.bind(tmp_path)
    speak()
    assert (budget.spent_usd, journal.spent_usd, len(sent)) == (0.06, 0.06, 1)


def test_an_unaffordable_voice_pauses_without_sending_or_changing_voice(tmp_path, offline, xai, monkeypatch):
    journal = OperationJournal()
    journal.bind(tmp_path)
    speak, sent = voice(journal, CostBudget(0.05), monkeypatch, tmp_path)
    with pytest.raises(RunPaused, match="does not fit"):
        speak()
    assert (sent, journal.records) == ([], {})


# Rules checked again just before each external action


def during(monkeypatch, root, stage, change, provider="grok_imagine", amount=0.10):
    """Resumes live, changes the world once the stage has begun, then tries one external action."""
    sent = []

    def act(self, handoff, run_dir, store):
        change(self)
        operation = self.services.journal.operation(provider, {})
        operation.start(amount)
        sent.append(provider)
        operation.complete(amount, {"video_id": "v"})
        raise RunPaused("sent")

    monkeypatch.setattr(PipelineOrchestrator, stage, act)
    return sent


def post_elsewhere(run):
    day = __import__("datetime").datetime.now(__import__("datetime").UTC).date().isoformat()
    for index in range(2):
        run.services.cadence.record(day=day, run_id=f"other-{index}", channel_id="forged_story")


@pytest.mark.parametrize(
    ("status", "stage", "provider"),
    [("script_complete", "_assets", "grok_imagine"), ("evaluation_complete", "_publish", UPLOAD)],
)
@pytest.mark.parametrize(
    ("change", "message"),
    [
        (post_elsewhere, "Stopped before"),
        (lambda run: edit_channel(run.root, cost_cap_usd=0.05), "over the .0.05 cap"),
        (lambda run: edit_channel(run.root, platforms=["tiktok"]), "no destination"),
        (lambda run: (run.root / "configs" / "channels.yaml").write_text("{", encoding="utf-8"), "Stopped before"),
    ],
    ids=["daily limit", "lower cap", "dropped destination", "unreadable config"],
)
def test_a_rule_that_changes_mid_run_stops_the_next_action(
    workspace, calls, length, monkeypatch, status, stage, provider, change, message
):
    store = begin(workspace, calls, status, dry_run=False)
    (store.run_dir / "assets" / "pack.json").write_text(
        json.dumps({"clips": [], "cost": {"spent_usd": 0.04}}), encoding="utf-8"
    )
    sent = during(monkeypatch, workspace, stage, change, provider, 0.10)
    with pytest.raises(RunPaused, match=message):
        resume(workspace, store, dry_run=False)
    assert sent == []
    assert not (store.run_dir / "operations.jsonl").exists()
    # Paused, not failed, so it can continue later.
    assert store.read().status == status


def test_an_allowed_action_is_sent(workspace, calls, length, monkeypatch):
    store = begin(workspace, calls, "evaluation_complete", dry_run=False)
    sent = during(monkeypatch, workspace, "_publish", lambda run: None, UPLOAD, 0.0)
    with pytest.raises(RunPaused, match="^sent$"):
        resume(workspace, store, dry_run=False)
    assert sent == [UPLOAD]


def test_a_legacy_run_is_checked_before_uploading_too(workspace, calls, length, monkeypatch):
    store = begin(workspace, calls, "evaluation_complete", dry_run=False)
    make_legacy(store)
    sent = during(monkeypatch, workspace, "_publish", post_elsewhere, UPLOAD, 0.0)
    with pytest.raises(RunPaused):
        resume(workspace, store, dry_run=False)
    assert sent == []


def test_approval_and_a_floor_added_before_the_upload_stop_it(workspace, calls, length, monkeypatch):
    edit_channel(workspace, require_approval=False)
    room_for_61_seconds(workspace)
    store = begin(workspace, calls, "evaluation_complete", dry_run=False, target_length_sec=70)
    approve = lambda run: edit_channel(run.root, require_approval=True)  # noqa: E731
    sent = during(monkeypatch, workspace, "_publish", approve, UPLOAD, 0)
    with pytest.raises(RunPaused, match="requires approval"):
        resume(workspace, store, dry_run=False)
    raised = lambda run: edit_channel(run.root, content={"min_length_sec": 61})  # noqa: E731
    sent += during(monkeypatch, workspace, "_publish", raised, UPLOAD, 0)
    with pytest.raises(RunPaused, match="below the required 61s"):
        resume(workspace, store, dry_run=False)
    assert sent == []


def test_language_model_requests_are_checked_and_a_judge_cannot_hide_it(workspace, calls, monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_API_KEY", "fixture-key")
    posts = []
    monkeypatch.setattr(httpx, "post", lambda *a, **k: posts.append(a))

    def no(*_):
        raise RunPaused("no")

    services = orchestrator(workspace, False).services
    services.guard(no)
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"x")
    judge = LlmJudge(before_request=services.llm.check)
    for send in (
        lambda: services.llm.complete_json("hello"),
        lambda: judge.score(script_text="a", hook="b", frame_paths=[]),
        lambda: services.vision.review_frame(image_path=frame, beat_text="a", topic_title="b"),
    ):
        with pytest.raises(RunPaused):
            send()
    assert posts == []


# The declared minimum and dry-run length


def declare_61(root):
    room_for_61_seconds(root)
    edit_channel(root, content={"min_length_sec": 61, "target_length_sec": 70})


@pytest.mark.parametrize(("seconds", "preview"), [(None, True), (60.99, True), (61.0, False)])
def test_a_dry_run_below_the_floor_is_only_a_preview(workspace, calls, seconds, preview):
    declare_61(workspace)
    store = begin(workspace, calls, "created", target_length_sec=seconds)
    plan = plan_of(store)
    assert (store.read().preview, plan.is_preview) == (preview, preview)
    assert plan.content.destinations[0].target_length_sec == 70


def test_a_preview_cannot_become_live(workspace, calls):
    declare_61(workspace)
    store = begin(workspace, calls, "evaluation_complete", target_length_sec=30)
    refused(workspace, calls, store, ResumeRefused, "--dry-run", dry_run=False)


def test_a_short_preview_is_reported_without_being_called_long_enough():
    report = QualityReport("run", [GateResult("minimum_length", False, "short", blocking=False)])
    assert (report.passed, report.results[0].passed) == (True, False)
    report.add(GateResult("minimum_length", False, "short"))
    assert report.passed is False


def test_a_legacy_dry_run_below_a_declared_floor_becomes_a_preview(workspace, calls):
    store = begin(workspace, calls, "evaluation_complete")
    make_legacy(store)
    declare_61(workspace)
    # The changed platform spec invalidates the earlier bound checks, even for a dry run.
    with pytest.raises(RunPaused, match="earlier version"):
        resume(workspace, store)
    assert resume(workspace, store).preview is True
