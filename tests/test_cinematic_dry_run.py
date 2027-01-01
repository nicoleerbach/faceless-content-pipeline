import json
import subprocess
from pathlib import Path

from faceless_pipeline.infrastructure.composition import build_services
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator


def test_cinematic_dry_run_renders_placeholder_story(repo_root, tmp_path, monkeypatch):
    work = tmp_path / "workspace"
    _copy_runtime_tree(repo_root, work)
    monkeypatch.chdir(work)
    services = build_services(work, dry_run=True, niche_id="object_origins")
    documents = PipelineOrchestrator(services, work).run(
        niche_id="object_origins",
        platforms=["youtube_shorts"],
        count=1,
        style_id="forged_story",
        voice_id="narrator_dramatic",
    )
    document = documents[0]
    assert document.status == "held_for_review"
    assert document.quality is not None and document.quality.passed
    assert document.evaluation is not None and document.evaluation.passed
    assert Path(document.evaluation.markdown_path).exists()
    video = Path(document.production.cuts["youtube_shorts"].video_path)
    assert (video.parents[1] / "review" / "contact_sheet.jpg").exists()
    pack_report = json.loads((video.parent / "ffmpeg_work" / "pack_report.json").read_text(encoding="utf-8"))
    assert pack_report["pack"] == "how_its_made"
    assert pack_report["layout_ok"] and pack_report["mid_motion_ok"]
    # The real track is private; a public checkout uses the stand-in groove.
    assert pack_report["music"]["track_id"] == "documentary_groove_120_a" or pack_report["music"]["placeholder"]
    assert (video.parent / "ffmpeg_work" / "stills" / "contact_sheet.jpg").exists()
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
    warehouse = json.loads((work / "runs" / "warehouse" / "index.json").read_text(encoding="utf-8"))
    videos = warehouse["portfolio"]["platforms"]["youtube_shorts"]["channels"]["forged_story"]["videos"]
    assert videos
    video = next(iter(videos.values()))
    assert video["eval"]["passed"] is True
    assert video["variant"]["style_id"] == "forged_story"
    assert video["cost"]["cap_usd"] is not None
    script = json.loads(Path(document.script.scripts["youtube_shorts"]).read_text(encoding="utf-8"))
    assert script["script_mode"] == "reference_story"
    roles = [beat["role"] for beat in script["beats"]]
    assert roles[0] == "opening"
    assert roles[-1] == "loop"
    orders = [beat["reference_order"] for beat in script["beats"]]
    assert orders == sorted(orders)
    spoken = " ".join(beat["text"] for beat in script["beats"])
    # The outline's 12 on-screen lines; facts left off screen stay in the outline.
    for fact in ("1872", "pill", "48", "108", "350", "10,000", "week"):
        assert fact in spoken
    assert script["beats"][0]["background"] in {"accent", "black", "white"}
    assert script["beats"][0]["impact_word"]
    assert script["beats"][0]["motion"] in {"drop", "rise", "slide", "pop"}
    brief = json.loads(Path(document.research.brief_path).read_text(encoding="utf-8"))
    selected = next(topic for topic in brief["topics"] if topic["topic_id"] == brief["selected_topic_id"])
    assert selected["sources"]
    assert selected["materials"]
    assert selected["process_steps"]
    pack = json.loads(Path(document.assets.pack_path).read_text(encoding="utf-8"))
    assert any(clip["source"] == "pack_placeholder" for clip in pack["clips"])
    assert all(scene["hero_path"].endswith(".cutout.png") for scene in pack["scenes"])
    assert document.palette["accent_name"] == "baseball"
    assert pack["palette"]["accent"] == "#C8102E"
    layouts = [scene["layout"] for scene in pack["scenes"]]
    assert all(left != right for left, right in zip(layouts, layouts[1:], strict=False))
    assert all("First the" not in beat["text"] for beat in script["beats"])
    assert pack["scenes"][0]["layout"]


def _copy_runtime_tree(source: Path, destination: Path) -> None:
    import shutil

    destination.mkdir(parents=True)
    for name in ("configs", "prompts", "library", "assets", "references", "style_packs"):
        shutil.copytree(source / name, destination / name)
    (destination / "runs").mkdir()
    (destination / "docs").mkdir()
