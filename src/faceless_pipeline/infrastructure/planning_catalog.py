"""Translates the config catalog into the language of content planning."""

from __future__ import annotations

from dataclasses import asdict
from typing import TypeVar

from faceless_pipeline.channels.domain.model import Channel
from faceless_pipeline.config.loader import (
    ConfigCatalog,
    ConfigError,
    load_content_profiles,
    load_platform_profiles,
)
from faceless_pipeline.config.style_picker import choose_style, resolve_style_id
from faceless_pipeline.infrastructure.style_locks import JsonStyleLockStore
from faceless_pipeline.planning.domain.model import (
    ChannelBrief,
    ContentSettings,
    DestinationRules,
    Limits,
    PlannedSource,
    PlatformProfile,
    Profanity,
    Profile,
    ProfileRef,
    StyleRules,
)

Config = TypeVar("Config")


class ConfigPlanningCatalog:
    """Reads config only. It never writes a style lock."""

    def __init__(
        self, catalog: ConfigCatalog, style_locks: JsonStyleLockStore | None = None, *, niche_id: str = ""
    ) -> None:
        self.catalog = catalog
        self.style_locks = style_locks
        # Stands in when a run names no channel.
        self.niche_id = niche_id
        self.profiles = load_content_profiles(catalog.root)
        self.platform_profiles = load_platform_profiles(catalog.root)

    def channel(self, channel_id: str, *, video_index: int) -> ChannelBrief:
        if not channel_id:
            return self._without_channel()
        channel = self.catalog.channel(channel_id)
        niche = self.catalog.niche(channel.niche_id)
        style = choose_style(
            channel=channel,
            niche=niche,
            styles=self.catalog.styles,
            locked_style=self.style_locks.get(channel_id) if self.style_locks else "",
            video_index=video_index,
        )
        # An auto style is a default, so a selected profile may replace it.
        style_is_default = channel.style == "auto" and not channel.style_variation
        content = channel.content
        return ChannelBrief(
            channel_id=channel_id,
            niche_id=channel.niche_id,
            source=_source(channel, niche.reference_dir),
            platforms=channel.platforms,
            cost_mode=channel.cost_mode,
            require_approval=channel.require_approval,
            defaults=ContentSettings(style=style if style_is_default else None, language=niche.language),
            settings=_settings(asdict(content.preferences)).overridden_by(
                ContentSettings(style=None if style_is_default else style, voice=channel.voice)
            ),
            limits=(
                Limits(
                    f"channel '{channel_id}'",
                    min_length_sec=content.min_length_sec,
                    max_length_sec=content.max_length_sec,
                    max_cost_usd=channel.cost_cap_usd,
                ),
                Limits("pipeline", max_cost_usd=self.catalog.pipeline.providers.visuals.max_usd_per_video),
            ),
            profiles=tuple(ProfileRef(item.profile_id, item.version) for item in content.profiles),
            platform_profiles={
                platform: ProfileRef(item.profile_id, item.version) for platform, item in content.platform_profiles
            },
            platform_overrides={platform: _settings(asdict(item)) for platform, item in content.platform_overrides},
        )

    def _without_channel(self) -> ChannelBrief:
        """A niche on its own has no account, so its plans are for dry runs and always held."""
        niche = self.catalog.niche(self.niche_id)
        return ChannelBrief(
            channel_id="",
            niche_id=self.niche_id,
            source=PlannedSource(
                strategy="reference_story" if niche.reference_dir else "topic_research",
                reference_dir=niche.reference_dir,
            ),
            platforms=tuple(self.catalog.platform_accounts),
            cost_mode=niche.cost_mode,
            require_approval=True,
            defaults=ContentSettings(language=niche.language),
            settings=ContentSettings(
                style=choose_style(channel=None, niche=niche, styles=self.catalog.styles), voice=niche.default_voice
            ),
            limits=(Limits("pipeline", max_cost_usd=self.catalog.pipeline.providers.visuals.max_usd_per_video),),
        )

    def profile(self, ref: ProfileRef) -> Profile:
        config = _find(self.profiles, ref, "profile")
        return Profile(
            ref=ref,
            settings=_settings(config.settings.model_dump()),
            limits=Limits(f"profile '{ref.profile_id}' version {ref.version}", **config.limits.model_dump()),
        )

    def platform_profile(self, ref: ProfileRef) -> PlatformProfile:
        config = _find(self.platform_profiles, ref, "platform profile")
        return PlatformProfile(
            ref=ref,
            platform_id=config.platform,
            settings=_settings(config.settings.model_dump()),
            limits=Limits(
                f"platform profile '{ref.profile_id}' version {ref.version}", **config.limits.model_dump()
            ),
        )

    def style(self, style_id: str) -> StyleRules:
        resolved = resolve_style_id(style_id, self.catalog.styles)
        cap = self.catalog.style(resolved).cost_cap_usd
        return StyleRules(resolved, Limits(f"style '{resolved}'", max_cost_usd=cap))

    def destination(self, platform_id: str) -> DestinationRules:
        spec = self.catalog.spec(platform_id)
        return DestinationRules(
            preferred_length_sec=spec.preferred_length_sec,
            limits=Limits(
                f"platform '{platform_id}'",
                min_length_sec=spec.min_length_sec,
                max_length_sec=spec.max_length_sec,
            ),
        )

    def voice_language(self, voice_id: str) -> str:
        return self.catalog.voice(voice_id).language


def _find(library: dict[str, dict[int, Config]], ref: ProfileRef, kind: str) -> Config:
    config = library.get(ref.profile_id, {}).get(ref.version)
    if config is None:
        known = ", ".join(f"{name}@{version}" for name in sorted(library) for version in library[name])
        raise ConfigError(f"Unknown {kind} '{ref.profile_id}' version {ref.version}. Known: {known or 'none'}")
    return config


def _settings(values: dict) -> ContentSettings:
    profanity = values["profanity"]
    return ContentSettings(**{**values, "profanity": Profanity(profanity) if profanity else None})


def _source(channel: Channel, niche_reference_dir: str) -> PlannedSource:
    source = channel.source
    return PlannedSource(
        strategy=source.strategy,
        reference_dir=source.reference_dir or niche_reference_dir,
        path=source.path,
        url=source.url,
        fixture=source.fixture,
    )
