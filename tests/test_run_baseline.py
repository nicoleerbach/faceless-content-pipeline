"""C0 characterization: dry runs and resume as they behave today.

Research, scripting, publishing and logging run for real on offline fixtures.
Asset sourcing, rendering and the checks on the rendered cut are replaced with
small artifacts, because test_cinematic_dry_run already renders a full video.

Tests named test_gap_* record behavior that is probably wrong. They exist so a
later chunk changes it deliberately, not because it should be kept.
"""

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from faceless_pipeline.assets.application.sharing import digest_of, file_sha256
from faceless_pipeline.infrastructure.composition import build_services
from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration import retry
from faceless_pipeline.orchestration.handoff import (
    AssetHandoff,
    EvaluationHandoff,
    HandoffStore,
    ProductionCutHandoff,
    ProductionHandoff,
    QualityHandoff,
)
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.publishing.application.binding import publication_binding, report_binding, rules_fingerprint
from faceless_pipeline.shared_kernel.errors import QualityGateFailed, ResumeRefused

STAGES = [
    "_research",
    "_script",
    "_reference_gate",
    "_assets",
    "_production",
    "_quality",
    "_evaluate",
    "_publish",
    "_log",
]
ORIGINAL = {name: getattr(PipelineOrchestrator, name) for name in STAGES}


@pytest.fixture
def calls(workspace, tmp_path, monkeypatch) -> list[str]:
    """Record every stage call, with fixtures standing in for the render-heavy stages."""
    recorded: list[str] = []
    video = tmp_path / "cut.mp4"
    source = "color=c=navy:s=270x480:d=1:r=30"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", source, "-pix_fmt", "yuv420p", str(video)],
        check=True,
        capture_output=True,
    )

    def assets(self, handoff, run_dir, store):
        cost = {"spent_usd": 1.40, "cap_usd": 1.50, "entries": []}
        pack = _write(run_dir / "assets" / "pack.json", {"clips": [], "scenes": [], "cost": cost})
        handoff.assets = AssetHandoff(pack_path=pack, voiceover_path="", captions_path="", clip_paths=[])
        handoff.status = "assets_complete"
        store.write(handoff)
        return handoff

    def production(self, handoff, run_dir, store):
        cut = ProductionCutHandoff(video_path=str(video), thumbnail_path="", duration_sec=1.0)
        handoff.production = ProductionHandoff(cuts={platform: cut for platform in handoff.platforms})
        handoff.status = "production_complete"
        store.write(handoff)
        return handoff

    def quality(self, handoff, run_dir, store):
        destinations = {
            platform: {"passed": True, "evidence": digest_of(self._evidence(handoff, platform))}
            for platform in handoff.platforms
        }
        report = _write(run_dir / "quality" / "report.json", {
            "passed": True, "results": [], "destinations": destinations,
        })
        handoff.quality = QualityHandoff(report_path=report, passed=True)
        store.write(handoff)
        return handoff

    def evaluate(self, handoff, run_dir, store):
        reports, evidence, bindings = {}, {}, {}
        rubric = self._rubric(handoff)
        rules = rules_fingerprint(self.catalog.pipeline.quality.model_dump(mode="json"), rubric)
        for platform in handoff.platforms:
            folder = run_dir / "evaluation"
            if platform != handoff.platforms[0]:
                folder /= platform
            reports[platform] = _write(folder / "report.json", {"passed": True, "checks": []})
            evidence[platform] = digest_of([self._evidence(handoff, platform), rubric])
            plan = self._publication(handoff, platform, self.settings.accounts[platform])
            bindings[platform] = report_binding(publication_binding(plan, rules), file_sha256(Path(reports[platform])))
        handoff.evaluation = EvaluationHandoff(
            report_path=reports[handoff.platforms[0]], markdown_path="", passed=True,
            reports=reports, evidence=evidence, bindings=bindings,
        )
        handoff.status = "evaluation_complete"
        store.write(handoff)
        return handoff

    doubles = {"_assets": assets, "_production": production, "_quality": quality, "_evaluate": evaluate}
    for name in STAGES:
        monkeypatch.setattr(PipelineOrchestrator, name, _recorded(name, doubles.get(name, ORIGINAL[name]), recorded))
    monkeypatch.setattr(retry.time, "sleep", lambda seconds: None)
    return recorded


@pytest.mark.parametrize(
    ("channel_id", "expected"),
    [
        ("forged_story", {"niche": "object_origins", "style": "forged_story", "voice": "narrator_dramatic"}),
        ("curious_desk", {"niche": "curious_facts", "style": "clean_modern", "voice": "narrator_calm"}),
    ],
)
def test_cli_dry_run_holds_the_video_and_posts_nothing(
    workspace, calls, tmp_path, monkeypatch, capsys, channel_id, expected
):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert cli.main(["--channel", channel_id, "--dry-run", "--root", str(workspace)]) == 0
    assert calls == STAGES
    assert f"channel={channel_id} status=held_for_review dry_run=True" in capsys.readouterr().out

    handoff = _only_run(workspace).read()
    assert handoff.channel == channel_id
    assert handoff.platforms == ["youtube_shorts"]
    assert {key: getattr(handoff, key) for key in expected} == expected
    assert handoff.dry_run is True
    assert handoff.review_mode is True
    receipts = json.loads(Path(handoff.publish.receipts_path).read_text(encoding="utf-8"))
    assert [(item["platform"], item["status"], item["dry_run"], item["url"]) for item in receipts] == [
        ("youtube_shorts", "held_for_review", True, None)
    ]
    # Held runs do not use up the daily posting allowance.
    assert not (workspace / "runs" / "cadence.jsonl").exists()
    assert list(elsewhere.iterdir()) == []


@pytest.mark.parametrize(
    ("status", "first_stage"),
    [
        ("created", "_research"),
        ("research_complete", "_script"),
        ("script_complete", "_reference_gate"),
        ("assets_complete", "_production"),
        ("production_complete", "_quality"),
        ("evaluation_complete", "_publish"),
        ("publish_complete", "_log"),
        ("logged", None),
    ],
)
def test_resume_continues_from_the_recorded_status(workspace, calls, status, first_stage):
    store = _finished_run(workspace, calls, status)
    document = _run(workspace, resume_run_id=store.read().run_id)
    assert calls == (STAGES[STAGES.index(first_stage) :] if first_stage else [])
    assert document.status == ("logged" if status in {"publish_complete", "logged"} else "held_for_review")
    assert document.errors == []


def test_resume_keeps_recorded_choices_and_new_runs_see_yaml_changes(workspace, calls):
    store = _finished_run(workspace, calls, "assets_complete")
    before = store.read()
    _edit_forged_story(workspace, voice="narrator_calm", cost_mode="balanced", require_approval=False)

    resumed = _run(workspace, resume_run_id=before.run_id, style_id="clean_modern", target_length_sec=30)
    for field in ("channel", "platforms", "style", "voice", "cost_mode", "target_length_sec", "review_mode"):
        assert getattr(resumed, field) == getattr(before, field), field
    assert resumed.research == before.research
    assert resumed.script == before.script

    fresh = _run(workspace)
    assert fresh.run_id != before.run_id
    assert (fresh.voice, fresh.cost_mode, fresh.review_mode) == ("narrator_calm", "balanced", False)


def test_force_reruns_every_stage_with_current_choices(workspace, calls):
    store = _finished_run(workspace, calls, "logged")
    document = _run(workspace, resume_run_id=store.read().run_id, force=True, voice_id="narrator_calm")
    assert calls == STAGES
    assert document.run_id == store.read().run_id
    assert document.voice == "narrator_calm"


def test_stage_failure_is_retried_then_recorded_and_raised(workspace, calls, monkeypatch):
    def broken(self, handoff, run_dir, store):
        calls.append("broken")
        raise RuntimeError("script provider down")

    monkeypatch.setattr(PipelineOrchestrator, "_script", broken)
    with pytest.raises(RuntimeError, match="script provider down"):
        _run(workspace)
    assert calls == ["_research", "broken", "broken", "broken"]
    handoff = _only_run(workspace).read()
    assert handoff.status == "failed"
    # Its own words could quote a key or an address, so only the kind of error is saved.
    assert handoff.errors == ["RuntimeError"]
    assert Path(handoff.research.brief_path).exists()
    assert handoff.publish is None


def test_gap_resuming_a_failed_run_does_nothing(workspace, calls):
    # C8 needs a parked run to resume. Today only --force moves it, redoing paid work.
    store = _finished_run(workspace, calls, "failed")
    assert _run(workspace, resume_run_id=store.read().run_id).status == "failed"
    assert calls == []


def test_gap_resuming_a_held_run_duplicates_history(workspace, calls):
    store = _finished_run(workspace, calls, "held_for_review")
    _run(workspace, resume_run_id=store.read().run_id)
    assert calls == ["_log"]
    for name in ("history.jsonl", "script_archive.jsonl", "clip_usage.jsonl"):
        rows = (workspace / "runs" / name).read_text(encoding="utf-8").splitlines()
        assert [json.loads(row)["run_id"] for row in rows] == [store.read().run_id] * 2, name


def test_gap_resume_with_unknown_id_starts_a_new_run(workspace, calls):
    assert _run(workspace, resume_run_id="no-such-run").run_id == "no-such-run"
    assert calls == STAGES


def test_gap_resume_id_is_ignored_when_count_is_above_one(workspace, calls):
    store = _finished_run(workspace, calls, "assets_complete")
    documents = _orchestrator(workspace).run(
        niche_id="object_origins", platforms=["youtube_shorts"], count=2, resume_run_id=store.read().run_id
    )
    assert store.read().run_id not in {document.run_id for document in documents}
    assert store.read().status == "assets_complete"


def test_resume_obeys_the_daily_cadence_limit(workspace, calls):
    orchestrator = _orchestrator(workspace)
    orchestrator.catalog.pipeline.cadence.apply_to_dry_run = True
    orchestrator.services.cadence.count_for_day = lambda day, channel_id="": 2
    request = {"niche_id": "object_origins", "platforms": ["youtube_shorts"], "count": 1}
    with pytest.raises(QualityGateFailed):
        orchestrator.run(**request)
    blocked = _only_run(workspace).read()
    assert (blocked.status, calls) == ("created", [])

    with pytest.raises(QualityGateFailed, match="Daily cap"):
        orchestrator.run(**request, resume_run_id=blocked.run_id)
    assert (_only_run(workspace).read(), calls) == (blocked, [])

    orchestrator.services.cadence.count_for_day = lambda day, channel_id="": 1
    orchestrator.run(**request, resume_run_id=blocked.run_id)
    assert calls == STAGES


def test_resume_keeps_prior_spend_and_the_stricter_cap(workspace, calls, monkeypatch):
    store = _finished_run(workspace, calls, "script_complete")
    pack = json.loads(Path(store.read().assets.pack_path).read_text(encoding="utf-8"))
    assert pack["cost"]["spent_usd"] == 1.40
    for current, cap in ((9.00, 1.50), (1.45, 1.45)):
        _edit_forged_story(workspace, cost_cap_usd=current)
        _reset_status(store, "script_complete")
        request = _capture_asset_request(monkeypatch, _orchestrator(workspace), store.read().run_id)
        assert (request["cost_budget"].spent_usd, request["cost_budget"].cap_usd) == (1.40, cap)

    _edit_forged_story(workspace, cost_cap_usd=0.25)
    _reset_status(store, "script_complete")
    with pytest.raises(ResumeRefused, match=r"spent \$1.40, over its \$0.25 cap"):
        _run(workspace, resume_run_id=store.read().run_id)
    assert store.read().status == "script_complete"


def test_a_dry_run_cannot_resume_live(workspace, calls, monkeypatch):
    store = _finished_run(workspace, calls, "script_complete")
    assert store.read().dry_run is True
    dry = _capture_asset_request(monkeypatch, _orchestrator(workspace), store.read().run_id)
    assert dry["fallback_chain"] == ["library", "cinematic_placeholder", "procedural"]

    _reset_status(store, "script_complete")
    live = _orchestrator(workspace)
    live.services.dry_run = False
    calls.clear()
    with pytest.raises(ResumeRefused, match="--dry-run"):
        live.run(niche_id="object_origins", platforms=["youtube_shorts"], count=1, resume_run_id=store.read().run_id)
    assert (calls, store.read().status) == ([], "script_complete")
    assert store.read().dry_run is True


def test_a_run_cannot_resume_under_another_channel(workspace, calls):
    store = _finished_run(workspace, calls, "script_complete")
    before = store.read()
    services = build_services(workspace, dry_run=True, niche_id="curious_facts", channel_id="curious_desk")
    with pytest.raises(ResumeRefused, match="forged_story, not curious_desk"):
        PipelineOrchestrator(services, workspace).run(
            niche_id="curious_facts",
            platforms=["youtube_shorts"],
            count=1,
            resume_run_id=before.run_id,
            channel_id="curious_desk",
        )
    assert (calls, store.read()) == ([], before)


class _Captured(Exception):
    retryable = False


def _capture_asset_request(monkeypatch, orchestrator, run_id) -> dict:
    """Resume into the real asset stage and return what it asks the sourcing service for."""
    seen: dict = {}

    def capture(**kwargs):
        seen.update(kwargs)
        raise _Captured("stop before sourcing")

    orchestrator.services.source_assets.execute = capture
    with monkeypatch.context() as patch:
        patch.setattr(PipelineOrchestrator, "_assets", ORIGINAL["_assets"])
        with pytest.raises(_Captured):
            orchestrator.run(
                niche_id="object_origins",
                platforms=["youtube_shorts"],
                count=1,
                resume_run_id=run_id,
            )
    return seen


def _recorded(name, stage, calls):
    def run(self, handoff, run_dir, store):
        calls.append(name)
        return stage(self, handoff, run_dir, store)

    return run


def _write(path: Path, payload: dict) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def _orchestrator(root: Path) -> PipelineOrchestrator:
    services = build_services(root, dry_run=True, niche_id="object_origins", channel_id="forged_story")
    return PipelineOrchestrator(services, root)


def _run(root: Path, **options):
    documents = _orchestrator(root).run(niche_id="object_origins", platforms=["youtube_shorts"], count=1, **options)
    assert len(documents) == 1
    return documents[0]


def _only_run(root: Path) -> HandoffStore:
    (handoff,) = (root / "runs").glob("*/handoff.json")
    return HandoffStore(handoff.parent)


def _finished_run(root: Path, calls: list[str], status: str) -> HandoffStore:
    """Complete a run, then rewind only its recorded status to the point under test."""
    _run(root)
    store = _only_run(root)
    _reset_status(store, status)
    calls.clear()
    return store


def _reset_status(store: HandoffStore, status: str) -> None:
    handoff = store.read()
    handoff.status = status
    handoff.errors = []
    store.write(handoff)


def _edit_forged_story(root: Path, **changes) -> None:
    path = root / "configs" / "channels.yaml"
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    payload["channels"]["forged_story"].update(changes)
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
