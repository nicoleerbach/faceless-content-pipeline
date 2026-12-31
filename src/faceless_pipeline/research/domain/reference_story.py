from __future__ import annotations

from dataclasses import dataclass

from faceless_pipeline.shared_kernel.errors import InvariantViolation


@dataclass(frozen=True, slots=True)
class ReferenceBeat:
    beat_id: str
    order: int
    summary: str
    facts: tuple[str, ...] = ()
    lines: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.beat_id.strip():
            raise InvariantViolation("Reference beat needs an id")
        if self.order < 1:
            raise InvariantViolation("Reference beat order starts at 1")
        if not self.summary.strip():
            raise InvariantViolation("Reference beat needs a summary")


@dataclass(frozen=True, slots=True)
class ReferenceStory:
    """Ordered story beats extracted from a reference outline."""

    topic_id: str
    title: str
    source_url: str
    beats: tuple[ReferenceBeat, ...]

    def __post_init__(self) -> None:
        if not self.topic_id.strip() or not self.source_url.strip():
            raise InvariantViolation("Reference story needs a topic id and source URL")
        if len(self.beats) < 2:
            raise InvariantViolation("Reference story needs at least two ordered beats")
        orders = [beat.order for beat in self.beats]
        if orders != list(range(1, len(orders) + 1)):
            raise InvariantViolation("Reference beats must be stored in contiguous order")

    def corpus(self) -> str:
        parts = [self.title]
        for beat in self.beats:
            parts.append(beat.summary)
            parts.extend(beat.facts)
        return " ".join(parts)

    def as_dict(self) -> dict:
        return {
            "topic_id": self.topic_id,
            "title": self.title,
            "source_url": self.source_url,
            "beats": [
                {
                    "id": beat.beat_id,
                    "order": beat.order,
                    "summary": beat.summary,
                    "facts": list(beat.facts),
                    "lines": list(beat.lines),
                }
                for beat in self.beats
            ],
        }


def reference_story_from_payload(payload: dict) -> ReferenceStory:
    beats = tuple(
        ReferenceBeat(
            beat_id=str(item["id"]),
            order=int(item["order"]),
            summary=str(item["summary"]).strip(),
            facts=tuple(str(fact) for fact in item.get("facts") or []),
            lines=tuple(str(line) for line in item.get("lines") or []),
        )
        for item in payload.get("beats") or []
    )
    return ReferenceStory(
        topic_id=str(payload["topic_id"]),
        title=str(payload.get("title") or payload["topic_id"]),
        source_url=str(payload["source_url"]),
        beats=beats,
    )
