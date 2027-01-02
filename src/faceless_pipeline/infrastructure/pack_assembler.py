"""Production for style packs: beat grid, engine render, music and sound effects."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from pathlib import Path

from faceless_pipeline.infrastructure.sfx import SfxLibrary, mix_sfx
from faceless_pipeline.production.domain.model import MasterCut, Timeline
from faceless_pipeline.shared_kernel.media import Duration
from faceless_pipeline.stylepacks import load_style_pack
from faceless_pipeline.stylepacks.beat_grid import plan_beat_grid
from faceless_pipeline.stylepacks.music import choose_track, load_tracks, placeholder_track, render_music_bed
from faceless_pipeline.stylepacks.render import render_pack_video

logger = logging.getLogger(__name__)


def render_pack_cut(timeline: Timeline, destination: Path, thumbnail: Path, work: Path, *, root: Path) -> MasterCut:
    # Imported here so the old assembler and this one share helpers without a cycle.
    from faceless_pipeline.infrastructure.ffmpeg_assembler import _mix_audio, _normalize_loudness, _probe_duration

    pack = load_style_pack(timeline.style_pack, root)
    scenes = list(timeline.scenes)
    if len(scenes) > pack.timing.max_scenes:
        logger.warning(
            "Script has %s scenes; the %s pack is tuned for %s or fewer",
            len(scenes),
            pack.pack_id,
            pack.timing.max_scenes,
        )
    object_name = _object_name(scenes, pack)
    haystack = " ".join([object_name, timeline.palette.get("accent_name", "")])
    palette = pack.palette.for_topic(haystack)
    weights = [max(len(str(scene.get("text") or "").split()), 1) for scene in scenes]
    max_total = timeline.max_duration_sec
    tracks = load_tracks(pack.music_index)
    needed = (
        pack.timing.min_beats_per_scene * len(scenes) * 60.0 / (tracks[0].bpm if tracks else pack.timing.bpm_fallback)
    )
    track = choose_track(tracks, needed_sec=needed, seed=f"{object_name}|{timeline.platform_id}")
    if track is None:
        logger.warning("No library track fits the %s pack; using the stand-in groove", pack.pack_id)
        track = placeholder_track(
            work / "placeholder_groove.wav",
            bpm=pack.timing.bpm_fallback,
            seconds=max(pack.timing.target_sec, needed) + 2,
        )
    grid = plan_beat_grid(
        weights,
        bpm=track.bpm,
        downbeat_sec=track.downbeat_sec,
        end_hit_sec=track.end_hit_sec,
        track_end_sec=track.track_end_sec,
        target_sec=max(pack.timing.target_sec, timeline.min_duration_sec),
        min_beats=pack.timing.min_beats_per_scene,
        max_beats=pack.timing.max_beats_per_scene,
        tail_sec=pack.timing.tail_sec,
        hits_sec=track.hits_sec,
        max_total_sec=max_total,
    )
    picture = work / "pack_picture.mp4"
    # A rerender with fewer scenes must not leave the last render's frames behind.
    for stale in (work / "stills", work / "cutouts"):
        if stale.is_dir():
            shutil.rmtree(stale)
    for stale_file in ("pack_manifest.json", "pack_report.json", "render_evidence.json"):
        (work / stale_file).unlink(missing_ok=True)
    result = render_pack_video(
        pack=pack,
        scenes=scenes,
        palette=palette,
        grid=grid,
        width=timeline.frame.width,
        height=timeline.frame.height,
        destination=picture,
        work_dir=work,
        object_name=object_name,
    )
    music = render_music_bed(track, work / "pack_music.wav", start_sec=grid.music_start, seconds=grid.total_sec)
    if pack.narration and timeline.voiceover_path and timeline.voiceover_path.exists():
        mixed = work / "pack_mix.wav"
        _mix_audio(timeline.voiceover_path, music, 0.55, mixed, grid.total_sec, ducking=True)
    else:
        mixed = music
    final_audio = mixed
    if result.events:
        library = SfxLibrary(timeline.sfx_index or Path("library/sfx/index.json"))
        effects = library.ensure(work / "sfx")
        final_audio = work / "pack_mix_sfx.wav"
        mix_sfx(mixed, result.events, effects, final_audio, pack.sfx.volume)
    final_audio = _normalize_loudness(final_audio, work / "pack_mix_loud.wav")
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(picture),
            "-i",
            str(final_audio),
            "-t",
            f"{grid.total_sec:.3f}",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(destination),
        ],
        check=True,
        capture_output=True,
    )
    hero_still = result.stills[0] if result.stills else None
    if hero_still is not None:
        subprocess.run(["ffmpeg", "-y", "-i", str(hero_still), str(thumbnail)], check=True, capture_output=True)
    report = dict(result.report)
    report["music"] = {
        "track_id": track.track_id,
        "placeholder": track.placeholder,
        "start_sec": grid.music_start,
        "source": track.source,
    }
    report["object"] = object_name
    report["palette"] = {"paper": palette.paper, "ink": palette.ink, "accent": palette.accent, "second": palette.second}
    (work / "pack_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    evidence = work / "render_evidence.json"
    evidence.write_text(
        json.dumps(
            {
                "version": 1,
                "pack": pack.pack_id,
                "scene_count": len(scenes),
                "scenes": result.manifest,
                "motion_checks": report.get("checks") or [],
                "stills": [str(path) for path in result.stills],
                "references": [str(path) for path in pack.references if path.exists()],
                "references_declared": len(pack.references),
                "vision_min_style": pack.vision_min_style,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    duration = _probe_duration(destination)
    return MasterCut(
        platform_id=timeline.platform_id,
        video_path=destination,
        thumbnail_path=thumbnail,
        duration=Duration(max(duration, 1.0)),
        frame=timeline.frame,
        evidence_path=evidence,
    )


def _object_name(scenes: list[dict], pack) -> str:
    """The finished object the header names ("How a pencil is made").

    The script may set hero_object to a part on some beats ("graphite core"),
    so a pack topic named anywhere in the script wins, then the most common
    hero_object, then the first.
    """

    words = " ".join(
        f"{scene.get('hero_object') or ''} {scene.get('text') or ''} {scene.get('visual_query') or ''}"
        for scene in scenes
    ).lower()
    for topic in pack.palette.topics:
        if topic.lower() in words:
            return str(topic)
    names = [str(scene.get("hero_object") or "").strip() for scene in scenes]
    names = [name for name in names if name]
    if not names:
        return "object"
    return max(names, key=names.count)

