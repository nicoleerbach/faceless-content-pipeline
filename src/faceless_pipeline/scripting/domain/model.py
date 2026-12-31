from __future__ import annotations

from dataclasses import dataclass, field

from faceless_pipeline.shared_kernel.errors import InvariantViolation
from faceless_pipeline.shared_kernel.identity import PlatformId, TopicId
from faceless_pipeline.shared_kernel.media import Duration


@dataclass(frozen=True, slots=True)
class WordBudget:
    target_words: int
    max_words: int

    def __post_init__(self) -> None:
        if self.target_words <= 0 or self.max_words < self.target_words:
            raise InvariantViolation("Word budget is invalid")

    @classmethod
    def from_duration(cls, duration: Duration, words_per_minute: int = 150) -> WordBudget:
        target = max(12, int(duration.seconds * words_per_minute / 60))
        return cls(target_words=target, max_words=int(target * 1.25))


@dataclass(frozen=True, slots=True)
class ScriptBeat:
    role: str
    text: str
    visual_query: str
    source_ids: tuple[str, ...] = ()
    claim: str = ""

    def __post_init__(self) -> None:
        if self.role not in {"hook", "body", "cta"}:
            raise InvariantViolation(f"Unknown beat role: {self.role}")
        if not self.text.strip():
            raise InvariantViolation("Beat text cannot be empty")


@dataclass
class PlatformScript:
    """Aggregate: one platform-aware spoken script."""

    platform_id: PlatformId
    topic_id: TopicId
    title: str
    hook: str
    beats: list[ScriptBeat] = field(default_factory=list)
    cta: str = ""
    description: str = ""
    hashtags: list[str] = field(default_factory=list)
    target_duration: Duration | None = None
    sources: list[dict] = field(default_factory=list)

    def spoken_text(self) -> str:
        return " ".join(beat.text.strip() for beat in self.beats)

    def word_count(self) -> int:
        return len(self.spoken_text().split())

    def visual_queries(self) -> list[str]:
        return [beat.visual_query for beat in self.beats if beat.visual_query.strip()]

    def ensure_structure(self) -> None:
        roles = [beat.role for beat in self.beats]
        if "hook" not in roles or "cta" not in roles:
            raise InvariantViolation("Script must include a hook beat and a CTA beat")
        if self.beats[0].role != "hook":
            raise InvariantViolation("Script must open with the hook")
