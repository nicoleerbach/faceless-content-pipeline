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
