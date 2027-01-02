"""C2b2: a run resumes from its saved plan, held to the mandatory rules in force now.

Render-heavy stages use the doubles of test_run_baseline. Live runs here have no
credentials, so they use mock language models and a publisher that posts nothing.
"""

import json
from types import SimpleNamespace

import pytest
import yaml

from faceless_pipeline.infrastructure.composition import build_services
from faceless_pipeline.infrastructure.operation_journal import OperationJournal
from faceless_pipeline.infrastructure.run_lock import RunLock
from faceless_pipeline.infrastructure.youtube import UPLOAD
from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration import orchestrator as orchestrator_module
from faceless_pipeline.orchestration.handoff import ProductionCutHandoff
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.planning.domain.model import PlanRejected
from faceless_pipeline.planning.domain.resolved import PlanArtifactRejected
from faceless_pipeline.shared_kernel.errors import ExternalOperationBlocked, QualityGateFailed, ResumeRefused
from test_run_baseline import ORIGINAL, STAGES, _only_run, _recorded, _reset_status
from test_run_baseline import calls as calls  # noqa: PLC0414 - shared fixture

REQUEST = {"niche_id": "object_origins", "platforms": ["youtube_shorts"], "count": 1, "channel_id": "forged_story"}


@pytest.fixture
def length(calls, monkeypatch):
    """Gives every finished cut this length."""
    cut = SimpleNamespace(seconds=45.0)
    production = PipelineOrchestrator._production

    def timed(self, handoff, run_dir, store):
        handoff = production(self, handoff, run_dir, store)
        for platform, made in handoff.production.cuts.items():
            handoff.production.cuts[platform] = ProductionCutHandoff(
                **{**made.model_dump(), "duration_sec": cut.seconds}
            )
        store.write(handoff)
        return handoff

    monkeypatch.setattr(PipelineOrchestrator, "_production", timed)
    # It samples frames across the claimed length, which the one-second fixture clip lacks.
    monkeypatch.setattr(orchestrator_module, "write_review_packet", lambda **_: None)
    return cut


def orchestrator(root, dry_run=True):
    services = build_services(root, dry_run=dry_run, niche_id="object_origins", channel_id="forged_story")
    return PipelineOrchestrator(services, root)


def begin(root, calls, status, dry_run=True, **options):
    """A complete run, rewound to the status under test."""
    orchestrator(root, dry_run).run(**REQUEST, **options)
    store = _only_run(root)
    _reset_status(store, status)
    calls.clear()
    return store


def resume(root, store, dry_run=True, **options):
    (document,) = orchestrator(root, dry_run).run(**REQUEST, resume_run_id=store.run_dir.name, **options)
    return document


def edit(root, name, *path, **change):
    file = root / "configs" / f"{name}.yaml"
    payload = yaml.safe_load(file.read_text(encoding="utf-8"))
    target = payload
    for key in path:
        target = target[key]
    target.update(change)
    file.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def edit_channel(root, **change):
    edit(root, "channels", "channels", "forged_story", **change)


def patch_handoff(store, **change):
    payload = {**json.loads(store.path.read_text(encoding="utf-8")), **change}
    store.path.write_text(json.dumps(payload), encoding="utf-8")


def make_legacy(store):
    patch_handoff(store, plan=None)
    for plan in (store.run_dir / "plans").iterdir():
        plan.unlink()


def refused(root, calls, store, error, match, **options):
    before = store.path.read_bytes()
    with pytest.raises(error, match=match):
        resume(root, store, **options)
    assert (calls, store.path.read_bytes()) == ([], before)


def room_for_61_seconds(root):
    """A test value for a disposable workspace, not a verified platform rule."""
    edit(root, "platforms_specs", "platforms", "youtube_shorts", max_length_sec=180)


# Original settings


def test_stages_work_from_the_plan_after_every_config_file_changes(workspace, calls):
    store = begin(workspace, calls, "created")
    original = orchestrator(workspace).catalog
    edit(workspace, "styles", "styles", "forged_story", art_direction="changed", visual_fallback_chain=["procedural"])
    edit(workspace, "niches", "niches", "object_origins", description="changed")
    edit(workspace, "voices", "voices", "narrator_dramatic", speaking_rate=1.3)
    edit(workspace, "platforms_specs", "platforms", "youtube_shorts", title_max_chars=12)
    edit(workspace, "platforms", "accounts", "youtube_shorts", title_template="changed {topic_title}")
    edit(workspace, "pipeline", "library", "reuse_threshold", quality=0.99)
    edit(workspace, "pipeline", "cost_modes", "quality", allow_ai_generation=False)
    for prompt in (workspace / "prompts").rglob("*.md"):
        prompt.write_text("changed", encoding="utf-8")
    edit_channel(workspace, source={"strategy": "rss", "url": "https://example.com/feed"})

    run = orchestrator(workspace)
    seen = {}
    real_write, real_send = run.services.write_scripts.execute, run.services.distribute.execute
    run.services.write_scripts.execute = lambda **kw: seen.update(script=kw) or real_write(**kw)
    run.services.distribute.execute = lambda **kw: seen.update(publish=kw) or real_send(**kw)
    run.run(**REQUEST, resume_run_id=store.run_dir.name)

    assert calls == STAGES
    settings, name = run.settings, "youtube_shorts"
    assert settings.style == original.style("forged_story")
    assert settings.voices["youtube_shorts"].voice == original.voice("narrator_dramatic")
    assert (settings.allow_ai_generation, settings.reuse_threshold) == (True, 0.60)
    assert seen["script"]["niche"] == original.niche("object_origins")
    assert seen["script"]["prompt_template"] != "changed"
    assert seen["script"]["specs"][name] == seen["publish"]["specs"][name] == original.spec(name)
    assert seen["publish"]["accounts"][name].title_template == original.account(name).title_template
    assert run.services.discover.source_strategy.source.strategy == "reference_story"
    assert run.services.discover.reference_library is not None


def test_a_live_resume_keeps_its_models(workspace, calls, length, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "fixture-key")
    monkeypatch.setenv("LLM_MODEL", "planned-llm")
    monkeypatch.setenv("HIGGSFIELD_VIDEO_MODEL", "planned/video")
    monkeypatch.setattr(PipelineOrchestrator, "_research", lambda *_: (_ for _ in ()).throw(ResumeRefused("stop")))
    with pytest.raises(ResumeRefused, match="stop"):
        orchestrator(workspace, False).run(**REQUEST)
    store = _only_run(workspace)
    _reset_status(store, "created")
    monkeypatch.setenv("LLM_MODEL", "other-llm")
    monkeypatch.setenv("HIGGSFIELD_VIDEO_MODEL", "other/video")
    run = orchestrator(workspace, False)
    with pytest.raises(ResumeRefused, match="stop"):
        run.run(**REQUEST, resume_run_id=store.run_dir.name)
    assert run.services.llm.model == run._planned_llm() == "planned-llm"
    assert run.services.source_assets.providers["higgsfield"].model == "planned/video"
    _reset_status(store, "created")
    monkeypatch.delenv("LLM_API_KEY")
    refused(workspace, calls, store, ResumeRefused, "live or mock language model", dry_run=False)


def test_requested_overrides_are_ignored_and_named(workspace, calls, caplog):
    store = begin(workspace, calls, "assets_complete")
    document = resume(workspace, store, style_id="clean_modern", cost_mode="balanced")
    assert (document.style, document.cost_mode) == ("forged_story", "quality")
    assert "own cost_mode, style" in caplog.text


@pytest.mark.parametrize("dry_run", [True, False])
def test_the_mode_cannot_change(workspace, calls, length, dry_run):
    store = begin(workspace, calls, "assets_complete", dry_run=dry_run)
    hint = "--dry-run" if dry_run else "--live"
    refused(workspace, calls, store, ResumeRefused, hint, dry_run=not dry_run)


# The plan must be trustworthy


@pytest.mark.parametrize(
    "change",
    [
        {"style": "clean_modern"},
        {"voice": "narrator_calm"},
        {"cost_mode": "balanced"},
        {"target_length_sec": 9},
        {"topic": "other"},
        {"count_index": 2},
        {"review_mode": False},
        {"platforms": ["youtube_shorts", "tiktok"]},
    ],
)
def test_a_handoff_that_contradicts_its_plan_is_refused(workspace, calls, change):
    store = begin(workspace, calls, "assets_complete")
    patch_handoff(store, **change)
    refused(workspace, calls, store, ResumeRefused, next(iter(change)))


def test_a_missing_damaged_or_unnamed_plan_is_refused(workspace, calls):
    store = begin(workspace, calls, "assets_complete")
    (plan,) = (store.run_dir / "plans").iterdir()
    saved = plan.read_bytes()
    plan.write_bytes(saved + b" ")
    refused(workspace, calls, store, PlanArtifactRejected, "digest")
    plan.unlink()
    refused(workspace, calls, store, PlanArtifactRejected, "missing")
    plan.write_bytes(saved)
    patch_handoff(store, plan=None)
    refused(workspace, calls, store, ResumeRefused, "handoff does not name")


# Current mandatory rules


def test_a_destination_the_channel_dropped_is_refused(workspace, calls):
    store = begin(workspace, calls, "assets_complete")
    edit_channel(workspace, platforms=["tiktok"])
    refused(workspace, calls, store, PlanRejected, "no destination youtube_shorts")


def test_approval_required_since_then_holds_the_run(workspace, calls, length):
    edit_channel(workspace, require_approval=False)
    store = begin(workspace, calls, "evaluation_complete", dry_run=False)
    assert store.read().review_mode is False
    edit_channel(workspace, require_approval=True)
    run = orchestrator(workspace, False)
    (document,) = run.run(**REQUEST, resume_run_id=store.run_dir.name)
    assert (document.review_mode, document.status) == (True, "held_for_review")
    assert run.settings.accounts["youtube_shorts"].privacy == "private"
    _reset_status(store, "evaluation_complete")
    assert resume(workspace, store, dry_run=False).status == "held_for_review"


def test_loosened_rules_do_not_loosen_a_saved_run(workspace, calls):
    store = begin(workspace, calls, "evaluation_complete")
    edit_channel(workspace, require_approval=False, cost_cap_usd=9.0)
    edit(workspace, "platforms", "accounts", "youtube_shorts", privacy="public")
    run = orchestrator(workspace)
    (document,) = run.run(**REQUEST, resume_run_id=store.run_dir.name)
    assert document.status == "held_for_review"
    assert (run.settings.max_cost_usd, run.settings.require_approval) == (1.50, True)
    assert run.settings.accounts["youtube_shorts"].privacy == "private"


def test_a_sister_channel_of_the_same_niche_cannot_take_over(workspace, calls):
    store = begin(workspace, calls, "assets_complete")
    before = store.path.read_bytes()
    channels = yaml.safe_load((workspace / "configs" / "channels.yaml").read_text(encoding="utf-8"))["channels"]
    edit(workspace, "channels", "channels", sister=channels["forged_story"])
    with pytest.raises(ResumeRefused, match="forged_story, not sister"):
        orchestrator(workspace).run(**{**REQUEST, "channel_id": "sister"}, resume_run_id=store.run_dir.name)
    assert (calls, store.path.read_bytes()) == ([], before)


def test_a_lowered_platform_limit_refuses_a_longer_target(workspace, calls):
    store = begin(workspace, calls, "assets_complete")
    edit(workspace, "platforms_specs", "platforms", "youtube_shorts", max_length_sec=40, preferred_length_sec=30)
    refused(workspace, calls, store, PlanRejected, "45s, outside the allowed 15-40s")


def test_a_new_61_second_floor_refuses_a_run_the_platform_cannot_hold(workspace, calls):
    store = begin(workspace, calls, "assets_complete")
    edit_channel(workspace, content={"min_length_sec": 61})
    refused(workspace, calls, store, PlanRejected, "at least 61s.*at most 60s")


def test_a_raised_floor_refuses_a_shorter_target(workspace, calls):
    store = begin(workspace, calls, "assets_complete")
    edit_channel(workspace, content={"min_length_sec": 50})
    refused(workspace, calls, store, PlanRejected, "45s, outside the allowed 50-60s")


@pytest.mark.parametrize("raised_later", [False, True])
@pytest.mark.parametrize(("seconds", "passes"), [(60.99, False), (61.0, True)])
def test_a_live_cut_below_the_floor_is_never_published(workspace, calls, length, seconds, passes, raised_later):
    room_for_61_seconds(workspace)
    floor = {"min_length_sec": 61, "target_length_sec": 90}
    edit_channel(workspace, content={"target_length_sec": 90} if raised_later else floor)
    length.seconds = 90.0
    store = begin(workspace, calls, "assets_complete", dry_run=False)
    edit_channel(workspace, content=floor)
    length.seconds = seconds
    if passes:
        assert resume(workspace, store, dry_run=False).status == "held_for_review"
        return
    with pytest.raises(QualityGateFailed, match="60.99s, below the required 61s"):
        resume(workspace, store, dry_run=False)
    assert "_log" not in calls
    assert store.read().status == "failed"


def test_the_quality_report_names_a_short_cut(workspace, calls, monkeypatch):
    run = orchestrator(workspace)
    run.settings = SimpleNamespace(min_length_sec={"youtube_shorts": 61.0})
    cuts = {"youtube_shorts": SimpleNamespace(duration_sec=float("nan"))}
    handoff = SimpleNamespace(dry_run=False, production=SimpleNamespace(cuts=cuts))
    assert "required 61s" in run._short_cuts(handoff)
    handoff.dry_run = True
    assert "required 61s" in run._short_cuts(handoff)


def test_a_finished_upload_is_recorded_even_when_the_day_is_full(workspace, calls, length):
    edit_channel(workspace, require_approval=False)
    store = begin(workspace, calls, "evaluation_complete", dry_run=False)
    ledger = workspace / "runs" / "cadence.jsonl"
    run = orchestrator(workspace, False)
    run.services.cadence.count_for_day = lambda day, channel_id="": 2
    # Counted already, so the limit does not apply and no second row is written.
    (document,) = run.run(**REQUEST, resume_run_id=store.run_dir.name)
    assert (document.status, len(ledger.read_text(encoding="utf-8").splitlines())) == ("logged", 1)
    ledger.unlink()
    _reset_status(store, "evaluation_complete")
    with pytest.raises(QualityGateFailed, match="Daily cap"):
        run.run(**REQUEST, resume_run_id=store.run_dir.name)
    record(store, UPLOAD, "completed")
    assert run.run(**REQUEST, resume_run_id=store.run_dir.name)[0].status == "logged"
    assert len(ledger.read_text(encoding="utf-8").splitlines()) == 1


# Spending and external operations


def record(store, provider, outcome, amount=0.30):
    journal = OperationJournal()
    journal.bind(store.run_dir)
    operation = journal.operation(provider, {"n": len(journal.records)})
    operation.start(amount)
    if outcome == "completed":
        operation.complete(amount, {"video_id": "v"})
    elif outcome == "failed":
        operation.fail(amount)


def test_spending_lost_before_the_asset_pack_is_still_counted(workspace, calls):
    store = begin(workspace, calls, "script_complete")
    (store.run_dir / "assets" / "pack.json").unlink()
    record(store, "higgsfield", "completed")
    record(store, "higgsfield", "failed")
    run = orchestrator(workspace)
    run.run(**REQUEST, resume_run_id=store.run_dir.name)
    budget = run.services.cost_budget
    assert (budget.spent_usd, budget.entries[0]["amount_usd"]) == (pytest.approx(0.60), 0.60)


def test_each_new_run_starts_with_its_own_budget(workspace, calls):
    run = orchestrator(workspace)
    run.services.cost_budget.spent_usd = 1.20
    run.run(**REQUEST)
    assert run.services.cost_budget.spent_usd == 0


@pytest.mark.parametrize("force", [False, True])
@pytest.mark.parametrize("status", ["script_complete", "failed", "logged"])
def test_an_operation_without_an_outcome_blocks_resume_and_force(workspace, calls, status, force):
    store = begin(workspace, calls, status)
    record(store, "higgsfield", "open")
    refused(workspace, calls, store, ExternalOperationBlocked, "no recorded outcome", force=force)


def test_force_cannot_follow_an_upload(workspace, calls):
    store = begin(workspace, calls, "logged")
    record(store, UPLOAD, "completed")
    refused(workspace, calls, store, ExternalOperationBlocked, "already uploaded", force=True)


@pytest.mark.parametrize("force", [False, True])
def test_an_upload_from_before_the_journal_is_not_repeated(workspace, calls, force):
    store = begin(workspace, calls, "evaluation_complete")
    make_legacy(store)
    receipts = store.run_dir / "publishing" / "receipts.json"
    receipts.write_text('[{"platform": "youtube_shorts", "remote_id": "v1", "dry_run": false}]', encoding="utf-8")
    refused(workspace, calls, store, ExternalOperationBlocked, "already show an upload", force=force)


def test_a_run_in_progress_cannot_be_resumed_or_forced(workspace, calls):
    store = begin(workspace, calls, "assets_complete")
    with RunLock(store.run_dir) as lock:
        lock.acquire()
        for force in (False, True):
            refused(workspace, calls, store, ResumeRefused, "already being worked on", force=force)
    assert resume(workspace, store).status == "held_for_review"


# Runs from before plans


def test_a_legacy_run_keeps_its_choices_its_mode_and_its_spending(workspace, calls, monkeypatch):
    store = begin(workspace, calls, "script_complete")
    make_legacy(store)
    refused(workspace, calls, store, ResumeRefused, "--dry-run", dry_run=False)
    edit_channel(workspace, voice="narrator_calm")
    run = orchestrator(workspace)
    seen = {}
    run.services.source_assets.execute = lambda **kw: seen.update(kw) or (_ for _ in ()).throw(ResumeRefused("stop"))
    monkeypatch.setattr(PipelineOrchestrator, "_assets", _recorded("_assets", ORIGINAL["_assets"], calls))
    with pytest.raises(ResumeRefused, match="stop"):
        run.run(**REQUEST, resume_run_id=store.run_dir.name)
    assert seen["voice"] == run.catalog.voice("narrator_dramatic")
    assert (seen["cost_budget"].spent_usd, seen["cost_budget"].cap_usd) == (1.40, 1.50)


def edit_handoff(store, change):
    payload = json.loads(store.path.read_text(encoding="utf-8"))
    change(payload)
    store.path.write_text(json.dumps(payload), encoding="utf-8")


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("name", ["dry_run", "review_mode", "status", "target_length_sec", "cost_mode", "platforms"])
def test_a_legacy_run_without_an_execution_setting_is_refused(workspace, calls, length, name, dry_run):
    store = begin(workspace, calls, "script_complete", dry_run=dry_run)
    make_legacy(store)
    edit_handoff(store, lambda payload: payload.pop(name))
    refused(workspace, calls, store, ResumeRefused, name, dry_run=dry_run)


@pytest.mark.parametrize("value", ["false", "no", 0, None, "secret-looking-value"])
@pytest.mark.parametrize("name", ["dry_run", "review_mode"])
def test_a_legacy_run_with_an_unclear_mode_is_never_taken_as_live(workspace, calls, length, name, value):
    store = begin(workspace, calls, "script_complete", dry_run=False)
    make_legacy(store)
    edit_handoff(store, lambda payload: payload.update({name: value}))
    with pytest.raises(ResumeRefused, match=f"unclear values: {name}$") as error:
        resume(workspace, store, dry_run=False)
    assert error.value.__context__ is None
    assert calls == []


def test_a_legacy_live_run_without_its_channel_is_refused(workspace, calls, length):
    store = begin(workspace, calls, "script_complete", dry_run=False)
    make_legacy(store)
    edit_handoff(store, lambda payload: payload.pop("channel"))
    refused(workspace, calls, store, ResumeRefused, "does not say its channel", dry_run=False)


@pytest.mark.parametrize("text", ["", "{", "[]"])
def test_an_unreadable_handoff_is_refused(workspace, calls, text):
    store = begin(workspace, calls, "script_complete")
    store.path.write_text(text, encoding="utf-8")
    refused(workspace, calls, store, ResumeRefused, "not readable JSON")


def test_a_run_folder_without_a_handoff_is_not_started_again(workspace, calls):
    store = begin(workspace, calls, "script_complete")
    store.path.unlink()
    with pytest.raises(ResumeRefused, match="has no handoff"):
        resume(workspace, store)
    assert (calls, store.path.exists()) == ([], False)


@pytest.mark.parametrize("legacy", [True, False])
def test_keys_alone_never_choose_live_for_a_resume(workspace, calls, length, monkeypatch, capsys, legacy):
    store = begin(workspace, calls, "script_complete", dry_run=False)
    if legacy:
        make_legacy(store)
    before = store.path.read_bytes()
    monkeypatch.setattr(cli, "secrets_ready_for_live", lambda *_: True)
    command = ["--channel", "forged_story", "--root", str(workspace), "--resume", store.run_dir.name]
    assert cli.main(command) == 2
    assert "--live or --dry-run" in capsys.readouterr().err
    assert (calls, store.path.read_bytes()) == ([], before)


def test_a_run_from_before_channels_were_recorded_still_resumes(workspace, calls):
    store = begin(workspace, calls, "assets_complete")
    make_legacy(store)
    patch_handoff(store, channel="")
    assert resume(workspace, store).status == "held_for_review"
    assert store.read().plan is None
