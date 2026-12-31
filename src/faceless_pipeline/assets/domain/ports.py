from __future__ import annotations

from pathlib import Path
from typing import Protocol

from faceless_pipeline.assets.domain.model import (
    BrollClip,
    BrollLibrary,
    MusicBed,
    VisualNeed,
    Voiceover,
)
from faceless_pipeline.shared_kernel.media import Duration, FrameSize


class BrollLibraryRepository(Protocol):
    def load(self) -> BrollLibrary:
        ...

    def save(self, library: BrollLibrary) -> None:
        ...

    def ingest_file(self, source: Path, clip: BrollClip) -> BrollClip:
        ...


class SpeechSynthesizer(Protocol):
    def synthesize(
        self,
        *,
        text: str,
        voice_id: str,
        destination: Path,
        target_duration: Duration,
    ) -> Voiceover:
        ...


class VisualProvider(Protocol):
    name: str

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        ...


class MusicCatalog(Protocol):
    def bed_for(self, *, style_id: str, destination: Path, duration: Duration, volume: float) -> MusicBed:
        ...


class AssetPackStore(Protocol):
    def save_manifest(self, payload: dict, destination: Path) -> Path:
        ...
