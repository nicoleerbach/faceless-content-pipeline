from __future__ import annotations

from pathlib import Path
from typing import Protocol


class TextSimilarity(Protocol):
    def score(self, left: str, right: str) -> float:
        ...


class ScriptArchive(Protocol):
    def past_scripts(self) -> list[str]:
        ...

    def remember(self, *, run_id: str, topic_title: str, script_text: str, sources: list[dict]) -> None:
        ...


class TopicArchive(Protocol):
    def past_topics(self) -> list[str]:
        ...


class VisionReviewer(Protocol):
    def review_frame(self, *, image_path: Path, beat_text: str, topic_title: str) -> dict:
        ...


class QualityFrames(Protocol):
    def sample(self, *, video_path: Path, beat_count: int, duration: float, destination_dir: Path) -> list[Path]:
        ...

    def measure(self, image_path: Path, scene: dict) -> dict:
        ...


class ClipUsage(Protocol):
    def recent_counts(self, window: int) -> dict:
        ...
