from __future__ import annotations

from typing import Protocol


class TextSimilarity(Protocol):
    def score(self, left: str, right: str) -> float:
        """Return similarity from 0 to 1."""


class ScriptArchive(Protocol):
    def past_topics(self) -> list[str]:
        ...

    def past_scripts(self) -> list[str]:
        ...

    def remember(self, *, run_id: str, topic_title: str, script_text: str, sources: list[dict]) -> None:
        ...


class ClipUsageLedger(Protocol):
    def recent_counts(self, window: int) -> dict[str, int]:
        ...

    def record(self, *, run_id: str, clip_ids: list[str]) -> None:
        ...
