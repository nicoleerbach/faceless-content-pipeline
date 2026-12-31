from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.improvement.application.record_variant import RecordVariant, build_variant
from faceless_pipeline.improvement.application.review_channel import ReviewChannel
from faceless_pipeline.improvement.domain.model import Experiment
from faceless_pipeline.improvement.domain.services import BaselineComparer, NextExperimentPolicy


def _variant(run_id: str, hook_type: str, length: float = 52.0):
    return build_variant(
        run_id=run_id,
        channel="forged_story",
        video_id=run_id,
        topic="How a baseball is made",
        hook_line="Since 1872, league standards lock weight." if hook_type == "number" else "Watch the ball.",
        length_sec=length,
        style_id="forged_story",
        cut_pace_sec=1.0,
        type_size=156,
        palette="#C8102E",
        voice="narrator_dramatic",
        music="cinematic_orchestral",
        title="How a baseball is made",
        eval_score=0.8,
    )


def test_variant_record_stores_levers(tmp_path):
    record = _variant("run-1", "number")
    assert record.levers["hook_type"] == "number"
    assert record.levers["style_id"] == "forged_story"
    assert record.palette == "#C8102E"
    RecordVariant().execute(record=record, channel_dir=tmp_path, max_levers=2)
    assert (tmp_path / "variants.jsonl").exists()


def test_changed_lever_logs_a_hypothesis(tmp_path):
    planner = RecordVariant()
    planner.execute(record=_variant("run-1", "number"), channel_dir=tmp_path, max_levers=2)
    payload = planner.execute(record=_variant("run-2", "short_statement"), channel_dir=tmp_path, max_levers=2)
    assert payload["experiment"] is not None
    assert "hook_type" in payload["experiment"]["changed_levers"]
    assert "percentage viewed" in payload["experiment"]["hypothesis"]
    assert len(payload["experiment"]["changed_levers"]) <= 2


def test_small_sample_stays_inconclusive():
    experiment = Experiment(
        experiment_id="e1",
        channel="forged_story",
        run_id="run-2",
        changed_levers=("hook_type",),
        hypothesis="shorter hook",
        baseline={"hook_type": "number"},
        variant={"hook_type": "short_statement"},
    )
    learning = BaselineComparer().compare(
        channel="forged_story",
        experiment=experiment,
        history=[{"channel": "forged_story", "run_id": "run-2", "average_view_percentage": 70}],
        window=8,
        min_sample=3,
        noise_band={"average_view_percentage": 3},
    )
    assert learning.verdict == "inconclusive"
    assert learning.confidence == "low"


def test_rolling_baseline_flags_noise_and_help():
    experiment = Experiment(
        experiment_id="e1",
        channel="forged_story",
        run_id="run-4",
        changed_levers=("length_sec",),
        hypothesis="shorter",
        baseline={},
        variant={},
    )
    history = [
        {"channel": "forged_story", "run_id": "run-1", "average_view_percentage": 50},
        {"channel": "forged_story", "run_id": "run-2", "average_view_percentage": 52},
        {"channel": "forged_story", "run_id": "run-3", "average_view_percentage": 51},
        {"channel": "forged_story", "run_id": "run-4", "average_view_percentage": 60},
    ]
    learning = BaselineComparer().compare(
        channel="forged_story",
        experiment=experiment,
        history=history,
        window=8,
        min_sample=3,
        noise_band={"average_view_percentage": 3},
    )
    assert learning.verdict == "helped"
    assert "rolling baseline" in learning.evidence


def test_guardrails_block_voice_and_allow_length():
    policy = NextExperimentPolicy()
    locked = policy.propose(
        channel="forged_story",
        learnings=[],
        guardrails={"length_sec": {"min": 48, "max": 60}},
        locked=["voice", "style_id"],
    )
    assert locked.lever == "hook_type"
    assert locked.auto_apply is False
    assert locked.within_guardrails is False
    blocked = policy.propose(
        channel="forged_story",
        learnings=[
            __import__("faceless_pipeline.improvement.domain.model", fromlist=["Learning"]).Learning(
                channel="forged_story",
                lever="voice",
                verdict="hurt",
                evidence="voice change hurt retention",
                confidence="medium",
                sample_size=4,
            )
        ],
        guardrails={"length_sec": {"min": 48, "max": 60}},
        locked=["voice"],
    )
    assert blocked.auto_apply is False


def test_weekly_report_is_written(tmp_path, repo_root):
    catalog = load_catalog(repo_root)
    RecordVariant().execute(record=_variant("run-1", "number"), channel_dir=tmp_path, max_levers=2)
    ReviewChannel().execute(
        channel="forged_story",
        channel_dir=tmp_path,
        metrics=[],
        config=catalog.improvement["defaults"],
    )
    report = (tmp_path / "weekly.md").read_text(encoding="utf-8")
    assert "Weekly improvement report" in report
    assert "Next experiment" in report
