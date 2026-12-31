from __future__ import annotations

import json
import math
import struct
import wave
from pathlib import Path


class SfxLibrary:
    def __init__(self, index_path: Path) -> None:
        self.index_path = index_path
        self.root = index_path.parent

    def ensure(self, destination_dir: Path) -> dict[str, Path]:
        destination_dir.mkdir(parents=True, exist_ok=True)
        paths: dict[str, Path] = {}
        catalog = _load_index(self.index_path)
        for effect_id in ("whoosh", "thud", "click"):
            configured = catalog.get(effect_id)
            if configured and configured.exists():
                paths[effect_id] = configured
                continue
            generated = destination_dir / f"{effect_id}.wav"
            if effect_id == "whoosh":
                _write_whoosh(generated)
            elif effect_id == "thud":
                _write_thud(generated)
            else:
                _write_click(generated)
            paths[effect_id] = generated
        return paths


def mix_sfx(
    base_wav: Path,
    events: list[tuple[float, str]],
    effects: dict[str, Path],
    destination: Path,
    volume: float,
) -> None:
    base = _read_wav(base_wav)
    mixed = list(base["samples"])
    for start, effect_id in events:
        path = effects.get(effect_id)
        if path is None:
            continue
        effect = _read_wav(path)
        offset = int(start * base["rate"])
        for index, sample in enumerate(effect["samples"]):
            target = offset + index
            if target >= len(mixed):
                break
            mixed[target] = max(-32767, min(32767, mixed[target] + int(sample * volume)))
    _write_samples(destination, mixed, base["rate"])


def _load_index(path: Path) -> dict[str, Path]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    found: dict[str, Path] = {}
    for item in payload.get("effects") or []:
        relative = item.get("path")
        if relative:
            found[str(item.get("effect_id"))] = path.parent / relative
        else:
            candidate = path.parent / f"{item.get('effect_id')}.wav"
            if candidate.exists():
                found[str(item.get("effect_id"))] = candidate
    return found


def _write_whoosh(path: Path) -> None:
    rate = 24000
    frames = int(rate * 0.28)
    samples = []
    for index in range(frames):
        t = index / rate
        env = math.sin(math.pi * index / frames) ** 1.4
        noise = math.sin(2 * math.pi * (420 + 1800 * t) * t)
        samples.append(int(0.28 * env * 32767 * noise))
    _write_samples(path, samples, rate)


def _write_thud(path: Path) -> None:
    rate = 24000
    frames = int(rate * 0.18)
    samples = []
    for index in range(frames):
        t = index / rate
        env = math.exp(-t * 18)
        samples.append(int(0.55 * env * 32767 * math.sin(2 * math.pi * 92 * t)))
    _write_samples(path, samples, rate)


def _write_click(path: Path) -> None:
    rate = 24000
    frames = int(rate * 0.05)
    samples = []
    for index in range(frames):
        t = index / rate
        env = math.exp(-t * 70)
        samples.append(int(0.32 * env * 32767 * math.sin(2 * math.pi * 1800 * t)))
    _write_samples(path, samples, rate)


def _read_wav(path: Path) -> dict:
    with wave.open(str(path), "r") as handle:
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
        samples = list(struct.unpack("<" + "h" * (len(frames) // 2), frames))
        if handle.getnchannels() == 2:
            samples = samples[::2]
    return {"rate": rate, "samples": samples}


def _write_samples(path: Path, samples: list[int], rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"".join(struct.pack("<h", int(sample)) for sample in samples))
