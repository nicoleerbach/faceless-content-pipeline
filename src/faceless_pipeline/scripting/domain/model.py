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
    visual_prompt: str = ""
    shot_kind: str = "object"
    background: str = ""
    hero_object: str = ""
    context_prompt: str = ""
    graphic: str = "none"
    impact_word: str = ""
    motion: str = "pop"
    text_chunks: tuple[str, ...] = ()
    counter_value: int | None = None
    layout: str = ""
    reference_beat_id: str = ""
    reference_order: int = 0

    def __post_init__(self) -> None:
        allowed = {
            "hook",
            "body",
            "cta",
            "setup",
            "question",
            "epiphany",
            "resolution",
            "loop",
            "title_card",
            "opening",
            "materials",
            "process",
            "surprise",
            "in_use",
        }
        if self.role not in allowed:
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
    script_mode: str = "explainer"
    loop_line: str = ""

    def spoken_text(self) -> str:
        return " ".join(beat.text.strip() for beat in self.beats)

    def word_count(self) -> int:
        return len(self.spoken_text().split())

    def visual_queries(self) -> list[str]:
        return [beat.visual_query for beat in self.beats if beat.visual_query.strip()]

    def ensure_structure(self) -> None:
        roles = [beat.role for beat in self.beats]
        if self.script_mode == "reference_story":
            if not self.beats or self.beats[0].role != "opening":
                raise InvariantViolation("Reference story must open with an opening line")
            if self.beats[-1].role != "loop":
                raise InvariantViolation("Reference story must end with the loop line")
            previous = 0
            for beat in self.beats:
                if not beat.reference_beat_id:
                    raise InvariantViolation(f"Reference beat is unmapped: {beat.text}")
                if beat.reference_order < previous:
                    raise InvariantViolation("Reference story beats left the source order")
                previous = beat.reference_order
                words = beat.text.split()
                if not 3 <= len(words) <= 14:
                    raise InvariantViolation(f"Reference line must be 3-14 words: {beat.text}")
            return
        if self.script_mode == "cinematic_made":
            roles = [beat.role for beat in self.beats]
            process_count = roles.count("process")
            if self.beats[0].role != "opening":
                raise InvariantViolation("Made story must open with a striking opening line")
            if self.beats[-1].role != "loop":
                raise InvariantViolation("Made story must end with the loop line")
            if "materials" not in roles or "surprise" not in roles or "in_use" not in roles:
                raise InvariantViolation("Made story needs materials, a surprise fact, and the object in use")
            if not 3 <= process_count <= 5:
                raise InvariantViolation("Made story needs 3 to 5 process steps")
            for beat in self.beats:
                words = beat.text.split()
                if beat.role != "title_card" and not 3 <= len(words) <= 8:
                    raise InvariantViolation(f"Cinematic line must be 3-8 words: {beat.text}")
            return
        if self.script_mode == "cinematic_story":
            required = {"setup", "question", "epiphany", "resolution", "loop"}
            missing = required - set(roles)
            if missing:
                raise InvariantViolation(f"Cinematic story is missing beats: {', '.join(sorted(missing))}")
            if self.beats[0].role != "setup":
                raise InvariantViolation("Cinematic story must open with the setup")
            if self.beats[-1].role != "loop":
                raise InvariantViolation("Cinematic story must end with the loop line")
            for beat in self.beats:
                words = beat.text.split()
                if beat.role != "title_card" and not 3 <= len(words) <= 8:
                    raise InvariantViolation(f"Cinematic line must be 3-8 words: {beat.text}")
            return
        if "hook" not in roles or "cta" not in roles:
            raise InvariantViolation("Script must include a hook beat and a CTA beat")
        if self.beats[0].role != "hook":
            raise InvariantViolation("Script must open with the hook")
