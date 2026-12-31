from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from faceless_pipeline.config.schemas import NicheConfig
from faceless_pipeline.quality.domain.ports import ScriptArchive, TextSimilarity
from faceless_pipeline.quality.domain.services import NoveltyPolicy
from faceless_pipeline.research.application.acl import candidates_from_niche
from faceless_pipeline.research.domain.model import RankedTopic, ResearchBrief, TopicCandidate
from faceless_pipeline.research.domain.ports import (
    ResearchBriefStore,
    TopicEvaluator,
    TrendHarvester,
)
from faceless_pipeline.research.domain.reference_story import ReferenceStory
from faceless_pipeline.research.domain.services import TopicRankingService
from faceless_pipeline.shared_kernel.errors import QualityGateFailed
from faceless_pipeline.shared_kernel.identity import NicheId, RunId


class DiscoverTopics:
    def __init__(
        self,
        harvesters: list[TrendHarvester],
        evaluator: TopicEvaluator,
        store: ResearchBriefStore,
        ranking: TopicRankingService | None = None,
        archive: ScriptArchive | None = None,
        similarity: TextSimilarity | None = None,
        topic_novelty_threshold: float = 0.78,
        reference_library=None,
        source_strategy=None,
        dry_run: bool = True,
    ) -> None:
        self.harvesters = harvesters
        self.evaluator = evaluator
        self.store = store
        self.ranking = ranking or TopicRankingService()
        self.archive = archive
        self.similarity = similarity
        self.topic_novelty_threshold = topic_novelty_threshold
        self.novelty = NoveltyPolicy()
        self.reference_library = reference_library
        self.source_strategy = source_strategy
        self.dry_run = dry_run

    def execute(
        self,
        *,
        run_id: RunId,
        niche_id: NicheId,
        niche: NicheConfig,
        platforms: list[str],
        destination: Path,
        preferred_topic: str | None = None,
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
        if self.source_strategy is not None:
            harvested.extend(
                self.source_strategy.collect(
                    niche_id=niche_id.value,
                    keywords=niche.keywords,
                    dry_run=self.dry_run,
                )
            )
        unique = self.ranking.dedupe(harvested)
        unique = self._attach_references(unique)
        ranked = self.evaluator.evaluate(
            niche_id=niche_id.value,
            candidates=unique,
            forbidden_topics=niche.forbidden_topics,
            platforms=platforms,
        )
        preferred = preferred_topic or niche.queued_topic
        ranked = self._drop_repeated_topics(ranked, keep_topic=preferred)
        ranked = self._prefer_topic(ranked, preferred)
        brief = self.ranking.assemble(
            run_id=run_id,
            niche_id=niche_id,
            ranked=ranked,
            forbidden_topics=niche.forbidden_topics,
        )
        self._select_preferred(brief, preferred_topic or niche.queued_topic)
        if niche.script.mode == "reference_story" and not brief.selected().candidate.reference_story:
            raise QualityGateFailed("Selected topic has no reference story outline.")
        self.store.save(brief, destination)
        return brief

    def _drop_repeated_topics(self, ranked: list[RankedTopic], keep_topic: str = "") -> list[RankedTopic]:
        if self.archive is None or self.similarity is None:
            return ranked
        past = self.archive.past_topics()
        kept: list[RankedTopic] = []
        needle = keep_topic.strip().lower()
        for topic in ranked:
            candidate = topic.candidate
            if needle and (
                needle in {candidate.topic_id.value, candidate.reference_id, candidate.title.lower()}
                or needle in candidate.title.lower()
            ):
                kept.append(topic)
                continue
            result = self.novelty.evaluate(
                text=topic.candidate.title,
                past_texts=past,
                threshold=self.topic_novelty_threshold,
                similarity=self.similarity,
                gate_name="topic_novelty",
            )
            if result.passed:
                kept.append(topic)
        if not kept:
            raise QualityGateFailed("No novel sourced topic remains after comparing past runs.")
        return kept

    def _attach_references(self, candidates: list[TopicCandidate]) -> list[TopicCandidate]:
        if self.reference_library is None:
            return candidates
        attached: list[TopicCandidate] = []
        for candidate in candidates:
            reference_id = candidate.reference_id or candidate.topic_id.value
            story: ReferenceStory | None = self.reference_library.load(reference_id)
            if story is None and candidate.reference_id:
                story = self.reference_library.load(candidate.reference_id)
            if story is None:
                attached.append(candidate)
                continue
            attached.append(replace(candidate, reference_id=story.topic_id, reference_story=story.as_dict()))
        return attached

    def _prefer_topic(self, ranked: list[RankedTopic], preferred_topic: str) -> list[RankedTopic]:
        if not preferred_topic:
            return ranked
        needle = preferred_topic.strip().lower()
        chosen = [
            topic
            for topic in ranked
            if needle in {topic.candidate.topic_id.value, topic.candidate.reference_id, topic.candidate.title.lower()}
            or needle in topic.candidate.title.lower()
        ]
        if not chosen:
            raise QualityGateFailed(f"No sourced topic matched '{preferred_topic}'.")
        rest = [topic for topic in ranked if topic not in chosen]
        return chosen + rest

    def _select_preferred(self, brief: ResearchBrief, preferred_topic: str) -> None:
        if not preferred_topic:
            return
        needle = preferred_topic.strip().lower()
        for topic in brief.topics:
            candidate = topic.candidate
            if needle in {candidate.topic_id.value, candidate.reference_id, candidate.title.lower()} or (
                needle in candidate.title.lower()
            ):
                brief.selected_topic_id = candidate.topic_id
                return
        raise QualityGateFailed(f"No sourced topic matched '{preferred_topic}'.")
