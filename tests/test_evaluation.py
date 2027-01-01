
from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.evaluation.application.evaluate_published import EvaluatePublished
from faceless_pipeline.evaluation.application.rubric import merge_rubric
from faceless_pipeline.evaluation.domain.model import EvalCheck, EvaluationReport, PublishedMetrics
from faceless_pipeline.evaluation.domain.services import PacingEvalPolicy, TechnicalEvalPolicy
from faceless_pipeline.infrastructure.youtube_analytics import YoutubeAnalyticsReader


def test_evaluation_rubric_loads_channel_and_style_overrides(repo_root):
    catalog = load_catalog(repo_root)
    merged = merge_rubric(
        catalog.evaluation["defaults"],
        catalog.evaluation["channels"]["forged_story"],
        catalog.evaluation["styles"]["forged_story"],
    )
    assert merged["pacing"]["min_cuts"] == 6
    assert merged["captions"]["min_font_size"] == 64
    assert merged["judge"]["min_score"] == 0.55


def test_technical_eval_rejects_wrong_resolution():
    checks = TechnicalEvalPolicy().evaluate(
        probe={
            "duration_sec": 50,
            "width": 720,
            "height": 1280,
            "video_codec": "h264",
            "size_mb": 2,
            "lufs": -14,
            "peak_db": -1.5,
            "longest_silence_sec": 0.2,
        },
        spec={
            "min_length_sec": 15,
            "max_length_sec": 60,
            "width": 1080,
            "height": 1920,
            "aspect": "9:16",
            "max_file_size_mb": 256,
            "video_codec": "h264",
        },
        rubric={
            "length_slack_sec": 1,
            "lufs_target": -14,
            "lufs_tolerance": 8,
            "max_peak_db": -0.1,
            "max_silence_sec": 2.5,
        },
    )
    failed = {check.name for check in checks if not check.passed}
    assert "resolution" in failed


def test_pacing_eval_rejects_repeated_layout():
    checks = PacingEvalPolicy().evaluate(
        scenes=[{"layout": "hero_circle"}, {"layout": "hero_circle"}, {"layout": "closeup"}, {"layout": "grid"}],
        palette={"black": "#000", "white": "#fff", "accent": "#f00"},
        rubric={"min_cuts": 4, "require_layout_variety": True, "require_palette_lock": True},
    )
    assert any(check.name == "layout_variety" and not check.passed for check in checks)


def test_failed_report_names_weakest_stage():
    report = EvaluationReport(run_id="run", channel="forged_story", style="forged_story")
    report.add(EvalCheck("loudness", False, 0.2, "quiet", "production"))
    report.add(EvalCheck("script_reference", False, 0.1, "order", "script"))
    report.finalize()
    assert report.passed is False
    assert report.retry_stage == "script"


def test_analytics_degrades_without_credentials(monkeypatch):
    monkeypatch.delenv("YOUTUBE_CLIENT_ID", raising=False)
    monkeypatch.delenv("YOUTUBE_REFRESH_TOKEN", raising=False)
    metrics = YoutubeAnalyticsReader().fetch(video_id="abc", window="48h")
    assert metrics.status == "skipped"
    assert metrics.views is None


def test_post_publish_feedback_stores_no_script(tmp_path):
    class FakeAnalytics:
        def fetch(self, *, video_id: str, window: str) -> PublishedMetrics:
            return PublishedMetrics(video_id=video_id, window=window, views=10, status="ok")

    rows = EvaluatePublished(FakeAnalytics()).execute(
        publications=[{"run_id": "run", "video_id": "abc", "topic_title": "Baseball", "hook": "Since 1872"}],
        destination=tmp_path / "post_publish.jsonl",
        feedback_path=tmp_path / "feedback.json",
    )
    assert rows
    text = (tmp_path / "feedback.json").read_text(encoding="utf-8")
    assert "Baseball" in text
    assert "beats" not in text
