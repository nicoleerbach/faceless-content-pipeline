import json
import subprocess
from pathlib import Path

from faceless_pipeline.infrastructure.composition import build_services
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator


def test_dry_run_produces_vertical_video(repo_root, tmp_path, monkeypatch):
    # Isolate run outputs and the B-roll library from the developer's workspace.
    work = tmp_path / "workspace"
    _copy_runtime_tree(repo_root, work)
    monkeypatch.chdir(work)
    services = build_services(work, dry_run=True, niche_id="curious_facts")
    documents = PipelineOrchestrator(services, work).run(
        niche_id="curious_facts",
        platforms=["youtube_shorts"],
        count=1,
    )
    document = documents[0]
    assert document.status == "held_for_review"
    assert document.production is not None
    video = Path(document.production.cuts["youtube_shorts"].video_path)
    assert video.exists()
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(video),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    stream = json.loads(probe.stdout)["streams"][0]
    assert stream["width"] == 1080
    assert stream["height"] == 1920
    handoff = json.loads((work / "runs" / document.run_id / "handoff.json").read_text(encoding="utf-8"))
    assert handoff["publish"]["statuses"]["youtube_shorts"] == "held_for_review"
    assert "beats" not in handoff
    assert handoff["quality"]["passed"] is True
    report = json.loads(Path(handoff["quality"]["report_path"]).read_text(encoding="utf-8"))
    assert report["sources"]
    assert report["script_text"]
    ledger = json.loads((work / "runs" / document.run_id / "analytics" / "run.json").read_text(encoding="utf-8"))
    assert ledger["sources"]
    assert ledger["gate_results"]


def _copy_runtime_tree(source: Path, destination: Path) -> None:
    import shutil

    destination.mkdir(parents=True)
    for name in ("configs", "prompts"):
        shutil.copytree(source / name, destination / name)
    (destination / "library" / "broll" / "clips").mkdir(parents=True)
    (destination / "runs").mkdir()
    (destination / "docs").mkdir()
