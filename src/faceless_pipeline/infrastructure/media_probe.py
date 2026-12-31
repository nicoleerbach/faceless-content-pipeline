from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path


class FfmpegMediaProbe:
    def probe(self, video_path: Path) -> dict:
        meta = _ffprobe(video_path)
        stream = next((item for item in meta.get("streams") or [] if item.get("codec_type") == "video"), {})
        duration = float((meta.get("format") or {}).get("duration") or 0.0)
        loudness = _loudness(video_path)
        return {
            "duration_sec": duration,
            "width": int(stream.get("width") or 0),
            "height": int(stream.get("height") or 0),
            "video_codec": str(stream.get("codec_name") or ""),
            "size_mb": video_path.stat().st_size / (1024 * 1024) if video_path.exists() else 0.0,
            "lufs": loudness.get("lufs"),
            "peak_db": loudness.get("peak_db"),
            "longest_silence_sec": _longest_silence(video_path),
        }


def sample_frames(video_path: Path, destination: Path, count: int = 3) -> list[Path]:
    destination.mkdir(parents=True, exist_ok=True)
    pattern = destination / "frame-%02d.jpg"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vf",
            f"fps={count}/60,scale=270:480",
            "-frames:v",
            str(count),
            str(pattern),
        ],
        check=False,
        capture_output=True,
    )
    return sorted(destination.glob("frame-*.jpg"))


def _ffprobe(video_path: Path) -> dict:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(video_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def _loudness(video_path: Path) -> dict:
    result = subprocess.run(
        ["ffmpeg", "-i", str(video_path), "-af", "ebur128=peak=true", "-f", "null", "-"],
        check=False,
        capture_output=True,
        text=True,
    )
    text = result.stderr
    integrated = re.findall(r"I:\s+(-?\d+(?:\.\d+)?)\s+LUFS", text)
    peaks = re.findall(r"Peak:\s+(-?\d+(?:\.\d+)?)\s+dBFS", text)
    return {
        "lufs": float(integrated[-1]) if integrated else None,
        "peak_db": float(peaks[-1]) if peaks else None,
    }


def _longest_silence(video_path: Path) -> float:
    result = subprocess.run(
        ["ffmpeg", "-i", str(video_path), "-af", "silencedetect=noise=-40dB:d=0.4", "-f", "null", "-"],
        check=False,
        capture_output=True,
        text=True,
    )
    durations = [float(value) for value in re.findall(r"silence_duration:\s+(\d+(?:\.\d+)?)", result.stderr)]
    return max(durations) if durations else 0.0
