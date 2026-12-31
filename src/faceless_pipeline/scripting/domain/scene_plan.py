from __future__ import annotations

from dataclasses import replace

from faceless_pipeline.scripting.domain.model import PlatformScript, ScriptBeat

BACKGROUNDS = ("white", "accent", "black")
GRAPHICS = ("none", "circle", "grid", "counter")
MOTIONS = ("drop", "rise", "slide", "pop")
STOPWORDS = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "this", "that"}


class ScenePlanService:
    """Fill any missing motion-graphics scene fields on a cinematic script."""

    def complete(self, script: PlatformScript, hero_object: str) -> PlatformScript:
        if script.script_mode not in {"cinematic_made", "cinematic_story"}:
            return script
        planned = []
        for index, beat in enumerate(script.beats):
            planned.append(self._complete_beat(beat, index, hero_object))
        script.beats = planned
        return script

    def _complete_beat(self, beat: ScriptBeat, index: int, hero_object: str) -> ScriptBeat:
        words = beat.text.split()
        impact = beat.impact_word or _impact_word(words)
        chunks = beat.text_chunks or tuple(_chunks(words))
        background = beat.background if beat.background in BACKGROUNDS else BACKGROUNDS[index % 3]
        graphic = beat.graphic if beat.graphic in GRAPHICS else "none"
        motion = beat.motion if beat.motion in MOTIONS else "pop"
        return replace(
            beat,
            background=background,
            hero_object=beat.hero_object or hero_object,
            context_prompt=beat.context_prompt or beat.visual_prompt or beat.visual_query,
            graphic=graphic,
            impact_word=impact,
            motion=motion,
            text_chunks=chunks,
        )


def _impact_word(words: list[str]) -> str:
    ranked = []
    for word in words:
        token = "".join(char for char in word if char.isalnum())
        if token and token.lower() not in STOPWORDS:
            ranked.append(token)
    return ranked[-1] if ranked else (words[-1] if words else "")


def _chunks(words: list[str]) -> list[str]:
    if len(words) <= 3:
        return [" ".join(words)]
    mid = max(1, len(words) // 2)
    return [" ".join(words[:mid]), " ".join(words[mid:])]
