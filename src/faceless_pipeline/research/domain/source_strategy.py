from __future__ import annotations

from typing import Protocol

from faceless_pipeline.research.domain.model import TopicCandidate


class SourceMaterialStrategy(Protocol):
    """Pluggable port for the material a channel turns into topics."""

    name: str

    def collect(self, *, niche_id: str, keywords: list[str], dry_run: bool) -> list[TopicCandidate]:
        """Return topic candidates from this channel's source material."""
