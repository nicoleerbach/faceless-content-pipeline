from __future__ import annotations

import json
import math
import struct
import wave
from pathlib import Path

from faceless_pipeline.assets.domain.model import MusicBed
from faceless_pipeline.shared_kernel.media import Duration


class LibraryMusicCatalog:
    def __init__(self, root: Path) -> None:
        self.root = root

    def bed_for(
        self,
        *,
        style_id: str,
        destination: Path,
        duration: Duration,
        volume: float,
    ) -> MusicBed:
        if volume <= 0:
            return MusicBed(path=None, volume=0.0)
        destination.parent.mkdir(parents=True, exist_ok=True)
        track = _library_track(self.root, style_id)
        if track and track.exists():
            destination.write_bytes(track.read_bytes())
            return MusicBed(path=destination, volume=volume)
        if "cinematic" in style_id.lower() or style_id == "Cinematic Story":
            _write_cinematic(destination, duration.seconds, volume)
        else:
            _write_pad(destination, duration.seconds, volume)
        return MusicBed(path=destination, volume=volume)


# Backwards-compatible alias used by older imports.
ProceduralMusicCatalog = LibraryMusicCatalog


def _library_track(root: Path, style_id: str) -> Path | None:
    index_path = root / "index.json"
    if not index_path.exists():
        return None
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    wanted = "cinematic_orchestral" if "cinematic" in style_id.lower() or style_id == "Cinematic Story" else None
    for track in payload.get("tracks") or []:
        if wanted and track.get("track_id") != wanted:
            continue
        relative = track.get("path")
        if relative:
            return root / relative
        candidate = root / "tracks" / f"{track.get('track_id')}.wav"
        if candidate.exists():
            return candidate
    return None


def _write_pad(path: Path, seconds: float, volume: float) -> None:
    sample_rate = 24000
    frames = int(sample_rate * seconds)
    amplitude = max(0.02, min(volume, 0.2))
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        payload = bytearray()
        for index in range(frames):
            sample = int(
                amplitude
                * 32767
                * (
                    0.6 * math.sin(2 * math.pi * 110 * index / sample_rate)
                    + 0.4 * math.sin(2 * math.pi * 164 * index / sample_rate)
                )
            )
            payload.extend(struct.pack("<h", sample))
        handle.writeframes(bytes(payload))


def _write_cinematic(path: Path, seconds: float, volume: float) -> None:
    sample_rate = 24000
    frames = int(sample_rate * seconds)
    amplitude = max(0.04, min(volume, 0.28))
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        payload = bytearray()
        for index in range(frames):
            t = index / sample_rate
            strings = (
                0.45 * math.sin(2 * math.pi * 98 * t)
                + 0.30 * math.sin(2 * math.pi * 146.8 * t)
                + 0.18 * math.sin(2 * math.pi * 196 * t)
            )
            beat = index % int(sample_rate * 0.5)
            percussion = 0.55 * math.exp(-beat / 900) if beat < 1200 else 0.0
            sample = int(amplitude * 32767 * max(-1.0, min(1.0, strings + percussion)))
            payload.extend(struct.pack("<h", sample))
        handle.writeframes(bytes(payload))
