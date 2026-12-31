"""Anti-corruption: map niche config and harvester output into research domain types."""

from __future__ import annotations

import re

from faceless_pipeline.config.schemas import NicheConfig, SeedTopic
from faceless_pipeline.quality.domain.model import SourceCitation
from faceless_pipeline.research.domain.model import TopicCandidate
from faceless_pipeline.shared_kernel.identity import TopicId


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "topic"


def candidate_from_seed(seed: SeedTopic) -> TopicCandidate:
    return TopicCandidate(
        topic_id=TopicId(slugify(seed.title)),
        title=seed.title,
        hook=seed.hook,
        keywords=tuple(seed.keywords),
        source="seed",
        materials=tuple(seed.materials),
        process_steps=tuple(seed.process_steps),
        reference_id=seed.reference_id,
        sources=tuple(
            SourceCitation(
                source_id=source.source_id,
                title=source.title,
                url=source.url,
                publisher=source.publisher,
                snippet=source.snippet,
            )
            for source in seed.sources
        ),
    )


def candidates_from_niche(niche: NicheConfig) -> list[TopicCandidate]:
    return [candidate_from_seed(seed) for seed in niche.seed_topics]
