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
        timeline.caption_size = style.caption.font_size
        timeline.caption_margin_v = style.caption.margin_v
        timeline.caption_spacing = style.caption.spacing
        timeline.caption_primary = style.caption.primary_color
        timeline.caption_outline = style.caption.outline_color
        timeline.music_ducking = style.music.ducking
        timeline.push_in = style.pacing.ken_burns
        timeline.fonts_dir = Path(style.fonts_dir)
        timeline.setup_font_file = style.type.setup_file
        timeline.impact_font_file = style.type.impact_file
        timeline.setup_font_size = style.type.setup_size
        timeline.impact_font_size = style.type.impact_size
        timeline.accent_color = style.accent_color
        timeline.text_color = style.text_color
        timeline.background_color = style.background_color
        timeline.finishing_grain = style.finishing.grain
        timeline.finishing_vignette = style.finishing.vignette
        timeline.finishing_grade = style.finishing.grade
        timeline.ember_overlay = style.finishing.ember_overlay
        timeline.end_card = style.finishing.end_card
        timeline.beat_sec = style.finishing.beat_sec
        timeline.sfx_enabled = style.sfx.enabled
        timeline.sfx_volume = style.sfx.volume
        timeline.sfx_index = Path(style.sfx.library_index)
        timeline.style_pack = style.style_pack or ""
        if timeline.palette:
            timeline.accent_color = timeline.palette.get("accent", style.accent_color)
            timeline.background_color = timeline.palette.get("black", style.background_color)
            timeline.text_color = timeline.palette.get("white", style.text_color)
        timeline.ensure_ready()
        video_path = destination_dir / f"{platform_id}.{spec.container}"
        thumbnail = destination_dir / f"{platform_id}.jpg"
        return self.assembler.render(timeline, video_path, thumbnail)
