from __future__ import annotations

from pathlib import Path
from typing import Protocol

from faceless_pipeline.research.domain.model import RankedTopic, ResearchBrief, TopicCandidate


class TrendHarvester(Protocol):
    name: str

    def harvest(self, *, niche_id: str, keywords: list[str], recency_days: int) -> list[TopicCandidate]:
        """Collect candidate topics from one source."""


class TopicEvaluator(Protocol):
    def evaluate(
        self,
        *,
        niche_id: str,
        candidates: list[TopicCandidate],
        forbidden_topics: list[str],
        platforms: list[str],
    ) -> list[RankedTopic]:
        """Score and explain candidate topics."""


class ResearchBriefStore(Protocol):
    def save(self, brief: ResearchBrief, destination: Path) -> Path:
        """Persist the brief as a run artifact."""

    def load(self, source: Path) -> ResearchBrief:
        """Reload a previously saved brief."""
