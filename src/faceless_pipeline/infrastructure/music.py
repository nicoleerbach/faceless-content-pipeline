from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from faceless_pipeline.assets.domain.model import MusicBed
from faceless_pipeline.shared_kernel.media import Duration


class ProceduralMusicCatalog:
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
        _write_pad(destination, duration.seconds, volume)
        return MusicBed(path=destination, volume=volume)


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
