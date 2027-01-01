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
