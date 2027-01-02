"""The settings one run works with, from its saved plan or, for an older run, from current config."""

from __future__ import annotations

from dataclasses import dataclass

from faceless_pipeline.channels.domain.model import ChannelSource
from faceless_pipeline.config.loader import ConfigCatalog
from faceless_pipeline.config.schemas import (
    NicheConfig,
    PlatformAccountConfig,
    PlatformSpec,
    StyleConfig,
    VoiceConfig,
)
from faceless_pipeline.infrastructure.plan_settings import PlanSettings
from faceless_pipeline.infrastructure.provider_choices import (
    DRY_RUN_SPEECH,
    DRY_RUN_VISUALS,
    speech_route,
    visual_chain,
)
from faceless_pipeline.planning.domain.model import CurrentRules
from faceless_pipeline.planning.domain.resolved import ResolvedPlan, SpeechStep

# Strictest first. An unknown value counts as the loosest.
PRIVACY = ("private", "unlisted")


@dataclass(frozen=True, slots=True)
class PlannedServices:
    """What the services themselves take from a plan. Model names are None in a dry run."""

    source: ChannelSource
    reference_dir: str
    research_prompt: str
    harvesters: tuple[str, ...]
    llm_model: str | None
    higgsfield_model: str | None


@dataclass(frozen=True, slots=True)
class DestinationVoice:
    voice_id: str
    voice: VoiceConfig
    speech: tuple[SpeechStep, ...]


@dataclass(frozen=True, slots=True)
class RunSettings:
    niche: NicheConfig
    style: StyleConfig
    voices: dict[str, DestinationVoice]
    specs: dict[str, PlatformSpec]
    accounts: dict[str, PlatformAccountConfig]
    script_prompt: str
    allow_ai_generation: bool
    reuse_threshold: float
    max_cost_usd: float
    require_approval: bool
    min_length_sec: dict[str, float]
    # What each destination's script and voiceover aim for. None means the platform's preferred length.
    script_length_sec: dict[str, float | None]
    visuals: tuple[str, ...]
    plan: ResolvedPlan | None = None
    planned: PlannedServices | None = None


def settings_from_plan(catalog: ConfigCatalog, plan: ResolvedPlan, rules: CurrentRules) -> RunSettings:
    saved, content = PlanSettings(plan), plan.content
    platforms = [item.platform_id for item in content.destinations]
    source = content.source
    # A plan saved earlier may name network providers or research for a dry run. They are not used.
    dry_run = plan.execution.dry_run
    visuals = tuple(name for name in plan.providers.visuals if not dry_run or name in DRY_RUN_VISUALS)
    return RunSettings(
        niche=saved.niche(),
        style=saved.style(),
        voices={
            item.platform_id: DestinationVoice(
                item.voice, saved.voice(item.platform_id), DRY_RUN_SPEECH if dry_run else kept.speech
            )
            for item, kept in zip(content.destinations, plan.destinations, strict=True)
        },
        specs={name: saved.spec(name) for name in platforms},
        accounts={name: _account(catalog, saved, name, rules) for name in platforms},
        script_prompt=plan.prompts.script,
        allow_ai_generation=plan.cost_policy.allow_ai_generation,
        reuse_threshold=plan.cost_policy.reuse_threshold,
        max_cost_usd=rules.max_cost_usd,
        require_approval=rules.require_approval,
        min_length_sec=dict(rules.min_length_sec),
        # A dry run has one length of its own, for every destination.
        script_length_sec={
            item.platform_id: plan.execution.dry_run_length_sec or item.target_length_sec
            for item in content.destinations
        },
        visuals=visuals,
        plan=plan,
        planned=PlannedServices(
            source=ChannelSource(source.strategy, source.reference_dir, source.path, source.url, source.fixture),
            reference_dir=source.reference_dir,
            research_prompt=plan.prompts.research,
            harvesters=() if dry_run else plan.providers.research,
            llm_model=plan.execution.llm_model,
            higgsfield_model=plan.execution.higgsfield_model,
        ),
    )


def _account(
    catalog: ConfigCatalog, saved: PlanSettings, platform_id: str, rules: CurrentRules
) -> PlatformAccountConfig:
    """Presentation as saved. Whether the account may be used at all, and its keys, are current."""
    current = catalog.account(platform_id)
    values = saved.account(platform_id).model_dump()
    values["privacy"] = (
        "private" if rules.require_approval else min(values["privacy"], current.privacy, key=openness)
    )
    return current.model_copy(update=values)


def openness(privacy: str) -> int:
    return PRIVACY.index(privacy) if privacy in PRIVACY else len(PRIVACY)


def settings_from_config(
    catalog: ConfigCatalog,
    *,
    niche_id: str,
    channel_id: str,
    style_id: str,
    voice_id: str,
    cost_mode: str,
    dry_run: bool,
    target_length_sec: float | None,
) -> RunSettings:
    """For a run from before plans. Its providers are chosen again each time it resumes.

    Such a run recorded one voice, and one length or none, for all its destinations.
    """
    channel = catalog.channel(channel_id) if channel_id else None
    niche, style = catalog.niche(niche_id), catalog.style(style_id)
    caps = [style.cost_cap_usd, catalog.pipeline.providers.visuals.max_usd_per_video]
    accounts = dict(catalog.platform_accounts)
    youtube = accounts.get("youtube_shorts")
    if channel and youtube:
        accounts["youtube_shorts"] = youtube.model_copy(
            update={
                "channel_name": channel.display_name,
                "channel_handle": channel.handle,
                "privacy": "private" if channel.require_approval else youtube.privacy,
            }
        )
    voice = catalog.voice(voice_id)
    allow_ai = catalog.pipeline.cost_modes[cost_mode].allow_ai_generation
    floor = (channel.content.min_length_sec if channel else None) or 0.0
    return RunSettings(
        niche=niche,
        style=style,
        voices=dict.fromkeys(
            catalog.platform_specs,
            DestinationVoice(voice_id, voice, speech_route(voice, root=catalog.root, dry_run=dry_run)),
        ),
        specs=dict(catalog.platform_specs),
        accounts=accounts,
        script_prompt=catalog.prompt_path(niche.script.prompt).read_text(encoding="utf-8"),
        allow_ai_generation=allow_ai,
        reuse_threshold=catalog.pipeline.library.reuse_threshold[cost_mode],
        max_cost_usd=min([*caps, channel.cost_cap_usd] if channel else caps),
        require_approval=channel.require_approval if channel else False,
        min_length_sec=dict.fromkeys(catalog.platform_specs, floor),
        script_length_sec=dict.fromkeys(catalog.platform_specs, target_length_sec),
        visuals=visual_chain(style, allow_ai_generation=allow_ai, dry_run=dry_run),
    )
