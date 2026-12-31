from __future__ import annotations

from dataclasses import replace

from faceless_pipeline.scripting.domain.model import ScriptBeat
from faceless_pipeline.shared_kernel.errors import QualityGateFailed

ID_KEYS = ("reference_beat_id", "beat_id", "id", "reference_id")
ORDER_KEYS = ("reference_order", "order", "beat_order")


def outline_beats(reference_story: dict | None) -> list[dict]:
    beats = []
    for item in (reference_story or {}).get("beats") or []:
        if not isinstance(item, dict):
            continue
        beat_id = str(item.get("id") or "").strip()
        if not beat_id:
            continue
        beats.append(
            {
                "id": beat_id,
                "order": _as_int(item.get("order")),
            }
        )
    return beats


def beat_catalog(reference_story: dict | None) -> str:
    lines = []
    for beat in outline_beats(reference_story):
        lines.append(f"- {beat['order']}: {beat['id']}")
    return "\n".join(lines)


def extract_reference_beat_id(payload: dict) -> str:
    for key in ID_KEYS:
        value = str(payload.get(key) or "").strip()
        if value:
            return value
    return ""


def extract_reference_order(payload: dict) -> int:
    for key in ORDER_KEYS:
        if key in payload and payload.get(key) not in (None, ""):
            return _as_int(payload.get(key))
    return 0


def map_reference_beats(
    beats: list[ScriptBeat],
    reference_story: dict | None,
) -> list[ScriptBeat]:
    """Attach outline ids without matching paraphrased narration text."""

    outline = outline_beats(reference_story)
    if not outline:
        raise QualityGateFailed("Reference story is missing ordered beat ids.")
    by_id = {_normalize_id(item["id"]): item for item in outline}
    by_order = {item["order"]: item for item in outline if item["order"] > 0}

    resolved: list[dict | None] = []
    unknown: list[str] = []
    for beat in beats:
        matched = _resolve_beat(beat, by_id, by_order)
        if beat.reference_beat_id and matched is None:
            unknown.append(beat.reference_beat_id)
        resolved.append(matched)

    if unknown and len(beats) != len(outline):
        raise QualityGateFailed(
            "Script beat ids are not in the reference outline: " + ", ".join(unknown)
        )

    if any(item is None for item in resolved):
        if len(beats) != len(outline):
            missing = [
                beat.text
                for beat, item in zip(beats, resolved, strict=True)
                if item is None
            ]
            preview = missing[0] if missing else "untitled beat"
            raise QualityGateFailed(
                "Script beats are missing reference ids and the beat count "
                f"does not match the outline: {preview}"
            )
        resolved = [
            item if item is not None else outline[index]
            for index, item in enumerate(resolved)
        ]

    mapped: list[ScriptBeat] = []
    previous = 0
    for beat, item in zip(beats, resolved, strict=True):
        assert item is not None
        order = int(item["order"])
        if order < previous:
            raise QualityGateFailed("Reference story beats left the source order.")
        previous = order
        mapped.append(
            replace(
                beat,
                reference_beat_id=str(item["id"]),
                reference_order=order,
            )
        )
    return mapped


def _resolve_beat(
    beat: ScriptBeat,
    by_id: dict[str, dict],
    by_order: dict[int, dict],
) -> dict | None:
    normalized = _normalize_id(beat.reference_beat_id)
    if normalized and normalized in by_id:
        return by_id[normalized]
    if beat.reference_order in by_order:
        return by_order[beat.reference_order]
    if normalized.isdigit() and int(normalized) in by_order:
        return by_order[int(normalized)]
    return None


def _normalize_id(value: str) -> str:
    return value.strip().lower().replace(" ", "_").replace("-", "_")


def _as_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0
