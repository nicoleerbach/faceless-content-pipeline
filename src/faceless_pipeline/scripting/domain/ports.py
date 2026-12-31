from __future__ import annotations

from pathlib import Path
from typing import Protocol

from faceless_pipeline.scripting.domain.model import PlatformScript, WordBudget


class ScriptComposer(Protocol):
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
        """Write one platform script."""


class PlatformScriptStore(Protocol):
    def save(self, script: PlatformScript, destination: Path) -> Path:
        ...

    def load(self, source: Path) -> PlatformScript:
        ...
