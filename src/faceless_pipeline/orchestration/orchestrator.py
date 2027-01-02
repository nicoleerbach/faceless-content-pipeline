from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from faceless_pipeline.assets.application.acl import script_view_from_payload
from faceless_pipeline.assets.application.sharing import ANY_SHOT, PACK, PackInputs, RunAssets, digest_of, file_sha256
from faceless_pipeline.config.loader import ConfigCatalog, load_catalog
from faceless_pipeline.config.schemas import PlatformAccountConfig
from faceless_pipeline.config.style_picker import choose_style
from faceless_pipeline.evaluation.application.destination import DestinationEvaluationInput
from faceless_pipeline.evaluation.application.rubric import merge_rubric
from faceless_pipeline.evaluation.domain.model import EvaluationReport
from faceless_pipeline.infrastructure.composition import PipelineServices
from faceless_pipeline.infrastructure.review_packet import write_public_job_summary, write_review_packet
from faceless_pipeline.infrastructure.run_lock import RunLock
from faceless_pipeline.infrastructure.run_settings import RunSettings
from faceless_pipeline.infrastructure.style_locks import JsonStyleLockStore
from faceless_pipeline.orchestration.handoff import (
    AnalyticsHandoff,
    AssetHandoff,
    EvaluationHandoff,
    HandoffDocument,
    HandoffStore,
    PlanHandoff,
    ProductionCutHandoff,
    ProductionHandoff,
    PublishHandoff,
    QualityHandoff,
    ResearchHandoff,
    ScriptHandoff,
)
from faceless_pipeline.orchestration.retry import with_retries
from faceless_pipeline.publishing.application.acl import PublicationFormatLimits, plan_from_cut
from faceless_pipeline.publishing.application.binding import publication_binding, report_binding, rules_fingerprint
from faceless_pipeline.publishing.application.eligibility import (
    ArtifactEvidence,
    EligibilityInput,
    EvaluationEvidence,
    PublicationDraft,
    PublicationEligibility,
    QualityEvidence,
)
from faceless_pipeline.publishing.domain.model import (
    UPLOAD_SUFFIX,
    EligibilityDecision,
    PublicationPlan,
    upload_provider,
)
from faceless_pipeline.quality.application.assess_destination import (
    DestinationQualityInput,
    DestinationQualityResult,
    unavailable_quality,
)
from faceless_pipeline.quality.application.assess_reference import ReferenceQualityInput
from faceless_pipeline.quality.application.report_run import (
    DestinationAssessment,
    QualityReportInput,
    write_quality_report,
)
from faceless_pipeline.quality.domain.model import GateResult, SourceCitation
from faceless_pipeline.quality.domain.services import CadencePolicy
from faceless_pipeline.scripting.application.acl import topic_from_brief_payload
from faceless_pipeline.shared_kernel.errors import (
    ExternalOperationBlocked,
    QualityGateFailed,
    ResumeRefused,
    RunPaused,
)
from faceless_pipeline.shared_kernel.identity import NicheId, RunId
from faceless_pipeline.shared_kernel.media import Duration, FrameSize
from faceless_pipeline.shared_kernel.palette import lock_palette
from faceless_pipeline.shared_kernel.safe_errors import safe_detail, scrub_text

logger = logging.getLogger(__name__)

STAGE_ORDER = [
    "research_complete",
    "script_complete",
    "assets_complete",
    "production_complete",
    "publish_complete",
    "logged",
]
# Work is left that could still spend money or post.
UNPUBLISHED = {
    "created",
    "research_complete",
    "script_complete",
    "assets_complete",
    "production_complete",
    "evaluation_complete",
    "partially_complete",
    "destinations_blocked",
}

BEFORE_ASSETS = {"created", "research_complete", "script_complete"}
# What a retry after evaluation can go back to, and the status from which each one runs.
RETRY_FROM = {"script": "research_complete", "assets": "script_complete", "production": "assets_complete"}
RETRY_ORDER = list(RETRY_FROM)


class PipelineOrchestrator:
    def __init__(self, services: PipelineServices, root: Path) -> None:
        self.services = services
        self.root = root
        self.catalog: ConfigCatalog = services.catalog
        # Set at the start of every run, before its first stage.
        self.settings: RunSettings
        # What publishing was allowed to send in this pass, by destination.
        self._approved: dict[str, PublicationPlan] = {}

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
        if resume_run_id and count == 1 and not force:
            run_dir = self._run_dir(RunId(resume_run_id))
            if run_dir.exists() and not HandoffStore(run_dir).exists():
                raise ResumeRefused(f"Run {resume_run_id} has no handoff, so how it was started is unknown")
            if HandoffStore(run_dir).exists():
                requested = {
                    "platforms": platforms,
                    "style": style_id,
                    "voice": voice_id,
                    "cost_mode": cost_mode,
                    "target_length_sec": target_length_sec,
                    "topic": topic,
                }
                return [
                    self._resume(
                        run_dir,
                        niche_id=niche_id,
                        channel_id=channel.channel_id if channel else "",
                        hold_for_review=review_mode is True,
                        requested=requested,
                    )
                ]
        niche = self.catalog.niche(niche_id)
        locks = JsonStyleLockStore(self.root / self.catalog.pipeline.paths.runs / "style_locks.json")
        voice = voice_id or (channel.voice if channel else niche.default_voice)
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
                    target_length_sec=target_length_sec,
                    count_index=index,
                    force=force,
                    review_mode=(
                        channel is None
                        or (channel.require_approval if review_mode is None else review_mode)
                    ),
                    topic=topic or "",
                    channel_id=channel.channel_id if channel else "",
                    requested={"style": style_id, "voice": voice_id, "cost_mode": cost_mode},
                )
            )
        return documents

    def _run_one(
        self,
        *,
        run_id: RunId,
        niche_id: str,
        platforms: list[str],
        target_length_sec: float | None,
        count_index: int,
        force: bool,
        review_mode: bool,
        topic: str = "",
        channel_id: str = "",
        requested: dict[str, str | None] | None = None,
    ) -> HandoffDocument:
        run_dir = self._run_dir(run_id)
        store = HandoffStore(run_dir)
        with RunLock(run_dir) as lock:
            if run_dir.exists():
                # Only --force starts over in an existing folder. What it paid for or posted still counts.
                lock.acquire()
                self.services.journal.bind(run_dir)
                self._require_clear_record(run_dir, starting_over=True)
            # Saved first, so a handoff never names a plan that is not there.
            plan, reference = self.services.planner.create(
                run_dir,
                run_id=run_id.value,
                channel_id=channel_id,
                niche_id=niche_id,
                platforms=platforms,
                dry_run=self.services.dry_run,
                hold_for_review=review_mode,
                video_index=count_index,
                topic=topic,
                length_sec=target_length_sec,
                **(requested or {}),
            )
            settings = self.services.planner.settings_for(plan)
            # Stages read each destination's voice and length from the settings. The handoff names the first's.
            first = plan.content.destinations[0]
            handoff = HandoffDocument(
                run_id=run_id.value,
                niche=niche_id,
                platforms=platforms,
                style=plan.content.style,
                voice=first.voice,
                cost_mode=plan.content.cost_mode,
                dry_run=self.services.dry_run,
                target_length_sec=plan.execution.dry_run_length_sec or first.target_length_sec,
                count_index=count_index,
                review_mode=review_mode,
                topic=topic,
                channel=channel_id,
                plan=PlanHandoff(path=reference.path, sha256=reference.sha256),
                preview=plan.is_preview,
            )
            store.write(handoff)
            lock.acquire()
            self.settings = settings
            self.services.use(settings, run_dir)
            self._enforce_cadence(handoff)
            return self._advance(handoff, run_dir, store, force=force)

    def _run_dir(self, run_id: RunId) -> Path:
        return self.root / self.catalog.pipeline.paths.runs / run_id.value

    def _resume(
        self,
        run_dir: Path,
        *,
        niche_id: str,
        channel_id: str,
        hold_for_review: bool,
        requested: dict[str, object],
    ) -> HandoffDocument:
        """Continue a run with its own choices, held to today's rules. A refusal changes nothing."""
        store = HandoffStore(run_dir)
        with RunLock(run_dir) as lock:
            lock.acquire()
            handoff = store.read_to_resume()
            logger.info("Resuming run %s from status %s", handoff.run_id, handoff.status)
            self._require_same_run(handoff, run_dir, niche_id, channel_id)
            self.services.journal.bind(run_dir)
            self._require_clear_record(run_dir, starting_over=False)
            if handoff.status in {"logged", "failed"}:
                return handoff
            recorded = handoff.to_json()
            ignored = sorted(name for name, value in requested.items() if value and value != recorded[name])
            if ignored:
                logger.warning("Resume keeps the run's own %s and ignores the request", ", ".join(ignored))
            unpublished = handoff.status in UNPUBLISHED
            planner = self.services.planner
            if handoff.plan:
                settings = planner.reopen(
                    run_dir,
                    path=handoff.plan.path,
                    sha256=handoff.plan.sha256,
                    recorded=recorded,
                    revalidate=unpublished,
                    assets_ahead=handoff.status in BEFORE_ASSETS,
                )
            else:
                settings = planner.unplanned(run_dir, recorded)
            self.settings = settings
            self.services.use(settings, run_dir)
            if unpublished:
                budget = self.services.cost_budget
                uploaded = all(self._uploaded(platform) is not None for platform in handoff.platforms)
                # A live run still has external actions ahead until its video is up.
                spending = handoff.status in BEFORE_ASSETS or not (handoff.dry_run or uploaded)
                if spending and not budget.can_spend(0.0):
                    raise ResumeRefused(
                        f"The run has spent ${budget.spent_usd:.2f}, over its ${budget.cap_usd:.2f} cap"
                    )
                # A video that is already up needs its records finished, not another slot.
                self._enforce_cadence(handoff)
                if (hold_for_review or settings.require_approval) and not handoff.review_mode:
                    handoff.review_mode = True
                    store.write(handoff)
                if self._below_minimum(handoff) and not handoff.preview:
                    handoff.preview = True
                    store.write(handoff)
            return self._advance(handoff, run_dir, store)

    def _require_same_run(
        self, handoff: HandoffDocument, run_dir: Path, niche_id: str, channel_id: str
    ) -> None:
        if handoff.run_id != run_dir.name:
            raise ResumeRefused(f"The handoff in {run_dir.name} belongs to run {handoff.run_id}")
        if handoff.dry_run != self.services.dry_run:
            mode = "a dry run. Resume it with --dry-run" if handoff.dry_run else "live. Resume it with --live"
            raise ResumeRefused(f"Run {handoff.run_id} was started as {mode}")
        if not (handoff.dry_run or handoff.channel or handoff.plan):
            raise ResumeRefused(f"Live run {handoff.run_id} does not say its channel, so its approval rule is unknown")
        # Runs from before channels were recorded name only their niche.
        if handoff.niche != niche_id or (handoff.channel and handoff.channel != channel_id):
            raise ResumeRefused(
                f"Run {handoff.run_id} belongs to {handoff.channel or handoff.niche}, not {channel_id or niche_id}"
            )

    def _require_clear_record(self, run_dir: Path, *, starting_over: bool) -> None:
        """Nothing may be unclear, and an existing upload may not be followed by a second one."""
        journal = self.services.journal
        journal.require_settled()
        if starting_over and self._any_uploaded():
            raise ExternalOperationBlocked("This run already uploaded its video. Start a new run instead of --force.")
        if not HandoffStore(run_dir).exists():
            return
        receipts = run_dir / "publishing" / "receipts.json"
        rows = json.loads(receipts.read_text(encoding="utf-8")) if receipts.exists() else []
        posted = [row for row in rows if row.get("remote_id") and not row.get("dry_run")]
        # One destination's journaled upload explains only its own receipt.
        if all(row.get("platform") and self._uploaded(row["platform"]) is not None for row in posted):
            return
        # Uploaded before uploads were journaled.
        if starting_over or HandoffStore(run_dir).read().status in UNPUBLISHED:
            raise ExternalOperationBlocked("This run's receipts already show an upload, so it is not posted again")

    def _uploaded(self, platform: str) -> dict | None:
        """The journal's record of this destination's finished upload."""
        return self.services.journal.result(upload_provider(platform))

    def _any_uploaded(self) -> bool:
        return any(
            item["event"] == "completed" and item["provider"].endswith(UPLOAD_SUFFIX)
            for item in self.services.journal.records.values()
        )

    def _advance(
        self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore, *, force: bool = False
    ) -> HandoffDocument:
        retries = self.catalog.pipeline.runtime.retries
        backoff = self.catalog.pipeline.runtime.retry_backoff_sec
        self.services.guard(lambda provider, amount: self._before_external(handoff, provider, amount))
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
            revisiting = handoff.status in {"partially_complete", "destinations_blocked"}
            if revisiting and handoff.script and handoff.script.reference_failures:
                handoff = self._reference_gate(handoff, run_dir, store)
            if revisiting and handoff.script:
                blocked = set(handoff.script.reference_failures)
                packs = handoff.assets.packs if handoff.assets else {}
                missing = [name for name in handoff.platforms if name not in blocked and name not in packs]
                if missing and (not handoff.assets or handoff.assets.packs):
                    handoff = self._assets(handoff, run_dir, store)
                    handoff = self._production(handoff, run_dir, store)
            if force or handoff.status == "production_complete" or revisiting:
                handoff = with_retries(
                    lambda: self._quality(handoff, run_dir, store),
                    attempts=1,
                    backoff_sec=backoff,
                    label="quality",
                )
            if (force or handoff.status == "production_complete" or revisiting) and handoff.quality:
                handoff = self._evaluate(handoff, run_dir, store)
                if handoff.evaluation and handoff.evaluation.failed:
                    retried = self._retried_destinations(handoff)
                    remaining = [name for name in handoff.evaluation.failed if name not in retried]
                    if remaining and self.services.cost_budget.spent_usd < self.services.cost_budget.cap_usd:
                        handoff = self._retry_weakest(handoff, run_dir, store)
                    elif len(handoff.platforms) == 1:
                        suffix = " Cost cap leaves no room for a retry." if remaining else ""
                        raise QualityGateFailed(_eval_failure(handoff) + suffix)
            if (
                (force or handoff.status in {"production_complete", "evaluation_complete",
                                             "partially_complete", "destinations_blocked"})
                and handoff.quality and (handoff.quality.passed or handoff.quality.shared_passed is True)
                and handoff.evaluation and (handoff.evaluation.passed or handoff.evaluation.shared_passed is True)
            ):
                # Retries each destination by itself, so one that is done is not sent through again.
                handoff = self._publish(handoff, run_dir, store)
            if force or handoff.status in {"publish_complete", "held_for_review"}:
                handoff = with_retries(
                    lambda: self._log(handoff, run_dir, store),
                    attempts=retries,
                    backoff_sec=backoff,
                    label="analytics",
                )
        except RunPaused as exc:
            # The status stays, so the run can resume where it stopped.
            handoff.errors.append(safe_detail(exc))
            store.write(handoff)
            raise
        except Exception as exc:
            handoff.status = "failed"
            handoff.errors.append(safe_detail(exc))
            store.write(handoff)
            raise
        return handoff

    def _research(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        brief_path = run_dir / "research" / "brief.json"
        brief = self.services.discover.execute(
            run_id=RunId(handoff.run_id),
            niche_id=NicheId(handoff.niche),
            niche=self.settings.niche,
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
        style = self.settings.style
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

    @staticmethod
    def _redo(handoff: HandoffDocument, stage: str) -> list[str]:
        """The destinations whose output of this stage is made again after a failed evaluation."""
        evaluation = handoff.evaluation
        if not handoff.eval_retried or not evaluation or evaluation.passed:
            return []
        # Older runs recorded one stage for all failures, and before that evaluated only the first destination.
        stages = evaluation.retry_stages or dict.fromkeys(
            evaluation.failed or handoff.platforms[:1], evaluation.retry_stage or "production"
        )
        reached = RETRY_ORDER[: RETRY_ORDER.index(stage) + 1]
        active = evaluation.retrying
        return [
            platform for platform in handoff.platforms
            if stages.get(platform) in reached and (active is None or platform in active)
        ]

    def _untouched(self, handoff: HandoffDocument, stage: str) -> list[str]:
        """The evaluated destinations whose output of this stage a retry leaves as it is."""
        redo = self._redo(handoff, stage)
        if not redo or not handoff.evaluation:
            return []
        return [name for name in handoff.platforms if name not in redo]

    @staticmethod
    def _one_per_pack(handoff: HandoffDocument) -> list[str]:
        """One destination for each asset pack, the first destination first."""
        assert handoff.assets is not None
        found: dict[str, str] = {}
        for platform in handoff.platforms:
            if handoff.assets.packs and platform not in handoff.assets.packs:
                continue
            found.setdefault(handoff.assets.pack_for(platform), platform)
        return list(found.values())

    def _packs(self, handoff: HandoffDocument) -> list[dict]:
        """Readable packs for reporting only; execution validates its own required artifacts."""
        if not handoff.assets:
            return []
        packs = []
        for platform in self._one_per_pack(handoff):
            try:
                packs.append(_read_json(handoff.assets.pack_for(platform)))
            except (OSError, ValueError):
                # A completed destination may no longer have its local copy.
                continue
        return packs

    def _script(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        assert handoff.research is not None
        brief_payload = json.loads(Path(handoff.research.brief_path).read_text(encoding="utf-8"))
        topic = topic_from_brief_payload(brief_payload)
        niche = self.settings.niche
        redo = self._redo(handoff, "script")
        scripts = self.services.write_scripts.execute(
            niche=niche,
            topic=topic,
            platforms=redo or handoff.platforms,
            specs=self.settings.specs,
            target_lengths=self.settings.script_length_sec,
            prompt_template=self.settings.script_prompt,
            destination_dir=run_dir / "script",
            art_direction=self._art_direction(),
            layouts=list(self.settings.style.layouts),
            motions=list(self.settings.style.motions),
        )
        # A retry rewrites only the destinations that failed.
        kept = handoff.script if redo else None
        handoff.script = ScriptHandoff(
            scripts={
                **(kept.scripts if kept else {}),
                **{platform: str(run_dir / "script" / f"{platform}.json") for platform in scripts},
            },
            word_counts={
                **(kept.word_counts if kept else {}),
                **{platform: script.word_count() for platform, script in scripts.items()},
            },
        )
        handoff.status = "script_complete"
        store.write(handoff)
        return handoff

    def _reference_gate(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        niche = self.settings.niche
        if niche.script.mode != "reference_story":
            return handoff
        assert handoff.research is not None
        assert handoff.script is not None
        brief = json.loads(Path(handoff.research.brief_path).read_text(encoding="utf-8"))
        selected = next(topic for topic in brief["topics"] if topic["topic_id"] == brief["selected_topic_id"])
        reference = selected.get("reference_story") or {}
        transcript = self._reference_transcript(selected)
        completed = self._completed_destinations(handoff)
        results = {}
        for platform in handoff.platforms:
            if platform in completed:
                continue
            try:
                results[platform] = self.services.assess_reference.execute(
                    ReferenceQualityInput(
                        beats=_read_json(handoff.script.scripts[platform]).get("beats") or [],
                        reference=reference,
                        transcript=transcript,
                    )
                )
            except (OSError, ValueError, KeyError, QualityGateFailed) as exc:
                results[platform] = GateResult("reference_fidelity", False, safe_detail(exc))
        if not results:
            return handoff
        failed = {platform: item for platform, item in results.items() if not item.passed}
        result = next(iter(results.values()))
        if failed:
            detail = "; ".join(_named(handoff, platform, item.detail) for platform, item in failed.items())
            result = replace(result, passed=False, detail=detail)
        report_path = run_dir / "quality" / "reference.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps({"passed": result.passed, "detail": result.detail, "gate": result.name}, indent=2) + "\n",
            encoding="utf-8",
        )
        handoff.script.reference_failures = {platform: item.detail for platform, item in failed.items()}
        if failed and len(handoff.platforms) == 1:
            handoff.errors.append(result.detail)
            handoff.status = "failed"
            store.write(handoff)
            raise QualityGateFailed(result.detail)
        if failed and not completed and len(failed) == len(handoff.platforms):
            handoff.status = "destinations_blocked"
            store.write(handoff)
            raise RunPaused("Every destination failed its reference check: " + result.detail)
        store.write(handoff)
        return handoff

    def _assets(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        """A voiceover, captions and visuals for each destination, from its own script, voice and length."""
        assert handoff.script is not None
        settings = self.settings
        try:
            piper = self.services.planner.require_providers(settings)
        except ResumeRefused as exc:
            raise RunPaused(str(exc)) from exc
        folder = run_dir / "assets"
        shared = RunAssets(folder)
        redo = self._redo(handoff, "assets")
        kept = self._kept_packs(handoff, shared)
        shared.finished += [_read_json(path) for path in _unique(kept.values()) if path.is_file()]
        # A pack that another destination still uses is never overwritten.
        taken = {path.parent for path in kept.values()}
        paths: dict[str, Path] = {}
        packs: dict[str, str] = {}
        completed = self._completed_destinations(handoff)
        for platform in handoff.platforms:
            if handoff.script.reference_failures.get(platform) and platform not in completed:
                continue
            if platform in kept:
                packs[platform] = str(kept[platform])
                continue
            inputs = self._pack_inputs(handoff, platform, attempt="evaluation retry" if platform in redo else "")
            if inputs.sha256 not in paths:
                homes = (_destination_dir(handoff, folder, platform), folder / platform, folder / f"{platform}-retry")
                work_dir = next(home for home in homes if home not in taken)
                taken.add(work_dir)
                pack = shared.saved_pack(work_dir, inputs)
                if pack is None:
                    self._source_pack(handoff, platform, inputs, shared, work_dir, piper.get(platform))
                    pack = _read_json(work_dir / PACK)
                shared.finished.append(pack)
                paths[inputs.sha256] = work_dir / PACK
            packs[platform] = str(paths[inputs.sha256])
        first_platform = next(name for name in handoff.platforms if name in packs)
        first_path = Path(packs[first_platform])
        first = _read_json(first_path) if first_path.is_file() else {
            "voiceover_path": handoff.assets.voiceover_path, "captions_path": handoff.assets.captions_path,
        }
        made = shared.finished
        handoff.assets = AssetHandoff(
            pack_path=packs[first_platform],
            voiceover_path=first["voiceover_path"],
            captions_path=first["captions_path"],
            clip_paths=_unique(clip["path"] for pack in made for clip in pack["clips"]),
            reused_clip_ids=_unique(name for pack in made for name in pack["reused_clip_ids"]),
            generated_clip_ids=_unique(name for pack in made for name in pack["generated_clip_ids"]),
            packs=packs,
        )
        handoff.status = "assets_complete"
        store.write(handoff)
        return handoff

    def _kept_packs(self, handoff: HandoffDocument, shared: RunAssets) -> dict[str, Path]:
        """The packs that a retry after evaluation leaves as they are, for the destinations that use them."""
        kept: dict[str, Path] = {}
        if not handoff.assets:
            return kept
        completed = self._completed_destinations(handoff)
        for platform in self._untouched(handoff, "assets"):
            if handoff.assets.packs and platform not in handoff.assets.packs:
                continue
            path = Path(handoff.assets.pack_for(platform))
            if platform in completed:
                kept[platform] = path
                continue
            pack = _read_json(path) if path.exists() else {}
            if pack.get("inputs_sha256"):
                intact = shared.saved_pack(path.parent, self._pack_inputs(handoff, platform, attempt="")) is not None
            else:
                # An older pack speaks the first destination's script, so it ends when that one is rewritten.
                files = [pack.get("voiceover_path"), pack.get("captions_path")]
                files += [clip["path"] for clip in pack.get("clips") or []]
                rewritten = handoff.platforms[0] in self._redo(handoff, "script")
                intact = not rewritten and all(name and Path(name).exists() for name in files)
                if intact:
                    # Protects its clips from being replaced by new ones of the same name.
                    shared.remember_shots(
                        {clip["clip_id"]: ANY_SHOT for clip in pack["clips"] if clip["clip_id"] not in shared.shots}
                    )
            if intact:
                kept[platform] = path
        return kept

    def _pack_inputs(self, handoff: HandoffDocument, platform: str, *, attempt: str) -> PackInputs:
        assert handoff.script is not None
        settings, quality = self.settings, self.catalog.pipeline.quality
        spec, voice = settings.specs[platform], settings.voices[platform]
        return PackInputs(
            script=script_view_from_payload(_read_json(handoff.script.scripts[platform])),
            voice=voice.voice,
            speech=tuple((step.provider, step.model_sha256) for step in voice.speech),
            target_length_sec=float(settings.script_length_sec[platform] or spec.preferred_length_sec),
            frame=FrameSize(spec.width, spec.height),
            common={
                "style": settings.style.model_dump(mode="json"),
                "visuals": list(settings.visuals),
                "reuse_threshold": settings.reuse_threshold,
                "max_reuse": quality.max_clip_reuse_per_video,
                "min_line_match": quality.min_line_match_score,
                "palette": handoff.palette,
                "niche": handoff.niche,
            },
            attempt=attempt,
        )

    def _source_pack(
        self,
        handoff: HandoffDocument,
        platform: str,
        inputs: PackInputs,
        shared: RunAssets,
        work_dir: Path,
        piper: Path | None,
    ) -> None:
        # Counted again for each destination, so a request that another one already paid for is replayed
        # and not bought twice. A retry after evaluation asks for new visuals on purpose.
        self.services.journal.begin_attempt(inputs.attempt)
        settings, quality = self.settings, self.catalog.pipeline.quality
        style = settings.style
        self.services.source_assets.execute(
            script=inputs.script,
            voice=inputs.voice,
            style=style,
            spec=settings.specs[platform],
            fallback_chain=list(settings.visuals),
            reuse_threshold=settings.reuse_threshold,
            max_reuse=quality.max_clip_reuse_per_video,
            target_length=Duration(inputs.target_length_sec),
            work_dir=work_dir,
            niche_id=handoff.niche,
            synthesizer=self.services.synthesizer(
                inputs.voice,
                settings.voices[platform].speech,
                journal=self.services.journal,
                budget=self.services.cost_budget,
                piper_model=piper,
            ),
            recent_counts=self.services.clip_usage.recent_counts(quality.recent_video_window),
            max_across_recent=quality.max_clip_reuse_across_recent_videos,
            min_line_match=quality.min_line_match_score,
            visual_mode=style.visual_mode,
            art_direction=style.art_direction,
            palette=handoff.palette,
            cost_budget=self.services.cost_budget,
            inputs=inputs,
            shared=shared,
        )

    def _production(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        assert handoff.assets is not None
        cuts: dict[str, ProductionCutHandoff] = {}
        untouched = self._untouched(handoff, "production")
        earlier = handoff.production.cuts if handoff.production else {}
        completed = self._completed_destinations(handoff)
        redo = self._redo(handoff, "production")
        for platform in handoff.platforms:
            if platform in completed:
                if platform in earlier:
                    cuts[platform] = earlier[platform]
                continue
            if handoff.script and handoff.script.reference_failures.get(platform):
                continue
            pack_path = Path(handoff.assets.pack_for(platform))
            pack_sha256 = file_sha256(pack_path)
            pack = _read_json(pack_path)
            cut = earlier.get(platform)
            # A retry renders only what failed or whose pack changed. Older cuts did not record their pack.
            # Older packs are never written again, so the one still in use is the one such a cut was made from.
            if cut and (platform in untouched or platform not in redo) and Path(cut.video_path).exists():
                made_from = cut.pack_sha256 or (None if pack.get("inputs_sha256") else pack_sha256)
                if made_from == pack_sha256:
                    cuts[platform] = cut
                    continue
            master = self.services.render_cut.execute(
                pack_payload=pack,
                spec=self.settings.specs[platform],
                style=self.settings.style,
                platform_id=platform,
                destination_dir=run_dir / "production",
            )
            cuts[platform] = ProductionCutHandoff(
                video_path=str(master.video_path),
                thumbnail_path=str(master.thumbnail_path),
                duration_sec=master.duration.seconds,
                pack_sha256=pack_sha256,
            )
        handoff.production = ProductionHandoff(cuts=cuts)
        handoff.status = "production_complete"
        store.write(handoff)
        return handoff

    def _record_variant(self, handoff: HandoffDocument, run_dir: Path) -> dict | None:
        if not handoff.channel or not handoff.research or not handoff.script or not handoff.production:
            return None
        from faceless_pipeline.improvement.application.record_variant import RecordVariant, build_variant

        scripts = _report_scripts(handoff)
        platform = next(
            (name for name in handoff.platforms if name in scripts and name in handoff.production.cuts), None
        )
        if platform is None:
            return None
        script_payload = scripts[platform]
        beats = script_payload.get("beats") or []
        style = self.settings.style
        score = None
        if handoff.evaluation:
            path = handoff.evaluation.reports.get(platform) or handoff.evaluation.report_path
            checks = _read_json(path).get("checks") or [] if Path(path).is_file() else []
            if checks:
                score = sum(float(item.get("score") or 0.0) for item in checks) / len(checks)
        video_id = ""
        if handoff.publish:
            receipts = json.loads(Path(handoff.publish.receipts_path).read_text(encoding="utf-8"))
            own = (row for row in receipts if row.get("platform") == platform)
            video_id = str(next(own, {}).get("remote_id") or "")
        record = build_variant(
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
        cost = _latest_cost(self._packs(handoff))
        if (cost.get("spent_usd") or 0.0) < self.services.cost_budget.spent_usd:
            cost["spent_usd"] = self.services.cost_budget.spent_usd
        if cost.get("cap_usd") is None:
            cost["cap_usd"] = self.services.cost_budget.cap_usd
        if not cost.get("entries"):
            cost["entries"] = list(self.services.cost_budget.entries)
        style = self.settings.style
        warehouse = ProjectWarehouse(
            JsonWarehouseStore(self.root / self.catalog.pipeline.paths.runs / "warehouse")
        )
        scripts = _report_scripts(handoff)
        for platform in handoff.platforms:
            # Never attribute another destination's script or cut to a missing local artifact.
            if platform not in scripts or platform not in handoff.production.cuts:
                continue
            script_payload = scripts[platform]
            beats = script_payload.get("beats") or []
            receipt = next((item for item in receipts if item.get("platform") == platform), {})
            video_id = str(receipt.get("remote_id") or handoff.run_id)
            score = None
            evaluation = None
            if handoff.evaluation:
                path = handoff.evaluation.reports.get(platform)
                evaluation = _read_json(path) if path and Path(path).is_file() else None
                checks = (evaluation or {}).get("checks") or []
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
                voice=self.settings.voices[platform].voice_id,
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

    def _planned_llm(self) -> str | None:
        return self.settings.planned.llm_model if self.settings.planned else None

    def _art_direction(self) -> str:
        style = self.settings.style
        prompts = " ".join(
            part for part in (style.art_direction, style.visual_prompts.hero, style.visual_prompts.context) if part
        )
        return prompts.strip()

    def _short_cuts(self, handoff: HandoffDocument, only: str | None = None) -> str:
        """Names finished cuts below their minimum length."""
        floors = self.settings.min_length_sec
        return "; ".join(
            f"{platform} lasts {handoff.production.cuts[platform].duration_sec:.2f}s, "
            f"below the required {floors[platform]:g}s"
            for platform in self._too_short(handoff)
            if only in (None, platform)
        )

    def _too_short(self, handoff: HandoffDocument) -> list[str]:
        cuts = handoff.production.cuts if handoff.production else {}
        # Written so that a duration that is not a number counts as short.
        return [name for name, cut in cuts.items() if not cut.duration_sec >= self.settings.min_length_sec[name]]

    @staticmethod
    def _script_path(handoff: HandoffDocument, platform: str) -> Path:
        """The script this destination's cut speaks. An older pack speaks the first one on every platform."""
        assert handoff.script is not None
        assert handoff.assets is not None
        own = _read_json(handoff.assets.pack_for(platform)).get("inputs_sha256")
        return Path(handoff.script.scripts[platform if own else handoff.platforms[0]])

    def _evidence(self, handoff: HandoffDocument, platform: str) -> list:
        """What a check of this destination looks at: its cut, pack, script and platform rules."""
        assert handoff.assets is not None
        assert handoff.production is not None
        return [
            file_sha256(Path(handoff.production.cuts[platform].video_path)),
            file_sha256(Path(handoff.assets.pack_for(platform))),
            file_sha256(self._script_path(handoff, platform)),
            self.settings.specs[platform].model_dump(mode="json"),
        ]

    def _below_minimum(self, handoff: HandoffDocument) -> bool:
        """Only a dry run may be asked to be shorter than its minimum. Live targets are refused when planned."""
        floors = [self.settings.min_length_sec[name] for name in handoff.platforms]
        return handoff.dry_run and (handoff.target_length_sec or 0.0) < max(floors)

    def _before_external(self, handoff: HandoffDocument, provider: str, amount_usd: float) -> None:
        """Runs just before every paid request, language model request and upload, on config read again now."""
        try:
            catalog = load_catalog(self.root)
            rules = self.services.planner.rules_now(catalog, self.settings, handoff.to_json())
            self._enforce_cadence(handoff, catalog)
        except Exception as exc:  # noqa: BLE001 - rules that cannot be confirmed do not allow anything
            raise RunPaused(scrub_text(f"Stopped before {provider}: {exc}")) from exc
        budget = self.services.cost_budget
        budget.cap_usd = min(budget.cap_usd, rules.max_cost_usd)
        if not budget.can_spend(amount_usd):
            raise RunPaused(
                f"Stopped before {provider}: ${budget.spent_usd:.2f} spent plus ${amount_usd:.4f} "
                f"is over the ${budget.cap_usd:.2f} cap"
            )
        target = PublicationEligibility.upload_target(provider, handoff.platforms, handoff.dry_run)
        if not target.is_upload:
            return
        if target.refusal:
            raise RunPaused(target.refusal)
        assert target.platform is not None
        platform = target.platform
        plan = self._approved.get(platform) or self._publication(handoff, platform, self.settings.accounts[platform])
        decision = self._publication_decision(handoff, plan)
        if not decision.eligible:
            raise RunPaused(f"Stopped before the upload: {'; '.join(decision.reasons)}")

    def _publication(
        self, handoff: HandoffDocument, platform: str, account: PlatformAccountConfig
    ) -> PublicationPlan:
        """Exactly what this destination would be sent, and to which account."""
        assert handoff.production is not None
        assert handoff.script is not None
        return plan_from_cut(
            platform_id=platform,
            video_path=Path(handoff.production.cuts[platform].video_path),
            script_payload=_read_json(handoff.script.scripts[platform]),
            account=account,
            spec=self.settings.specs[platform],
            dry_run=handoff.dry_run,
            contains_synthetic_media=self._synthetic(handoff, platform),
            held_for_review=handoff.review_mode,
        )

    def _publishing(self, handoff: HandoffDocument) -> PublicationEligibility:
        # The legacy planner needs only these execution choices, not the handoff or artifacts.
        recorded = {
            "niche": handoff.niche,
            "channel": handoff.channel,
            "style": handoff.style,
            "voice": handoff.voice,
            "cost_mode": handoff.cost_mode,
            "dry_run": handoff.dry_run,
            "target_length_sec": handoff.target_length_sec,
        }
        return self.services.publication_for(self.settings, recorded)

    def _synthetic(self, handoff: HandoffDocument, platform: str) -> bool:
        quality = handoff.quality
        return self._publishing(handoff).synthetic_for(
            Path(quality.report_path) if quality else None,
            platform,
            quality.contains_synthetic_media if quality else False,
        )

    def _publication_decision(self, handoff: HandoffDocument, plan: PublicationPlan) -> EligibilityDecision:
        assert handoff.production is not None and handoff.script is not None and handoff.assets is not None
        platform = plan.platform_id.value
        quality, evaluation = handoff.quality, handoff.evaluation
        legacy_single = len(handoff.platforms) == 1 and bool(evaluation is not None and not evaluation.bindings)
        evaluation_path = (
            evaluation.reports.get(platform) or (evaluation.report_path if legacy_single else "")
        ) if evaluation else ""
        spec = self.settings.specs[platform]
        cut = handoff.production.cuts[platform]
        draft = PublicationDraft(
            platform=platform,
            video_path=Path(cut.video_path),
            script_path=Path(handoff.script.scripts[platform]),
            spec=PublicationFormatLimits(spec.hashtag_limit, spec.title_max_chars, spec.description_max_chars),
            dry_run=handoff.dry_run,
            synthetic=self._synthetic(handoff, platform),
            held_for_review=handoff.review_mode,
            duration_sec=cut.duration_sec,
        )
        quality_ref = (
            QualityEvidence(
                Path(quality.report_path), quality.passed, platform in quality.failed, quality.shared_passed
            ) if quality else None
        )
        evaluation_ref = EvaluationEvidence(
            Path(evaluation_path) if evaluation_path else None,
            evaluation.passed,
            platform in evaluation.failed,
            evaluation.evidence.get(platform),
            evaluation.bindings.get(platform) or {},
            legacy_single,
            evaluation.shared_passed,
        ) if evaluation else None
        artifacts = ArtifactEvidence(
            video=draft.video_path,
            pack=Path(handoff.assets.pack_for(platform)),
            script=draft.script_path,
            legacy_script=Path(handoff.script.scripts[handoff.platforms[0]]),
            spec=spec.model_dump(mode="json"),
            quality=quality_ref,
            evaluation=evaluation_ref,
        )
        result = self._publishing(handoff).assess(EligibilityInput(plan, draft, artifacts))
        if result.min_length_sec is not None:
            self.settings = replace(self.settings, min_length_sec=result.min_length_sec)
        return result.decision

    def _enforce_cadence(self, handoff: HandoffDocument, catalog: ConfigCatalog | None = None) -> None:
        # A video that is already up needs its records finished, not another slot.
        if self._any_uploaded() or self.services.cadence.has(handoff.run_id):
            return
        catalog = catalog or self.catalog
        cadence = catalog.pipeline.cadence
        if handoff.dry_run and not cadence.apply_to_dry_run:
            return
        channel = catalog.channel(handoff.channel) if handoff.channel else None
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

    def _reference_transcript(self, selected: dict) -> str:
        niche = self.settings.niche
        if niche.reference_dir and selected.get("reference_id"):
            local = self.root / niche.reference_dir / f"{selected['reference_id']}.local.txt"
            if local.exists():
                return local.read_text(encoding="utf-8")
        return ""

    def _assess_destination(
        self,
        handoff: HandoffDocument,
        run_dir: Path,
        platform: str,
        selected: dict,
        sources: list[SourceCitation],
        reviews: list[dict] | None,
    ) -> DestinationQualityResult:
        assert handoff.assets is not None and handoff.production is not None
        script = _read_json(self._script_path(handoff, platform))
        cut = handoff.production.cuts[platform]
        data = DestinationQualityInput(
            script_payload=script,
            pack=_read_json(handoff.assets.pack_for(platform)),
            reference=selected.get("reference_story") or {},
            transcript=self._reference_transcript(selected) if script.get("script_mode") == "reference_story" else "",
            sources=sources,
            quality=self.catalog.pipeline.quality,
            spec=self.settings.specs[platform],
            edit_template=self.settings.style.edit_template,
            dry_run=handoff.dry_run,
            topic_title=handoff.research.selected_title if handoff.research else "",
            video_path=Path(cut.video_path),
            duration_sec=float(cut.duration_sec),
            frames_dir=_destination_dir(handoff, run_dir / "quality", platform) / "frames",
            reviews=reviews,
        )
        return self.services.assess_destination.execute(data)

    def _completed_destinations(self, handoff: HandoffDocument) -> set[str]:
        completed = {name for name in handoff.platforms if self._uploaded(name) is not None}
        if handoff.dry_run and handoff.publish:
            completed.update(
                name for name, status in handoff.publish.statuses.items() if status in {"dry_run", "held_for_review"}
            )
        return completed

    def _quality_destinations(self, handoff: HandoffDocument) -> set[str]:
        """Only explicit shared and destination passes can advance to evaluation."""
        quality = handoff.quality
        if not quality or quality.shared_passed is False or not (quality.passed or quality.shared_passed is True):
            return set()
        try:
            rows = _read_json(quality.report_path).get("destinations") or {}
        except (OSError, ValueError):
            return set()
        return {
            name for name, row in rows.items()
            if row.get("passed") is True and row.get("evidence") and name not in quality.failed
        }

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
        report_path = run_dir / "quality" / "report.json"
        earlier_report = _read_json(report_path) if handoff.quality and report_path.exists() else {}
        earlier = earlier_report.get("destinations") or {}
        completed = self._completed_destinations(handoff)
        too_short = [] if handoff.preview else self._too_short(handoff)
        assessments: list[DestinationAssessment] = []
        for platform in handoff.platforms:
            before = earlier.get(platform) or {}
            if platform in completed:
                # Preserve the exact evidence used for the confirmed upload, even if local files changed.
                if before:
                    checked = DestinationQualityResult(
                        [GateResult(**item) for item in before.get("results") or []],
                        bool(before.get("contains_synthetic_media")), before.get("vision_reviews"),
                    )
                    assessments.append(DestinationAssessment(
                        platform, platform == handoff.platforms[0], not before.get("passed"),
                        before.get("evidence", ""), checked
                    ))
                continue
            evidence = ""
            try:
                evidence = digest_of(self._evidence(handoff, platform))
                reviews = before.get("vision_reviews") if before.get("evidence") == evidence else None
                reference_failure = handoff.script.reference_failures.get(platform) if handoff.script else None
                if reference_failure:
                    checked = unavailable_quality(reference_failure)
                else:
                    checked = self._assess_destination(handoff, run_dir, platform, selected, sources, reviews)
            except (OSError, ValueError, KeyError, QualityGateFailed) as exc:
                checked = unavailable_quality(safe_detail(exc))
            assessments.append(DestinationAssessment(
                platform=platform, primary=platform == handoff.platforms[0],
                too_short=platform in too_short, evidence=evidence, assessment=checked,
            ))
        written = write_quality_report(
            QualityReportInput(
                run_id=handoff.run_id,
                sources=sources,
                script_text=(
                    earlier_report.get("script_text", "") if handoff.platforms[0] in completed
                    else _spoken(next(iter(_report_scripts(handoff).values()), {}))
                ),
                topic_title=handoff.research.selected_title,
                preview=handoff.preview,
                short_detail="; ".join(
                    detail for name in handoff.platforms if name not in completed
                    if (detail := self._short_cuts(handoff, name))
                ),
                destinations=assessments,
            ),
            report_path,
        )
        report, destinations, needs = written.report, written.destinations, written.contains_synthetic_media
        handoff.quality = QualityHandoff(
            report_path=str(report_path),
            passed=report.passed,
            contains_synthetic_media=needs,
            failed=[platform for platform, item in destinations.items() if not item["passed"]],
            shared_passed=True,
        )
        store.write(handoff)
        if not report.passed and (len(handoff.platforms) == 1 or not handoff.quality.failed):
            raise QualityGateFailed("; ".join(item.detail for item in report.blocking_failures()))
        return handoff

    def _evaluate(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        before = handoff.evaluation
        completed = self._completed_destinations(handoff)
        ready = self._quality_destinations(handoff)
        rubric = self._rubric(handoff)
        reports: dict[str, str] = {}
        evidence: dict[str, str] = {}
        bindings: dict[str, dict[str, str]] = {}
        stages: dict[str, str] = {}
        details: dict[str, str] = {}
        passed: set[str] = set()
        for platform in handoff.platforms:
            if platform in completed:
                if before:
                    if platform in before.reports:
                        reports[platform] = before.reports[platform]
                    if platform in before.evidence:
                        evidence[platform] = before.evidence[platform]
                    if platform in before.bindings:
                        bindings[platform] = before.bindings[platform]
                passed.add(platform)
                continue
            if platform not in ready:
                continue
            path = _destination_dir(handoff, run_dir / "evaluation", platform) / "report.json"
            try:
                evidence[platform] = digest_of([self._evidence(handoff, platform), rubric])
                plan = self._publication(handoff, platform, self.settings.accounts[platform])
                binding = publication_binding(
                    plan, rules_fingerprint(self.catalog.pipeline.quality.model_dump(mode="json"), rubric)
                )
                if (before and platform in before.reports and platform not in before.failed
                    and before.evidence.get(platform) == evidence[platform] and path.is_file()
                    and before.bindings.get(platform) == report_binding(binding, file_sha256(path))):
                    reports[platform] = str(path)
                    bindings[platform] = before.bindings[platform]
                    passed.add(platform)
                    continue
                report = self._evaluate_destination(handoff, run_dir, platform)
                reports[platform] = str(path)
                bindings[platform] = report_binding(binding, file_sha256(path) if path.is_file() else "")
                if report.passed:
                    passed.add(platform)
                else:
                    stages[platform] = report.retry_stage or "production"
            except (OSError, ValueError, KeyError, QualityGateFailed) as exc:
                stages[platform] = "production"
                details[platform] = safe_detail(exc)
        first = _destination_dir(handoff, run_dir / "evaluation", handoff.platforms[0])
        handoff.evaluation = EvaluationHandoff(
            report_path=str(first / "report.json"), markdown_path=str(first / "report.md"),
            passed=len(passed) == len(handoff.platforms), shared_passed=True,
            retry_stage=min(stages.values(), key=RETRY_ORDER.index, default=""),
            reports=reports, failed=list(stages), retry_stages=stages,
            evidence=evidence, bindings=bindings, failure_details=details,
            retried=sorted(self._retried_destinations(handoff)), retrying=[],
        )
        if handoff.evaluation.passed:
            handoff.status = "evaluation_complete"
        store.write(handoff)
        return handoff

    def _rubric(self, handoff: HandoffDocument, catalog: ConfigCatalog | None = None) -> dict:
        evaluation = (catalog or self.catalog).evaluation
        return merge_rubric(
            evaluation.get("defaults") or {},
            (evaluation.get("channels") or {}).get(handoff.channel),
            (evaluation.get("styles") or {}).get(handoff.style),
        )

    def _evaluate_destination(self, handoff: HandoffDocument, run_dir: Path, platform: str) -> EvaluationReport:
        assert handoff.production is not None
        assert handoff.script is not None
        assert handoff.assets is not None
        video_path = Path(handoff.production.cuts[platform].video_path)
        script_payload = _read_json(self._script_path(handoff, platform))
        pack = _read_json(handoff.assets.pack_for(platform))
        style = self.settings.style
        spec = self.settings.specs[platform]
        reference = {}
        if handoff.research:
            brief = json.loads(Path(handoff.research.brief_path).read_text(encoding="utf-8"))
            selected = next(topic for topic in brief["topics"] if topic["topic_id"] == brief["selected_topic_id"])
            reference = selected.get("reference_story") or {}
        destination_dir = _destination_dir(handoff, run_dir / "evaluation", platform)
        data = DestinationEvaluationInput(
            run_id=handoff.run_id,
            channel=handoff.channel,
            style_id=handoff.style,
            video_path=video_path,
            script_payload=script_payload,
            pack=pack,
            palette=handoff.palette,
            style={
                "caption_size": style.caption.font_size,
                "caption_margin_v": style.caption.margin_v,
                "caption_alignment": style.caption.alignment,
            },
            spec=spec.model_dump(),
            rubric=self._rubric(handoff),
            reference=reference,
            destination_dir=destination_dir,
            dry_run=handoff.dry_run,
        )
        return self.services.evaluate_destination(
            dry_run=handoff.dry_run or self.services.dry_run, planned_model=self._planned_llm()
        ).execute(data)

    def _retried_destinations(self, handoff: HandoffDocument) -> set[str]:
        evaluation = handoff.evaluation
        if not evaluation:
            return set()
        if evaluation.retried is not None:
            return set(evaluation.retried)
        # Older handoffs only recorded a run-wide retry flag.
        return set(evaluation.failed or handoff.platforms[:1]) if handoff.eval_retried else set()

    def _retry_weakest(
        self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore, *, destinations: list[str] | None = None
    ) -> HandoffDocument:
        rubric = self.catalog.evaluation.get("defaults") or {}
        retry = rubric.get("retry") or {}
        if not retry.get("enabled", True) or not handoff.evaluation:
            if len(handoff.platforms) > 1:
                return handoff
            raise QualityGateFailed(_eval_failure(handoff))
        budget = self.services.cost_budget
        if budget.spent_usd >= budget.cap_usd:
            raise QualityGateFailed(_eval_failure(handoff) + " Cost cap leaves no room for a retry.")
        destinations = destinations or [
            name for name in handoff.evaluation.failed if name not in self._retried_destinations(handoff)
        ]
        if not destinations:
            return handoff
        stages = handoff.evaluation.retry_stages or dict.fromkeys(
            destinations, handoff.evaluation.retry_stage or "production"
        )
        stage = min((stages.get(name, "production") for name in destinations), key=RETRY_ORDER.index)
        handoff.evaluation.retried = sorted(self._retried_destinations(handoff) | set(destinations))
        handoff.evaluation.retrying = destinations
        handoff.eval_retried = True
        # Saved before any work, so a run that is interrupted resumes the retry and not the checks.
        handoff.status = RETRY_FROM[stage]
        store.write(handoff)
        if stage == "script":
            handoff = self._script(handoff, run_dir, store)
            handoff = self._reference_gate(handoff, run_dir, store)
        if stage in {"script", "assets"}:
            handoff = self._assets(handoff, run_dir, store)
        handoff = self._production(handoff, run_dir, store)
        handoff = self._quality(handoff, run_dir, store)
        handoff = self._evaluate(handoff, run_dir, store)
        if not handoff.evaluation or not handoff.evaluation.passed:
            if len(handoff.platforms) == 1:
                raise QualityGateFailed(_eval_failure(handoff))
        store.write(handoff)
        return handoff

    def _publish(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        assert handoff.production is not None
        assert handoff.script is not None
        short = "" if handoff.dry_run or len(handoff.platforms) > 1 else self._short_cuts(handoff)
        if short:
            raise QualityGateFailed(short)
        receipts_path = run_dir / "publishing" / "receipts.json"
        scripts = {}
        for platform, path in handoff.script.scripts.items():
            try:
                scripts[platform] = _read_json(path)
            except (OSError, ValueError):
                # Publishing will preserve a confirmed receipt or block this destination.
                continue
        runtime = self.catalog.pipeline.runtime
        self._approved = {}
        recheck = False

        def decide(plan: PublicationPlan) -> EligibilityDecision:
            nonlocal recheck
            decision = self._publication_decision(handoff, plan)
            recheck = recheck or decision.recheck
            if decision.eligible:
                self._approved[plan.platform_id.value] = plan
            return decision

        try:
            receipts = self.services.distribute.execute(
                platforms=handoff.platforms,
                cuts={platform: Path(cut.video_path) for platform, cut in handoff.production.cuts.items()},
                scripts=scripts,
                accounts=self.settings.accounts,
                specs=self.settings.specs,
                dry_run=handoff.dry_run,
                destination=receipts_path,
                decide=decide,
                unavailable={
                    name: "its reference quality check did not pass" if handoff.script.reference_failures.get(name)
                    else "its production cut is missing"
                    for name in handoff.platforms
                    if name not in handoff.production.cuts or handoff.script.reference_failures.get(name)
                },
                synthetic_media={platform: self._synthetic(handoff, platform) for platform in handoff.platforms},
                review_mode=handoff.review_mode,
                uploaded=self._uploaded,
                attempt=lambda send, label: with_retries(
                    send, attempts=runtime.retries, backoff_sec=runtime.retry_backoff_sec, label=label
                ),
            )
        except BaseException:
            if receipts_path.exists():
                rows = json.loads(receipts_path.read_text(encoding="utf-8"))
                handoff.publish = PublishHandoff(
                    receipts_path=str(receipts_path), statuses={row["platform"]: row["status"] for row in rows}
                )
            completed = self._completed_destinations(handoff)
            if self._any_uploaded():
                self._count_post(handoff)
            if len(handoff.platforms) > 1:
                handoff.status = "partially_complete" if completed else "destinations_blocked"
            elif recheck:
                handoff.status = "production_complete"
            store.write(handoff)
            raise
        handoff.publish = PublishHandoff(
            receipts_path=str(receipts_path),
            statuses={receipt.platform_id.value: receipt.status for receipt in receipts},
        )
        # A missing historical local copy must not prevent recording another destination.
        for receipt in receipts:
            platform = receipt.platform_id.value
            cut = handoff.production.cuts.get(platform)
            if not cut or platform not in scripts or not Path(cut.video_path).is_file():
                continue
            script_payload = scripts[platform]
            write_review_packet(
                run_dir=run_dir,
                video_path=Path(cut.video_path),
                title=str(script_payload.get("title") or (handoff.research.selected_title if handoff.research else "")),
                script_text=_spoken(script_payload),
                youtube_url=receipt.url or "",
                beat_count=max(len(script_payload.get("beats") or []), 1),
                duration=float(cut.duration_sec),
            )
            break
        packs = self._packs(handoff)
        spent = max(
            float(_latest_cost(packs).get("spent_usd") or 0.0),
            float(self.services.cost_budget.spent_usd),
        )
        write_public_job_summary(
            status="held_for_review" if handoff.review_mode else "publish_complete",
            quality_passed=bool(handoff.quality.passed) if handoff.quality else None,
            spent_usd=spent,
        )
        if handoff.review_mode:
            handoff.status = "held_for_review"
        else:
            handoff.status = "publish_complete"
            self._count_post(handoff)
        store.write(handoff)
        return handoff

    def _count_post(self, handoff: HandoffDocument) -> None:
        """A run takes one place in the day, from its first upload on. A video held for review takes none."""
        counted = (not handoff.dry_run) or self.catalog.pipeline.cadence.apply_to_dry_run
        if counted and not handoff.review_mode and not self.services.cadence.has(handoff.run_id):
            self.services.cadence.record(
                day=datetime.now(UTC).date().isoformat(),
                run_id=handoff.run_id,
                channel_id=handoff.channel,
            )

    def _log(self, handoff: HandoffDocument, run_dir: Path, store: HandoffStore) -> HandoffDocument:
        ledger_path = run_dir / "analytics" / "run.json"
        self.services.record_run.execute(handoff, ledger_path)
        handoff.analytics = AnalyticsHandoff(ledger_path=str(ledger_path))
        experiment = self._record_variant(handoff, run_dir)
        self._write_warehouse(handoff, experiment)
        scripts = _report_scripts(handoff)
        if handoff.research and scripts:
            script_payload = next(iter(scripts.values()))
            spoken = _spoken(script_payload)
            self.services.archive.remember(
                run_id=handoff.run_id,
                topic_title=handoff.research.selected_title,
                script_text=spoken,
                sources=script_payload.get("sources") or [],
            )
        if handoff.assets:
            self.services.clip_usage.record(
                run_id=handoff.run_id,
                # One run counts once for a clip, however many destinations show it.
                clip_ids=_unique(clip["clip_id"] for pack in self._packs(handoff) for clip in pack.get("clips", [])),
            )
        handoff.status = "logged" if handoff.status != "held_for_review" else "held_for_review"
        store.write(handoff)
        return handoff


def _read_json(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _report_scripts(handoff: HandoffDocument) -> dict[str, dict]:
    """Available scripts for human-facing reports, never for publication authorization."""
    scripts = {}
    for platform, path in (handoff.script.scripts.items() if handoff.script else []):
        try:
            scripts[platform] = _read_json(path)
        except (OSError, ValueError):
            continue
    return scripts


def _unique(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _spoken(script_payload: dict) -> str:
    return " ".join(beat.get("text", "") for beat in script_payload.get("beats") or [])


def _named(handoff: HandoffDocument, platform: str, detail: str) -> str:
    """Names the destination, except the first, whose messages stay as they were."""
    return detail if platform == handoff.platforms[0] else f"{platform}: {detail}"


def _destination_dir(handoff: HandoffDocument, folder: Path, platform: str) -> Path:
    """The first destination keeps the folder that runs have always used."""
    return folder if platform == handoff.platforms[0] else folder / platform


def _latest_cost(packs: list[dict]) -> dict:
    """Each pack holds the run's whole spending when it was made, so the largest is the latest."""
    costs = [dict(pack.get("cost") or {}) for pack in packs]
    return max(costs, key=lambda cost: cost.get("spent_usd") or 0.0, default={})


def _eval_failure(handoff: HandoffDocument) -> str:
    if not handoff.evaluation:
        return "Evaluation did not produce a report."
    evaluation = handoff.evaluation
    reports = {evaluation.reports.get(name, evaluation.report_path): name for name in reversed(evaluation.failed)}
    failed = [
        _named(handoff, name, detail) for name, detail in evaluation.failure_details.items()
    ]
    failed += [
        _named(handoff, name, item["detail"])
        for path, name in reversed((reports or {evaluation.report_path: handoff.platforms[0]}).items())
        if Path(path).is_file()
        for item in _read_json(path).get("checks") or []
        if not item.get("passed")
    ]
    return "Evaluation failed: " + "; ".join(failed[:4])
