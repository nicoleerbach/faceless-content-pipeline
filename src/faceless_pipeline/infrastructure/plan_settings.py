"""Copies config into a resolved plan, and reads it back as the types stages use."""

from __future__ import annotations

from collections.abc import Mapping

from faceless_pipeline.channels.domain.model import Channel
from faceless_pipeline.config.loader import ConfigCatalog
from faceless_pipeline.config.schemas import (
    NicheConfig,
    PlatformAccountConfig,
    PlatformSpec,
    StrictConfig,
    StyleConfig,
    VoiceConfig,
)
from faceless_pipeline.planning.domain.model import ContentPlan
from faceless_pipeline.planning.domain.resolved import (
    CostPolicy,
    DestinationSettings,
    ExecutionChoices,
    PlanArtifactRejected,
    PromptTexts,
    ProviderRoute,
    ResolvedPlan,
    Snapshot,
    SpeechStep,
)

RESEARCH_PROMPT = "prompts/research/v1.md"


class AccountSettings(StrictConfig):
    """How a destination presents a video. Credential names and the enabled switch stay in config."""

    publisher: str
    channel_label: str
    channel_name: str
    channel_handle: str
    privacy: str
    made_for_kids: bool
    category_id: str | None
    default_language: str
    hashtags: list[str]
    title_template: str
    description_template: str


def snapshot_plan(
    catalog: ConfigCatalog,
    content: ContentPlan,
    *,
    run_id: str,
    execution: ExecutionChoices,
    providers: ProviderRoute,
    speech: Mapping[str, tuple[SpeechStep, ...]],
) -> ResolvedPlan:
    """`speech` holds the voice providers of each destination."""
    channel = catalog.channel(content.channel_id) if content.channel_id else None
    niche = catalog.niche(content.niche_id)
    policy = catalog.pipeline.cost_modes[content.cost_mode]
    return ResolvedPlan(
        run_id=run_id,
        content=content,
        execution=execution,
        cost_policy=CostPolicy(
            allow_ai_generation=policy.allow_ai_generation,
            prefer_stock=policy.prefer_stock,
            reuse_threshold=catalog.pipeline.library.reuse_threshold[content.cost_mode],
        ),
        providers=providers,
        prompts=PromptTexts(
            research=catalog.prompt_path(RESEARCH_PROMPT).read_text(encoding="utf-8"),
            script=catalog.prompt_path(niche.script.prompt).read_text(encoding="utf-8"),
        ),
        niche=Snapshot.of(niche.model_dump(mode="json")),
        style=Snapshot.of(catalog.style(content.style).model_dump(mode="json")),
        destinations=tuple(
            DestinationSettings(
                platform_id=item.platform_id,
                voice=Snapshot.of(catalog.voice(item.voice).model_dump(mode="json")),
                spec=Snapshot.of(catalog.spec(item.platform_id).model_dump(mode="json")),
                account=Snapshot.of(_account(catalog.account(item.platform_id), channel).model_dump(mode="json")),
                speech=speech[item.platform_id],
            )
            for item in content.destinations
        ),
    )


def _account(account: PlatformAccountConfig, channel: Channel | None) -> AccountSettings:
    return AccountSettings.model_validate(
        {
            **account.model_dump(exclude={"enabled", "secrets"}),
            "channel_name": channel.display_name if channel else "",
            "channel_handle": channel.handle if channel else "",
            "privacy": "private" if channel is None or channel.require_approval else account.privacy,
        }
    )


class PlanSettings:
    """Typed view of one plan. Every call returns a fresh copy."""

    def __init__(self, plan: ResolvedPlan) -> None:
        self.plan = plan

    def niche(self) -> NicheConfig:
        return NicheConfig.model_validate(self.plan.niche.values())

    def style(self) -> StyleConfig:
        return StyleConfig.model_validate(self.plan.style.values())

    def voice(self, platform_id: str) -> VoiceConfig:
        return VoiceConfig.model_validate(self._destination(platform_id).voice.values())

    def spec(self, platform_id: str) -> PlatformSpec:
        return PlatformSpec.model_validate(self._destination(platform_id).spec.values())

    def account(self, platform_id: str) -> AccountSettings:
        return AccountSettings.model_validate(self._destination(platform_id).account.values())

    def _destination(self, platform_id: str) -> DestinationSettings:
        for item in self.plan.destinations:
            if item.platform_id == platform_id:
                return item
        raise PlanArtifactRejected(f"The plan has no destination '{platform_id}'")
