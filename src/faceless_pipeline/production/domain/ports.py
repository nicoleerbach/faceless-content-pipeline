from __future__ import annotations

from pathlib import Path
from typing import Protocol

from faceless_pipeline.production.domain.model import MasterCut, Timeline


class VideoAssembler(Protocol):
    def render(self, timeline: Timeline, destination: Path, thumbnail: Path) -> MasterCut:
        ...


class MasterCutStore(Protocol):
    def exists(self, video_path: Path) -> bool:
        ...
