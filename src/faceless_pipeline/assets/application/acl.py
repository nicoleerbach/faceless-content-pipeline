"""Anti-corruption: scripting artifacts become visual needs and spoken text."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AssetScriptView:
    spoken_text: str
    visual_queries: list[str]
    beats: list[dict]
    title: str = ""


def script_view_from_payload(payload: dict) -> AssetScriptView:
    beats = list(payload.get("beats") or [])
    spoken = " ".join(str(beat.get("text", "")).strip() for beat in beats).strip()
    queries = [str(beat.get("visual_query", "")).strip() for beat in beats if beat.get("visual_query")]
    return AssetScriptView(
        spoken_text=spoken, visual_queries=queries, beats=beats, title=str(payload.get("title") or "")
    )
