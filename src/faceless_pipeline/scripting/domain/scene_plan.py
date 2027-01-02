from __future__ import annotations

from dataclasses import replace

from faceless_pipeline.scripting.domain.model import PlatformScript, ScriptBeat

BACKGROUNDS = ("white", "accent", "black")
GRAPHICS = ("none", "circle", "grid", "counter")
MOTIONS = ("drop", "rise", "slide", "pop")
LAYOUTS = (
    "hero_circle",
    "drop_through",
    "closeup",
    "grid",
    "exploded",
    "counter",
    "split",
    "context_hero",
    "text_card",
)
ROLE_LAYOUTS = {
    "opening": ("drop_through", "context_hero", "hero_circle"),
    "materials": ("exploded", "split", "context_hero"),
    "process": ("closeup", "hero_circle", "context_hero", "drop_through"),
    "surprise": ("counter", "text_card", "closeup"),
    "in_use": ("grid", "hero_circle", "split"),
    "loop": ("hero_circle", "drop_through", "context_hero"),
    "setup": ("context_hero", "drop_through"),
    "question": ("text_card", "hero_circle"),
    "epiphany": ("counter", "closeup"),
    "resolution": ("grid", "split"),
}
STOPWORDS = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "this", "that"}


class ScenePlanService:
    """Fill scene fields and keep consecutive layouts distinct."""

    def complete(
        self,
        script: PlatformScript,
        hero_object: str,
        layouts: tuple[str, ...] | list[str] | None = None,
        motions: tuple[str, ...] | list[str] | None = None,
    ) -> PlatformScript:
        if script.script_mode not in {"cinematic_made", "cinematic_story", "reference_story"}:
            return script
        layout_library = tuple(layouts or LAYOUTS)
        motion_library = tuple(motions or MOTIONS)
        planned: list[ScriptBeat] = []
        previous_layout = ""
        previous_background = ""
        for index, beat in enumerate(script.beats):
            planned_beat = self._complete_beat(
                beat,
                index,
                hero_object,
                previous_layout=previous_layout,
                previous_background=previous_background,
                layouts=layout_library,
                motions=motion_library,
            )
            planned.append(planned_beat)
            previous_layout = planned_beat.layout
            previous_background = planned_beat.background
        script.beats = planned
        return script

    def _complete_beat(
        self,
        beat: ScriptBeat,
        index: int,
        hero_object: str,
        *,
        previous_layout: str,
        previous_background: str,
        layouts: tuple[str, ...],
        motions: tuple[str, ...],
    ) -> ScriptBeat:
        words = beat.text.split()
        impact = beat.impact_word or _impact_word(words)
        chunks = beat.text_chunks or tuple(_chunks(words))
        layout = _pick_layout(beat, index, previous_layout, layouts)
        background = beat.background if beat.background in BACKGROUNDS else BACKGROUNDS[index % 3]
        if background == previous_background:
            background = BACKGROUNDS[(BACKGROUNDS.index(background) + 1) % 3]
        graphic = _graphic_for_layout(layout, beat.graphic)
        motion = beat.motion if beat.motion in motions else motions[0]
        if layout == "drop_through":
            motion = "drop"
        return replace(
            beat,
            background=background,
            hero_object=beat.hero_object or hero_object,
            context_prompt=beat.context_prompt or beat.visual_prompt or beat.visual_query,
            graphic=graphic,
            impact_word=impact,
            motion=motion,
            text_chunks=chunks,
            layout=layout,
        )


def _pick_layout(beat: ScriptBeat, index: int, previous_layout: str, layouts: tuple[str, ...]) -> str:
    preferred = []
    if beat.layout in layouts:
        preferred.append(beat.layout)
    else:
        meant = suggest_layout(beat.text, layouts, previous_layout)
        if meant:
            preferred.append(meant)
    preferred.extend(layout for layout in ROLE_LAYOUTS.get(beat.role, layouts) if layout in layouts)
    preferred.extend(layouts)
    for layout in preferred:
        if layout != previous_layout:
            return layout
    return layouts[index % len(layouts)]


def _graphic_for_layout(layout: str, current: str) -> str:
    mapping = {
        "hero_circle": "circle",
        "grid": "grid",
        "counter": "counter",
    }
    if layout in mapping:
        return mapping[layout]
    if current in GRAPHICS and layout not in {"grid", "counter", "hero_circle"}:
        return "none" if layout != "hero_circle" else "circle"
    return "none"


def _impact_word(words: list[str]) -> str:
    ranked = []
    for word in words:
        token = "".join(char for char in word if char.isalnum())
        if token and token.lower() not in STOPWORDS:
            ranked.append(token)
    return ranked[-1] if ranked else (words[-1] if words else "")


def _chunks(words: list[str]) -> list[str]:
    chunks = []
    for index in range(0, len(words), 3):
        chunks.append(" ".join(words[index : index + 3]))
    return chunks


# Style pack scene recipes matched to what a line says, used when the script
# did not pick a valid one. Only recipes present in the style's layout list
# are ever returned.
MEANING_LAYOUTS = (
    (("hundreds", "thousands", "millions", "a day", "every year", "per day", "a year"), "tile_grid"),
    (("day", "days", "week", "weeks", "month"), "day_row"),
    (("hour", "hours", "minute", "minutes", "dries", "dry", "wait"), "tick_ring"),
    (("layer", "layers", "wound", "wind", "winds", "wrapped", "wool", "yarn"), "layers"),
    (("stamp", "stamped", "official", "approved", "certified", "standard", "standards"), "stamp"),
    (("hand", "hands", "needle", "needles", "sewn", "sew", "stitch", "stitches", "sewers"), "accent_disc"),
    (("bath", "poured", "dumped", "batch", "drum"), "rain_pile"),
)


def suggest_layout(text: str, layouts: tuple[str, ...], previous: str = "") -> str:
    import re

    lowered = text.lower()
    for words, layout in MEANING_LAYOUTS:
        if layout in layouts and layout != previous:
            if any(re.search(rf"\b{re.escape(word)}\b", lowered) for word in words):
                return layout
    if any(char.isdigit() for char in text) and "count_up" in layouts and previous != "count_up":
        return "count_up"
    return ""
