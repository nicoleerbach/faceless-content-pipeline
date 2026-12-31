from __future__ import annotations

from pathlib import Path

from faceless_pipeline.config.schemas import PlatformSpec, StyleConfig
from faceless_pipeline.production.application.acl import timeline_from_pack
from faceless_pipeline.production.domain.model import MasterCut
from faceless_pipeline.production.domain.ports import VideoAssembler


class RenderMasterCut:
    def __init__(self, assembler: VideoAssembler) -> None:
        self.assembler = assembler

    def execute(
        self,
        *,
        pack_payload: dict,
        spec: PlatformSpec,
        style: StyleConfig,
        platform_id: str,
        destination_dir: Path,
    ) -> MasterCut:
        destination_dir.mkdir(parents=True, exist_ok=True)
        timeline = timeline_from_pack(pack_payload, spec, platform_id)
        timeline.music_volume = style.music.volume if style.music.enabled else 0.0
        timeline.edit_template = style.edit_template
        timeline.caption_font = style.caption.font_name
        timeline.music_ducking = style.music.ducking
        timeline.push_in = style.pacing.ken_burns
        timeline.ensure_ready()
        video_path = destination_dir / f"{platform_id}.{spec.container}"
        thumbnail = destination_dir / f"{platform_id}.jpg"
        return self.assembler.render(timeline, video_path, thumbnail)
