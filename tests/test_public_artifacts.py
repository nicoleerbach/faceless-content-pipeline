import json
import logging
from pathlib import Path

from faceless_pipeline.infrastructure.log_redaction import install_log_redaction, redact_text


def test_public_summary_omits_scripts_and_media(tmp_path, monkeypatch):
    run = tmp_path / "runs" / "run-1"
    (run / "assets").mkdir(parents=True)
    (run / "script").mkdir()
    (run / "production").mkdir()
    (run / "handoff.json").write_text(
        json.dumps(
            {
                "run_id": "run-1",
                "channel": "forged_story",
                "niche": "object_origins",
                "status": "logged",
                "dry_run": True,
                "style": "forged_story",
                "quality": {"passed": True},
            }
        ),
        encoding="utf-8",
    )
    (run / "assets" / "pack.json").write_text(
        json.dumps({"spent_usd": 0.0, "cap_usd": 1.5}),
        encoding="utf-8",
    )
    (run / "script" / "youtube_shorts.json").write_text('{"beats":[{"text":"secret script"}]}', encoding="utf-8")
    (run / "production" / "youtube_shorts.mp4").write_bytes(b"media")
    monkeypatch.chdir(tmp_path)
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "scripts" / "write_public_run_summary.py"
    spec = importlib.util.spec_from_file_location("write_public_run_summary", script)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # The script resolves ROOT from its own location, so call the helper through a copied tree.
    source = script.read_text(encoding="utf-8").replace(
        "ROOT = Path(__file__).resolve().parents[1]",
        f"ROOT = Path({str(tmp_path)!r})",
    )
    local = tmp_path / "write_public_run_summary.py"
    local.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("write_public_run_summary_local", local)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    assert module.main() == 0
    summary = json.loads((tmp_path / "public-summaries" / "run-1.json").read_text(encoding="utf-8"))
    blob = json.dumps(summary)
    assert summary["status"] == "logged"
    assert summary["spent_usd"] == 0.0
    assert "secret script" not in blob
    assert "youtube_shorts.mp4" not in blob
    assert "beats" not in summary


def test_public_job_summary_omits_script_frames_and_private_links(tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    from faceless_pipeline.infrastructure.review_packet import write_public_job_summary

    write_public_job_summary(status="held_for_review", quality_passed=True, spent_usd=0.12)
    text = summary.read_text(encoding="utf-8")
    assert "held_for_review" in text
    assert "pass" in text
    assert "$0.12" in text
    assert "League standards" not in text
    assert "youtube.com/shorts" not in text
    assert "contact_sheet" not in text
    assert ".jpg" not in text
    assert ".mp4" not in text


def test_workflow_uploads_only_encrypted_review_packet(repo_root):
    workflow = (repo_root / ".github" / "workflows" / "daily-pipeline.yml").read_text(encoding="utf-8")
    assert "runs/*/review/packet.age" in workflow
    assert "contact_sheet.jpg" not in workflow
    assert "REVIEW_AGE_RECIPIENT" in workflow
    assert "youtube_shorts.mp4" not in workflow


def test_log_redaction_hides_tokens(monkeypatch, caplog):
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "refresh-token-value")
    message = redact_text("upload failed for refresh-token-value and Bearer abc.def")
    assert "refresh-token-value" not in message
    assert "abc.def" not in message
    assert "[redacted]" in message
    install_log_redaction()
    logger = logging.getLogger("redaction-test")
    with caplog.at_level(logging.INFO):
        logger.info("token %s", "refresh-token-value")
    assert "refresh-token-value" not in caplog.text
