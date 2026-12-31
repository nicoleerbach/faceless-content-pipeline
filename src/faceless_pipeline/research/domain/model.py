from __future__ import annotations

from dataclasses import dataclass, field

from faceless_pipeline.quality.domain.model import SourceCitation
from faceless_pipeline.shared_kernel.errors import InvariantViolation
from faceless_pipeline.shared_kernel.identity import NicheId, RunId, TopicId


@dataclass(frozen=True, slots=True)
class TopicScore:
    novelty: float
    niche_fit: float
    hook_strength: float
    safety: float

    def weighted(self, weights: dict[str, float]) -> float:
        return (
            self.novelty * weights["novelty"]
            + self.niche_fit * weights["niche_fit"]
            + self.hook_strength * weights["hook_strength"]
            + self.safety * weights["safety"]
        )


@dataclass(frozen=True, slots=True)
class TopicCandidate:
    topic_id: TopicId
    title: str
    hook: str
    keywords: tuple[str, ...]
    source: str
    notes: str = ""
    sources: tuple[SourceCitation, ...] = ()
    materials: tuple[str, ...] = ()
    process_steps: tuple[str, ...] = ()
    reference_id: str = ""
    reference_story: dict | None = None

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise InvariantViolation("Topic title cannot be empty")
        if not self.hook.strip():
            raise InvariantViolation("Topic hook cannot be empty")


@dataclass(frozen=True, slots=True)
class RankedTopic:
    candidate: TopicCandidate
    score: TopicScore
    overall: float
    rationale: str
    safety_ok: bool


@dataclass
class ResearchBrief:
    """Aggregate: the ranked topic set chosen for one pipeline run."""

    run_id: RunId
    niche_id: NicheId
    topics: list[RankedTopic] = field(default_factory=list)
    selected_topic_id: TopicId | None = None

    def replace_rankings(self, topics: list[RankedTopic]) -> None:
        safe = [topic for topic in topics if topic.safety_ok]
        if not safe:
            raise InvariantViolation("Research brief needs at least one safe topic")
        self.topics = sorted(safe, key=lambda item: item.overall, reverse=True)
        self.selected_topic_id = self.topics[0].candidate.topic_id
        if not self.topics[0].candidate.sources:
            raise InvariantViolation("Selected topic must record at least one source")

    def selected(self) -> RankedTopic:
        if not self.topics or self.selected_topic_id is None:
            raise InvariantViolation("Research brief has no selected topic")
        for topic in self.topics:
            if topic.candidate.topic_id == self.selected_topic_id:
                return topic
        raise InvariantViolation("Selected topic is missing from the brief")
