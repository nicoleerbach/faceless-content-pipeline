from __future__ import annotations

from faceless_pipeline.research.domain.model import RankedTopic, ResearchBrief, TopicCandidate
from faceless_pipeline.shared_kernel.identity import NicheId, RunId


class TopicRankingService:
    """Domain service that turns evaluated topics into a research brief."""

    def assemble(
        self,
        *,
        run_id: RunId,
        niche_id: NicheId,
        ranked: list[RankedTopic],
        forbidden_topics: list[str],
    ) -> ResearchBrief:
        forbidden = {item.lower() for item in forbidden_topics}
        filtered: list[RankedTopic] = []
        for topic in ranked:
            haystack = f"{topic.candidate.title} {topic.candidate.hook}".lower()
            if any(term in haystack for term in forbidden):
                continue
            if not topic.candidate.sources:
                continue
            filtered.append(topic)
        brief = ResearchBrief(run_id=run_id, niche_id=niche_id)
        brief.replace_rankings(filtered)
        return brief

    def dedupe(self, candidates: list[TopicCandidate]) -> list[TopicCandidate]:
        seen: set[str] = set()
        unique: list[TopicCandidate] = []
        for candidate in candidates:
            key = candidate.title.strip().lower()
            if key in seen:
                continue
            seen.add(key)
            unique.append(candidate)
        return unique
