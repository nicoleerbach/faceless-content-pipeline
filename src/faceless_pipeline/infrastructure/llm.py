from __future__ import annotations

import json
import os
from typing import Any

import httpx

from faceless_pipeline.quality.domain.model import SourceCitation
from faceless_pipeline.research.application.acl import slugify
from faceless_pipeline.research.domain.model import RankedTopic, TopicCandidate, TopicScore
from faceless_pipeline.scripting.domain.model import PlatformScript, ScriptBeat, WordBudget
from faceless_pipeline.scripting.domain.reference_mapping import (
    beat_catalog,
    extract_reference_beat_id,
    extract_reference_order,
    map_reference_beats,
)
from faceless_pipeline.scripting.domain.roles import normalize_beat_role, repair_script_roles
from faceless_pipeline.shared_kernel.errors import QualityGateFailed
from faceless_pipeline.shared_kernel.identity import PlatformId, TopicId
from faceless_pipeline.shared_kernel.media import Duration


class MockTopicEvaluator:
    def evaluate(
        self,
        *,
        niche_id: str,
        candidates: list[TopicCandidate],
        forbidden_topics: list[str],
        platforms: list[str],
    ) -> list[RankedTopic]:
        ranked: list[RankedTopic] = []
        forbidden = {item.lower() for item in forbidden_topics}
        for index, candidate in enumerate(candidates):
            haystack = f"{candidate.title} {candidate.hook}".lower()
            safety_ok = not any(term in haystack for term in forbidden)
            novelty = max(0.4, 0.9 - index * 0.05)
            score = TopicScore(novelty=novelty, niche_fit=0.85, hook_strength=0.8, safety=1.0 if safety_ok else 0.0)
            ranked.append(
                RankedTopic(
                    candidate=candidate,
                    score=score,
                    overall=score.weighted(
                        {"novelty": 0.35, "niche_fit": 0.35, "hook_strength": 0.20, "safety": 0.10}
                    ),
                    rationale=f"Dry-run ranking for {niche_id} on {', '.join(platforms)}.",
                    safety_ok=safety_ok,
                )
            )
        return ranked


class MockScriptComposer:
    def compose(
        self,
        *,
        niche_id: str,
        tone: str,
        cta: str,
        topic_title: str,
        topic_hook: str,
        keywords: list[str],
        platform_id: str,
        target_length_sec: float,
        max_length_sec: float,
        monetization_notes: str,
        content_notes: str,
        word_budget: WordBudget,
        prompt_template: str,
        sources: list[dict],
        unsupported_claims: list[str] | None = None,
        script_mode: str = "explainer",
        art_direction: str = "",
        reference_story: dict | None = None,
    ) -> PlatformScript:
        if script_mode == "reference_story":
            return ReferenceStoryComposer().compose(
                topic_title=topic_title,
                topic_hook=topic_hook,
                keywords=keywords,
                platform_id=platform_id,
                target_length_sec=target_length_sec,
                cta=cta,
                art_direction=art_direction,
                reference_story=reference_story or {},
            )
        if script_mode == "cinematic_made":
            return MockMadeComposer().compose(
                niche_id=niche_id,
                tone=tone,
                cta=cta,
                topic_title=topic_title,
                topic_hook=topic_hook,
                keywords=keywords,
                platform_id=platform_id,
                target_length_sec=target_length_sec,
                max_length_sec=max_length_sec,
                monetization_notes=monetization_notes,
                content_notes=content_notes,
                word_budget=word_budget,
                prompt_template=prompt_template,
                sources=sources,
                unsupported_claims=unsupported_claims,
                script_mode=script_mode,
                art_direction=art_direction,
            )
        if script_mode == "cinematic_story":
            return MockCinematicComposer().compose(
                niche_id=niche_id,
                tone=tone,
                cta=cta,
                topic_title=topic_title,
                topic_hook=topic_hook,
                keywords=keywords,
                platform_id=platform_id,
                target_length_sec=target_length_sec,
                max_length_sec=max_length_sec,
                monetization_notes=monetization_notes,
                content_notes=content_notes,
                word_budget=word_budget,
                prompt_template=prompt_template,
                sources=sources,
                unsupported_claims=unsupported_claims,
                script_mode=script_mode,
                art_direction=art_direction,
            )
        query = keywords[0] if keywords else topic_title
        source_ids = tuple(source["source_id"] for source in sources[:1])
        raw_snippet = sources[0]["snippet"] if sources else topic_hook
        snippet = " ".join(raw_snippet.split()[:18])
        beats = [
            ScriptBeat(
                role="hook",
                text=topic_hook,
                visual_query=query,
                source_ids=source_ids,
                claim=snippet,
            ),
            ScriptBeat(
                role="body",
                text=snippet,
                visual_query=f"{query} close-up",
                source_ids=source_ids,
                claim=snippet,
            ),
            ScriptBeat(role="cta", text=cta, visual_query=f"{query} closing shot"),
        ]
        return PlatformScript(
            platform_id=PlatformId(platform_id),
            topic_id=TopicId(slugify(topic_title)),
            title=topic_title[:90],
            hook=topic_hook,
            beats=beats,
            cta=cta,
            description=f"{topic_hook} {cta}",
            hashtags=["facts", "shorts"],
            target_duration=Duration(target_length_sec),
            sources=sources,
        )


class ReferenceStoryComposer:
    """Build the script straight from the reference outline, in stored order, with no LLM.

    Dry runs use it, and so do live runs without an LLM key. A line can be a plain
    string or a mapping with ``text`` and optional ``impact_word``, ``visual_query``
    and ``layout``. A beat with ``lines: []`` is left off screen. An optional
    ``publish`` block sets the title, description and hashtags.
    """

    def compose(
        self,
        *,
        topic_title: str,
        topic_hook: str,
        keywords: list[str],
        platform_id: str,
        target_length_sec: float,
        cta: str,
        art_direction: str,
        reference_story: dict,
    ) -> PlatformScript:
        beats_payload = list(reference_story.get("beats") or [])
        if not beats_payload:
            raise ValueError("Reference story is missing ordered beats")
        query = keywords[0] if keywords else topic_title
        script_beats: list[ScriptBeat] = []
        layouts = [
            "drop_through",
            "hero_circle",
            "closeup",
            "exploded",
            "context_hero",
            "grid",
            "split",
            "counter",
            "text_card",
        ]
        backgrounds = ("white", "accent", "black")
        motions = ("drop", "rise", "slide", "pop")
        line_index = 0
        for beat in beats_payload:
            if "lines" in beat and not beat.get("lines"):
                continue  # kept in the outline for order and facts, but not shown
            entries = [_reference_line(item) for item in beat.get("lines") or []]
            entries = [entry for entry in entries if entry["text"]]
            if not entries:
                entries = [_reference_line(str(beat.get("summary") or topic_hook))]
            for entry in entries:
                line = entry["text"]
                role = "opening" if line_index == 0 else "process"
                words = line.split()
                impact = entry.get("impact_word") or words[-1].strip(".,")
                subject = entry.get("visual_query") or f"{query} {beat.get('id')}"
                digits = impact.replace(",", "")
                script_beats.append(
                    ScriptBeat(
                        role=role,
                        text=line,
                        visual_query=subject,
                        claim=str(beat.get("summary") or line),
                        visual_prompt=f"{art_direction} {subject}".strip(),
                        shot_kind="hero",
                        background=backgrounds[line_index % 3],
                        hero_object=query,
                        context_prompt=subject if entry.get("visual_query") else f"grayscale factory view of {subject}",
                        impact_word=impact,
                        motion=motions[line_index % 4],
                        text_chunks=tuple(_phrase_chunks(words)),
                        counter_value=int(digits) if digits.isdigit() else None,
                        layout=entry.get("layout") or layouts[line_index % len(layouts)],
                        reference_beat_id=str(beat["id"]),
                        reference_order=int(beat["order"]),
                    )
                )
                line_index += 1
        if script_beats:
            last = script_beats[-1]
            script_beats[-1] = ScriptBeat(
                role="loop",
                text=last.text,
                visual_query=last.visual_query,
                claim=last.claim,
                visual_prompt=last.visual_prompt,
                shot_kind=last.shot_kind,
                background=last.background,
                hero_object=last.hero_object,
                context_prompt=last.context_prompt,
                impact_word=last.impact_word,
                motion=last.motion,
                text_chunks=last.text_chunks,
                layout=last.layout,
                reference_beat_id=last.reference_beat_id,
                reference_order=last.reference_order,
            )
        opening = script_beats[0].text
        publish = dict(reference_story.get("publish") or {})
        return PlatformScript(
            platform_id=PlatformId(platform_id),
            topic_id=TopicId(slugify(topic_title)),
            title=str(publish.get("title") or topic_title)[:90],
            hook=opening,
            beats=script_beats,
            cta=cta,
            description=str(publish.get("description") or f"{topic_hook} {cta}").strip(),
            hashtags=[str(tag) for tag in publish.get("hashtags") or ["ForgedStory", "shorts"]],
            target_duration=Duration(target_length_sec),
            sources=[],
            script_mode="reference_story",
            loop_line=script_beats[-1].text,
        )


def _reference_line(item: object) -> dict[str, str]:
    if isinstance(item, dict):
        return {key: str(value).strip() for key, value in item.items() if value is not None}
    return {"text": str(item).strip()}


class MockMadeComposer:
    def compose(
        self,
        *,
        niche_id: str,
        tone: str,
        cta: str,
        topic_title: str,
        topic_hook: str,
        keywords: list[str],
        platform_id: str,
        target_length_sec: float,
        max_length_sec: float,
        monetization_notes: str,
        content_notes: str,
        word_budget: WordBudget,
        prompt_template: str,
        sources: list[dict],
        unsupported_claims: list[str] | None = None,
        script_mode: str = "cinematic_made",
        art_direction: str = "",
        reference_story: dict | None = None,
    ) -> PlatformScript:
        del reference_story
        query = keywords[0] if keywords else topic_title
        source_ids = tuple(source["source_id"] for source in sources[:1])
        snippet = sources[0]["snippet"] if sources else topic_hook
        opening = f"Watch this {query} take shape."
        if not 3 <= len(opening.split()) <= 8:
            opening = "Watch this object take shape."
        lines = [
            ("opening", opening, "white", "drop", "drop_through", None, f"{query} factory etching"),
            ("materials", "Raw materials wait ready.", "accent", "slide", "exploded", None, f"{query} raw materials"),
            ("process", "The inner core forms.", "black", "pop", "closeup", None, f"{query} core diagram"),
            ("process", "Outer layers lock tight.", "white", "rise", "context_hero", None, f"{query} winding step"),
            ("process", "The outer shell seals.", "accent", "drop", "split", None, f"{query} finishing step"),
            (
                "surprise",
                "One hidden detail changes everything.",
                "black",
                "pop",
                "counter",
                108,
                f"{query} detail diagram",
            ),
            ("in_use", "The finished object meets use.", "white", "slide", "grid", None, f"{query} in use"),
            ("loop", opening, "accent", "drop", "hero_circle", None, f"{query} opening reprise"),
        ]
        beats = []
        for role, text, background, motion, layout, counter, context in lines:
            clipped = text if 3 <= len(text.split()) <= 8 else " ".join(text.split()[:8])
            words = clipped.split()
            beats.append(
                ScriptBeat(
                    role=role,
                    text=clipped,
                    visual_query=context,
                    source_ids=source_ids,
                    claim=snippet,
                    visual_prompt=f"{art_direction} grayscale {context}".strip(),
                    shot_kind="hero",
                    background=background,
                    hero_object=query,
                    context_prompt=f"vintage grayscale etching of {context}",
                    graphic="none",
                    impact_word=words[-1].strip("."),
                    motion=motion,
                    text_chunks=tuple(_phrase_chunks(words)),
                    counter_value=counter,
                    layout=layout,
                )
            )
        return PlatformScript(
            platform_id=PlatformId(platform_id),
            topic_id=TopicId(slugify(topic_title)),
            title=topic_title[:90],
            hook=opening,
            beats=beats,
            cta=cta,
            description=f"{topic_hook} {cta}",
            hashtags=["ForgedStory", "shorts"],
            target_duration=Duration(target_length_sec),
            sources=sources,
            script_mode="cinematic_made",
            loop_line=opening,
        )


def _phrase_chunks(words: list[str]) -> list[str]:
    return [" ".join(words[index : index + 3]) for index in range(0, len(words), 3)]


class MockCinematicComposer:
    def compose(
        self,
        *,
        niche_id: str,
        tone: str,
        cta: str,
        topic_title: str,
        topic_hook: str,
        keywords: list[str],
        platform_id: str,
        target_length_sec: float,
        max_length_sec: float,
        monetization_notes: str,
        content_notes: str,
        word_budget: WordBudget,
        prompt_template: str,
        sources: list[dict],
        unsupported_claims: list[str] | None = None,
        script_mode: str = "cinematic_story",
        art_direction: str = "",
        reference_story: dict | None = None,
    ) -> PlatformScript:
        del reference_story
        query = keywords[0] if keywords else topic_title
        source_ids = tuple(source["source_id"] for source in sources[:1])
        snippet = sources[0]["snippet"] if sources else topic_hook
        opening = "Look at this ordinary object."
        lines = [
            ("setup", opening, "wide", f"{query} ordinary object on a quiet street"),
            ("setup", "People pass it every day.", "object", f"{query} close-up slow motion"),
            ("question", "Then someone asks why.", "portrait", "engineer portrait thoughtful light"),
            ("question", "Why is it shaped this way?", "object", f"{query} silver material render"),
            ("epiphany", "The answer is geometry.", "wireframe", f"{query} wireframe 3D render"),
            ("epiphany", "A square could slip through.", "motion_graphic", f"{query} diagram motion"),
            ("resolution", "A circle cannot fall in.", "object", f"{query} top-down cinematic"),
            ("resolution", "The constant width saves it.", "wide", f"{query} atmospheric wide shot"),
            ("title_card", "Constant width.", "title_card", "red title card"),
            ("loop", opening, "object", f"{query} opening reprise"),
        ]
        beats = [
            ScriptBeat(
                role=role,
                text=text,
                visual_query=visual,
                source_ids=() if role in {"question", "title_card"} else source_ids,
                claim=snippet if role not in {"question", "title_card"} else text,
                visual_prompt=f"{art_direction} {visual}".strip(),
                shot_kind=kind,
            )
            for role, text, kind, visual in lines
        ]
        return PlatformScript(
            platform_id=PlatformId(platform_id),
            topic_id=TopicId(slugify(topic_title)),
            title=topic_title[:90],
            hook=opening,
            beats=beats,
            cta=cta,
            description=f"{topic_hook} {cta}",
            hashtags=["engineering", "shorts"],
            target_duration=Duration(target_length_sec),
            sources=sources,
            script_mode="cinematic_story",
            loop_line=opening,
        )


class OpenAICompatibleClient:
    def __init__(self, api_key: str, base_url: str, model: str) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model

    def complete_json(self, prompt: str, schema: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "temperature": 0.4,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Return valid JSON only."},
                {"role": "user", "content": prompt},
            ],
        }
        if schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "script_payload", "schema": schema, "strict": False},
            }
        response = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=payload,
            timeout=60.0,
        )
        if schema is not None and response.status_code >= 400:
            payload["response_format"] = {"type": "json_object"}
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
                timeout=60.0,
            )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return _parse_json_object(content)


class LlmTopicEvaluator:
    def __init__(self, client: OpenAICompatibleClient, prompt_template: str, niche_meta: dict[str, str]) -> None:
        self.client = client
        self.prompt_template = prompt_template
        self.niche_meta = niche_meta

    def evaluate(
        self,
        *,
        niche_id: str,
        candidates: list[TopicCandidate],
        forbidden_topics: list[str],
        platforms: list[str],
    ) -> list[RankedTopic]:
        payload = [
            {
                "id": candidate.topic_id.value,
                "title": candidate.title,
                "hook": candidate.hook,
                "keywords": list(candidate.keywords),
                "source": candidate.source,
            }
            for candidate in candidates
        ]
        prompt = (
            self.prompt_template.replace("{{niche_name}}", self.niche_meta.get("name", niche_id))
            .replace("{{niche_description}}", self.niche_meta.get("description", ""))
            .replace("{{keywords}}", self.niche_meta.get("keywords", ""))
            .replace("{{forbidden_topics}}", ", ".join(forbidden_topics))
            .replace("{{platforms}}", ", ".join(platforms))
            .replace("{{candidates_json}}", json.dumps(payload))
        )
        data = self.client.complete_json(prompt)
        by_id = {candidate.topic_id.value: candidate for candidate in candidates}
        ranked: list[RankedTopic] = []
        for item in data.get("topics", []):
            topic_id = str(item.get("id") or slugify(item.get("title", "topic")))
            llm_sources = tuple(
                SourceCitation(
                    source_id=str(source.get("source_id") or "llm-source"),
                    title=str(source.get("title") or item["title"]),
                    url=str(source.get("url") or ""),
                    publisher=str(source.get("publisher") or "llm"),
                    snippet=str(source.get("snippet") or item.get("hook") or ""),
                )
                for source in item.get("sources") or []
                if source.get("url") and source.get("snippet")
            )
            existing = by_id.get(topic_id)
            if existing is None:
                candidate = TopicCandidate(
                    topic_id=TopicId(topic_id),
                    title=item["title"],
                    hook=item["hook"],
                    keywords=tuple(item.get("keywords") or []),
                    source="llm",
                    sources=llm_sources,
                )
            else:
                candidate = TopicCandidate(
                    topic_id=existing.topic_id,
                    title=existing.title,
                    hook=existing.hook,
                    keywords=existing.keywords,
                    source=existing.source,
                    notes=existing.notes,
                    sources=llm_sources or existing.sources,
                    materials=existing.materials,
                    process_steps=existing.process_steps,
                    reference_id=existing.reference_id,
                    reference_story=existing.reference_story,
                )
            overall = float(item.get("score", 0.5))
            score = TopicScore(novelty=overall, niche_fit=overall, hook_strength=overall, safety=1.0)
            ranked.append(
                RankedTopic(
                    candidate=candidate,
                    score=score,
                    overall=overall,
                    rationale=str(item.get("rationale", "")),
                    safety_ok=bool(item.get("safety_ok", True)),
                )
            )
        return ranked or MockTopicEvaluator().evaluate(
            niche_id=niche_id,
            candidates=candidates,
            forbidden_topics=forbidden_topics,
            platforms=platforms,
        )


class LlmScriptComposer:
    def __init__(self, client: OpenAICompatibleClient) -> None:
        self.client = client

    def compose(
        self,
        *,
        niche_id: str,
        tone: str,
        cta: str,
        topic_title: str,
        topic_hook: str,
        keywords: list[str],
        platform_id: str,
        target_length_sec: float,
        max_length_sec: float,
        monetization_notes: str,
        content_notes: str,
        word_budget: WordBudget,
        prompt_template: str,
        sources: list[dict],
        unsupported_claims: list[str] | None = None,
        script_mode: str = "explainer",
        art_direction: str = "",
        reference_story: dict | None = None,
    ) -> PlatformScript:
        prompt = (
            prompt_template.replace("{{niche_name}}", niche_id)
            .replace("{{art_direction}}", art_direction)
            .replace("{{tone}}", tone)
            .replace("{{topic_title}}", topic_title)
            .replace("{{topic_hook}}", topic_hook)
            .replace("{{keywords}}", ", ".join(keywords))
            .replace("{{platform}}", platform_id)
            .replace("{{target_length_sec}}", str(target_length_sec))
            .replace("{{max_length_sec}}", str(max_length_sec))
            .replace("{{cta}}", cta)
            .replace("{{monetization_notes}}", monetization_notes)
            .replace("{{content_notes}}", content_notes)
            .replace("{{sources_json}}", json.dumps(sources))
            .replace("{{unsupported_claims}}", json.dumps(unsupported_claims or []))
            .replace("{{reference_json}}", json.dumps(reference_story or {}))
            .replace("{{reference_beat_ids}}", beat_catalog(reference_story))
        )
        if script_mode == "reference_story" and "{{reference_beat_ids}}" not in prompt_template:
            catalog = beat_catalog(reference_story)
            if catalog:
                prompt = (
                    f"{prompt}\n\nRequired reference beat ids, in order:\n{catalog}\n"
                    "Return reference_beat_id on every beat using those exact ids."
                )
        data = self.client.complete_json(prompt, schema=_script_schema(script_mode, reference_story))
        raw_beats = [_coerce_beat(item) for item in list(data.get("beats") or [])]
        if not raw_beats:
            raise QualityGateFailed("Script model returned no usable beats.")
        beats = []
        for index, beat in enumerate(raw_beats):
            text = str(beat.get("text") or "").strip()
            if not text:
                continue
            beats.append(
                ScriptBeat(
                    role=normalize_beat_role(
                        beat.get("role"),
                        script_mode=script_mode,
                        index=index,
                        total=len(raw_beats),
                    ),
                    text=text,
                    visual_query=str(beat.get("visual_query") or topic_title),
                    source_ids=tuple(_as_str_list(beat.get("source_ids"))),
                    claim=str(beat.get("claim") or text),
                    visual_prompt=str(beat.get("visual_prompt") or ""),
                    shot_kind=str(beat.get("shot_kind") or "object"),
                    background=str(beat.get("background") or ""),
                    hero_object=str(beat.get("hero_object") or ""),
                    context_prompt=str(beat.get("context_prompt") or ""),
                    graphic=str(beat.get("graphic") or "none"),
                    impact_word=str(beat.get("impact_word") or ""),
                    motion=str(beat.get("motion") or "pop"),
                    text_chunks=tuple(_as_str_list(beat.get("text_chunks"))),
                    counter_value=_as_optional_int(beat.get("counter_value")),
                    layout=str(beat.get("layout") or ""),
                    reference_beat_id=extract_reference_beat_id(beat),
                    reference_order=extract_reference_order(beat),
                )
            )
        if not beats:
            raise QualityGateFailed("Script model returned beats without spoken text.")
        beats = repair_script_roles(beats, script_mode=script_mode)
        if script_mode == "reference_story":
            beats = map_reference_beats(beats, reference_story)
        title = str(data.get("title") or topic_title).strip() or topic_title
        return PlatformScript(
            platform_id=PlatformId(platform_id),
            topic_id=TopicId(slugify(topic_title)),
            title=title[:100],
            hook=str(data.get("hook") or topic_hook),
            beats=beats,
            cta=str(data.get("cta") or cta),
            description=str(data.get("description") or topic_hook),
            hashtags=_as_str_list(data.get("hashtags")),
            target_duration=Duration(target_length_sec),
            sources=sources,
            script_mode=script_mode,
            loop_line=str(data.get("loop_line") or ""),
        )


def _parse_json_object(content: str) -> dict[str, Any]:
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise QualityGateFailed("Script model returned unusable JSON.") from exc
    if not isinstance(payload, dict):
        raise QualityGateFailed("Script model returned JSON that is not an object.")
    return payload


def _as_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _as_optional_int(value: object) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_str_list(value: object) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item).strip()]
    return [str(value)]


def _coerce_beat(item: object) -> dict[str, Any]:
    if isinstance(item, dict):
        return item
    if isinstance(item, str):
        return {"text": item}
    return {"text": str(item or "")}


def _script_schema(script_mode: str, reference_story: dict | None = None) -> dict[str, Any]:
    roles = {
        "reference_story": ["opening", "process", "loop"],
        "cinematic_made": ["opening", "materials", "process", "surprise", "in_use", "loop"],
        "cinematic_story": ["setup", "question", "epiphany", "resolution", "title_card", "loop"],
        "explainer": ["hook", "body", "cta"],
    }.get(script_mode, ["hook", "body", "cta"])
    beat_properties: dict[str, Any] = {
        "role": {"type": "string", "enum": roles},
        "text": {"type": "string"},
    }
    required = ["role", "text"]
    if script_mode == "reference_story":
        beat_ids = [item["id"] for item in (reference_story or {}).get("beats") or [] if item.get("id")]
        id_schema: dict[str, Any] = {"type": "string"}
        if beat_ids:
            id_schema["enum"] = beat_ids
        beat_properties["reference_beat_id"] = id_schema
        beat_properties["reference_order"] = {"type": "integer"}
        required.append("reference_beat_id")
    return {
        "type": "object",
        "required": ["title", "hook", "beats"],
        "properties": {
            "title": {"type": "string"},
            "hook": {"type": "string"},
            "loop_line": {"type": "string"},
            "beats": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": required,
                    "properties": beat_properties,
                },
            },
        },
    }


def llm_client_from_env(default_base_url: str, default_model: str) -> OpenAICompatibleClient | None:
    api_key = os.getenv("LLM_API_KEY", "").strip()
    if not api_key:
        return None
    return OpenAICompatibleClient(
        api_key=api_key,
        base_url=os.getenv("LLM_BASE_URL", default_base_url),
        model=os.getenv("LLM_MODEL", default_model),
    )
