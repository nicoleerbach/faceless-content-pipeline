from __future__ import annotations

from pathlib import Path

from faceless_pipeline.config.schemas import NicheConfig, PlatformSpec
from faceless_pipeline.scripting.application.acl import ScriptingTopic
from faceless_pipeline.scripting.domain.model import PlatformScript, WordBudget
from faceless_pipeline.scripting.domain.ports import PlatformScriptStore, ScriptComposer
from faceless_pipeline.scripting.domain.services import ScriptConstraintService
from faceless_pipeline.shared_kernel.media import Duration


class WritePlatformScripts:
    def __init__(
        self,
        composer: ScriptComposer,
        store: PlatformScriptStore,
        constraints: ScriptConstraintService | None = None,
    ) -> None:
        self.composer = composer
        self.store = store
        self.constraints = constraints or ScriptConstraintService()

    def execute(
        self,
        *,
        niche: NicheConfig,
        topic: ScriptingTopic,
        platforms: list[str],
        specs: dict[str, PlatformSpec],
        target_length_sec: float | None,
        prompt_template: str,
        destination_dir: Path,
    ) -> dict[str, PlatformScript]:
        destination_dir.mkdir(parents=True, exist_ok=True)
        written: dict[str, PlatformScript] = {}
        for platform_id in platforms:
            spec = specs[platform_id]
            length = target_length_sec or float(spec.preferred_length_sec)
            length = min(max(length, spec.min_length_sec), spec.max_length_sec)
            budget = WordBudget.from_duration(Duration(length))
            script = self.composer.compose(
                niche_id=niche.display_name,
                tone=niche.script.tone,
                cta=niche.script.cta,
                topic_title=topic.title,
                topic_hook=topic.hook,
                keywords=topic.keywords,
                platform_id=platform_id,
                target_length_sec=length,
                max_length_sec=float(spec.max_length_sec),
                monetization_notes=spec.monetization_notes,
                content_notes=spec.content_notes,
                word_budget=budget,
                prompt_template=prompt_template,
            )
            self.constraints.validate(script, budget, spec.title_max_chars)
            path = destination_dir / f"{platform_id}.json"
            self.store.save(script, path)
            written[platform_id] = script
        return written
