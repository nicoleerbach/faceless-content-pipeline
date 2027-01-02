from __future__ import annotations

from pathlib import Path
from typing import Protocol

from faceless_pipeline.evaluation.domain.model import PublishedMetrics


class MediaProbe(Protocol):
    def probe(self, video_path: Path) -> dict:
        """Return technical measurements for one render."""


class ScriptJudge(Protocol):
    def score(self, *, script_text: str, hook: str, frame_paths: list[Path]) -> dict:
        """Return hook, clarity, retention scores and a rationale."""


class AnalyticsReader(Protocol):
    def fetch(self, *, video_id: str, window: str) -> PublishedMetrics:
        """Return post-publish metrics, or a degraded status."""


class TextSimilarity(Protocol):
    def score(self, left: str, right: str) -> float: ...


class ReferenceFidelityResult(Protocol):
    @property
    def passed(self) -> bool: ...

    @property
    def detail(self) -> str: ...


class ReferenceFidelity(Protocol):
    def evaluate(
        self, *, beats: list[dict], reference: dict, similarity: TextSimilarity
    ) -> ReferenceFidelityResult: ...
