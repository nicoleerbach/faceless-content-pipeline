"""Anti-corruption: asset pack manifests become a production timeline."""

from __future__ import annotations

from pathlib import Path

from faceless_pipeline.config.schemas import PlatformSpec
from faceless_pipeline.production.domain.model import Shot, Timeline
from faceless_pipeline.shared_kernel.identity import PlatformId
from faceless_pipeline.shared_kernel.media import Duration, FrameSize


def timeline_from_pack(payload: dict, spec: PlatformSpec, platform_id: str) -> Timeline:
    shots = [
        Shot(
            clip_path=Path(clip["path"]),
            duration=Duration(float(clip["duration_sec"])),
            kind=str(clip.get("shot_kind") or clip.get("role") or "object"),
        )
        for clip in payload["clips"]
    ]
    music_path = payload.get("music_path")
    alignment = payload.get("alignment_path")
    windows = [
        (float(item[0]), float(item[1]))
        for item in payload.get("title_card_windows") or []
        if isinstance(item, list) and len(item) == 2
    ]
    return Timeline(
        platform_id=PlatformId(platform_id),
        frame=FrameSize(spec.width, spec.height),
        shots=shots,
        voiceover_path=Path(payload["voiceover_path"]),
        captions_path=Path(payload["captions_path"]),
        music_path=Path(music_path) if music_path else None,
        min_duration_sec=float(spec.min_length_sec),
        max_duration_sec=float(spec.max_length_sec),
        alignment_path=Path(alignment) if alignment else None,
        title_card_windows=windows,
        scenes=list(payload.get("scenes") or []),
        palette=dict(payload.get("palette") or {}),
    )
