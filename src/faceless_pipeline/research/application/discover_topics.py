from __future__ import annotations

from pathlib import Path

from faceless_pipeline.config.schemas import NicheConfig
from faceless_pipeline.research.application.acl import candidates_from_niche
from faceless_pipeline.research.domain.model import ResearchBrief, TopicCandidate
from faceless_pipeline.research.domain.ports import (
    ResearchBriefStore,
    TopicEvaluator,
    TrendHarvester,
)
from faceless_pipeline.research.domain.services import TopicRankingService
from faceless_pipeline.shared_kernel.identity import NicheId, RunId


class DiscoverTopics:
    def __init__(
        self,
        harvesters: list[TrendHarvester],
        evaluator: TopicEvaluator,
        store: ResearchBriefStore,
        ranking: TopicRankingService | None = None,
    ) -> None:
        self.harvesters = harvesters
        self.evaluator = evaluator
        self.store = store
        self.ranking = ranking or TopicRankingService()

    def execute(
        self,
        *,
        run_id: RunId,
        niche_id: NicheId,
        niche: NicheConfig,
        platforms: list[str],
        destination: Path,
    ) -> ResearchBrief:
        harvested: list[TopicCandidate] = []
        if "seed" in niche.research.sources:
            harvested.extend(candidates_from_niche(niche))
        for harvester in self.harvesters:
            if harvester.name not in niche.research.sources:
                continue
            harvested.extend(
                harvester.harvest(
                    niche_id=niche_id.value,
                    keywords=niche.keywords,
                    recency_days=niche.research.recency_days,
                )
            )
        unique = self.ranking.dedupe(harvested)
        ranked = self.evaluator.evaluate(
            niche_id=niche_id.value,
            candidates=unique,
            forbidden_topics=niche.forbidden_topics,
            platforms=platforms,
        )
        brief = self.ranking.assemble(
            run_id=run_id,
            niche_id=niche_id,
            ranked=ranked,
            forbidden_topics=niche.forbidden_topics,
        )
        self.store.save(brief, destination)
        return brief
