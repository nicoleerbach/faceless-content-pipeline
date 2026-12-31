from __future__ import annotations

from dataclasses import replace

from faceless_pipeline.scripting.domain.model import ScriptBeat
from faceless_pipeline.shared_kernel.errors import InvariantViolation

ALLOWED_ROLES = frozenset(
    {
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
)

ROLE_SYNONYMS = {
    "beat": "process",
    "beats": "process",
    "step": "process",
    "steps": "process",
    "stage": "process",
    "process_step": "process",
    "manufacturing": "process",
    "intro": "opening",
    "introduction": "opening",
    "open": "opening",
    "start": "opening",
    "hook_line": "opening",
    "end": "loop",
    "ending": "loop",
    "close": "loop",
    "closing": "loop",
    "outro": "loop",
    "callback": "loop",
    "material": "materials",
    "surprise_fact": "surprise",
    "inuse": "in_use",
    "in-use": "in_use",
    "title": "title_card",
    "titlecard": "title_card",
    "title-card": "title_card",
}

MODE_ROLE_MAP = {
    "reference_story": {
        "hook": "opening",
        "body": "process",
        "cta": "loop",
        "setup": "opening",
        "question": "process",
        "resolution": "loop",
    },
    "cinematic_made": {
        "hook": "opening",
        "body": "process",
        "cta": "loop",
        "setup": "opening",
    },
    "explainer": {
        "opening": "hook",
        "process": "body",
        "loop": "cta",
        "setup": "hook",
    },
    "cinematic_story": {
        "opening": "setup",
        "hook": "setup",
        "body": "question",
        "process": "question",
        "cta": "loop",
    },
}


def normalize_beat_role(role: object, *, script_mode: str, index: int, total: int) -> str:
    raw = str(role or "").strip().lower().replace(" ", "_")
    mapped = ROLE_SYNONYMS.get(raw, raw)
    mapped = MODE_ROLE_MAP.get(script_mode, {}).get(mapped, mapped)
    if mapped in ALLOWED_ROLES:
        return mapped
    if not raw:
        return _fallback_role(script_mode, index, total)
    # Unknown labels with usable narration are kept in the story as a middle beat.
    return _fallback_role(script_mode, index, total)


def repair_script_roles(beats: list[ScriptBeat], *, script_mode: str) -> list[ScriptBeat]:
    if not beats:
        raise InvariantViolation("Script output has no usable beats.")
    repaired = list(beats)
    if script_mode in {"reference_story", "cinematic_made"}:
        repaired[0] = replace(repaired[0], role="opening")
        repaired[-1] = replace(repaired[-1], role="loop")
    elif script_mode == "cinematic_story":
        repaired[0] = replace(repaired[0], role="setup")
        repaired[-1] = replace(repaired[-1], role="loop")
    elif script_mode == "explainer":
        repaired[0] = replace(repaired[0], role="hook")
        if repaired[-1].role != "cta":
            repaired[-1] = replace(repaired[-1], role="cta")
    return repaired


def _fallback_role(script_mode: str, index: int, total: int) -> str:
    if script_mode in {"reference_story", "cinematic_made"}:
        if index == 0:
            return "opening"
        if index == total - 1:
            return "loop"
        return "process"
    if script_mode == "cinematic_story":
        if index == 0:
            return "setup"
        if index == total - 1:
            return "loop"
        return "question"
    if index == 0:
        return "hook"
    if index == total - 1:
        return "cta"
    return "body"
