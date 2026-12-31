"""Anti-corruption: research brief artifacts become scripting inputs."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ScriptingTopic:
    topic_id: str
    title: str
    hook: str
    keywords: list[str]
    sources: list[dict]
    materials: list[str]
    process_steps: list[str]
    reference_story: dict | None = None


def topic_from_brief_payload(payload: dict) -> ScriptingTopic:
    selected_id = payload["selected_topic_id"]
    for topic in payload["topics"]:
        if topic["topic_id"] == selected_id:
            return ScriptingTopic(
                topic_id=topic["topic_id"],
                title=topic["title"],
                hook=topic["hook"],
                keywords=list(topic.get("keywords") or []),
                sources=list(topic.get("sources") or []),
                materials=list(topic.get("materials") or []),
                process_steps=list(topic.get("process_steps") or []),
                reference_story=topic.get("reference_story"),
            )
    raise ValueError("Selected topic is missing from the research brief")
