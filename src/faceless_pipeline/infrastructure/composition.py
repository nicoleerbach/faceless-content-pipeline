from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from faceless_pipeline.analytics.application.record_run import RecordRun
from faceless_pipeline.assets.application.source_assets import SourceAssets
from faceless_pipeline.assets.domain.cost import CostBudget
from faceless_pipeline.config.loader import ConfigCatalog, load_catalog
from faceless_pipeline.config.style_picker import choose_style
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
)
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
    llm_client_from_env,
)
from faceless_pipeline.infrastructure.llm_providers import FallbackLlmClient, llm_configured
from faceless_pipeline.infrastructure.music import LibraryMusicCatalog
from faceless_pipeline.infrastructure.reference_stories import YamlReferenceStoryLibrary
from faceless_pipeline.infrastructure.research_sources import (
    RedditHarvester,
    YoutubeSearchHarvester,
)
from faceless_pipeline.infrastructure.similarity import TokenCosineSimilarity
from faceless_pipeline.infrastructure.source_strategies import ConfiguredSourceStrategy
from faceless_pipeline.infrastructure.style_locks import JsonStyleLockStore
from faceless_pipeline.infrastructure.tts import synthesizer_for_voice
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
from faceless_pipeline.research.application.discover_topics import DiscoverTopics
from faceless_pipeline.scripting.application.write_scripts import WritePlatformScripts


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
    vision: LlmVisionReviewer | MockVisionReviewer | None = None
    llm: FallbackLlmClient | None = None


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
    if llm is None:
        evaluator = MockTopicEvaluator()
        composer = MockScriptComposer()
    else:
        evaluator = LlmTopicEvaluator(
            llm,
            research_prompt,
            {
                "name": niche.display_name,
                "description": niche.description,
                "keywords": ", ".join(niche.keywords),
            },
        )
        composer = LlmScriptComposer(llm)

    strategy_name = channel.source.strategy if channel else "topic_research"
    harvesters = []
    if not dry_run and strategy_name == "topic_research":
        harvesters = [
            RedditHarvester(catalog.pipeline.providers.research.reddit_user_agent),
            YoutubeSearchHarvester(),
        ]

    voice_id = channel.voice if channel else niche.default_voice
    voice = catalog.voice(voice_id)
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
    source_strategy = ConfiguredSourceStrategy(channel.source, root) if channel else None
    return PipelineServices(
        catalog=catalog,
        discover=DiscoverTopics(
            harvesters,
            evaluator,
            JsonResearchBriefStore(),
            archive=archive,
            similarity=similarity,
            topic_novelty_threshold=quality.topic_novelty_threshold,
            reference_library=YamlReferenceStoryLibrary(root / reference_dir) if reference_dir else None,
            source_strategy=source_strategy,
            dry_run=dry_run,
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
            synthesizer=synthesizer_for_voice(voice, allow_mock_fallback=True),
            providers={
                "pexels": PexelsVisualProvider(),
                "pixabay": PixabayVisualProvider(),
                "higgsfield": HiggsfieldCinematicProvider(budget),
                "grok_imagine": GrokImagineVisualProvider(budget),
                "ken_burns": KenBurnsVisualProvider(budget),
                "cinematic_placeholder": CinematicPlaceholderProvider(),
                "procedural": ProceduralVisualProvider(),
                "diagram": DiagramVisualProvider(),
                **_pack_providers(style, budget, root, llm),
            },
            music=LibraryMusicCatalog(root / "library" / "music"),
        ),
        render_cut=RenderMasterCut(FfmpegVideoAssembler(project_root=root)),
        distribute=DistributeCuts(publishers),
        record_run=RecordRun(JsonlRunLedger(root / catalog.pipeline.paths.runs / "history.jsonl")),
        dry_run=dry_run,
        archive=archive,
        clip_usage=clip_usage,
        cadence=cadence,
        similarity=similarity,
        cost_budget=budget,
        # A live run without an LLM key gets no vision reviewer, rather than a mock
        # that always passes; quality then says plainly that the review was skipped.
        vision=MockVisionReviewer() if dry_run else (LlmVisionReviewer(llm) if llm is not None else None),
        llm=llm,
    )


def _pack_providers(style, budget: CostBudget, root: Path, llm=None) -> dict:
    """Providers for a style pack's stills, only when the style uses a pack.

    With an LLM key, each still is checked against its line before it is used.
    """

    if not style.style_pack:
        return {}
    from faceless_pipeline.infrastructure.pack_visuals import (
        PackPlaceholderProvider,
        PackStillProvider,
        StillReviewer,
    )
    from faceless_pipeline.stylepacks import load_style_pack

    pack = load_style_pack(style.style_pack, root)
    return {
        "pack_still": PackStillProvider(pack, budget, reviewer=StillReviewer(llm) if llm is not None else None),
        "pack_placeholder": PackPlaceholderProvider(pack),
    }


def secrets_ready_for_live(channel_id: str | None = None, root: Path | None = None) -> bool:
    """Live posting needs YouTube OAuth, and an LLM key (any of them) unless the script comes from a stored outline.

    A reference-story channel builds its script from the outline in references/, so it
    can run live without an LLM key (topic ranking and the vision review are then skipped
    or mocked, and the quality report says so). TTS and stock have free defaults.
    """
    has_llm = llm_configured()
    if channel_id and root is not None:
        catalog = load_catalog(root)
        channel = catalog.channel(channel_id)
        if not has_llm and catalog.niche(channel.niche_id).script.mode != "reference_story":
            return False
        return resolve_youtube_secrets(channel.secrets).present()
    return has_llm and youtube_secrets_present()
