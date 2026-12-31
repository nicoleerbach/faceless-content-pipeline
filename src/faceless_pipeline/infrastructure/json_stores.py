from __future__ import annotations

import json
from pathlib import Path

from faceless_pipeline.analytics.domain.model import RunLedgerEntry
from faceless_pipeline.quality.domain.model import SourceCitation
from faceless_pipeline.research.domain.model import (
    RankedTopic,
    ResearchBrief,
    TopicCandidate,
    TopicScore,
)
from faceless_pipeline.scripting.domain.model import PlatformScript, ScriptBeat
from faceless_pipeline.shared_kernel.identity import NicheId, PlatformId, RunId, TopicId
from faceless_pipeline.shared_kernel.media import Duration


class JsonResearchBriefStore:
    def save(self, brief: ResearchBrief, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "run_id": brief.run_id.value,
            "niche_id": brief.niche_id.value,
            "selected_topic_id": brief.selected_topic_id.value if brief.selected_topic_id else None,
            "topics": [
                {
                    "topic_id": topic.candidate.topic_id.value,
                    "title": topic.candidate.title,
                    "hook": topic.candidate.hook,
                    "keywords": list(topic.candidate.keywords),
                    "source": topic.candidate.source,
                    "score": topic.overall,
                    "rationale": topic.rationale,
                    "safety_ok": topic.safety_ok,
                    "materials": list(topic.candidate.materials),
                    "process_steps": list(topic.candidate.process_steps),
                    "reference_id": topic.candidate.reference_id,
                    "reference_story": topic.candidate.reference_story,
                    "sources": [
                        {
                            "source_id": source.source_id,
                            "title": source.title,
                            "url": source.url,
                            "publisher": source.publisher,
                            "snippet": source.snippet,
                        }
                        for source in topic.candidate.sources
                    ],
                }
                for topic in brief.topics
            ],
        }
        destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return destination

    def load(self, source: Path) -> ResearchBrief:
        payload = json.loads(source.read_text(encoding="utf-8"))
        brief = ResearchBrief(
            run_id=RunId(payload["run_id"]),
            niche_id=NicheId(payload["niche_id"]),
        )
        ranked = []
        for item in payload["topics"]:
            candidate = TopicCandidate(
                topic_id=TopicId(item["topic_id"]),
                title=item["title"],
                hook=item["hook"],
                keywords=tuple(item.get("keywords") or []),
                source=item.get("source", "unknown"),
                materials=tuple(item.get("materials") or []),
                process_steps=tuple(item.get("process_steps") or []),
                reference_id=str(item.get("reference_id") or ""),
                reference_story=item.get("reference_story"),
                sources=tuple(
                    SourceCitation(
                        source_id=source["source_id"],
                        title=source["title"],
                        url=source["url"],
                        publisher=source.get("publisher", ""),
                        snippet=source["snippet"],
                    )
                    for source in item.get("sources") or []
                ),
            )
            score = TopicScore(novelty=0.5, niche_fit=0.5, hook_strength=0.5, safety=1.0)
            ranked.append(
                RankedTopic(
                    candidate=candidate,
                    score=score,
                    overall=float(item["score"]),
                    rationale=item.get("rationale", ""),
                    safety_ok=bool(item.get("safety_ok", True)),
                )
            )
        brief.replace_rankings(ranked)
        if payload.get("selected_topic_id"):
            brief.selected_topic_id = TopicId(payload["selected_topic_id"])
        return brief


class JsonPlatformScriptStore:
    def save(self, script: PlatformScript, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "platform_id": script.platform_id.value,
            "topic_id": script.topic_id.value,
            "title": script.title,
            "hook": script.hook,
            "cta": script.cta,
            "description": script.description,
            "hashtags": script.hashtags,
            "target_duration_sec": script.target_duration.seconds if script.target_duration else None,
            "word_count": script.word_count(),
            "sources": script.sources,
            "script_mode": script.script_mode,
            "loop_line": script.loop_line,
            "beats": [
                {
                    "role": beat.role,
                    "text": beat.text,
                    "visual_query": beat.visual_query,
                    "source_ids": list(beat.source_ids),
                    "claim": beat.claim or beat.text,
                    "visual_prompt": beat.visual_prompt,
                    "shot_kind": beat.shot_kind,
                    "background": beat.background,
                    "hero_object": beat.hero_object,
                    "context_prompt": beat.context_prompt,
                    "graphic": beat.graphic,
                    "impact_word": beat.impact_word,
                    "motion": beat.motion,
                    "text_chunks": list(beat.text_chunks),
                    "counter_value": beat.counter_value,
                    "layout": beat.layout,
                    "reference_beat_id": beat.reference_beat_id,
                    "reference_order": beat.reference_order,
                }
                for beat in script.beats
            ],
        }
        destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return destination

    def load(self, source: Path) -> PlatformScript:
        payload = json.loads(source.read_text(encoding="utf-8"))
        duration = payload.get("target_duration_sec")
        return PlatformScript(
            platform_id=PlatformId(payload["platform_id"]),
            topic_id=TopicId(payload["topic_id"]),
            title=payload["title"],
            hook=payload["hook"],
            beats=[
                ScriptBeat(
                    role=beat["role"],
                    text=beat["text"],
                    visual_query=beat["visual_query"],
                    source_ids=tuple(beat.get("source_ids") or []),
                    claim=beat.get("claim") or beat["text"],
                    visual_prompt=beat.get("visual_prompt") or "",
                    shot_kind=beat.get("shot_kind") or "object",
                    background=beat.get("background") or "",
                    hero_object=beat.get("hero_object") or "",
                    context_prompt=beat.get("context_prompt") or "",
                    graphic=beat.get("graphic") or "none",
                    impact_word=beat.get("impact_word") or "",
                    motion=beat.get("motion") or "pop",
                    text_chunks=tuple(beat.get("text_chunks") or []),
                    counter_value=beat.get("counter_value"),
                    layout=beat.get("layout") or "",
                    reference_beat_id=beat.get("reference_beat_id") or "",
                    reference_order=int(beat.get("reference_order") or 0),
                )
                for beat in payload["beats"]
            ],
            sources=list(payload.get("sources") or []),
            script_mode=payload.get("script_mode") or "explainer",
            loop_line=payload.get("loop_line") or "",
            cta=payload.get("cta", ""),
            description=payload.get("description", ""),
            hashtags=list(payload.get("hashtags") or []),
            target_duration=Duration(float(duration)) if duration else None,
        )


class JsonlRunLedger:
    def __init__(self, path: Path) -> None:
        self.path = path

    def append(self, entry: RunLedgerEntry) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry.__dict__) + "\n")

    def recent(self, limit: int = 50) -> list[RunLedgerEntry]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        entries = []
        for line in lines:
            if not line.strip():
                continue
            payload = json.loads(line)
            entries.append(
                RunLedgerEntry(
                    run_id=payload["run_id"],
                    niche=payload["niche"],
                    platforms=payload["platforms"],
                    topic_title=payload.get("topic_title", ""),
                    status=payload.get("status", ""),
                    dry_run=bool(payload.get("dry_run", True)),
                    video_paths=payload.get("video_paths") or {},
                    publish_urls=payload.get("publish_urls") or {},
                    reused_clips=int(payload.get("reused_clips") or 0),
                    generated_clips=int(payload.get("generated_clips") or 0),
                    recorded_at=payload.get("recorded_at") or "",
                    script_text=payload.get("script_text", ""),
                    sources=payload.get("sources") or [],
                    gate_results=payload.get("gate_results") or [],
                )
            )
        return entries[-limit:]
