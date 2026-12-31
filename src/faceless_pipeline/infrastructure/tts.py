from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import wave
from pathlib import Path

import httpx

from faceless_pipeline.assets.domain.model import Voiceover
from faceless_pipeline.config.schemas import VoiceConfig
from faceless_pipeline.shared_kernel.media import Duration

logger = logging.getLogger(__name__)


class MockSpeechSynthesizer:
    """Last-resort tone bed so dry-run still finishes if free TTS is unavailable."""

    def __init__(self, words_per_minute: int = 145, tone_hz: int = 196) -> None:
        self.words_per_minute = words_per_minute
        self.tone_hz = tone_hz

    def synthesize(
        self,
        *,
        text: str,
        voice_id: str,
        destination: Path,
        target_duration: Duration,
    ) -> Voiceover:
        words = max(1, len(text.split()))
        spoken = words * 60 / self.words_per_minute
        seconds = max(target_duration.seconds, min(spoken, target_duration.seconds * 1.15))
        destination.parent.mkdir(parents=True, exist_ok=True)
        _write_tone_wav(destination, seconds, self.tone_hz)
        _write_proportional_alignment(destination, text, seconds)
        return Voiceover(
            path=destination,
            duration=Duration(seconds),
            provider="mock",
            voice_id=voice_id,
        )


class EdgeTtsSynthesizer:
    """Free neural TTS via Microsoft Edge voices. No API key required."""

    def __init__(self, speaking_rate: float = 1.0) -> None:
        self.speaking_rate = speaking_rate

    def synthesize(
        self,
        *,
        text: str,
        voice_id: str,
        destination: Path,
        target_duration: Duration,
    ) -> Voiceover:
        destination.parent.mkdir(parents=True, exist_ok=True)
        mp3_path = destination.with_suffix(".mp3")
        rate = _edge_rate(self.speaking_rate)
        edge_voice = voice_id if "Neural" in voice_id else "en-US-GuyNeural"
        words = asyncio.run(_edge_save(text, edge_voice, mp3_path, rate))
        _to_wav(mp3_path, destination)
        if words:
            destination.with_suffix(".words.json").write_text(
                json.dumps({"words": words}, indent=2) + "\n",
                encoding="utf-8",
            )
        seconds = _media_duration(destination)
        return Voiceover(
            path=destination,
            duration=Duration(max(seconds, 1.0)),
            provider="edge_tts",
            voice_id=voice_id,
        )


class PiperSynthesizer:
    """Optional local open-source TTS. Needs a downloaded ONNX voice model."""

    def __init__(self, model_path: Path) -> None:
        self.model_path = model_path

    def synthesize(
        self,
        *,
        text: str,
        voice_id: str,
        destination: Path,
        target_duration: Duration,
    ) -> Voiceover:
        if not self.model_path.exists():
            raise FileNotFoundError(f"Piper model not found: {self.model_path}")
        piper = shutil.which("piper") or shutil.which("piper-tts")
        if piper is None:
            raise RuntimeError("piper executable is not installed")
        destination.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [piper, "-m", str(self.model_path), "-f", str(destination)],
            input=text,
            check=True,
            capture_output=True,
            text=True,
        )
        seconds = _wav_duration(destination)
        return Voiceover(
            path=destination,
            duration=Duration(max(seconds, 1.0)),
            provider="piper",
            voice_id=voice_id,
        )


class XaiTtsSynthesizer:
    def __init__(self, api_key: str, speaking_rate: float = 0.88) -> None:
        self.api_key = api_key
        self.speaking_rate = speaking_rate

    def synthesize(
        self,
        *,
        text: str,
        voice_id: str,
        destination: Path,
        target_duration: Duration,
    ) -> Voiceover:
        destination.parent.mkdir(parents=True, exist_ok=True)
        spoken = text.replace(". ", ". [pause] ")
        response = httpx.post(
            "https://api.x.ai/v1/tts",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "text": spoken,
                "voice_id": voice_id or "rex",
                "language": "en",
                "speed": max(0.7, min(self.speaking_rate, 1.5)),
            },
            timeout=60.0,
        )
        response.raise_for_status()
        audio_path = destination.with_suffix(".mp3")
        audio_path.write_bytes(response.content)
        _to_wav(audio_path, destination)
        seconds = _media_duration(destination)
        return Voiceover(
            path=destination,
            duration=Duration(max(seconds, 1.0)),
            provider="xai_tts",
            voice_id=voice_id,
        )


class ElevenLabsSynthesizer:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def synthesize(
        self,
        *,
        text: str,
        voice_id: str,
        destination: Path,
        target_duration: Duration,
    ) -> Voiceover:
        destination.parent.mkdir(parents=True, exist_ok=True)
        mp3_path = destination.with_suffix(".mp3")
        response = httpx.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
            headers={"xi-api-key": self.api_key, "Accept": "audio/mpeg"},
            json={"text": text, "model_id": "eleven_multilingual_v2"},
            timeout=60.0,
        )
        response.raise_for_status()
        mp3_path.write_bytes(response.content)
        _to_wav(mp3_path, destination)
        seconds = _media_duration(destination)
        return Voiceover(
            path=destination,
            duration=Duration(max(seconds, 1.0)),
            provider="elevenlabs",
            voice_id=voice_id,
        )


class FallbackSpeechSynthesizer:
    def __init__(self, adapters: list[tuple[str, object]]) -> None:
        if not adapters:
            raise ValueError("At least one TTS adapter is required")
        self.adapters = adapters

    def synthesize(
        self,
        *,
        text: str,
        voice_id: str,
        destination: Path,
        target_duration: Duration,
    ) -> Voiceover:
        errors: list[str] = []
        for name, adapter in self.adapters:
            try:
                return adapter.synthesize(
                    text=text,
                    voice_id=voice_id,
                    destination=destination,
                    target_duration=target_duration,
                )
            except Exception as exc:  # noqa: BLE001 - fallback chain must continue
                logger.warning("TTS adapter %s failed: %s", name, exc)
                errors.append(f"{name}: {exc}")
        raise RuntimeError(f"All TTS adapters failed: {errors}")


def synthesizer_for_voice(voice: VoiceConfig, *, allow_mock_fallback: bool = True):
    forced = os.getenv("FACELESS_TTS", "").strip().lower()
    if forced == "mock":
        return MockSpeechSynthesizer(
            words_per_minute=voice.mock.words_per_minute,
            tone_hz=voice.mock.tone_hz,
        )

    adapters: list[tuple[str, object]] = []
    provider = forced or voice.provider
    if provider == "xai_tts":
        api_key = os.getenv("XAI_API_KEY", "").strip()
        if api_key:
            adapters.append(("xai_tts", XaiTtsSynthesizer(api_key, speaking_rate=voice.speaking_rate)))
        else:
            logger.warning("Voice requests xAI TTS but XAI_API_KEY is missing; using free TTS")
            provider = "edge_tts"
    if provider == "elevenlabs":
        api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
        if api_key:
            adapters.append(("elevenlabs", ElevenLabsSynthesizer(api_key)))
        else:
            logger.warning("Voice requests ElevenLabs but ELEVENLABS_API_KEY is missing; using free TTS")
            provider = "edge_tts"
    if provider == "piper" or voice.piper_model:
        model = Path(os.getenv("PIPER_MODEL", voice.piper_model or ""))
        if model and str(model) != ".":
            adapters.append(("piper", PiperSynthesizer(model)))
    if provider in {"edge_tts", "elevenlabs", "piper", "xai_tts"} or not adapters:
        adapters.append(("edge_tts", EdgeTtsSynthesizer(speaking_rate=voice.speaking_rate)))
    if allow_mock_fallback:
        adapters.append(
            (
                "mock",
                MockSpeechSynthesizer(
                    words_per_minute=voice.mock.words_per_minute,
                    tone_hz=voice.mock.tone_hz,
                ),
            )
        )
    # Keep the configured provider first, then free fallbacks.
    ordered = _prioritize(adapters, provider)
    return FallbackSpeechSynthesizer(ordered)


def _prioritize(adapters: list[tuple[str, object]], provider: str) -> list[tuple[str, object]]:
    preferred = [item for item in adapters if item[0] == provider]
    rest = [item for item in adapters if item[0] != provider]
    # Deduplicate by adapter name while preserving order.
    seen: set[str] = set()
    ordered: list[tuple[str, object]] = []
    for item in preferred + rest:
        if item[0] in seen:
            continue
        seen.add(item[0])
        ordered.append(item)
    return ordered


async def _edge_save(text: str, voice_id: str, destination: Path, rate: str) -> list[dict]:
    import edge_tts

    communicate = edge_tts.Communicate(text, voice_id, rate=rate)
    words: list[dict] = []
    with destination.open("wb") as handle:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                handle.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = float(chunk.get("offset", 0)) / 10_000_000
                duration = float(chunk.get("duration", 0)) / 10_000_000
                words.append(
                    {
                        "text": str(chunk.get("text", "")).strip(),
                        "start": start,
                        "end": start + max(duration, 0.04),
                    }
                )
    return words


def _edge_rate(speaking_rate: float) -> str:
    percent = int(round((speaking_rate - 1.0) * 100))
    return f"{percent:+d}%"


def _to_wav(source: Path, destination: Path) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(source), str(destination)],
        check=True,
        capture_output=True,
    )


def _write_proportional_alignment(destination: Path, text: str, seconds: float) -> None:
    tokens = [token for token in text.split() if token]
    if not tokens:
        return
    slot = seconds / len(tokens)
    words = [
        {"text": token, "start": index * slot, "end": (index + 1) * slot}
        for index, token in enumerate(tokens)
    ]
    destination.with_suffix(".words.json").write_text(
        json.dumps({"words": words}, indent=2) + "\n",
        encoding="utf-8",
    )


def _write_tone_wav(path: Path, seconds: float, hz: int) -> None:
    sample_rate = 24000
    frames = int(sample_rate * seconds)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        import math
        import struct

        payload = bytearray()
        for index in range(frames):
            envelope = 0.18 if (index // (sample_rate // 4)) % 2 == 0 else 0.10
            sample = int(envelope * 32767 * math.sin(2 * math.pi * hz * index / sample_rate))
            payload.extend(struct.pack("<h", sample))
        handle.writeframes(bytes(payload))


def _wav_duration(path: Path) -> float:
    with wave.open(str(path), "r") as handle:
        return handle.getnframes() / float(handle.getframerate())


def _media_duration(path: Path) -> float:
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
