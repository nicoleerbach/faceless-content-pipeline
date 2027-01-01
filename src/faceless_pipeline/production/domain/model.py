from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from faceless_pipeline.shared_kernel.errors import InvariantViolation
from faceless_pipeline.shared_kernel.identity import PlatformId
from faceless_pipeline.shared_kernel.media import Duration, FrameSize


@dataclass(frozen=True, slots=True)
class Shot:
    clip_path: Path
    duration: Duration
    kind: str = "object"


@dataclass
class Timeline:
    platform_id: PlatformId
    frame: FrameSize
    shots: list[Shot] = field(default_factory=list)
    voiceover_path: Path | None = None
    captions_path: Path | None = None
    music_path: Path | None = None
    music_volume: float = 0.12
    min_duration_sec: float = 0.0
    max_duration_sec: float | None = None
    edit_template: str = "standard"
    caption_font: str = "Liberation Sans"
    music_ducking: bool = False
    push_in: bool = False
    fonts_dir: Path | None = None
    setup_font_file: str = "Inter-ExtraBold.ttf"
    impact_font_file: str = "GreatVibes-Regular.ttf"
    setup_font_size: int = 156
    impact_font_size: int = 360
    caption_size: int = 62
    caption_margin_v: int = 320
    caption_spacing: float = 0
    caption_primary: str = "&H00FFFFFF"
    caption_outline: str = "&H00000000"
    accent_color: str = "#E85D04"
    text_color: str = "#F3E6D4"
    background_color: str = "#0B0C10"
    alignment_path: Path | None = None
    title_card_windows: list[tuple[float, float]] = field(default_factory=list)
    finishing_grain: bool = False
    finishing_vignette: bool = False
    finishing_grade: bool = False
    ember_overlay: bool = False
    end_card: bool = False
    beat_sec: float = 0.5
    brand_name: str = "Forged Story"
    scenes: list[dict] = field(default_factory=list)
    palette: dict[str, str] = field(default_factory=dict)
    sfx_enabled: bool = False
    sfx_volume: float = 0.34
    sfx_index: Path | None = None
    style_pack: str = ""

    def ensure_ready(self) -> None:
        if not self.shots:
            raise InvariantViolation("Timeline has no shots")
        if self.voiceover_path is None:
            raise InvariantViolation("Timeline is missing a voiceover")
        if not self.frame.is_vertical:
            raise InvariantViolation("Short-form timeline must be vertical")


@dataclass
class MasterCut:
    """Aggregate: the rendered deliverable for one platform."""

    platform_id: PlatformId
    video_path: Path
    thumbnail_path: Path
    duration: Duration
    frame: FrameSize
    # Render evidence for quality review (style pack renders): one file that
    # lists this render's scenes, motion checks and stills. Quality reads it
    # through the handoff instead of looking inside the renderer's work folder.
    evidence_path: Path | None = None
