import json
from pathlib import Path

import pytest

from faceless_pipeline.quality.domain.render_evidence import (
    FrameFillPolicy,
    MotionReadabilityPolicy,
    StyleReferencePolicy,
)


def _checks(count, **overrides):
    return [{"scene": index, "mid_motion_ok": True, **overrides} for index in range(1, count + 1)]


def test_motion_gate_passes_only_with_a_passing_check_for_every_scene():
    assert MotionReadabilityPolicy().evaluate(scene_count=3, checks=_checks(3)).passed


@pytest.mark.parametrize(
    ("scene_count", "checks", "reason"),
    [
        (0, [], "no scenes"),
        (3, [], "No motion check for scene 1, 2, 3"),
        (3, _checks(2), "No motion check for scene 3"),
        (2, [{"scene": 1, "mid_motion_ok": True}, {"scene": 2}], "not measured in scene 2"),
        (2, [{"scene": 1, "mid_motion_ok": True}, {"scene": 2, "mid_motion_ok": False}], "scene 2"),
        (1, [{"mid_motion_ok": True}], "No motion check for scene 1"),
    ],
)
def test_motion_gate_blocks_missing_or_failed_evidence(scene_count, checks, reason):
    result = MotionReadabilityPolicy().evaluate(scene_count=scene_count, checks=checks)
    assert not result.passed
    assert reason in result.detail


def test_missing_reference_frames_block_a_live_run_but_not_a_dry_run():
    policy = StyleReferencePolicy()
    assert not policy.evaluate(declared=5, available=0, dry_run=False).passed
    assert policy.evaluate(declared=5, available=0, dry_run=True).passed
    assert policy.evaluate(declared=5, available=5, dry_run=False).passed
    assert policy.evaluate(declared=0, available=0, dry_run=False).passed
    held = policy.evaluate(declared=5, available=0, dry_run=False, human_review=True)
    assert held.passed and "skipped" in held.detail


def _timeline(scenes):
    from faceless_pipeline.production.domain.model import Shot, Timeline
    from faceless_pipeline.shared_kernel.identity import PlatformId
    from faceless_pipeline.shared_kernel.media import Duration, FrameSize

    return Timeline(
        platform_id=PlatformId("youtube_shorts"),
        frame=FrameSize(360, 640),
        shots=[Shot(Path("unused.mp4"), Duration(1.0))],
        voiceover_path=None,
        scenes=scenes,
        palette={"accent_name": "baseball"},
        style_pack="how_its_made",
        max_duration_sec=60,
        min_duration_sec=5,
    )


def _scenes(count):
    lines = [
        ("Then it dries for 48 hours", "48", "tick_ring"),
        ("Two leather figure eights", "figure eights", "hero_drop"),
        ("One ball takes a week", "week", "day_row"),
    ]
    return [
        {"text": text, "impact_word": hero, "layout": layout, "hero_object": "baseball", "context_prompt": "a baseball"}
        for text, hero, layout in lines[:count]
    ]


def test_pack_render_resolves_from_the_project_root_and_leaves_no_stale_frames(repo_root, tmp_path, monkeypatch):
    from faceless_pipeline.infrastructure.pack_assembler import render_pack_cut

    work = tmp_path / "ffmpeg_work"
    monkeypatch.chdir(tmp_path)  # not the repo: packs must still resolve from the injected root
    first = render_pack_cut(_timeline(_scenes(3)), tmp_path / "a.mp4", tmp_path / "a.jpg", work, root=repo_root)
    first_evidence = json.loads(first.evidence_path.read_text(encoding="utf-8"))
    assert first_evidence["scene_count"] == 3 and len(first_evidence["stills"]) == 3

    second = render_pack_cut(_timeline(_scenes(2)), tmp_path / "b.mp4", tmp_path / "b.jpg", work, root=repo_root)
    evidence = json.loads(second.evidence_path.read_text(encoding="utf-8"))
    assert evidence["scene_count"] == 2
    assert len(evidence["stills"]) == 2
    assert not (work / "stills" / "scene_02.png").exists()  # scene 3 of the first render is gone
    assert MotionReadabilityPolicy().evaluate(scene_count=2, checks=evidence["motion_checks"]).passed


def test_frame_fill_fails_a_scene_with_empty_space_under_the_headline():
    checks = [{"scene": 1, "fills_frame": True}, {"scene": 2, "fills_frame": False, "headline_gap": 0.2}]
    result = FrameFillPolicy().evaluate(scene_count=2, checks=checks)
    assert not result.passed
    assert "scene 2" in result.detail
    assert FrameFillPolicy().evaluate(scene_count=2, checks=[{"scene": 1, "fills_frame": True}, {"scene": 2, "fills_frame": True}]).passed


def test_frame_fill_never_passes_without_a_measurement():
    assert not FrameFillPolicy().evaluate(scene_count=1, checks=[{"scene": 1}]).passed
    assert not FrameFillPolicy().evaluate(scene_count=0, checks=[]).passed
