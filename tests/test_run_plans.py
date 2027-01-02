"""C2b1: a new run saves its resolved plan before its first handoff.

Runs stop at the research stage, when both files must already be on disk.
Resuming from the plan is covered in test_run_resume.py.
"""

import json

import pytest
import yaml

from faceless_pipeline.infrastructure.composition import build_services
from faceless_pipeline.infrastructure.plan_settings import PlanSettings
from faceless_pipeline.infrastructure.plan_store import JsonPlanStore
from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration.handoff import HandoffStore
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.planning.domain.model import PlanRejected, ProfileRef
from faceless_pipeline.planning.domain.resolved import PlanArtifactRejected, PlanReference
from faceless_pipeline.shared_kernel.errors import QualityGateFailed

SHORTS = ["youtube_shorts"]


class Stopped(Exception):
    retryable = False


@pytest.fixture(autouse=True)
def reached(monkeypatch):
    """Stop every run at its first stage and record the handoff that stage received."""
    seen = []

    def stop(self, handoff, run_dir, store):
        seen.append(handoff.model_copy(deep=True))
        raise Stopped("stop before research")

    monkeypatch.setattr(PipelineOrchestrator, "_research", stop)
    return seen


@pytest.fixture
def stories(workspace, repo_root):
    overlay = yaml.safe_load(
        (repo_root / "tests/fixtures/animated_storytelling/overlay.yaml").read_text(encoding="utf-8")
    )
    for name, change in overlay.items():
        edit(workspace, name, change)
    return workspace


def edit(root, name, change):
    path = root / "configs" / f"{name}.yaml"
    current = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    path.write_text(yaml.safe_dump(merge(current, change), sort_keys=False), encoding="utf-8")


def merge(base, change):
    if not (isinstance(base, dict) and isinstance(change, dict)):
        return change
    return {**base, **{key: merge(base.get(key), value) for key, value in change.items()}}


def edit_channel(root, channel_id="forged_story", **change):
    edit(root, "channels", {"channels": {channel_id: change}})


def orchestrator(root, channel_id="forged_story", niche_id="object_origins", dry_run=True):
    return PipelineOrchestrator(
        build_services(root, dry_run=dry_run, niche_id=niche_id, channel_id=channel_id), root
    )


def start(root, channel_id="forged_story", niche_id="object_origins", platforms=SHORTS, dry_run=True, **options):
    with pytest.raises(Stopped):
        orchestrator(root, channel_id, niche_id, dry_run).run(
            niche_id=niche_id, platforms=list(platforms), count=1, channel_id=channel_id, **options
        )


def start_stories(root, platforms=("youtube_shorts", "tiktok"), **options):
    start(root, "fixture_stories", "fixture_awkward_stories", platforms, **options)


def load(root, handoff):
    run_dir = root / "runs" / handoff.run_id
    return JsonPlanStore(run_dir).load(PlanReference(path=handoff.plan.path, sha256=handoff.plan.sha256))


def run_folders(root):
    return [path for path in (root / "runs").iterdir() if path.is_dir()]


# Creation


def test_the_plan_is_on_disk_before_the_first_handoff_names_it(workspace, reached, monkeypatch):
    writes = []
    real = HandoffStore.write

    def watch(self, document):
        writes.append((document.status, load(workspace, document), self.exists()))
        real(self, document)

    monkeypatch.setattr(HandoffStore, "write", watch)
    start(workspace)
    status, plan, existed = writes[0]
    assert (status, existed, plan.run_id) == ("created", False, reached[0].run_id)
    stored = json.loads((workspace / "runs" / reached[0].run_id / "handoff.json").read_text(encoding="utf-8"))
    assert stored["plan"] == {"path": reached[0].plan.path, "sha256": reached[0].plan.sha256}


@pytest.mark.parametrize(
    ("channel_id", "niche_id", "length"), [("forged_story", "object_origins", 52), ("curious_desk", "curious_facts", 8)]
)
def test_a_new_run_persists_the_settings_it_uses(workspace, reached, channel_id, niche_id, length):
    run = orchestrator(workspace, channel_id, niche_id)
    with pytest.raises(Stopped):
        run.run(niche_id=niche_id, platforms=SHORTS, count=1, channel_id=channel_id, topic="baseball")
    (handoff,) = reached
    plan, catalog = load(workspace, handoff), run.catalog
    settings, channel = PlanSettings(plan), catalog.channel(channel_id)
    assert (plan.content.channel_id, plan.content.niche_id) == (channel_id, niche_id)
    assert (handoff.channel, handoff.niche) == (channel_id, niche_id)
    assert plan.content.style == handoff.style
    assert plan.content.cost_mode == handoff.cost_mode == channel.cost_mode
    assert plan.content.destinations[0].voice == handoff.voice == channel.voice
    assert plan.content.max_cost_usd == run.services.cost_budget.cap_usd
    assert plan.execution.dry_run is handoff.dry_run is True
    assert plan.execution.dry_run_length_sec == handoff.target_length_sec == length
    assert plan.execution.hold_for_review is handoff.review_mode is True
    assert (plan.execution.topic, plan.execution.video_index) == ("baseball", 1)
    assert (plan.execution.llm_model, plan.execution.higgsfield_model) == (None, None)
    assert settings.style() == catalog.style(handoff.style)
    assert settings.voice("youtube_shorts") == catalog.voice(handoff.voice)
    assert settings.niche() == catalog.niche(niche_id)
    assert settings.spec("youtube_shorts") == catalog.spec("youtube_shorts")
    assert settings.account("youtube_shorts").privacy == "private"


def test_a_live_run_persists_its_target_length_and_model_names_but_no_key(workspace, reached, monkeypatch):
    for name, value in {
        "LLM_API_KEY": "fixture-key-value",
        "LLM_BASE_URL": "https://llm.invalid/v1",
        "LLM_MODEL": "fixture-llm",
        "HIGGSFIELD_VIDEO_MODEL": "fixture/video",
    }.items():
        monkeypatch.setenv(name, value)
    start(workspace, dry_run=False)
    (handoff,) = reached
    plan = load(workspace, handoff)
    assert handoff.dry_run is plan.execution.dry_run is False
    assert handoff.target_length_sec == plan.content.destinations[0].target_length_sec == 45
    assert plan.execution.dry_run_length_sec is None
    assert (plan.execution.llm_model, plan.execution.higgsfield_model) == ("fixture-llm", "fixture/video")
    text = (workspace / "runs" / handoff.run_id / handoff.plan.path).read_text(encoding="utf-8")
    assert "fixture-key-value" not in text
    assert "llm.invalid" not in text


def test_requested_choices_reach_both_the_plan_and_the_handoff(workspace, reached):
    pipeline = yaml.safe_load((workspace / "configs/pipeline.yaml").read_text(encoding="utf-8"))
    choices = {"style_id": "clean_modern", "voice_id": "narrator_calm", "cost_mode": "balanced"}
    start(workspace, dry_run=False, target_length_sec=30, **choices)
    (handoff,) = reached
    plan = load(workspace, handoff)
    (shorts,) = plan.content.destinations
    assert (handoff.style, handoff.voice, handoff.cost_mode) == ("clean_modern", "narrator_calm", "balanced")
    assert (plan.content.style, shorts.voice, plan.content.cost_mode) == (handoff.style, handoff.voice, "balanced")
    assert handoff.target_length_sec == shorts.target_length_sec == 30
    assert plan.cost_policy.reuse_threshold == pipeline["library"]["reuse_threshold"]["balanced"]


def test_a_requested_dry_run_length_shortens_the_run_and_not_the_target(workspace, reached):
    start(workspace, target_length_sec=6)
    (handoff,) = reached
    plan = load(workspace, handoff)
    assert handoff.target_length_sec == plan.execution.dry_run_length_sec == 6
    assert plan.content.destinations[0].target_length_sec == 45


def test_a_channel_content_block_now_shapes_new_runs(stories, reached):
    start_stories(stories, dry_run=False)
    (handoff,) = reached
    plan = load(stories, handoff)
    assert plan.content.profiles == (ProfileRef("animated_storytelling", 2),)
    assert handoff.style == plan.content.style == "dark_cinematic"
    assert handoff.target_length_sec == 90
    assert [item.target_length_sec for item in plan.content.destinations] == [90, 80]


def test_each_video_of_a_batch_gets_its_own_plan(workspace, reached, monkeypatch):
    edit_channel(workspace, style_variation=True, allowed_styles=["forged_story", "clean_modern"])
    stop = PipelineOrchestrator._research

    def carry_on(self, handoff, run_dir, store):
        with pytest.raises(Stopped):
            stop(self, handoff, run_dir, store)
        handoff.status = "logged"
        store.write(handoff)
        return handoff

    monkeypatch.setattr(PipelineOrchestrator, "_research", carry_on)
    orchestrator(workspace).run(niche_id="object_origins", platforms=SHORTS, count=2, channel_id="forged_story")
    plans = [load(workspace, handoff) for handoff in reached]
    assert [plan.execution.video_index for plan in plans] == [1, 2]
    assert [plan.content.style for plan in plans] == ["forged_story", "clean_modern"]
    assert len({plan.run_id for plan in plans}) == 2


def test_an_auto_style_is_planned_from_its_lock_and_still_locked(workspace, reached):
    start(workspace, "curious_desk", "curious_facts")
    locks = json.loads((workspace / "runs/style_locks.json").read_text(encoding="utf-8"))
    assert locks == {"curious_desk": "clean_modern"}
    (workspace / "runs/style_locks.json").write_text('{"curious_desk": "high_energy"}', encoding="utf-8")
    start(workspace, "curious_desk", "curious_facts")
    assert [load(workspace, handoff).content.style for handoff in reached] == ["clean_modern", "high_energy"]


def test_the_cli_saves_a_plan_from_another_directory(workspace, reached, tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    with pytest.raises(Stopped):
        cli.main(["--channel", "forged_story", "--dry-run", "--root", str(workspace)])
    assert load(workspace, reached[0]).run_id == reached[0].run_id
    assert list(elsewhere.iterdir()) == []


# Refusal. Nothing may be started or left behind.


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"platforms": ["tiktok"]}, "has no destination tiktok"),
        ({"dry_run": False, "target_length_sec": 90}, "outside the allowed"),
        ({"review_mode": False}, "approval"),
        ({"platforms": ["youtube_shorts", "youtube_shorts"]}, "more than once"),
    ],
)
def test_a_run_that_cannot_be_planned_never_starts(workspace, reached, options, message):
    run = orchestrator(workspace, dry_run=options.pop("dry_run", True))
    request = {"niche_id": "object_origins", "platforms": SHORTS, "count": 1, "channel_id": "forged_story"}
    with pytest.raises(PlanRejected, match=message):
        run.run(**{**request, **options})
    assert reached == []
    assert run_folders(workspace) == []


def test_a_channel_cannot_be_planned_for_another_niche(workspace, reached):
    run = orchestrator(workspace)
    with pytest.raises(PlanRejected, match="not 'curious_facts'"):
        run.run(niche_id="curious_facts", platforms=SHORTS, count=1, channel_id="forged_story")
    assert (reached, run_folders(workspace)) == ([], [])


def test_an_unsafe_source_url_stops_the_run_without_repeating_it(workspace, reached, caplog, capfd):
    secret = "Zq7Rk2Xw9Lm4Tp8V"
    edit_channel(workspace, source={"strategy": "rss", "url": f"https://example.com/feed?id={secret}"})
    with pytest.raises(PlanArtifactRejected, match="content.source.url") as caught:
        cli.main(["--channel", "forged_story", "--dry-run", "--root", str(workspace)])
    assert secret not in str(caught.value) + caplog.text + "".join(capfd.readouterr())
    assert (reached, run_folders(workspace)) == ([], [])


def test_a_failed_plan_write_leaves_no_handoff(workspace, reached, monkeypatch):
    def fail(self, plan):
        raise OSError("disk full")

    monkeypatch.setattr(JsonPlanStore, "save", fail)
    with pytest.raises(OSError, match="disk full"):
        orchestrator(workspace).run(niche_id="object_origins", platforms=SHORTS, count=1)
    assert reached == []
    assert list((workspace / "runs").glob("*/handoff.json")) == []


def test_a_run_over_the_daily_limit_keeps_its_plan(workspace, reached):
    run = orchestrator(workspace)
    run.catalog.pipeline.cadence.apply_to_dry_run = True
    run.services.cadence.count_for_day = lambda day, channel_id="": 2
    with pytest.raises(QualityGateFailed):
        run.run(niche_id="object_origins", platforms=SHORTS, count=1)
    (folder,) = run_folders(workspace)
    handoff = HandoffStore(folder).read()
    assert handoff.status == "created"
    assert load(workspace, handoff).run_id == folder.name
    assert reached == []


# Existing runs


def rewind(root, handoff, *, legacy):
    path = root / "runs" / handoff.run_id / "handoff.json"
    payload = {**json.loads(path.read_text(encoding="utf-8")), "status": "created", "errors": []}
    if legacy:
        del payload["plan"]
        for plan in (path.parent / "plans").iterdir():
            plan.unlink()
        (path.parent / "plans").rmdir()
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_a_legacy_run_resumes_from_its_handoff_and_gains_no_plan(workspace, reached):
    start(workspace)
    path = rewind(workspace, reached[0], legacy=True)
    edit_channel(workspace, voice="narrator_calm", source={"url": "https://example.com/?id=refused-for-new-runs"})
    start(workspace, resume_run_id=reached[0].run_id)
    before, resumed = reached
    assert resumed == before.model_copy(update={"plan": None})
    assert "plans" not in {item.name for item in path.parent.iterdir()}
    assert json.loads(path.read_text(encoding="utf-8"))["plan"] is None


def test_resuming_keeps_the_saved_plan_and_makes_no_other(workspace, reached):
    start(workspace)
    path = rewind(workspace, reached[0], legacy=False)
    saved = {item.name: item.read_bytes() for item in (path.parent / "plans").iterdir()}
    edit_channel(workspace, voice="narrator_calm", cost_mode="balanced")
    start(workspace, resume_run_id=reached[0].run_id)
    assert reached[1] == reached[0]
    assert {item.name: item.read_bytes() for item in (path.parent / "plans").iterdir()} == saved
    start(workspace)
    assert load(workspace, reached[2]).content.destinations[0].voice == "narrator_calm"


def test_force_plans_the_run_again_and_keeps_the_earlier_plan(workspace, reached):
    start(workspace)
    first = load(workspace, reached[0])
    start(workspace, resume_run_id=reached[0].run_id, force=True, voice_id="narrator_calm")
    assert reached[1].run_id == reached[0].run_id
    assert reached[1].plan != reached[0].plan
    assert load(workspace, reached[1]).content.destinations[0].voice == reached[1].voice == "narrator_calm"
    assert load(workspace, reached[0]) == first


def test_a_niche_without_a_channel_gets_a_held_dry_run_plan(workspace, reached):
    start(workspace, None, "everyday_engineering", review_mode=False)
    (handoff,) = reached
    plan = load(workspace, handoff)
    assert (handoff.channel, plan.content.niche_id) == ("", "everyday_engineering")
    assert (plan.content.require_approval, plan.execution.hold_for_review, handoff.review_mode) == (True, True, True)
    assert plan.content.max_cost_usd <= 1.50
    assert PlanSettings(plan).account("youtube_shorts").privacy == "private"


def test_a_niche_without_a_channel_cannot_run_live(workspace, reached):
    with pytest.raises(PlanRejected, match="no account, approval or daily limit"):
        orchestrator(workspace, None, "everyday_engineering", False).run(
            niche_id="everyday_engineering", platforms=SHORTS, count=1
        )
    assert (reached, run_folders(workspace)) == ([], [])


def test_a_niche_plan_resumes_and_follows_later_limits(workspace, reached):
    start(workspace, None, "everyday_engineering")
    first = reached[0]
    rewind(workspace, first, legacy=False)
    edit(workspace, "pipeline", {"providers": {"visuals": {"max_usd_per_video": 0.01}}})
    run = orchestrator(workspace, None, "everyday_engineering")
    with pytest.raises(Stopped):
        run.run(niche_id="everyday_engineering", platforms=SHORTS, count=1, resume_run_id=first.run_id)
    assert reached[1].plan == first.plan
    assert run.settings.max_cost_usd == 0.01
