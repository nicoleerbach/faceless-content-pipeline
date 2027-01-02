from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from faceless_pipeline.config.schemas import NicheConfig, PlatformSpec
from faceless_pipeline.quality.domain.model import SourceCitation
from faceless_pipeline.quality.domain.ports import ScriptArchive, TextSimilarity
from faceless_pipeline.quality.domain.reference_fidelity import ReferenceFidelityPolicy
from faceless_pipeline.quality.domain.services import FactSupportPolicy, NoveltyPolicy
from faceless_pipeline.scripting.application.acl import ScriptingTopic
from faceless_pipeline.scripting.domain.model import PlatformScript, WordBudget
from faceless_pipeline.scripting.domain.ports import PlatformScriptStore, ScriptComposer
from faceless_pipeline.scripting.domain.reference_mapping import map_reference_beats
from faceless_pipeline.scripting.domain.scene_plan import ScenePlanService
from faceless_pipeline.scripting.domain.services import ScriptConstraintService
from faceless_pipeline.shared_kernel.errors import InvariantViolation, QualityGateFailed
from faceless_pipeline.shared_kernel.media import Duration


class WritePlatformScripts:
    def __init__(
        self,
        composer: ScriptComposer,
        store: PlatformScriptStore,
        constraints: ScriptConstraintService | None = None,
        archive: ScriptArchive | None = None,
        similarity: TextSimilarity | None = None,
        fact_overlap_threshold: float = 0.18,
        novelty_threshold: float = 0.82,
        regenerate_attempts: int = 2,
    ) -> None:
        self.composer = composer
        self.store = store
        self.constraints = constraints or ScriptConstraintService()
        self.archive = archive
        self.similarity = similarity
        self.fact_overlap_threshold = fact_overlap_threshold
        self.novelty_threshold = novelty_threshold
        self.regenerate_attempts = regenerate_attempts
        self.facts = FactSupportPolicy()
        self.novelty = NoveltyPolicy()
        self.scene_plan = ScenePlanService()

    def execute(
        self,
        *,
        niche: NicheConfig,
        topic: ScriptingTopic,
        platforms: list[str],
        specs: dict[str, PlatformSpec],
        target_lengths: Mapping[str, float | None],
        prompt_template: str,
        destination_dir: Path,
        art_direction: str = "",
        layouts: list[str] | None = None,
        motions: list[str] | None = None,
    ) -> dict[str, PlatformScript]:
        destination_dir.mkdir(parents=True, exist_ok=True)
        written: dict[str, PlatformScript] = {}
        sources = [
            SourceCitation(
                source_id=item["source_id"],
                title=item["title"],
                url=item["url"],
                publisher=item.get("publisher", ""),
                snippet=item["snippet"],
            )
            for item in topic.sources
        ]
        for platform_id in platforms:
            spec = specs[platform_id]
            length = target_lengths[platform_id] or float(spec.preferred_length_sec)
            length = min(max(length, spec.min_length_sec), spec.max_length_sec)
            cinematic = niche.script.mode in {"cinematic_story", "cinematic_made", "reference_story"}
            wpm = 110 if cinematic else 150
            budget = WordBudget.from_duration(Duration(length), words_per_minute=wpm)
            if cinematic:
                budget = WordBudget(target_words=max(budget.target_words, 40), max_words=max(budget.max_words, 80))
            if niche.script.mode == "reference_story":
                budget = WordBudget(
                    target_words=max(budget.target_words, 90),
                    max_words=max(budget.max_words, 220),
                )
            script = self._compose_until_supported(
                niche=niche,
                topic=topic,
                platform_id=platform_id,
                spec_max=float(spec.max_length_sec),
                length=length,
                budget=budget,
                prompt_template=prompt_template,
                sources=sources,
                title_max=spec.title_max_chars,
                monetization_notes=spec.monetization_notes,
                content_notes=spec.content_notes,
                art_direction=art_direction,
                layouts=layouts,
                motions=motions,
            )
            path = destination_dir / f"{platform_id}.json"
            self.store.save(script, path)
            written[platform_id] = script
        return written

    def _compose_until_supported(
        self,
        *,
        niche: NicheConfig,
        topic: ScriptingTopic,
        platform_id: str,
        spec_max: float,
        length: float,
        budget: WordBudget,
        prompt_template: str,
        sources: list[SourceCitation],
        title_max: int,
        monetization_notes: str,
        content_notes: str,
        art_direction: str = "",
        layouts: list[str] | None = None,
        motions: list[str] | None = None,
    ) -> PlatformScript:
        unsupported: list[str] = []
        last_detail = "Script failed quality gates."
        source_payload = [
            {
                "source_id": source.source_id,
                "title": source.title,
                "url": source.url,
                "publisher": source.publisher,
                "snippet": source.snippet,
            }
            for source in sources
        ]
        for _attempt in range(self.regenerate_attempts + 1):
            try:
                script = self.composer.compose(
                    niche_id=niche.display_name,
                    tone=niche.script.tone,
                    cta=niche.script.cta,
                    topic_title=topic.title,
                    topic_hook=topic.hook,
                    keywords=topic.keywords,
                    platform_id=platform_id,
                    target_length_sec=length,
                    max_length_sec=spec_max,
                    monetization_notes=monetization_notes,
                    content_notes=content_notes,
                    word_budget=budget,
                    prompt_template=prompt_template,
                    sources=source_payload,
                    unsupported_claims=unsupported,
                    script_mode=niche.script.mode,
                    art_direction=art_direction,
                    reference_story=topic.reference_story,
                )
            except (InvariantViolation, QualityGateFailed) as exc:
                last_detail = str(exc)
                unsupported = [last_detail]
                continue
            script.sources = source_payload
            script.script_mode = niche.script.mode
            if niche.script.mode == "reference_story":
                try:
                    script.beats = map_reference_beats(script.beats, topic.reference_story)
                except QualityGateFailed as exc:
                    last_detail = str(exc)
                    unsupported = [last_detail]
                    continue
            hero = topic.keywords[0] if topic.keywords else topic.title
            script = self.scene_plan.complete(script, hero_object=hero, layouts=layouts, motions=motions)
            try:
                self.constraints.validate(script, budget, title_max)
            except InvariantViolation as exc:
                last_detail = str(exc)
                unsupported = [last_detail]
                continue
            if niche.script.mode == "reference_story":
                fidelity = ReferenceFidelityPolicy().evaluate(
                    beats=[
                        {
                            "text": beat.text,
                            "claim": beat.claim or beat.text,
                            "reference_beat_id": beat.reference_beat_id,
                        }
                        for beat in script.beats
                    ],
                    reference=topic.reference_story or {},
                    similarity=self.similarity or _NullSimilarity(),
                )
                if fidelity.passed:
                    return script
                last_detail = fidelity.detail
                unsupported = [fidelity.detail]
                continue
            if self.similarity is None:
                return script
            fact = self.facts.evaluate(
                beats=[
                    {
                        "role": beat.role,
                        "text": beat.text,
                        "claim": beat.claim or beat.text,
                        "source_ids": list(beat.source_ids),
                    }
                    for beat in script.beats
                ],
                sources=sources,
                overlap_threshold=self.fact_overlap_threshold,
                similarity=self.similarity,
            )
            novelty = self.novelty.evaluate(
                text=script.spoken_text(),
                past_texts=self.archive.past_scripts() if self.archive else [],
                threshold=self.novelty_threshold,
                similarity=self.similarity,
                gate_name="script_novelty",
            )
            if fact.passed and novelty.passed:
                return script
            last_detail = "; ".join(
                result.detail for result in (fact, novelty) if not result.passed
            )
            unsupported = [fact.detail] if not fact.passed else [novelty.detail]
        raise QualityGateFailed(last_detail)


class _NullSimilarity:
    def score(self, left: str, right: str) -> float:
        return 0.0
