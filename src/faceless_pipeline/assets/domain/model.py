from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from faceless_pipeline.shared_kernel.errors import InvariantViolation
from faceless_pipeline.shared_kernel.media import Duration, FrameSize


@dataclass(frozen=True, slots=True)
class VisualNeed:
    query: str
    duration: Duration
    tags: tuple[str, ...]
    overlay_text: str = ""
    visual_prompt: str = ""
    shot_kind: str = "object"
    art_direction: str = ""
    # The scene recipe the picture goes into, and words naming the video's object,
    # so a style pack can frame the picture and pick the topic's colours.
    layout: str = ""
    topic: str = ""


@dataclass(frozen=True, slots=True)
class BrollClip:
    clip_id: str
    path: Path
    tags: tuple[str, ...]
    duration: Duration
    frame: FrameSize
    source: str
    niche: str | None = None
    realistic_ai: bool = False
    line_match_score: float = 1.0

    def matches(self, need: VisualNeed) -> float:
        haystack = {tag.lower() for tag in self.tags}
        haystack.update(self.path.stem.lower().replace("_", " ").split())
        needles = {token.lower() for token in need.query.replace("-", " ").split() if token}
        needles.update(tag.lower() for tag in need.tags)
        if not needles:
            return 0.0
        overlap = len(haystack & needles)
        return overlap / len(needles)


# Stand-ins drawn for dry runs. They mark where a real picture goes, so they are
# never stored in the library or reused: a live run must not pick one up.
STAND_IN_SOURCES = frozenset({"procedural", "cinematic_placeholder", "pack_placeholder"})


@dataclass
class BrollLibrary:
    """Aggregate: reusable clips plus the search index."""

    clips: list[BrollClip] = field(default_factory=list)

    def search(self, need: VisualNeed, threshold: float) -> BrollClip | None:
        ranked = sorted(
            ((clip.matches(need), clip) for clip in self.clips),
            key=lambda item: item[0],
            reverse=True,
        )
        if not ranked or ranked[0][0] < threshold:
            return None
        return ranked[0][1]

    def ingest(self, clip: BrollClip) -> None:
        if any(existing.clip_id == clip.clip_id for existing in self.clips):
            return
        self.clips.append(clip)


@dataclass(frozen=True, slots=True)
class Voiceover:
    path: Path
    duration: Duration
    provider: str
    voice_id: str


@dataclass(frozen=True, slots=True)
class CaptionCue:
    start: float
    end: float
    text: str


@dataclass(frozen=True, slots=True)
class MusicBed:
    path: Path | None
    volume: float


@dataclass
class AssetPack:
    """Aggregate: everything the production context needs to cut a video."""

    voiceover: Voiceover | None = None
    clips: list[BrollClip] = field(default_factory=list)
    captions: list[CaptionCue] = field(default_factory=list)
    music: MusicBed | None = None
    reused_clip_ids: list[str] = field(default_factory=list)
    generated_clip_ids: list[str] = field(default_factory=list)

    def ensure_complete(self) -> None:
        if self.voiceover is None:
            raise InvariantViolation("Asset pack is missing a voiceover")
        if not self.clips:
            raise InvariantViolation("Asset pack is missing visual clips")
        if not self.captions:
            raise InvariantViolation("Asset pack is missing captions")
