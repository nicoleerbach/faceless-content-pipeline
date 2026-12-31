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
