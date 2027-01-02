from __future__ import annotations

import subprocess
from pathlib import Path

from faceless_pipeline.infrastructure.brand_frames import fonts_dir, paint_end_card
from faceless_pipeline.infrastructure.kinetic_captions import load_alignment, parse_srt, write_kinetic_ass
from faceless_pipeline.infrastructure.motion_graphics import render_motion_picture
from faceless_pipeline.infrastructure.sfx import SfxLibrary, mix_sfx
from faceless_pipeline.production.domain.model import MasterCut, Timeline
from faceless_pipeline.shared_kernel.errors import InvariantViolation
from faceless_pipeline.shared_kernel.media import Duration, FrameSize
from faceless_pipeline.shared_kernel.palette import PaletteLock


class FfmpegVideoAssembler:
    def __init__(self, project_root: Path | None = None) -> None:
        # Style packs resolve from the configured project root, never the working directory.
        self.project_root = project_root

    def render(self, timeline: Timeline, destination: Path, thumbnail: Path) -> MasterCut:
        timeline.ensure_ready()
        work = destination.parent / "ffmpeg_work"
        work.mkdir(parents=True, exist_ok=True)
        cinematic = timeline.edit_template == "cinematic"
        if timeline.style_pack and timeline.scenes:
            from faceless_pipeline.infrastructure.pack_assembler import render_pack_cut

            if self.project_root is None:
                raise InvariantViolation("Style pack renders need the project root")
            return render_pack_cut(timeline, destination, thumbnail, work, root=self.project_root)
        if cinematic and timeline.scenes:
            return _render_motion_cut(timeline, destination, thumbnail, work)
        normalized: list[Path] = []
        for index, shot in enumerate(timeline.shots):
            out = work / f"shot_{index:02d}.mp4"
            seconds = shot.duration.seconds
            if cinematic:
                seconds = _snap_to_beat(seconds, timeline.beat_sec)
            _normalize_shot(
                shot.clip_path,
                out,
                timeline.frame.width,
                timeline.frame.height,
                seconds,
                push_in=timeline.push_in,
                pan=cinematic and index % 2 == 1,
            )
            normalized.append(out)

        if cinematic and timeline.end_card:
            end_still = work / "end_card.png"
            end_clip = work / "end_card.mp4"
            paint_end_card(end_still, FrameSize(timeline.frame.width, timeline.frame.height))
            _normalize_shot(
                end_still,
                end_clip,
                timeline.frame.width,
                timeline.frame.height,
                1.2,
                push_in=True,
            )
            normalized.append(end_clip)

        concat_list = work / "concat.txt"
        concat_list.write_text("".join(f"file '{path.resolve()}'\n" for path in normalized), encoding="utf-8")
        silent_video = work / "picture.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c",
                "copy",
                str(silent_video),
            ],
            check=True,
            capture_output=True,
        )

        voice_duration = _probe_duration(timeline.voiceover_path)
        picture_duration = _probe_duration(silent_video)
        target_duration = max(voice_duration, timeline.min_duration_sec, picture_duration if cinematic else 0.0)
        if timeline.max_duration_sec is not None:
            target_duration = min(target_duration, timeline.max_duration_sec)
        mixed_audio = work / "mix.wav"
        _mix_audio(
            timeline.voiceover_path,
            timeline.music_path,
            timeline.music_volume,
            mixed_audio,
            target_duration,
            ducking=timeline.music_ducking,
        )

        vf_parts = [f"scale={timeline.frame.width}:{timeline.frame.height}", "setsar=1"]
        if cinematic and timeline.finishing_grade:
            vf_parts.append("eq=contrast=1.06:saturation=0.90:gamma=1.03:brightness=-0.015")
            vf_parts.append("colorbalance=rs=0.05:gs=0.01:bs=-0.04")
        if cinematic and timeline.finishing_vignette:
            vf_parts.append("vignette=PI/4.6")
        if cinematic and timeline.finishing_grain:
            vf_parts.append("noise=alls=6:allf=t+u")

        overlay_path = None
        if cinematic and timeline.ember_overlay:
            overlay_path = work / "embers.mp4"
            _write_ember_overlay(overlay_path, timeline.frame.width, timeline.frame.height, target_duration)

        if timeline.captions_path and timeline.captions_path.exists():
            ass_path = work / "captions.ass"
            if cinematic:
                write_kinetic_ass(
                    destination=ass_path,
                    width=timeline.frame.width,
                    height=timeline.frame.height,
                    font_name=timeline.caption_font,
                    font_size=timeline.caption_size,
                    margin_v=timeline.caption_margin_v,
                    spacing=timeline.caption_spacing,
                    primary=timeline.caption_primary,
                    outline=timeline.caption_outline,
                    accent_hex=timeline.accent_color,
                    text_hex=timeline.text_color,
                    cues=parse_srt(timeline.captions_path.read_text(encoding="utf-8")),
                    alignment=load_alignment(timeline.alignment_path),
                    hidden_windows=timeline.title_card_windows,
                )
            else:
                _srt_to_ass(
                    timeline.captions_path,
                    ass_path,
                    timeline.frame.width,
                    timeline.frame.height,
                    font_name=timeline.caption_font,
                )
            ass_filter = f"ass={_escape_filter_path(ass_path)}"
            font_root = fonts_dir(timeline.fonts_dir)
            if font_root.exists():
                ass_filter += f":fontsdir={_escape_filter_path(font_root)}"
            vf_parts.append(ass_filter)

        destination.parent.mkdir(parents=True, exist_ok=True)
        mixed_audio = _normalize_loudness(mixed_audio, work / "mix_loud.wav")
        command = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(silent_video), "-i", str(mixed_audio)]
        if overlay_path is not None:
            command.extend(["-stream_loop", "-1", "-i", str(overlay_path)])
            graph = (
                f"[0:v]{','.join(vf_parts[:-1] if vf_parts[-1].startswith('ass=') else vf_parts)}[base];"
                "[base][2:v]blend=all_mode=addition:all_opacity=0.16[lit]"
            )
            if vf_parts[-1].startswith("ass="):
                graph += f";[lit]{vf_parts[-1]}[v]"
            else:
                graph += ";[lit]null[v]"
            command.extend(["-filter_complex", graph, "-map", "[v]", "-map", "1:a"])
        else:
            command.extend(["-vf", ",".join(vf_parts), "-map", "0:v", "-map", "1:a"])
        command.extend(
            [
                "-t",
                f"{target_duration:.3f}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                "-movflags",
                "+faststart",
                str(destination),
            ]
        )
        subprocess.run(command, check=True, capture_output=True)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(destination),
                "-ss",
                "1.2",
                "-frames:v",
                "1",
                str(thumbnail),
            ],
            check=True,
            capture_output=True,
        )
        duration = _probe_duration(destination)
        return MasterCut(
            platform_id=timeline.platform_id,
            video_path=destination,
            thumbnail_path=thumbnail,
            duration=Duration(max(duration, 1.0)),
            frame=timeline.frame,
        )


def _render_motion_cut(timeline: Timeline, destination: Path, thumbnail: Path, work: Path) -> MasterCut:
    voice_duration = _probe_duration(timeline.voiceover_path)
    target_duration = max(voice_duration, timeline.min_duration_sec)
    if timeline.max_duration_sec is not None:
        target_duration = min(target_duration, timeline.max_duration_sec)
    palette = PaletteLock(
        black=timeline.palette.get("black", timeline.background_color),
        white=timeline.palette.get("white", timeline.text_color),
        accent=timeline.palette.get("accent", timeline.accent_color),
        accent_name=timeline.palette.get("accent_name", "default"),
    )
    picture = work / "motion.mp4"
    events = render_motion_picture(
        scenes=timeline.scenes,
        palette=palette,
        frame=timeline.frame,
        duration=target_duration,
        destination=picture,
        fonts=timeline.fonts_dir,
        setup_font_file=timeline.setup_font_file,
        impact_font_file=timeline.impact_font_file,
        setup_font_size=timeline.setup_font_size,
        impact_font_size=timeline.impact_font_size,
        alignment=load_alignment(timeline.alignment_path),
    )
    mixed_audio = work / "mix.wav"
    _mix_audio(
        timeline.voiceover_path,
        timeline.music_path,
        timeline.music_volume,
        mixed_audio,
        target_duration,
        ducking=timeline.music_ducking,
    )
    final_audio = mixed_audio
    if timeline.sfx_enabled:
        library = SfxLibrary(timeline.sfx_index or Path("library/sfx/index.json"))
        effects = library.ensure(work / "sfx")
        final_audio = work / "mix_sfx.wav"
        mix_sfx(mixed_audio, events, effects, final_audio, timeline.sfx_volume)
    final_audio = _normalize_loudness(final_audio, work / "mix_loud.wav")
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
            f"{target_duration:.3f}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            "-movflags",
            "+faststart",
            str(destination),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(destination),
            "-ss",
            "1.0",
            "-frames:v",
            "1",
            str(thumbnail),
        ],
        check=True,
        capture_output=True,
    )
    duration = _probe_duration(destination)
    return MasterCut(
        platform_id=timeline.platform_id,
        video_path=destination,
        thumbnail_path=thumbnail,
        duration=Duration(max(duration, 1.0)),
        frame=timeline.frame,
    )


def _normalize_shot(
    source: Path,
    destination: Path,
    width: int,
    height: int,
    seconds: float,
    push_in: bool = False,
    pan: bool = False,
) -> None:
    vf = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,fps=30"
    if push_in:
        frames = max(int(max(seconds, 1.0) * 30), 30)
        if pan:
            motion = (
                f"zoompan=z='1.08':x='(iw-iw/zoom)*on/{frames}':"
                f"y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps=30"
            )
        else:
            motion = (
                f"zoompan=z='min(zoom+0.0007,1.06)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={frames}:s={width}x{height}:fps=30"
            )
        vf = (
            f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
            f"crop={width * 2}:{height * 2},"
            f"{motion}"
        )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-stream_loop",
            "-1",
            "-i",
            str(source),
            "-t",
            f"{max(seconds, 1.0):.3f}",
            "-vf",
            vf,
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(destination),
        ],
        check=True,
        capture_output=True,
    )


def _normalize_loudness(source: Path, destination: Path) -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(source),
            "-af",
            "loudnorm=I=-14:TP=-1.5:LRA=11",
            str(destination),
        ],
        check=True,
        capture_output=True,
    )
    return destination


def _mix_audio(
    voice: Path,
    music: Path | None,
    volume: float,
    destination: Path,
    duration: float,
    ducking: bool = False,
) -> None:
    if music and music.exists() and volume > 0:
        if ducking:
            mix = (
                f"[1:a]volume={volume}[m];"
                "[m][0:a]sidechaincompress=threshold=0.05:ratio=8:attack=20:release=250[ducked];"
                "[0:a][ducked]amix=inputs=2:duration=first:dropout_transition=0,"
                f"apad=whole_dur={duration:.3f}[a]"
            )
        else:
            mix = (
                f"[1:a]volume={volume}[m];"
                "[0:a][m]amix=inputs=2:duration=first:dropout_transition=0,"
                f"apad=whole_dur={duration:.3f}[a]"
            )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(voice),
                "-stream_loop",
                "-1",
                "-i",
                str(music),
                "-filter_complex",
                mix,
                "-map",
                "[a]",
                "-t",
                f"{duration:.3f}",
                str(destination),
            ],
            check=True,
            capture_output=True,
        )
        return
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(voice),
            "-af",
            f"apad=whole_dur={duration:.3f}",
            "-t",
            f"{duration:.3f}",
            str(destination),
        ],
        check=True,
        capture_output=True,
    )


def _write_ember_overlay(path: Path, width: int, height: int, duration: float) -> None:
    # Sparse warm sparks on black, later added at low opacity.
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s={width}x{height}:d={max(duration, 1.0):.3f}:r=30",
            "-vf",
            "geq=r='if(lt(mod(X*13+Y*7+N*3,97),2),180,0)':"
            "g='if(lt(mod(X*13+Y*7+N*3,97),2),70,0)':"
            "b='if(lt(mod(X*13+Y*7+N*3,97),2),12,0)'",
            "-t",
            f"{max(duration, 1.0):.3f}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def _probe_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip())


def _srt_to_ass(
    srt_path: Path,
    ass_path: Path,
    width: int,
    height: int,
    font_name: str = "Liberation Sans",
) -> None:
    cues = parse_srt(srt_path.read_text(encoding="utf-8"))
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, \
Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, \
Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},62,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,\
100,0,0,1,3,0,2,60,60,320,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for start, end, text in cues:
        safe = text.replace("\n", "\\N")
        events.append(f"Dialogue: 0,{_ass_ts(start)},{_ass_ts(end)},Default,,0,0,0,,{safe}")
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def _ass_ts(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


def _snap_to_beat(seconds: float, beat_sec: float) -> float:
    if beat_sec <= 0:
        return seconds
    snapped = round(max(seconds, beat_sec) / beat_sec) * beat_sec
    return max(snapped, beat_sec)


def _escape_filter_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
