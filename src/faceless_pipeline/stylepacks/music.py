"""Music for style packs: pick a library track, or write a stand-in on the grid."""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class MusicTrack:
    track_id: str
    path: Path
    bpm: float
    downbeat_sec: float
    duration_sec: float
    end_hit_sec: float | None = None
    track_end_sec: float | None = None
    hits_sec: tuple[float, ...] = ()
    source: str = ""
    license: str = ""
    placeholder: bool = False


def load_tracks(index_path: Path) -> list[MusicTrack]:
    if not index_path.exists():
        return []
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    tracks = []
    for item in payload.get("tracks") or []:
        path = index_path.parent / str(item.get("file") or "")
        if not path.is_file():
            continue
        tracks.append(
            MusicTrack(
                track_id=str(item["track_id"]),
                path=path,
                bpm=float(item["bpm"]),
                downbeat_sec=float(item.get("downbeat_sec", 0.0)),
                duration_sec=float(item["duration_sec"]),
                end_hit_sec=_optional_float(item.get("end_hit_sec")),
                track_end_sec=_optional_float(item.get("track_end_sec")),
                hits_sec=tuple(float(value) for value in item.get("hits_sec") or ()),
                source=str(item.get("source") or ""),
                license=str(item.get("license") or ""),
            )
        )
    return tracks


def choose_track(tracks: list[MusicTrack], *, needed_sec: float, seed: str) -> MusicTrack | None:
    """Pick a track long enough for the video, spread across tracks by seed."""

    fitting = [track for track in tracks if (track.end_hit_sec or track.duration_sec) >= needed_sec]
    if not fitting:
        return None
    digest = int(hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8], 16)
    return sorted(fitting, key=lambda track: track.track_id)[digest % len(fitting)]


def placeholder_track(destination: Path, *, bpm: float, seconds: float) -> MusicTrack:
    """A plain drum-and-bass groove on the grid, for dry runs and empty libraries.

    It is a stand-in so timing can be checked. Real channel videos should use a
    library track.
    """

    rate = 44100
    beat = 60.0 / bpm
    total = int(rate * (seconds + 2.5))
    out = np.zeros(total, dtype=np.float32)
    t_kick = np.arange(int(rate * 0.25)) / rate
    kick = np.sin(2 * np.pi * (48 + 90 * np.exp(-t_kick * 28)) * t_kick) * np.exp(-t_kick * 14)
    rng = np.random.default_rng(7)
    t_snare = np.arange(int(rate * 0.18)) / rate
    snare = (rng.standard_normal(len(t_snare)) * 0.6 + np.sin(2 * np.pi * 190 * t_snare) * 0.4) * np.exp(-t_snare * 22)
    t_hat = np.arange(int(rate * 0.04)) / rate
    hat = rng.standard_normal(len(t_hat)) * np.exp(-t_hat * 90) * 0.25
    t_bass = np.arange(int(rate * beat * 0.9)) / rate
    bass_notes = [55.0, 55.0, 65.41, 49.0]
    beats = int(seconds / beat)
    for index in range(beats):
        start = int(index * beat * rate)
        in_bar = index % 4
        if in_bar in (0, 2):
            _add(out, start, kick * 0.9)
        else:
            _add(out, start, snare * 0.5)
        _add(out, start, hat)
        _add(out, start + int(beat * rate / 2), hat * 0.7)
        note = bass_notes[(index // 4) % len(bass_notes)]
        _add(out, start, np.sin(2 * np.pi * note * t_bass) * np.exp(-t_bass * 3) * 0.35)
    end = int(beats * beat * rate)
    t_hit = np.arange(int(rate * 2.0)) / rate
    hit = (np.sin(2 * np.pi * 41 * t_hit) + rng.standard_normal(len(t_hit)) * 0.3) * np.exp(-t_hit * 2.2)
    _add(out, end, hit * 0.8)
    peak = float(np.max(np.abs(out))) or 1.0
    samples = (out / peak * 0.8 * 32767).astype(np.int16)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(destination), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(samples.tobytes())
    return MusicTrack(
        track_id="placeholder_groove",
        path=destination,
        bpm=bpm,
        downbeat_sec=0.0,
        duration_sec=total / rate,
        end_hit_sec=beats * beat,
        track_end_sec=beats * beat + 2.0,
        source="procedural stand-in",
        license="procedural-original",
        placeholder=True,
    )


def render_music_bed(track: MusicTrack, destination: Path, *, start_sec: float, seconds: float) -> Path:
    """Cut the track from ``start_sec`` for ``seconds`` to mono 44.1 kHz WAV."""

    fade = min(0.8, seconds / 6)
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{max(start_sec, 0.0):.3f}",
            "-i",
            str(track.path),
            "-t",
            f"{seconds:.3f}",
            "-af",
            f"afade=t=out:st={max(seconds - fade, 0):.3f}:d={fade:.3f}",
            "-ac",
            "1",
            "-ar",
            "44100",
            "-c:a",
            "pcm_s16le",
            str(destination),
        ],
        check=True,
        capture_output=True,
    )
    return destination


def estimate_bpm(path: Path, *, low: float = 70.0, high: float = 180.0) -> dict:
    """Measure a track's tempo and first downbeat from its onset envelope."""

    rate = 22050
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
        check=True,
        capture_output=True,
    ).stdout
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    hop = 256
    count = len(samples) // hop
    if count < 64:
        return {"bpm": None, "downbeat_sec": None, "duration_sec": len(samples) / rate}
    frames = samples[: count * hop].reshape(count, hop)
    rms = np.sqrt((frames**2).mean(axis=1))
    envelope = np.maximum(0.0, np.diff(np.log(rms + 1e-4), prepend=0.0))
    envelope -= envelope.mean()
    fps = rate / hop
    best_bpm, best_score = None, -math.inf
    for bpm in np.arange(low, high + 0.5, 0.5):
        score = 0.0
        for multiple in (1, 2, 4):
            lag = fps * 60.0 / bpm * multiple
            whole = int(lag)
            frac = lag - whole
            if whole + 1 >= len(envelope):
                continue
            shifted = (1 - frac) * envelope[whole:-1] + frac * envelope[whole + 1 :]
            score += float(np.dot(envelope[: len(shifted)], shifted))
        if score > best_score:
            best_bpm, best_score = float(bpm), score
    period = fps * 60.0 / float(best_bpm)
    best_offset, best_phase = 0.0, -math.inf
    for offset in np.arange(0.0, period, 0.5):
        index = (offset + np.arange(0, count / period - 1) * period).astype(int)
        total = float(envelope[index].sum())
        if total > best_phase:
            best_offset, best_phase = float(offset), total
    return {
        "bpm": best_bpm,
        "downbeat_sec": round(best_offset / fps, 3),
        "duration_sec": round(len(samples) / rate, 3),
    }


def _add(buffer: np.ndarray, start: int, clip: np.ndarray) -> None:
    if start >= len(buffer):
        return
    end = min(len(buffer), start + len(clip))
    buffer[start:end] += clip[: end - start].astype(np.float32)


def _optional_float(value) -> float | None:
    return None if value is None else float(value)
