"""C2c3: every cut is checked against its own platform and script, and a retry touches only what failed.

Runs start at the command line. The first group renders and measures real video in a dry run.
The others use the fixture keys and fake HTTP layer of test_destination_assets.py.
"""

import json
import subprocess
from pathlib import Path

import pytest

from faceless_pipeline.assets.application.sharing import digest_of
from faceless_pipeline.evaluation.application.evaluate_cut import EvaluateCut
from faceless_pipeline.evaluation.domain.model import EvalCheck, EvaluationReport
from faceless_pipeline.infrastructure.llm import MockScriptComposer
from faceless_pipeline.infrastructure.vision import MockVisionReviewer
from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration.handoff import HandoffStore, QualityHandoff
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.production.application.render_cut import RenderMasterCut
from faceless_pipeline.shared_kernel.errors import PublishIncomplete, RunPaused
from test_destination_assets import (
    CHANNEL,
    PRODUCTION,
    SHORTS,
    TIKTOK,
    _stop,
    fake_render,
    make_legacy,
    packs,
    read,
    resume,
    same_settings,
    snapshot,
    start,
)
from test_destination_assets import own_words as own_words  # noqa: PLC0414 - shared fixture
from test_destination_assets import paid as paid  # noqa: PLC0414 - shared fixture
from test_destination_assets import root as root  # noqa: PLC0414 - shared fixture
from test_destination_assets import stories as stories  # noqa: PLC0414 - shared fixture
from test_run_plans import edit

BOTH = [SHORTS, TIKTOK]


# Real cuts. Both destinations share one asset pack.


@pytest.fixture
def shared(root, monkeypatch):
    """Same script, voice and length. Only the platform rules differ."""
    monkeypatch.setattr(PipelineOrchestrator, "_production", PRODUCTION)
    same_settings(root)
    edit(root, "platforms_specs", {"platforms": {TIKTOK: {"max_file_size_mb": 77}}})
    # A tone stands in for the voice and a fixed script for the writer, so their quality is not the point here.
    edit(root, "evaluation", {"defaults": {"technical": {"max_silence_sec": 60}, "judge": {"min_score": 0.1}}})
    return root


def dry_run(root, *options):
    try:
        return cli.main(["--channel", CHANNEL, "--dry-run", "--root", str(root), "--target-length", "20", *options])
    finally:
        (path,) = (root / "runs").glob("*/handoff.json")
        dry_run.store = HandoffStore(path.parent)


def watch_evaluation(monkeypatch):
    seen, execute = [], EvaluateCut.execute

    def watch(self, **request):
        seen.append(request)
        return execute(self, **request)

    monkeypatch.setattr(EvaluateCut, "execute", watch)
    return seen


def shrink_cuts(monkeypatch, platform, times):
    """The renderer delivers this platform in the wrong frame size, as often as asked."""
    rendered, execute = [], RenderMasterCut.execute

    def render(self, **request):
        master = execute(self, **request)
        rendered.append(request["platform_id"])
        if request["platform_id"] == platform and rendered.count(platform) <= times:
            small = master.video_path.with_name("small.mp4")
            command = ["ffmpeg", "-v", "error", "-y", "-i", master.video_path, "-vf", "scale=720:1280", small]
            subprocess.run(command, check=True)
            small.replace(master.video_path)
        return master

    monkeypatch.setattr(RenderMasterCut, "execute", render)
    return rendered


def checks(path):
    return {item["name"]: item["passed"] for item in read(path)["checks"]}


def test_cuts_from_one_pack_are_each_checked_against_their_own_platform(shared, monkeypatch):
    seen = watch_evaluation(monkeypatch)
    assert dry_run(shared) == 0
    handoff = dry_run.store.read()
    assert len(set(handoff.assets.packs.values())) == 1
    assert [Path(item["video_path"]).stem for item in seen] == BOTH
    assert [item["spec"]["max_file_size_mb"] for item in seen] == [256, 77]
    assert [item["script_payload"]["platform_id"] for item in seen] == BOTH
    assert len(set(handoff.evaluation.reports.values())) == 2
    quality = read(handoff.quality.report_path)
    assert set(quality["destinations"]) == set(BOTH)
    assert all(item["passed"] for item in quality["destinations"].values())
    assert (handoff.quality.failed, handoff.evaluation.failed) == ([], [])


def test_only_the_second_cut_fails_and_only_it_is_rendered_again(shared, monkeypatch):
    rendered = shrink_cuts(monkeypatch, TIKTOK, times=1)
    kept, retry = {}, PipelineOrchestrator._retry_weakest

    def before(self, handoff, run_dir, store):
        assert (handoff.evaluation.failed, handoff.evaluation.retry_stages) == ([TIKTOK], {TIKTOK: "production"})
        assert checks(handoff.evaluation.reports[SHORTS])["resolution"]
        assert not checks(handoff.evaluation.reports[TIKTOK])["resolution"]
        for folder in ("assets", "script"):
            kept.update(snapshot(run_dir / folder))
        kept.update({path: data for path, data in snapshot(run_dir / "production").items() if path.stem == SHORTS})
        return retry(self, handoff, run_dir, store)

    monkeypatch.setattr(PipelineOrchestrator, "_retry_weakest", before)
    assert dry_run(shared) == 0
    run_dir, handoff = dry_run.store.run_dir, dry_run.store.read()
    assert rendered == [SHORTS, TIKTOK, TIKTOK]
    after = {path: data for name in ("assets", "script", "production") for path, data in
             snapshot(run_dir / name).items()}
    assert kept and {path: after[path] for path in kept} == kept
    assert (handoff.evaluation.passed, handoff.eval_retried) == (True, True)
    assert checks(handoff.evaluation.reports[TIKTOK])["resolution"]


def test_a_second_cut_that_keeps_failing_does_not_block_the_first(shared, monkeypatch):
    shrink_cuts(monkeypatch, TIKTOK, times=9)
    with pytest.raises(PublishIncomplete, match=TIKTOK):
        dry_run(shared)
    handoff = dry_run.store.read()
    assert handoff.status == "partially_complete"
    assert handoff.publish.statuses[SHORTS] in {"dry_run", "held_for_review"}
    assert handoff.publish.statuses[TIKTOK] == "blocked"
    assert handoff.evaluation.failed == [TIKTOK]
    assert read(handoff.evaluation.reports[SHORTS])["passed"]


def test_an_older_handoff_has_each_cut_checked_with_the_script_it_speaks(shared, own_words, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(PipelineOrchestrator, "_evaluate", _stop)
        with pytest.raises(Exception, match="stop before production"):
            dry_run(shared)
    store = dry_run.store
    one_pack = store.run_dir / "assets" / "pack.json"
    payload = read(one_pack)
    payload.pop("inputs_sha256")
    one_pack.write_text(json.dumps(payload), encoding="utf-8")
    make_legacy(store, quality=None, evaluation=None)
    seen = watch_evaluation(monkeypatch)
    assert cli.main(["--channel", CHANNEL, "--dry-run", "--root", str(shared), "--resume", store.run_dir.name]) == 0
    assert [Path(item["video_path"]).stem for item in seen] == BOTH
    assert [item["spec"]["max_file_size_mb"] for item in seen] == [256, 77]
    # An older run has one voiceover, which speaks the first script on every platform.
    assert [item["script_payload"]["platform_id"] for item in seen] == [SHORTS, SHORTS]


# What a retry makes again


class Retries:
    """Fails the evaluation of chosen destinations once, at a chosen stage, and records the work."""

    def __init__(self):
        self.fail, self.evaluated, self.written, self.rendered = {}, [], [], []

    def work(self):
        return self.written[2:], [name for name, _ in self.rendered[2:]], self.evaluated[2:]


@pytest.fixture
def retries(root, paid, monkeypatch):
    log = Retries()
    log.rendered = fake_render(monkeypatch)
    compose = MockScriptComposer.compose

    def write(self, **request):
        log.written.append(request["platform_id"])
        return compose(self, **request)

    def quality(self, handoff, run_dir, store):
        path = run_dir / "quality" / "report.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        destinations = {
            platform: {"passed": True, "evidence": digest_of(self._evidence(handoff, platform))}
            for platform in handoff.platforms
        }
        path.write_text(json.dumps({"passed": True, "shared_passed": True, "destinations": destinations}))
        handoff.quality = QualityHandoff(report_path=str(path), passed=True, shared_passed=True)
        return handoff

    def evaluate(self, handoff, run_dir, platform):
        log.evaluated.append(platform)
        report = EvaluationReport(run_id=handoff.run_id, channel=CHANNEL, style=handoff.style)
        stage = log.fail.get(platform) if log.evaluated.count(platform) == 1 else None
        report.add(EvalCheck("fixture", not stage, 0.0 if stage else 1.0, "fixture failure", stage or "script"))
        report.finalize()
        folder = run_dir / "evaluation" / platform
        folder = folder if platform != handoff.platforms[0] else folder.parent
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "report.json").write_text(json.dumps(report.as_dict()), encoding="utf-8")
        return report

    monkeypatch.setattr(MockScriptComposer, "compose", write)
    monkeypatch.setattr(PipelineOrchestrator, "_production", PRODUCTION)
    monkeypatch.setattr(PipelineOrchestrator, "_quality", quality)
    monkeypatch.setattr(PipelineOrchestrator, "_evaluate_destination", evaluate)
    monkeypatch.setattr(PipelineOrchestrator, "_publish", _stop)
    return log


# A new voice is recorded, while shots that did not change come from the library, as before.
@pytest.mark.parametrize("failed", BOTH)
@pytest.mark.parametrize(
    ("stage", "scripts", "bought"),
    [("script", 1, (2, 3)), ("assets", 0, (2, 3)), ("production", 0, (1, 3))],
)
def test_a_retry_leaves_the_other_destination_of_a_shared_pack_alone(
    root, paid, retries, monkeypatch, failed, stage, scripts, bought
):
    same_settings(root)
    retries.fail = {failed: stage}
    other = next(name for name in BOTH if name != failed)
    before, retry = {}, PipelineOrchestrator._retry_weakest

    def remember(self, handoff, run_dir, store):
        before["pack"] = handoff.assets.packs[other]
        before["files"] = {
            path: data for path, data in snapshot(run_dir / "assets").items() if path.name != "clips.json"
        }
        before["script"] = Path(handoff.script.scripts[other]).stat().st_mtime_ns
        before["clips"] = {clip["path"]: Path(clip["path"]).read_bytes() for clip in read(before["pack"])["clips"]}
        return retry(self, handoff, run_dir, store)

    monkeypatch.setattr(PipelineOrchestrator, "_retry_weakest", remember)
    store = start(root)
    handoff = store.read()
    assert retries.work() == ([failed] * scripts, [failed], [failed])
    assert paid.bought() == bought
    assert handoff.assets.packs[other] == before["pack"]
    after = snapshot(store.run_dir / "assets")
    assert {path: after[path] for path in before["files"]} == before["files"]
    assert Path(handoff.script.scripts[other]).stat().st_mtime_ns == before["script"]
    assert {path: Path(path).read_bytes() for path in before["clips"]} == before["clips"]
    assert (handoff.assets.packs[failed] == before["pack"]) == (stage == "production")
    assert handoff.assets.pack_path == handoff.assets.packs[SHORTS]
    assert handoff.assets.voiceover_path == packs(store)[SHORTS]["voiceover_path"]


def test_each_failed_destination_goes_back_only_as_far_as_it_needs(root, paid, own_words, retries):
    retries.fail = {SHORTS: "production", TIKTOK: "script"}
    store = start(root)
    assert retries.work() == ([TIKTOK], BOTH, BOTH)
    assert [voice for voice, _ in paid.voices] == ["calm", "es", "es"]
    assert store.read().evaluation.passed


def test_a_retry_that_was_interrupted_continues_with_the_same_destination(root, paid, own_words, retries, monkeypatch):
    retries.fail = {TIKTOK: "script"}
    compose = MockScriptComposer.compose

    def killed(self, **request):
        if len(retries.written) == 2:
            raise KeyboardInterrupt
        return compose(self, **request)

    with monkeypatch.context() as patch:
        patch.setattr(MockScriptComposer, "compose", killed)
        store = start(root, error=KeyboardInterrupt, match="")
    handoff = store.read()
    # Saved before any work, so an old cut is never judged next to a half-made retry.
    assert (handoff.status, handoff.eval_retried) == ("research_complete", True)
    resume(root, store)
    assert retries.work() == ([TIKTOK], [TIKTOK], [TIKTOK])


def test_a_resumed_retry_that_fails_again_keeps_the_other_result(root, paid, own_words, retries, monkeypatch):
    retries.fail = {TIKTOK: "production"}
    with monkeypatch.context() as patch:
        patch.setattr(RenderMasterCut, "execute", _killed_after(2, RenderMasterCut.execute))
        store = start(root, error=KeyboardInterrupt, match="")
    # The fixture fails the first evaluation it sees, so this makes the retried cut fail too.
    retries.evaluated.clear()
    # The fixture stops at the publishing boundary; the valid peer remains eligible.
    resume(root, store, error=RunPaused, match="stop before production")
    handoff = store.read()
    assert handoff.evaluation.failed == [TIKTOK]
    assert read(handoff.evaluation.reports[SHORTS])["passed"]


def _killed_after(times, execute):
    calls = []

    def run(self, **request):
        calls.append(request)
        if len(calls) > times:
            raise KeyboardInterrupt
        return execute(self, **request)

    return run


@pytest.mark.parametrize("stage", ["script", "assets"])
def test_an_older_evaluation_retries_the_only_destination_it_checked(root, paid, own_words, retries, stage):
    store = start(root)
    report = {"report_path": "", "markdown_path": "", "passed": False, "retry_stage": stage}
    status = "research_complete" if stage == "script" else "script_complete"
    make_legacy(store, status=status, evaluation=report, eval_retried=True)
    retries.written.clear()
    resume(root, store)
    assert retries.written == ([SHORTS] if stage == "script" else [])
    assert store.read().evaluation.passed


# Paid checks


def test_vision_looks_again_only_at_the_cut_that_changed(shared, monkeypatch):
    rendered = shrink_cuts(monkeypatch, TIKTOK, times=1)
    looked = []

    review = MockVisionReviewer.review_frame

    def watch(self, **request):
        looked.append(TIKTOK if TIKTOK in request["image_path"].parts else SHORTS)
        return review(self, **request)

    monkeypatch.setattr(MockVisionReviewer, "review_frame", watch)
    assert dry_run(shared) == 0
    assert rendered == [SHORTS, TIKTOK, TIKTOK]
    assert looked.count(SHORTS) and looked.count(TIKTOK) == 2 * looked.count(SHORTS)


def test_a_quality_failure_on_the_second_cut_leaves_the_first_eligible(shared, monkeypatch):
    review = MockVisionReviewer.review_frame

    def reject_second(self, **request):
        found = review(self, **request)
        covered = {"text_readable": False, "detail": "covered"} if TIKTOK in request["image_path"].parts else {}
        return {**found, **covered}

    monkeypatch.setattr(MockVisionReviewer, "review_frame", reject_second)
    with pytest.raises(PublishIncomplete, match=TIKTOK):
        dry_run(shared)
    handoff = dry_run.store.read()
    assert handoff.status == "partially_complete"
    assert handoff.publish.statuses[SHORTS] in {"dry_run", "held_for_review"}
    assert handoff.publish.statuses[TIKTOK] == "blocked"
    destinations = read(handoff.quality.report_path)["destinations"]
    assert handoff.quality.failed == [TIKTOK]
    assert {name: item["passed"] for name, item in destinations.items()} == {SHORTS: True, TIKTOK: False}


def test_a_pass_is_not_kept_when_the_rubric_changed_since(root, paid, own_words, retries, monkeypatch):
    retries.fail = {TIKTOK: "production"}
    with monkeypatch.context() as patch:
        patch.setattr(RenderMasterCut, "execute", _killed_after(2, RenderMasterCut.execute))
        store = start(root, error=KeyboardInterrupt, match="")
    edit(root, "evaluation", {"defaults": {"judge": {"min_score": 0.9}}})
    resume(root, store)
    assert retries.work() == ([], [TIKTOK], BOTH)


@pytest.mark.parametrize(("stage", "kept"), [("assets", True), ("production", True), ("script", False)])
def test_a_retry_of_an_older_run_keeps_its_pack_while_its_script_stands(
    root, paid, own_words, retries, monkeypatch, stage, kept
):
    monkeypatch.setattr(PipelineOrchestrator, "_production", _stop)
    store = start(root)
    path = store.run_dir / "assets" / "pack.json"
    payload = read(path)
    payload.pop("inputs_sha256")
    path.write_text(json.dumps(payload), encoding="utf-8")
    (store.run_dir / "assets" / "clips.json").unlink()
    make_legacy(store)
    before = path.read_bytes()
    clips = {clip["path"]: Path(clip["path"]).read_bytes() for clip in payload["clips"]}
    monkeypatch.setattr(PipelineOrchestrator, "_production", PRODUCTION)
    retries.fail = {SHORTS: stage}
    resume(root, store)
    handoff = store.read()
    assert handoff.evaluation.passed
    assert (handoff.assets.pack_for(TIKTOK) == str(path)) == kept
    assert [name for name, _ in retries.rendered] == [*BOTH, SHORTS] + ([] if kept else [TIKTOK])
    if kept:
        assert path.read_bytes() == before
        assert {name: Path(name).read_bytes() for name in clips} == clips
