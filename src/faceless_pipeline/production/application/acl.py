"""Anti-corruption: asset pack manifests become a production timeline."""

from __future__ import annotations

from pathlib import Path

from faceless_pipeline.config.schemas import PlatformSpec
from faceless_pipeline.production.domain.model import Shot, Timeline
from faceless_pipeline.shared_kernel.identity import PlatformId
from faceless_pipeline.shared_kernel.media import Duration, FrameSize


def timeline_from_pack(payload: dict, spec: PlatformSpec, platform_id: str) -> Timeline:
    shots = [
        Shot(clip_path=Path(clip["path"]), duration=Duration(float(clip["duration_sec"])))
        for clip in payload["clips"]
    ]
    music_path = payload.get("music_path")
    return Timeline(
        platform_id=PlatformId(platform_id),
        frame=FrameSize(spec.width, spec.height),
        shots=shots,
        voiceover_path=Path(payload["voiceover_path"]),
        captions_path=Path(payload["captions_path"]),
        music_path=Path(music_path) if music_path else None,
        min_duration_sec=float(spec.min_length_sec),
        max_duration_sec=float(spec.max_length_sec),
    )
