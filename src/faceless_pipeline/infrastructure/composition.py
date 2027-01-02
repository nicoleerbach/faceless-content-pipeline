from __future__ import annotations

import json
import math
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from dotenv import load_dotenv

from faceless_pipeline.analytics.application.record_run import RecordRun
from faceless_pipeline.assets.application.source_assets import SourceAssets
from faceless_pipeline.assets.domain.cost import CostBudget
from faceless_pipeline.channels.domain.model import ChannelSource
from faceless_pipeline.config.loader import ConfigCatalog, load_catalog
from faceless_pipeline.config.schemas import NicheConfig
from faceless_pipeline.config.style_picker import choose_style
from faceless_pipeline.evaluation.application.destination import EvaluateDestination
from faceless_pipeline.evaluation.application.evaluate_cut import EvaluateCut
from faceless_pipeline.infrastructure.archive import (
    JsonCadenceLedger,
    JsonClipUsageLedger,
    JsonlScriptArchive,
)
from faceless_pipeline.infrastructure.channel_secrets import resolve_youtube_secrets
from faceless_pipeline.infrastructure.cinematic_visuals import (
    CinematicPlaceholderProvider,
    GrokImagineVisualProvider,
    HiggsfieldCinematicProvider,
    KenBurnsVisualProvider,
    higgsfield_video_model,
)
from faceless_pipeline.infrastructure.eval_judge import HeuristicJudge, LlmJudge
from faceless_pipeline.infrastructure.evaluation_media import FfmpegEvaluationMedia
from faceless_pipeline.infrastructure.ffmpeg_assembler import FfmpegVideoAssembler
from faceless_pipeline.infrastructure.json_stores import (
    JsonlRunLedger,
    JsonPlatformScriptStore,
    JsonResearchBriefStore,
)
from faceless_pipeline.infrastructure.library import FilesystemBrollLibrary
from faceless_pipeline.infrastructure.llm import (
    LlmScriptComposer,
    LlmTopicEvaluator,
    MockScriptComposer,
    MockTopicEvaluator,
    OpenAICompatibleClient,
    llm_client_from_env,
)
from faceless_pipeline.infrastructure.media_probe import FfmpegMediaProbe
from faceless_pipeline.infrastructure.music import LibraryMusicCatalog
from faceless_pipeline.infrastructure.operation_journal import OperationJournal
from faceless_pipeline.infrastructure.publication_checks import ConfiguredPublicationRules, LocalPublicationArtifacts
from faceless_pipeline.infrastructure.quality_media import FfmpegQualityFrames
from faceless_pipeline.infrastructure.reference_stories import YamlReferenceStoryLibrary
from faceless_pipeline.infrastructure.research_sources import (
    RedditHarvester,
    YoutubeSearchHarvester,
)
from faceless_pipeline.infrastructure.run_planner import RunPlanner
from faceless_pipeline.infrastructure.run_settings import RunSettings
from faceless_pipeline.infrastructure.similarity import TokenCosineSimilarity
from faceless_pipeline.infrastructure.source_strategies import ConfiguredSourceStrategy
from faceless_pipeline.infrastructure.style_locks import JsonStyleLockStore
from faceless_pipeline.infrastructure.tts import (
    FallbackSpeechSynthesizer,
    MockSpeechSynthesizer,
    offline_synthesizer,
    synthesizer_for_route,
)
from faceless_pipeline.infrastructure.vision import LlmVisionReviewer, MockVisionReviewer
from faceless_pipeline.infrastructure.visuals import (
    DiagramVisualProvider,
    PexelsVisualProvider,
    PixabayVisualProvider,
    ProceduralVisualProvider,
)
from faceless_pipeline.infrastructure.youtube import (
    DryRunPublisher,
    YoutubePublisher,
    youtube_secrets_present,
)
from faceless_pipeline.production.application.render_cut import RenderMasterCut
from faceless_pipeline.publishing.application.distribute import DistributeCuts
from faceless_pipeline.publishing.application.eligibility import PublicationEligibility
from faceless_pipeline.quality.application.assess_destination import AssessDestination
from faceless_pipeline.quality.application.assess_reference import AssessReference
from faceless_pipeline.quality.domain.reference_fidelity import ReferenceFidelityPolicy
from faceless_pipeline.research.application.discover_topics import DiscoverTopics
from faceless_pipeline.scripting.application.write_scripts import WritePlatformScripts
from faceless_pipeline.shared_kernel.errors import ExternalOperationBlocked


class EvaluationFactory(Protocol):
    def __call__(self, *, dry_run: bool, planned_model: str | None) -> EvaluateDestination: ...


class PublicationFactory(Protocol):
    def __call__(self, settings: RunSettings, recorded: dict) -> PublicationEligibility: ...


@dataclass
class PipelineServices:
    catalog: ConfigCatalog
    discover: DiscoverTopics
    write_scripts: WritePlatformScripts
    source_assets: SourceAssets
    render_cut: RenderMasterCut
    distribute: DistributeCuts
    record_run: RecordRun
    dry_run: bool
    archive: JsonlScriptArchive
    clip_usage: JsonClipUsageLedger
    cadence: JsonCadenceLedger
    similarity: TokenCosineSimilarity
    cost_budget: CostBudget
    planner: RunPlanner
    assess_reference: AssessReference
    assess_destination: AssessDestination
    evaluate_destination: EvaluationFactory
    publication_for: PublicationFactory
    # Builds the voices of one destination from its planned route. In a dry run it can build only the mock.
    synthesizer: Callable[..., FallbackSpeechSynthesizer]
    vision: LlmVisionReviewer | MockVisionReviewer | None = None
    llm: OpenAICompatibleClient | None = None
    journal: OperationJournal = field(default_factory=OperationJournal)

    def guard(self, check: Callable[[str, float], None]) -> None:
        """Runs this check before every paid request, language model request and upload."""
        self.journal.before_start = check
        if self.llm is not None:
            self.llm.before_request = lambda: check("the language model", 0.0)

    def use(self, settings: RunSettings, run_dir: Path) -> None:
        """Point the shared services at one run: its budget, earlier spending, models and sources."""
        self.journal.bind(run_dir)
        spent, entries = _earlier_spending(run_dir, self.journal)
        self.cost_budget.cap_usd = settings.max_cost_usd
        self.cost_budget.spent_usd = spent
        self.cost_budget.entries = entries
        planned = settings.planned
        if planned is None:
            return
        if self.llm is not None and planned.llm_model:
            self.llm.model = planned.llm_model
        if planned.higgsfield_model and not self.dry_run:
            self.source_assets.providers["higgsfield"].model = planned.higgsfield_model
        self.discover = _discover(
            self.catalog,
            settings.niche,
            planned.source,
            planned.reference_dir,
            planned.research_prompt,
            llm=self.llm,
            dry_run=self.dry_run,
            archive=self.archive,
            similarity=self.similarity,
            allowed=planned.harvesters,
        )


def _earlier_spending(run_dir: Path, journal: OperationJournal) -> tuple[float, list[dict]]:
    """The larger of the journal and the asset packs. Runs from before the journal have only a pack.

    Each pack holds the run's whole spending when it was made, so the largest is the latest.
    """
    spent, entries = 0.0, []
    assets = run_dir / "assets"
    for pack in (assets / "pack.json", *sorted(assets.glob("*/pack.json"))):
        if not pack.exists():
            continue
        cost = json.loads(pack.read_text(encoding="utf-8")).get("cost") or {}
        amount = cost.get("spent_usd") or 0.0
        if isinstance(amount, bool) or not isinstance(amount, int | float) or not math.isfinite(amount) or amount < 0:
            raise ExternalOperationBlocked(
                f"What this run has already spent is unreadable in {pack.relative_to(run_dir)}"
            )
        if amount >= spent:
            spent, entries = amount, list(cost.get("entries") or [])
    if journal.spent_usd > spent + 1e-9:
        missing = round(journal.spent_usd - spent, 4)
        entries.append({"provider": "journal", "amount_usd": missing, "detail": "interrupted earlier attempt"})
    return max(float(spent), journal.spent_usd), entries


def _discover(
    catalog: ConfigCatalog,
    niche: NicheConfig,
    source: ChannelSource | None,
    reference_dir: str,
    research_prompt: str,
    *,
    llm: OpenAICompatibleClient | None,
    dry_run: bool,
    archive: JsonlScriptArchive,
    similarity: TokenCosineSimilarity,
    allowed: tuple[str, ...] = ("reddit", "youtube"),
) -> DiscoverTopics:
    evaluator = MockTopicEvaluator()
    if llm is not None:
        evaluator = LlmTopicEvaluator(
            llm,
            research_prompt,
            {
                "name": niche.display_name,
                "description": niche.description,
                "keywords": ", ".join(niche.keywords),
            },
        )
    harvesters = []
    if not dry_run and (source is None or source.strategy == "topic_research"):
        harvesters = [
            RedditHarvester(catalog.pipeline.providers.research.reddit_user_agent),
            YoutubeSearchHarvester(),
        ]
    return DiscoverTopics(
        [item for item in harvesters if item.name in allowed],
        evaluator,
        JsonResearchBriefStore(),
        archive=archive,
        similarity=similarity,
        topic_novelty_threshold=catalog.pipeline.quality.topic_novelty_threshold,
        reference_library=YamlReferenceStoryLibrary(catalog.root / reference_dir) if reference_dir else None,
        source_strategy=ConfiguredSourceStrategy(source, catalog.root) if source else None,
        dry_run=dry_run,
    )


def _visual_providers(budget: CostBudget, journal: OperationJournal, *, dry_run: bool) -> dict[str, object]:
    """A dry run gets no adapter that could use the network, so no chain, plan or key can reach one."""
    offline = {
        "cinematic_placeholder": CinematicPlaceholderProvider(),
        "procedural": ProceduralVisualProvider(),
        "diagram": DiagramVisualProvider(),
    }
    if dry_run:
        return offline
    return {
        "pexels": PexelsVisualProvider(),
        "pixabay": PixabayVisualProvider(),
        "higgsfield": HiggsfieldCinematicProvider(budget, journal),
        "grok_imagine": GrokImagineVisualProvider(budget, journal),
        "ken_burns": KenBurnsVisualProvider(budget, journal),
        **offline,
    }


def build_services(
    root: Path,
    *,
    dry_run: bool,
    niche_id: str,
    channel_id: str | None = None,
) -> PipelineServices:
    load_dotenv(root / ".env")
    catalog = load_catalog(root)
    niche = catalog.niche(niche_id)
    channel = catalog.channel(channel_id) if channel_id else catalog.channel_for_niche(niche_id)
    llm = None if dry_run else llm_client_from_env(
        catalog.pipeline.providers.llm.default_base_url,
        catalog.pipeline.providers.llm.default_model,
    )
    research_prompt = catalog.prompt_path("prompts/research/v1.md").read_text(encoding="utf-8")
    composer = MockScriptComposer() if llm is None else LlmScriptComposer(llm)

    library = FilesystemBrollLibrary(root / catalog.pipeline.paths.library)
    archive = JsonlScriptArchive(root / catalog.pipeline.paths.runs / "script_archive.jsonl")
    clip_usage = JsonClipUsageLedger(root / catalog.pipeline.paths.runs / "clip_usage.jsonl")
    cadence = JsonCadenceLedger(root / catalog.pipeline.paths.runs / "cadence.jsonl")
    similarity = TokenCosineSimilarity()
    quality = catalog.pipeline.quality
    locks = JsonStyleLockStore(root / catalog.pipeline.paths.runs / "style_locks.json")
    style_id = choose_style(
        channel=channel,
        niche=niche,
        styles=catalog.styles,
        locked_style=locks.get(channel.channel_id) if channel else "",
    )
    style = catalog.style(style_id)
    channel_cap = channel.cost_cap_usd if channel else style.cost_cap_usd
    budget = CostBudget(
        cap_usd=min(channel_cap, style.cost_cap_usd, catalog.pipeline.providers.visuals.max_usd_per_video)
    )
    journal = OperationJournal()
    resolved = resolve_youtube_secrets(channel.secrets) if channel else None
    youtube_ready = (
        resolved.present()
        if resolved
        else youtube_secrets_present()
    )
    publishers = {
        "youtube_shorts": (
            YoutubePublisher(
                client_id_env=resolved.client_id_env if resolved else "YOUTUBE_CLIENT_ID",
                client_secret_env=resolved.client_secret_env if resolved else "YOUTUBE_CLIENT_SECRET",
                refresh_token_env=resolved.refresh_token_env if resolved else "YOUTUBE_REFRESH_TOKEN",
                expected_handle=channel.handle if channel else "",
                journal=journal,
            )
            if (not dry_run and youtube_ready)
            else DryRunPublisher("youtube_shorts")
        ),
        "tiktok": DryRunPublisher("tiktok"),
    }
    reference_dir = ""
    if channel and channel.source.reference_dir:
        reference_dir = channel.source.reference_dir
    elif niche.reference_dir:
        reference_dir = niche.reference_dir
    fidelity = ReferenceFidelityPolicy()
    assess_reference = AssessReference(similarity, fidelity)
    vision = MockVisionReviewer() if dry_run or llm is None else LlmVisionReviewer(llm)
    assess_destination = AssessDestination(
        frames=FfmpegQualityFrames(),
        similarity=similarity,
        archive=archive,
        vision=vision,
        reference=assess_reference,
        clip_usage=clip_usage,
    )

    offline_only = dry_run

    def evaluation_for(*, dry_run: bool, planned_model: str | None) -> EvaluateDestination:
        if dry_run or offline_only:
            judge = HeuristicJudge()
        elif llm is None:
            judge = LlmJudge(model=planned_model)
        else:
            judge = LlmJudge(model=llm.model, base_url=llm.base_url, before_request=llm.check)
        cut = EvaluateCut(FfmpegMediaProbe(), judge, similarity, fidelity)
        return EvaluateDestination(cut, FfmpegEvaluationMedia())

    planner = RunPlanner(
        catalog, locks, llm_model=llm.model if llm else None,
        llm_address=llm.base_url if llm else None,
        higgsfield_model=None if dry_run else higgsfield_video_model(),
    )

    def publication_for(settings: RunSettings, recorded: dict) -> PublicationEligibility:
        return PublicationEligibility(
            LocalPublicationArtifacts(), ConfiguredPublicationRules(root, planner, settings, recorded)
        )

    return PipelineServices(
        catalog=catalog,
        discover=_discover(
            catalog,
            niche,
            channel.source if channel else None,
            reference_dir,
            research_prompt,
            llm=llm,
            dry_run=dry_run,
            archive=archive,
            similarity=similarity,
        ),
        write_scripts=WritePlatformScripts(
            composer,
            JsonPlatformScriptStore(),
            archive=archive,
            similarity=similarity,
            fact_overlap_threshold=quality.fact_overlap_threshold,
            novelty_threshold=quality.novelty_threshold,
            regenerate_attempts=quality.regenerate_attempts,
        ),
        source_assets=SourceAssets(
            library_repo=library,
            # Never used by a run, which passes the voices of its own plan. This one cannot pay for anything.
            synthesizer=MockSpeechSynthesizer(),
            providers=_visual_providers(budget, journal, dry_run=dry_run),
            music=LibraryMusicCatalog(root / "library" / "music"),
        ),
        render_cut=RenderMasterCut(FfmpegVideoAssembler()),
        distribute=DistributeCuts(publishers),
        record_run=RecordRun(JsonlRunLedger(root / catalog.pipeline.paths.runs / "history.jsonl")),
        dry_run=dry_run,
        archive=archive,
        clip_usage=clip_usage,
        cadence=cadence,
        similarity=similarity,
        cost_budget=budget,
        llm=llm,
        journal=journal,
        assess_reference=assess_reference,
        assess_destination=assess_destination,
        evaluate_destination=evaluation_for,
        synthesizer=offline_synthesizer if dry_run else synthesizer_for_route,
        planner=planner,
        publication_for=publication_for,
        vision=vision,
    )


def secrets_ready_for_live(channel_id: str | None = None, root: Path | None = None) -> bool:
    """Live posting needs an LLM key and YouTube OAuth. TTS and stock have free defaults."""
    if not os.getenv("LLM_API_KEY", "").strip():
        return False
    if channel_id and root is not None:
        channel = load_catalog(root).channel(channel_id)
        return resolve_youtube_secrets(channel.secrets).present()
    return youtube_secrets_present()
