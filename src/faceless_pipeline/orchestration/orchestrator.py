from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from faceless_pipeline.assets.application.acl import script_view_from_payload
from faceless_pipeline.config.loader import ConfigCatalog
from faceless_pipeline.config.style_picker import choose_style
from faceless_pipeline.evaluation.application.evaluate_cut import EvaluateCut
from faceless_pipeline.evaluation.application.rubric import merge_rubric
from faceless_pipeline.infrastructure.composition import PipelineServices
from faceless_pipeline.infrastructure.eval_judge import HeuristicJudge, LlmJudge
from faceless_pipeline.infrastructure.media_probe import FfmpegMediaProbe, sample_frames
from faceless_pipeline.infrastructure.frame_sampler import measure_frame_layout, sample_beat_frames
from faceless_pipeline.infrastructure.review_packet import write_public_job_summary, write_review_packet
from faceless_pipeline.infrastructure.style_locks import JsonStyleLockStore
from faceless_pipeline.infrastructure.tts import synthesizer_for_voice
from faceless_pipeline.orchestration.handoff import (
    AnalyticsHandoff,
    AssetHandoff,
    EvaluationHandoff,
    HandoffDocument,
    HandoffStore,
    ProductionCutHandoff,
    ProductionHandoff,
    PublishHandoff,
    QualityHandoff,
    ResearchHandoff,
    ScriptHandoff,
)
from faceless_pipeline.orchestration.retry import with_retries
from faceless_pipeline.quality.domain.model import GateResult, QualityReport, SourceCitation
from faceless_pipeline.quality.domain.render_evidence import (
    FrameFillPolicy,
    MotionReadabilityPolicy,
    StyleReferencePolicy,
)
from faceless_pipeline.quality.domain.reference_fidelity import ReferenceFidelityPolicy
from faceless_pipeline.quality.domain.services import (
    CadencePolicy,
    DisclosurePolicy,
    FactSupportPolicy,
    NoveltyPolicy,
    StoryStructurePolicy,
    VisualVarietyPolicy,
)
from faceless_pipeline.quality.domain.visual_gates import (
    SubjectRealismPolicy,
    TextLayoutPolicy,
    VisionReviewPolicy,
)
from faceless_pipeline.scripting.application.acl import topic_from_brief_payload
from faceless_pipeline.shared_kernel.errors import QualityGateFailed
from faceless_pipeline.shared_kernel.identity import NicheId, RunId
from faceless_pipeline.shared_kernel.media import Duration
from faceless_pipeline.shared_kernel.palette import lock_palette
from faceless_pipeline.stylepacks import load_style_pack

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
        review_mode: bool | None = None,
        topic: str | None = None,
        channel_id: str | None = None,
    ) -> list[HandoffDocument]:
        channel = self.catalog.channel(channel_id) if channel_id else self.catalog.channel_for_niche(niche_id)
        niche = self.catalog.niche(niche_id)
        locks = JsonStyleLockStore(self.root / self.catalog.pipeline.paths.runs / "style_locks.json")
        voice = voice_id or (channel.voice if channel else niche.default_voice)
        mode = cost_mode or (channel.cost_mode if channel else niche.cost_mode)
        self.catalog.voice(voice)
        for platform in platforms:
            self.catalog.spec(platform)
            self.catalog.account(platform)

        documents: list[HandoffDocument] = []
        for index in range(1, count + 1):
            run_id = RunId(resume_run_id) if resume_run_id and count == 1 else RunId.new(niche_id)
            locked = locks.get(channel.channel_id) if channel else ""
            style = choose_style(
                channel=channel,
                niche=niche,
                styles=self.catalog.styles,
                locked_style=locked,
                video_index=index,
                requested_style=style_id,
            )
            self.catalog.style(style)
            if channel and channel.style == "auto" and not channel.style_variation and not locked:
                locks.lock(channel.channel_id, style)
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
                    review_mode=(
                        channel.require_approval
                        if review_mode is None and channel
                        else (
                            self.catalog.pipeline.runtime.review_mode
                            if review_mode is None
                            else review_mode
                        )
                    ),
                    topic=topic or "",
                    channel_id=channel.channel_id if channel else "",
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
        review_mode: bool,
        topic: str = "",
        channel_id: str = "",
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
                    style_length = self.catalog.style(style).dry_run_length_sec
                    length = float(style_length or self.catalog.pipeline.runtime.dry_run_length_sec)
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
                review_mode=review_mode,
                topic=topic,
                channel=channel_id,
            )
            store.write(handoff)
            self._enforce_cadence(handoff)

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
                handoff = self._reference_gate(handoff, run_dir, store)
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
                    lambda: self._quality(handoff, run_dir, store),
                    attempts=1,
                    backoff_sec=backoff,
                    label="quality",
                )
            if (force or handoff.status == "production_complete") and handoff.quality and handoff.quality.passed:
                handoff = self._evaluate(handoff, run_dir, store)
                if handoff.evaluation and not handoff.evaluation.passed and not handoff.eval_retried:
                    handoff = self._retry_weakest(handoff, run_dir, store)
            if (
                (force or handoff.status in {"production_complete", "evaluation_complete"})
                and handoff.quality
                and handoff.quality.passed
                and handoff.evaluation
                and handoff.evaluation.passed
            ):
                handoff = with_retries(
                    lambda: self._publish(handoff, run_dir, store),
                    attempts=retries,
                    backoff_sec=backoff,
                    label="publish",
                )
            if force or handoff.status in {"publish_complete", "held_for_review"}:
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
        finally:
            self._record_llm_usage(run_dir)
        return handoff

    def _record_llm_usage(self, run_dir: Path) -> None:
        """Say which LLM keys answered and which failed, so a fallback is visible after the run."""

        llm = getattr(self.services, "llm", None)
        if llm is None or not hasattr(llm, "usage_summary"):
            return
        summary = llm.usage_summary()
        logger.info("LLM usage: %s", json.dumps(summary, sort_keys=True))
        try:
            (run_dir / "llm_usage.json").write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
        except OSError:
            pass

    def _research(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        brief_path = run_dir / "research" / "brief.json"
        brief = self.services.discover.execute(
            run_id=RunId(handoff.run_id),
            niche_id=NicheId(handoff.niche),
            niche=self.catalog.niche(handoff.niche),
            platforms=handoff.platforms,
            destination=brief_path,
            preferred_topic=handoff.topic or None,
        )
        selected = brief.selected()
        handoff.research = ResearchHandoff(
            brief_path=str(brief_path),
            selected_topic_id=selected.candidate.topic_id.value,
            selected_title=selected.candidate.title,
            topic_count=len(brief.topics),
        )
        style = self.catalog.style(handoff.style)
        locked = lock_palette(
            topic_title=selected.candidate.title,
            keywords=list(selected.candidate.keywords),
            black=style.palette.black,
            white=style.palette.white,
            default_accent=style.palette.default_accent,
            accents=style.palette.accents,
        )
        handoff.palette = locked.as_dict()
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
        style = self.catalog.style(handoff.style)
        layouts = list(style.layouts)
        if style.style_pack:
            style_pack = load_style_pack(style.style_pack, self.root)
            prompt += style_pack.script_rules_block()
            layouts = list(style_pack.recipes)
        scripts = self.services.write_scripts.execute(
            niche=niche,
            topic=topic,
            platforms=handoff.platforms,
            specs=self.catalog.platform_specs,
            target_length_sec=handoff.target_length_sec,
            prompt_template=prompt,
            destination_dir=run_dir / "script",
            art_direction=self._art_direction(handoff.style),
            layouts=layouts,
            motions=list(self.catalog.style(handoff.style).motions),
        )
        handoff.script = ScriptHandoff(
            scripts={platform: str(run_dir / "script" / f"{platform}.json") for platform in scripts},
            word_counts={platform: script.word_count() for platform, script in scripts.items()},
        )
        handoff.status = "script_complete"
        store.write(handoff)
        return handoff

    def _reference_gate(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        niche = self.catalog.niche(handoff.niche)
        if niche.script.mode != "reference_story":
            return handoff
        assert handoff.research is not None
        assert handoff.script is not None
        brief = json.loads(Path(handoff.research.brief_path).read_text(encoding="utf-8"))
        selected = next(topic for topic in brief["topics"] if topic["topic_id"] == brief["selected_topic_id"])
        reference = selected.get("reference_story") or {}
        script_payload = json.loads(
            Path(handoff.script.scripts[handoff.platforms[0]]).read_text(encoding="utf-8")
        )
        transcript = ""
        if niche.reference_dir and selected.get("reference_id"):
            local = self.root / niche.reference_dir / f"{selected['reference_id']}.local.txt"
            if local.exists():
                transcript = local.read_text(encoding="utf-8")
        result = ReferenceFidelityPolicy().evaluate(
            beats=script_payload.get("beats") or [],
            reference=reference,
            similarity=self.services.similarity,
            transcript=transcript,
        )
        report_path = run_dir / "quality" / "reference.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps({"passed": result.passed, "detail": result.detail, "gate": result.name}, indent=2) + "\n",
            encoding="utf-8",
        )
        if not result.passed:
            handoff.errors.append(result.detail)
            handoff.status = "failed"
            store.write(handoff)
            raise QualityGateFailed(result.detail)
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
            chain = [name for name in chain if name not in {"higgsfield", "grok_imagine", "pack_still"}]
        if not style.higgsfield_upgrade:
            chain = [name for name in chain if name != "higgsfield"]
        if self.services.dry_run:
            chain = ["library"]
            if style.style_pack:
                chain.append("pack_placeholder")
            elif style.visual_mode == "labeled_diagram":
                chain.append("diagram")
            elif style.visual_mode == "cinematic":
                chain.append("cinematic_placeholder")
            else:
                if os.getenv("PEXELS_API_KEY", "").strip():
                    chain.append("pexels")
                if os.getenv("PIXABAY_API_KEY", "").strip():
                    chain.append("pixabay")
            chain.append("procedural")
        threshold = self.catalog.pipeline.library.reuse_threshold[handoff.cost_mode]
        if style.style_pack and not self.services.dry_run:
            # Style pack stills are made for each line at $0.01 and checked one by one,
            # so a picture from an earlier look or another line is never reused.
            threshold = 1.01
        pack = self.services.source_assets.execute(
            script=script_view_from_payload(script_payload),
            voice=voice,
            style=style,
            spec=spec,
            fallback_chain=chain,
            reuse_threshold=threshold,
            max_reuse=self.catalog.pipeline.quality.max_clip_reuse_per_video,
            target_length=Duration(float(handoff.target_length_sec or spec.preferred_length_sec)),
            work_dir=run_dir / "assets",
            niche_id=handoff.niche,
            synthesizer=synthesizer_for_voice(voice, allow_mock_fallback=True),
            recent_counts=self.services.clip_usage.recent_counts(
                self.catalog.pipeline.quality.recent_video_window
            ),
            max_across_recent=self.catalog.pipeline.quality.max_clip_reuse_across_recent_videos,
            min_line_match=self.catalog.pipeline.quality.min_line_match_score,
            visual_mode=style.visual_mode,
            art_direction=style.art_direction,
            palette=handoff.palette,
            cost_budget=self.services.cost_budget,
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
                evidence_path=str(master.evidence_path or ""),
            )
        handoff.production = ProductionHandoff(cuts=cuts)
        handoff.status = "production_complete"
        store.write(handoff)
        return handoff

    def _record_variant(self, handoff: HandoffDocument, run_dir: Path) -> dict | None:
        if not handoff.channel or not handoff.research or not handoff.script or not handoff.production:
            return None
        from faceless_pipeline.improvement.application.record_variant import RecordVariant, build_variant

        script_payload = json.loads(
            Path(handoff.script.scripts[handoff.platforms[0]]).read_text(encoding="utf-8")
        )
        beats = script_payload.get("beats") or []
        style = self.catalog.style(handoff.style)
        score = None
        if handoff.evaluation:
            checks = json.loads(Path(handoff.evaluation.report_path).read_text(encoding="utf-8")).get("checks") or []
            if checks:
                score = sum(float(item.get("score") or 0.0) for item in checks) / len(checks)
        video_id = ""
        if handoff.publish:
            receipts = json.loads(Path(handoff.publish.receipts_path).read_text(encoding="utf-8"))
            video_id = str((receipts[0] or {}).get("remote_id") or "") if receipts else ""
        record = build_variant(
            run_id=handoff.run_id,
            channel=handoff.channel,
            video_id=video_id,
            topic=handoff.research.selected_title,
            hook_line=str((beats[0] or {}).get("text") or "") if beats else "",
            length_sec=float(handoff.production.cuts[handoff.platforms[0]].duration_sec),
            style_id=handoff.style,
            cut_pace_sec=float(style.pacing.clip_min_sec),
            type_size=int(style.type.setup_size),
            palette=str(handoff.palette.get("accent") or ""),
            voice=handoff.voice,
            music=str(style.music.library_track or ""),
            title=str(script_payload.get("title") or ""),
            eval_score=score,
        )
        improvement = self.catalog.improvement
        channel_cfg = {
            **(improvement.get("defaults") or {}),
            **((improvement.get("channels") or {}).get(handoff.channel) or {}),
        }
        payload = RecordVariant().execute(
            record=record,
            channel_dir=self.root / self.catalog.pipeline.paths.runs / "improvement" / handoff.channel,
            max_levers=int(channel_cfg.get("max_levers_per_experiment") or 2),
        )
        return payload.get("experiment")

    def _write_warehouse(self, handoff: HandoffDocument, experiment: dict | None) -> None:
        if not handoff.channel or not handoff.research or not handoff.script or not handoff.production:
            return
        from faceless_pipeline.analytics.application.project_warehouse import ProjectWarehouse
        from faceless_pipeline.improvement.application.record_variant import build_variant
        from faceless_pipeline.infrastructure.warehouse_store import JsonWarehouseStore

        receipts = []
        if handoff.publish:
            receipts = json.loads(Path(handoff.publish.receipts_path).read_text(encoding="utf-8"))
        evaluation = None
        if handoff.evaluation:
            evaluation = json.loads(Path(handoff.evaluation.report_path).read_text(encoding="utf-8"))
        pack = json.loads(Path(handoff.assets.pack_path).read_text(encoding="utf-8")) if handoff.assets else {}
        cost = dict(pack.get("cost") or {})
        if cost.get("spent_usd") is None:
            cost["spent_usd"] = self.services.cost_budget.spent_usd
        if cost.get("cap_usd") is None:
            cost["cap_usd"] = self.services.cost_budget.cap_usd
        if not cost.get("entries"):
            cost["entries"] = list(self.services.cost_budget.entries)
        style = self.catalog.style(handoff.style)
        warehouse = ProjectWarehouse(
            JsonWarehouseStore(self.root / self.catalog.pipeline.paths.runs / "warehouse")
        )
        for platform in handoff.platforms:
            script_path = handoff.script.scripts.get(platform) or next(iter(handoff.script.scripts.values()))
            script_payload = json.loads(Path(script_path).read_text(encoding="utf-8"))
            beats = script_payload.get("beats") or []
            receipt = next(
                (item for item in receipts if item.get("platform") == platform),
                receipts[0] if receipts else {},
            )
            video_id = str((receipt or {}).get("remote_id") or handoff.run_id)
            score = None
            if evaluation:
                checks = evaluation.get("checks") or []
                if checks:
                    score = sum(float(item.get("score") or 0.0) for item in checks) / len(checks)
            variant = build_variant(
                run_id=handoff.run_id,
                channel=handoff.channel,
                video_id=video_id,
                topic=handoff.research.selected_title,
                hook_line=str((beats[0] or {}).get("text") or "") if beats else "",
                length_sec=float(handoff.production.cuts[platform].duration_sec),
                style_id=handoff.style,
                cut_pace_sec=float(style.pacing.clip_min_sec),
                type_size=int(style.type.setup_size),
                palette=str(handoff.palette.get("accent") or ""),
                voice=handoff.voice,
                music=str(style.music.library_track or ""),
                title=str(script_payload.get("title") or ""),
                eval_score=score,
            )
            warehouse.record_run(
                platform=platform,
                channel_id=handoff.channel,
                video_id=video_id,
                run_id=handoff.run_id,
                variant=variant.as_dict(),
                evaluation=evaluation,
                cost=cost,
                experiment=experiment,
            )

    def _art_direction(self, style_id: str) -> str:
        style = self.catalog.style(style_id)
        prompts = " ".join(
            part for part in (style.art_direction, style.visual_prompts.hero, style.visual_prompts.context) if part
        )
        return prompts.strip()

    def _accounts_for(self, handoff: HandoffDocument) -> dict:
        accounts = dict(self.catalog.platform_accounts)
        if not handoff.channel:
            return accounts
        channel = self.catalog.channel(handoff.channel)
        youtube = accounts.get("youtube_shorts")
        if youtube is None:
            return accounts
        accounts["youtube_shorts"] = youtube.model_copy(
            update={
                "channel_name": channel.display_name,
                "channel_handle": channel.handle,
                "privacy": "private" if channel.require_approval else youtube.privacy,
            }
        )
        return accounts

    def _enforce_cadence(self, handoff: HandoffDocument) -> None:
        cadence = self.catalog.pipeline.cadence
        if handoff.dry_run and not cadence.apply_to_dry_run:
            return
        channel = self.catalog.channel(handoff.channel) if handoff.channel else None
        posted = self.services.cadence.count_for_day(
            datetime.now(UTC).date().isoformat(),
            channel_id=handoff.channel,
        )
        result = CadencePolicy().evaluate(
            posted_today=posted,
            max_per_day=channel.max_per_day if channel else cadence.max_shorts_per_day,
        )
        if not result.passed:
            raise QualityGateFailed(result.detail)

    def _quality(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        assert handoff.research is not None
        assert handoff.script is not None
        assert handoff.assets is not None
        assert handoff.production is not None
        brief = json.loads(Path(handoff.research.brief_path).read_text(encoding="utf-8"))
        selected = next(
            topic for topic in brief["topics"] if topic["topic_id"] == brief["selected_topic_id"]
        )
        sources = [
            SourceCitation(
                source_id=item["source_id"],
                title=item["title"],
                url=item["url"],
                publisher=item.get("publisher", ""),
                snippet=item["snippet"],
            )
            for item in selected.get("sources") or []
        ]
        script_payload = json.loads(
            Path(handoff.script.scripts[handoff.platforms[0]]).read_text(encoding="utf-8")
        )
        pack = json.loads(Path(handoff.assets.pack_path).read_text(encoding="utf-8"))
        report = QualityReport(
            run_id=handoff.run_id,
            sources=sources,
            script_text=" ".join(beat.get("text", "") for beat in script_payload.get("beats") or []),
            topic_title=handoff.research.selected_title,
        )
        quality = self.catalog.pipeline.quality
        script_mode = str(script_payload.get("script_mode") or "explainer")
        if script_mode == "reference_story":
            transcript = ""
            niche = self.catalog.niche(handoff.niche)
            if niche.reference_dir and selected.get("reference_id"):
                local = self.root / niche.reference_dir / f"{selected['reference_id']}.local.txt"
                if local.exists():
                    transcript = local.read_text(encoding="utf-8")
            report.add(
                ReferenceFidelityPolicy().evaluate(
                    beats=script_payload.get("beats") or [],
                    reference=selected.get("reference_story") or {},
                    similarity=self.services.similarity,
                    transcript=transcript,
                )
            )
        else:
            report.add(
                FactSupportPolicy().evaluate(
                    beats=script_payload.get("beats") or [],
                    sources=sources,
                    overlap_threshold=quality.fact_overlap_threshold,
                    similarity=self.services.similarity,
                )
            )
        report.add(
            StoryStructurePolicy().evaluate(
                beats=script_payload.get("beats") or [],
                script_mode=str(script_payload.get("script_mode") or "explainer"),
            )
        )
        report.add(
            NoveltyPolicy().evaluate(
                text=report.script_text,
                past_texts=[
                    text
                    for text in self.services.archive.past_scripts()
                    if text != report.script_text
                ],
                threshold=quality.novelty_threshold,
                similarity=self.services.similarity,
                gate_name="script_novelty",
            )
        )
        clip_ids = [clip["clip_id"] for clip in pack.get("clips") or []]
        report.add(
            VisualVarietyPolicy().evaluate(
                clip_ids=clip_ids,
                recent_counts=self.services.clip_usage.recent_counts(quality.recent_video_window),
                max_per_video=quality.max_clip_reuse_per_video,
                max_across_recent=quality.max_clip_reuse_across_recent_videos,
                line_match_scores=[float(clip.get("line_match_score", 1.0)) for clip in pack.get("clips") or []],
                min_line_match=quality.min_line_match_score,
            )
        )
        disclosure = DisclosurePolicy()
        needs = disclosure.needs_disclosure(
            [clip.get("source", "") for clip in pack.get("clips") or []],
            [bool(clip.get("realistic_ai")) for clip in pack.get("clips") or []],
        )
        report.add(disclosure.evaluate(needs_disclosure=needs, disclosure_set=True))
        report.add(
            SubjectRealismPolicy().evaluate(
                clips=list(pack.get("clips") or []),
                dry_run=handoff.dry_run,
            )
        )
        spec = self.catalog.spec(handoff.platforms[0])
        video_path = Path(handoff.production.cuts[handoff.platforms[0]].video_path)
        beats = script_payload.get("beats") or []
        frames = sample_beat_frames(
            video_path=video_path,
            beat_count=max(len(beats), 1),
            duration=float(handoff.production.cuts[handoff.platforms[0]].duration_sec),
            destination_dir=run_dir / "quality" / "frames",
        )
        scenes = list(pack.get("scenes") or [])
        style = self.catalog.style(handoff.style)
        pack_manifest: list[dict] = []
        references: list[Path] = []
        min_style = 0.0
        if style.style_pack:
            # Production owns the evidence; quality reads it through the handoff.
            cut = handoff.production.cuts[handoff.platforms[0]]
            evidence = _load_render_evidence(cut.evidence_path)
            report.add(
                MotionReadabilityPolicy().evaluate(
                    scene_count=int(evidence.get("scene_count") or 0),
                    checks=evidence.get("motion_checks") or [],
                )
            )
            fill = FrameFillPolicy().evaluate(
                scene_count=int(evidence.get("scene_count") or 0),
                checks=evidence.get("motion_checks") or [],
            )
            if not fill.passed and handoff.review_mode and os.getenv("FACELESS_VISION_ADVISORY", "").strip() == "1":
                # A person watches before anything goes public, so a gap is advice, not a block.
                fill = GateResult(fill.name, True, f"Advice for review: {fill.detail}")
            report.add(fill)
            pack_manifest = list(evidence.get("scenes") or [])
            stills = [Path(path) for path in evidence.get("stills") or [] if Path(path).exists()]
            if stills:
                frames = stills
            references = [Path(path) for path in evidence.get("references") or [] if Path(path).exists()]
            report.add(
                StyleReferencePolicy().evaluate(
                    declared=int(evidence.get("references_declared") or 0),
                    available=len(references),
                    dry_run=handoff.dry_run,
                    human_review=handoff.review_mode,
                )
            )
            if references:
                min_style = float(evidence.get("vision_min_style") or 0.0)
        layout_frames = []
        for index, frame_path in enumerate(frames):
            scene = scenes[index] if index < len(scenes) else {}
            if pack_manifest:
                measured = pack_manifest[min(index, len(pack_manifest) - 1)]
            elif style.edit_template == "cinematic":
                measured = measure_frame_layout(frame_path, scene)
            else:
                measured = {
                    "text_boxes": [
                        {
                            "x0": 64,
                            "y0": spec.height - 500,
                            "x1": spec.width - 64,
                            "y1": spec.height - 420,
                            "role": "caption",
                        }
                    ],
                    "subject_boxes": [],
                    "graphic_boxes": [],
                    "contrast_ratios": [quality.min_text_contrast],
                }
            layout_frames.append(measured)
        report.add(
            TextLayoutPolicy().evaluate(
                frames=layout_frames,
                width=spec.width,
                height=spec.height,
                min_contrast=quality.min_text_contrast,
            )
        )
        if self.services.vision is None and not handoff.dry_run and handoff.review_mode:
            report.add(
                GateResult(
                    "vision_review",
                    True,
                    "Vision review skipped: no AI key for it in this run. Check the frames by eye before publishing.",
                )
            )
        elif self.services.vision is None and not handoff.dry_run:
            report.add(
                VisionReviewPolicy().evaluate(
                    reviews=[],
                    min_subject=quality.vision_min_subject,
                    min_text=quality.vision_min_text,
                    min_overall=quality.vision_min_overall,
                )
            )
        elif self.services.vision is not None:
            reviews = []
            for index, frame_path in enumerate(frames):
                beat_text = str(beats[index].get("text") or "") if index < len(beats) else ""
                reviews.append(
                    self.services.vision.review_frame(
                        image_path=frame_path,
                        beat_text=beat_text,
                        topic_title=report.topic_title,
                        reference_path=references[index % len(references)] if references else None,
                    )
                )
            for index, review in enumerate(reviews):
                logger.info(
                    "Frame review %d/%d: subject %.2f, text %.2f, overall %.2f%s. %s",
                    index + 1,
                    len(reviews),
                    float(review.get("subject_score") or 0),
                    float(review.get("text_score") or 0),
                    float(review.get("overall_score") or 0),
                    f", style {float(review['style_score']):.2f}" if "style_score" in review else "",
                    str(review.get("detail") or "")[:400],
                )
            gate = VisionReviewPolicy().evaluate(
                reviews=reviews,
                min_subject=quality.vision_min_subject,
                min_text=quality.vision_min_text,
                min_overall=quality.vision_min_overall,
                min_style=min_style,
            )
            if not gate.passed and handoff.review_mode and os.getenv("FACELESS_VISION_ADVISORY", "").strip() == "1":
                gate = _advisory_vision_gate(
                    gate,
                    reviews,
                    min_subject=quality.vision_min_subject,
                    min_text=quality.vision_min_text,
                    min_overall=quality.vision_min_overall,
                    min_style=min_style,
                )
            report.add(gate)
        report_path = run_dir / "quality" / "report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(
                {
                    "run_id": report.run_id,
                    "passed": report.passed,
                    "topic_title": report.topic_title,
                    "script_text": report.script_text,
                    "sources": [asdict(source) for source in report.sources],
                    "results": [asdict(result) for result in report.results],
                    "contains_synthetic_media": needs,
                    "numbers_to_check": _numbers_to_check(beats),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        handoff.quality = QualityHandoff(
            report_path=str(report_path),
            passed=report.passed,
            contains_synthetic_media=needs,
        )
        store.write(handoff)
        if not report.passed:
            raise QualityGateFailed("; ".join(item.detail for item in report.blocking_failures()))
        return handoff

    def _evaluate(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        assert handoff.production is not None
        assert handoff.script is not None
        assert handoff.assets is not None
        platform = handoff.platforms[0]
        video_path = Path(handoff.production.cuts[platform].video_path)
        script_payload = json.loads(Path(handoff.script.scripts[platform]).read_text(encoding="utf-8"))
        pack = json.loads(Path(handoff.assets.pack_path).read_text(encoding="utf-8"))
        style = self.catalog.style(handoff.style)
        spec = self.catalog.spec(platform)
        evaluation = self.catalog.evaluation
        rubric = merge_rubric(
            evaluation.get("defaults") or {},
            (evaluation.get("channels") or {}).get(handoff.channel),
            (evaluation.get("styles") or {}).get(handoff.style),
        )
        reference = {}
        if handoff.research:
            brief = json.loads(Path(handoff.research.brief_path).read_text(encoding="utf-8"))
            selected = next(topic for topic in brief["topics"] if topic["topic_id"] == brief["selected_topic_id"])
            reference = selected.get("reference_story") or {}
        frames = sample_frames(video_path, run_dir / "evaluation" / "frames")
        judge = HeuristicJudge() if handoff.dry_run else LlmJudge()
        report = EvaluateCut(FfmpegMediaProbe(), judge, self.services.similarity).execute(
            run_id=handoff.run_id,
            channel=handoff.channel,
            style_id=handoff.style,
            video_path=video_path,
            script_payload=script_payload,
            scenes=list(pack.get("scenes") or []),
            palette=handoff.palette,
            style={
                "caption_size": style.caption.font_size,
                "caption_margin_v": style.caption.margin_v,
                "caption_alignment": style.caption.alignment,
            },
            spec=spec.model_dump(),
            rubric=rubric,
            reference=reference,
            captions=_caption_cues(Path(handoff.assets.captions_path)),
            voice_duration=_voice_duration(Path(handoff.assets.voiceover_path)),
            frame_paths=frames,
            destination_dir=run_dir / "evaluation",
            dry_run=handoff.dry_run,
        )
        handoff.evaluation = EvaluationHandoff(
            report_path=str(run_dir / "evaluation" / "report.json"),
            markdown_path=str(run_dir / "evaluation" / "report.md"),
            passed=report.passed,
            retry_stage=report.retry_stage,
        )
        if report.passed:
            handoff.status = "evaluation_complete"
        store.write(handoff)
        return handoff

    def _retry_weakest(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        rubric = self.catalog.evaluation.get("defaults") or {}
        retry = rubric.get("retry") or {}
        if not retry.get("enabled", True) or not handoff.evaluation:
            raise QualityGateFailed(_eval_failure(handoff))
        pack = json.loads(Path(handoff.assets.pack_path).read_text(encoding="utf-8")) if handoff.assets else {}
        cost = pack.get("cost") or {}
        spent = float(cost.get("spent_usd") or 0.0)
        cap = float(cost.get("cap_usd") or self.catalog.style(handoff.style).cost_cap_usd)
        if spent >= cap:
            raise QualityGateFailed(_eval_failure(handoff) + " Cost cap leaves no room for a retry.")
        stage = handoff.evaluation.retry_stage or "production"
        handoff.eval_retried = True
        if stage == "script":
            handoff.status = "research_complete"
            handoff = self._script(handoff, run_dir, store)
            handoff = self._reference_gate(handoff, run_dir, store)
            handoff = self._assets(handoff, run_dir, store)
            handoff = self._production(handoff, run_dir, store)
        elif stage == "assets":
            handoff.status = "script_complete"
            handoff = self._assets(handoff, run_dir, store)
            handoff = self._production(handoff, run_dir, store)
        else:
            handoff.status = "assets_complete"
            handoff = self._production(handoff, run_dir, store)
        handoff = self._quality(handoff, run_dir, store)
        handoff = self._evaluate(handoff, run_dir, store)
        if not handoff.evaluation or not handoff.evaluation.passed:
            raise QualityGateFailed(_eval_failure(handoff))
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
            accounts=self._accounts_for(handoff),
            specs=self.catalog.platform_specs,
            dry_run=handoff.dry_run,
            destination=receipts_path,
            contains_synthetic_media=bool(
                handoff.quality.contains_synthetic_media if handoff.quality else False
            ),
            review_mode=handoff.review_mode,
        )
        handoff.publish = PublishHandoff(
            receipts_path=str(receipts_path),
            statuses={receipt.platform_id.value: receipt.status for receipt in receipts},
        )
        script_payload = scripts[handoff.platforms[0]]
        spoken = " ".join(beat.get("text", "") for beat in script_payload.get("beats") or [])
        youtube_url = next((receipt.url or "" for receipt in receipts if receipt.url), "")
        write_review_packet(
            run_dir=run_dir,
            video_path=Path(handoff.production.cuts[handoff.platforms[0]].video_path),
            title=str(script_payload.get("title") or (handoff.research.selected_title if handoff.research else "")),
            script_text=spoken,
            youtube_url=youtube_url,
            beat_count=max(len(script_payload.get("beats") or []), 1),
            duration=float(handoff.production.cuts[handoff.platforms[0]].duration_sec),
        )
        spent = 0.0
        if handoff.assets:
            pack = json.loads(Path(handoff.assets.pack_path).read_text(encoding="utf-8"))
            spent = float((pack.get("cost") or {}).get("spent_usd") or pack.get("spent_usd") or 0.0)
        write_public_job_summary(
            status="held_for_review" if handoff.review_mode else "publish_complete",
            quality_passed=bool(handoff.quality.passed) if handoff.quality else None,
            spent_usd=spent,
        )
        if handoff.review_mode:
            handoff.status = "held_for_review"
        else:
            handoff.status = "publish_complete"
            if (not handoff.dry_run) or self.catalog.pipeline.cadence.apply_to_dry_run:
                self.services.cadence.record(
                    day=datetime.now(UTC).date().isoformat(),
                    run_id=handoff.run_id,
                    channel_id=handoff.channel,
                )
        store.write(handoff)
        return handoff

    def _log(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        ledger_path = run_dir / "analytics" / "run.json"
        self.services.record_run.execute(handoff, ledger_path)
        handoff.analytics = AnalyticsHandoff(ledger_path=str(ledger_path))
        experiment = self._record_variant(handoff, run_dir)
        self._write_warehouse(handoff, experiment)
        if handoff.research and handoff.script:
            script_payload = json.loads(
                Path(next(iter(handoff.script.scripts.values()))).read_text(encoding="utf-8")
            )
            spoken = " ".join(beat.get("text", "") for beat in script_payload.get("beats") or [])
            self.services.archive.remember(
                run_id=handoff.run_id,
                topic_title=handoff.research.selected_title,
                script_text=spoken,
                sources=script_payload.get("sources") or [],
            )
        if handoff.assets:
            self.services.clip_usage.record(
                run_id=handoff.run_id,
                clip_ids=[
                    clip["clip_id"]
                    for clip in json.loads(Path(handoff.assets.pack_path).read_text(encoding="utf-8")).get(
                        "clips", []
                    )
                ],
            )
        handoff.status = "logged" if handoff.status != "held_for_review" else "held_for_review"
        store.write(handoff)
        return handoff


def _eval_failure(handoff: HandoffDocument) -> str:
    if not handoff.evaluation:
        return "Evaluation did not produce a report."
    payload = json.loads(Path(handoff.evaluation.report_path).read_text(encoding="utf-8"))
    failed = [item["detail"] for item in payload.get("checks") or [] if not item.get("passed")]
    return "Evaluation failed: " + "; ".join(failed[:4])


def _caption_cues(path: Path) -> list[dict]:
    if not path.exists():
        return []
    cues: list[dict] = []
    blocks = path.read_text(encoding="utf-8").strip().split("\n\n")
    for block in blocks:
        lines = [line for line in block.splitlines() if line.strip()]
        timing = next((line for line in lines if "-->" in line), "")
        if not timing:
            continue
        start_raw, end_raw = [part.strip() for part in timing.split("-->")]
        cues.append({"start": _srt_seconds(start_raw), "end": _srt_seconds(end_raw)})
    return cues


def _srt_seconds(value: str) -> float:
    hours, minutes, rest = value.replace(",", ".").split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(rest)


def _voice_duration(path: Path) -> float:
    if not path.exists():
        return 0.0
    import subprocess

    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        check=False,
        capture_output=True,
        text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 0.0


def _load_render_evidence(path: str) -> dict:
    """The render's own evidence, read through the production handoff. Missing means empty."""

    if not path or not Path(path).is_file():
        return {}
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _numbers_to_check(beats: list[dict]) -> list[dict]:
    """Every on-screen number, so the reviewer can confirm it before approving."""

    found = []
    for beat in beats:
        text = str(beat.get("text") or "")
        if any(char.isdigit() for char in text):
            found.append(
                {"line": text, "claim": str(beat.get("claim") or ""), "sources": list(beat.get("source_ids") or [])}
            )
    return found


def _advisory_vision_gate(
    gate: GateResult,
    reviews: list[dict],
    *,
    min_subject: float,
    min_text: float,
    min_overall: float,
    min_style: float,
) -> GateResult:
    """In review mode a person watches before anything goes public, so weak frames are advice, not a block."""

    low = []
    for index, review in enumerate(reviews, start=1):
        scores_low = (
            float(review.get("subject_score") or 0) < min_subject
            or float(review.get("text_score") or 0) < min_text
            or float(review.get("overall_score") or 0) < min_overall
            or (min_style > 0 and "style_score" in review and float(review.get("style_score") or 0) < min_style)
            or review.get("photoreal_subject") is False
            or review.get("text_readable") is False
        )
        if scores_low:
            low.append(index)
    frames = ", ".join(str(index) for index in low) or "none"
    return GateResult(
        "vision_review",
        True,
        f"Advice for your review, not a block: frames {frames} of {len(reviews)} scored under the bar. "
        f"First note: {gate.detail}",
        score=gate.score,
    )

