from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from faceless_pipeline.assets.application.acl import script_view_from_payload
from faceless_pipeline.config.loader import ConfigCatalog
from faceless_pipeline.infrastructure.composition import PipelineServices
from faceless_pipeline.infrastructure.tts import synthesizer_for_voice
from faceless_pipeline.orchestration.handoff import (
    AnalyticsHandoff,
    AssetHandoff,
    HandoffDocument,
    HandoffStore,
    ProductionCutHandoff,
    ProductionHandoff,
    PublishHandoff,
    ResearchHandoff,
    ScriptHandoff,
)
from faceless_pipeline.orchestration.retry import with_retries
from faceless_pipeline.scripting.application.acl import topic_from_brief_payload
from faceless_pipeline.shared_kernel.identity import NicheId, RunId
from faceless_pipeline.shared_kernel.media import Duration

logger = logging.getLogger(__name__)

STAGE_ORDER = [
    "research_complete",
    "script_complete",
    "assets_complete",
    "production_complete",
    "publish_complete",
    "logged",
]


class PipelineOrchestrator:
    def __init__(self, services: PipelineServices, root: Path) -> None:
        self.services = services
        self.root = root
        self.catalog: ConfigCatalog = services.catalog

    def run(
        self,
        *,
        niche_id: str,
        platforms: list[str],
        count: int,
        style_id: str | None = None,
        voice_id: str | None = None,
        cost_mode: str | None = None,
        target_length_sec: float | None = None,
        resume_run_id: str | None = None,
        force: bool = False,
    ) -> list[HandoffDocument]:
        niche = self.catalog.niche(niche_id)
        style = style_id or niche.default_style
        voice = voice_id or niche.default_voice
        mode = cost_mode or niche.cost_mode
        self.catalog.style(style)
        self.catalog.voice(voice)
        for platform in platforms:
            self.catalog.spec(platform)
            self.catalog.account(platform)

        documents: list[HandoffDocument] = []
        for index in range(1, count + 1):
            run_id = RunId(resume_run_id) if resume_run_id and count == 1 else RunId.new(niche_id)
            documents.append(
                self._run_one(
                    run_id=run_id,
                    niche_id=niche_id,
                    platforms=platforms,
                    style=style,
                    voice=voice,
                    cost_mode=mode,
                    target_length_sec=target_length_sec,
                    count_index=index,
                    force=force,
                )
            )
        return documents

    def _run_one(
        self,
        *,
        run_id: RunId,
        niche_id: str,
        platforms: list[str],
        style: str,
        voice: str,
        cost_mode: str,
        target_length_sec: float | None,
        count_index: int,
        force: bool,
    ) -> HandoffDocument:
        run_dir = self.root / self.catalog.pipeline.paths.runs / run_id.value
        store = HandoffStore(run_dir)
        if store.exists() and not force:
            handoff = store.read()
            logger.info("Resuming run %s from status %s", run_id, handoff.status)
        else:
            length = target_length_sec
            if length is None:
                if self.services.dry_run:
                    length = float(self.catalog.pipeline.runtime.dry_run_length_sec)
                else:
                    length = float(self.catalog.spec(platforms[0]).preferred_length_sec)
            handoff = HandoffDocument(
                run_id=run_id.value,
                niche=niche_id,
                platforms=platforms,
                style=style,
                voice=voice,
                cost_mode=cost_mode,
                dry_run=self.services.dry_run,
                target_length_sec=length,
                count_index=count_index,
            )
            store.write(handoff)

        retries = self.catalog.pipeline.runtime.retries
        backoff = self.catalog.pipeline.runtime.retry_backoff_sec
        try:
            if force or handoff.status == "created":
                handoff = with_retries(
                    lambda: self._research(handoff, run_dir, store),
                    attempts=retries,
                    backoff_sec=backoff,
                    label="research",
                )
            if force or handoff.status == "research_complete":
                handoff = with_retries(
                    lambda: self._script(handoff, run_dir, store),
                    attempts=retries,
                    backoff_sec=backoff,
                    label="script",
                )
            if force or handoff.status == "script_complete":
                handoff = with_retries(
                    lambda: self._assets(handoff, run_dir, store),
                    attempts=retries,
                    backoff_sec=backoff,
                    label="assets",
                )
            if force or handoff.status == "assets_complete":
                handoff = with_retries(
                    lambda: self._production(handoff, run_dir, store),
                    attempts=retries,
                    backoff_sec=backoff,
                    label="production",
                )
            if force or handoff.status == "production_complete":
                handoff = with_retries(
                    lambda: self._publish(handoff, run_dir, store),
                    attempts=retries,
                    backoff_sec=backoff,
                    label="publish",
                )
            if force or handoff.status == "publish_complete":
                handoff = with_retries(
                    lambda: self._log(handoff, run_dir, store),
                    attempts=retries,
                    backoff_sec=backoff,
                    label="analytics",
                )
        except Exception as exc:
            handoff.status = "failed"
            handoff.errors.append(str(exc))
            store.write(handoff)
            raise
        return handoff

    def _research(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        brief_path = run_dir / "research" / "brief.json"
        brief = self.services.discover.execute(
            run_id=RunId(handoff.run_id),
            niche_id=NicheId(handoff.niche),
            niche=self.catalog.niche(handoff.niche),
            platforms=handoff.platforms,
            destination=brief_path,
        )
        selected = brief.selected()
        handoff.research = ResearchHandoff(
            brief_path=str(brief_path),
            selected_topic_id=selected.candidate.topic_id.value,
            selected_title=selected.candidate.title,
            topic_count=len(brief.topics),
        )
        handoff.status = "research_complete"
        store.write(handoff)
        logger.info("Research selected '%s'", selected.candidate.title)
        return handoff

    def _script(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        assert handoff.research is not None
        brief_payload = json.loads(Path(handoff.research.brief_path).read_text(encoding="utf-8"))
        topic = topic_from_brief_payload(brief_payload)
        niche = self.catalog.niche(handoff.niche)
        prompt = self.catalog.prompt_path(niche.script.prompt).read_text(encoding="utf-8")
        scripts = self.services.write_scripts.execute(
            niche=niche,
            topic=topic,
            platforms=handoff.platforms,
            specs=self.catalog.platform_specs,
            target_length_sec=handoff.target_length_sec,
            prompt_template=prompt,
            destination_dir=run_dir / "script",
        )
        handoff.script = ScriptHandoff(
            scripts={platform: str(run_dir / "script" / f"{platform}.json") for platform in scripts},
            word_counts={platform: script.word_count() for platform, script in scripts.items()},
        )
        handoff.status = "script_complete"
        store.write(handoff)
        return handoff

    def _assets(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        assert handoff.script is not None
        # One asset pack per run, driven by the first platform script. Additional
        # platforms reuse the same voice and visuals unless a later version
        # introduces per-platform asset packs.
        primary = handoff.platforms[0]
        script_payload = json.loads(Path(handoff.script.scripts[primary]).read_text(encoding="utf-8"))
        style = self.catalog.style(handoff.style)
        voice = self.catalog.voice(handoff.voice)
        spec = self.catalog.spec(primary)
        chain = list(style.visual_fallback_chain)
        policy = self.catalog.pipeline.cost_modes[handoff.cost_mode]
        if not policy.allow_ai_generation:
            chain = [name for name in chain if name != "higgsfield"]
        if self.services.dry_run:
            chain = ["library"]
            if os.getenv("PEXELS_API_KEY", "").strip():
                chain.append("pexels")
            if os.getenv("PIXABAY_API_KEY", "").strip():
                chain.append("pixabay")
            chain.append("procedural")
        threshold = self.catalog.pipeline.library.reuse_threshold[handoff.cost_mode]
        pack = self.services.source_assets.execute(
            script=script_view_from_payload(script_payload),
            voice=voice,
            style=style,
            spec=spec,
            fallback_chain=chain,
            reuse_threshold=threshold,
            max_reuse=self.catalog.pipeline.library.max_clip_reuse_per_run,
            target_length=Duration(float(handoff.target_length_sec or spec.preferred_length_sec)),
            work_dir=run_dir / "assets",
            niche_id=handoff.niche,
            synthesizer=synthesizer_for_voice(voice, allow_mock_fallback=True),
        )
        pack_path = run_dir / "assets" / "pack.json"
        handoff.assets = AssetHandoff(
            pack_path=str(pack_path),
            voiceover_path=str(pack.voiceover.path) if pack.voiceover else "",
            captions_path=str(run_dir / "assets" / "captions.srt"),
            clip_paths=[str(clip.path) for clip in pack.clips],
            reused_clip_ids=pack.reused_clip_ids,
            generated_clip_ids=pack.generated_clip_ids,
        )
        handoff.status = "assets_complete"
        store.write(handoff)
        return handoff

    def _production(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        assert handoff.assets is not None
        pack_payload = json.loads(Path(handoff.assets.pack_path).read_text(encoding="utf-8"))
        cuts: dict[str, ProductionCutHandoff] = {}
        for platform in handoff.platforms:
            master = self.services.render_cut.execute(
                pack_payload=pack_payload,
                spec=self.catalog.spec(platform),
                style=self.catalog.style(handoff.style),
                platform_id=platform,
                destination_dir=run_dir / "production",
            )
            cuts[platform] = ProductionCutHandoff(
                video_path=str(master.video_path),
                thumbnail_path=str(master.thumbnail_path),
                duration_sec=master.duration.seconds,
            )
        handoff.production = ProductionHandoff(cuts=cuts)
        handoff.status = "production_complete"
        store.write(handoff)
        return handoff

    def _publish(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        assert handoff.production is not None
        assert handoff.script is not None
        receipts_path = run_dir / "publishing" / "receipts.json"
        scripts = {
            platform: json.loads(Path(path).read_text(encoding="utf-8"))
            for platform, path in handoff.script.scripts.items()
        }
        receipts = self.services.distribute.execute(
            platforms=handoff.platforms,
            cuts={platform: Path(cut.video_path) for platform, cut in handoff.production.cuts.items()},
            scripts=scripts,
            accounts=self.catalog.platform_accounts,
            specs=self.catalog.platform_specs,
            dry_run=handoff.dry_run,
            destination=receipts_path,
        )
        handoff.publish = PublishHandoff(
            receipts_path=str(receipts_path),
            statuses={receipt.platform_id.value: receipt.status for receipt in receipts},
        )
        handoff.status = "publish_complete"
        store.write(handoff)
        return handoff

    def _log(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        ledger_path = run_dir / "analytics" / "run.json"
        self.services.record_run.execute(handoff, ledger_path)
        handoff.analytics = AnalyticsHandoff(ledger_path=str(ledger_path))
        handoff.status = "logged"
        store.write(handoff)
        return handoff
