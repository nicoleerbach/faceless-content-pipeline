from __future__ import annotations

import subprocess
from pathlib import Path

from faceless_pipeline.production.domain.model import MasterCut, Timeline
from faceless_pipeline.shared_kernel.media import Duration


class FfmpegVideoAssembler:
    def render(self, timeline: Timeline, destination: Path, thumbnail: Path) -> MasterCut:
        timeline.ensure_ready()
        work = destination.parent / "ffmpeg_work"
        work.mkdir(parents=True, exist_ok=True)
        normalized: list[Path] = []
        for index, shot in enumerate(timeline.shots):
            out = work / f"shot_{index:02d}.mp4"
            _normalize_shot(
                shot.clip_path,
                out,
                timeline.frame.width,
                timeline.frame.height,
                shot.duration.seconds,
                push_in=timeline.push_in,
            )
            normalized.append(out)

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
        target_duration = max(voice_duration, timeline.min_duration_sec)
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

        vf = f"scale={timeline.frame.width}:{timeline.frame.height},setsar=1"
        if timeline.captions_path and timeline.captions_path.exists():
            ass_path = work / "captions.ass"
            _srt_to_ass(
                timeline.captions_path,
                ass_path,
                timeline.frame.width,
                timeline.frame.height,
                font_name=timeline.caption_font,
                kinetic=timeline.edit_template == "cinematic",
            )
            vf = f"{vf},ass={_escape_filter_path(ass_path)}"

        destination.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-stream_loop",
                "-1",
                "-i",
                str(silent_video),
                "-i",
                str(mixed_audio),
                "-vf",
                vf,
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
                "0.4",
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
) -> None:
    vf = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,fps=30"
    if push_in:
        frames = max(int(max(seconds, 1.0) * 30), 30)
        vf = (
            f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
            f"crop={width * 2}:{height * 2},"
            f"zoompan=z='min(zoom+0.0007,1.06)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={width}x{height}:fps=30"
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
    kinetic: bool = False,
) -> None:
    cues = _parse_srt(srt_path.read_text(encoding="utf-8"))
    primary = "&H00FFFFFF"
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, \
Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, \
Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},62,{primary},&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,\
100,0,0,1,3,0,2,60,60,320,1
Style: Accent,{font_name},62,&H000000FF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,\
100,0,0,1,3,0,2,60,60,320,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for start, end, text in cues:
        if kinetic:
            phrases = _phrases(text)
            slot = max((end - start) / max(len(phrases), 1), 0.35)
            cursor = start
            for index, phrase in enumerate(phrases):
                phrase_end = end if index == len(phrases) - 1 else min(end, cursor + slot)
                style = "Accent" if index % 2 else "Default"
                safe = phrase.replace("\n", "\\N")
                events.append(
                    f"Dialogue: 0,{_ass_ts(cursor)},{_ass_ts(phrase_end)},{style},,0,0,0,,{{\\fad(80,80)}}{safe}"
                )
                cursor = phrase_end
        else:
            safe = text.replace("\n", "\\N")
            events.append(f"Dialogue: 0,{_ass_ts(start)},{_ass_ts(end)},Default,,0,0,0,,{safe}")
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def _phrases(text: str) -> list[str]:
    words = text.split()
    if len(words) <= 3:
        return [text]
    mid = max(1, len(words) // 2)
    return [" ".join(words[:mid]), " ".join(words[mid:])]


def _parse_srt(raw: str) -> list[tuple[float, float, str]]:
    blocks = [block.strip() for block in raw.split("\n\n") if block.strip()]
    cues = []
    for block in blocks:
        lines = block.splitlines()
        if len(lines) < 3:
            continue
        start_raw, end_raw = [part.strip() for part in lines[1].split("-->")]
        cues.append((_srt_seconds(start_raw), _srt_seconds(end_raw), " ".join(lines[2:])))
    return cues


def _srt_seconds(stamp: str) -> float:
    hours, minutes, rest = stamp.replace(",", ".").split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(rest)


def _ass_ts(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


def _escape_filter_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
