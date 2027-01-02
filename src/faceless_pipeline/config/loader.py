from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from faceless_pipeline.channels.domain.model import (
    Channel,
    ChannelContent,
    ChannelSecrets,
    ChannelSource,
    ContentPreferences,
    ProfileSelection,
)
from faceless_pipeline.config.schemas import (
    ChannelConfig,
    ChannelContentConfig,
    ChannelsFile,
    ContentProfileConfig,
    ContentProfilesFile,
    NicheConfig,
    NichesFile,
    PipelineConfig,
    PlatformAccountConfig,
    PlatformProfileConfig,
    PlatformProfilesFile,
    PlatformsFile,
    PlatformSpec,
    PlatformSpecsFile,
    StyleConfig,
    StylesFile,
    VoiceConfig,
    VoicesFile,
)


class ConfigError(ValueError):
    """Raised when a config file is missing or fails validation."""


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"Missing config file: {path}")
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"Config file must contain a mapping: {path}")
    return data


@dataclass(frozen=True)
class ConfigCatalog:
    root: Path
    pipeline: PipelineConfig
    niches: dict[str, NicheConfig]
    styles: dict[str, StyleConfig]
    voices: dict[str, VoiceConfig]
    platform_specs: dict[str, PlatformSpec]
    platform_accounts: dict[str, PlatformAccountConfig]
    channels: dict[str, Channel]
    evaluation: dict
    improvement: dict

    def niche(self, niche_id: str) -> NicheConfig:
        try:
            return self.niches[niche_id]
        except KeyError as exc:
            known = ", ".join(sorted(self.niches))
            raise ConfigError(f"Unknown niche '{niche_id}'. Known: {known}") from exc

    def style(self, style_id: str) -> StyleConfig:
        resolved = "forged_story" if style_id == "cinematic_story" else style_id
        try:
            return self.styles[resolved]
        except KeyError as exc:
            known = ", ".join(sorted(self.styles))
            raise ConfigError(f"Unknown style '{style_id}'. Known: {known}") from exc

    def voice(self, voice_id: str) -> VoiceConfig:
        try:
            return self.voices[voice_id]
        except KeyError as exc:
            raise ConfigError(f"Unknown voice '{voice_id}'") from exc

    def spec(self, platform_id: str) -> PlatformSpec:
        try:
            return self.platform_specs[platform_id]
        except KeyError as exc:
            raise ConfigError(f"Unknown platform spec '{platform_id}'") from exc

    def channel(self, channel_id: str) -> Channel:
        try:
            return self.channels[channel_id]
        except KeyError as exc:
            known = ", ".join(sorted(self.channels))
            raise ConfigError(f"Unknown channel '{channel_id}'. Known: {known}") from exc

    def enabled_channels(self) -> list[Channel]:
        return [channel for channel in self.channels.values() if channel.enabled]

    def channel_for_niche(self, niche_id: str) -> Channel | None:
        matches = [channel for channel in self.channels.values() if channel.niche_id == niche_id]
        enabled = [channel for channel in matches if channel.enabled]
        if enabled:
            return enabled[0]
        return matches[0] if matches else None

    def account(self, platform_id: str) -> PlatformAccountConfig:
        try:
            return self.platform_accounts[platform_id]
        except KeyError as exc:
            raise ConfigError(f"Unknown platform account '{platform_id}'") from exc

    def prompt_path(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.exists():
            raise ConfigError(f"Missing prompt template: {relative}")
        return path


def load_catalog(root: Path | None = None) -> ConfigCatalog:
    repo_root = (root or Path.cwd()).resolve()
    configs = repo_root / "configs"
    pipeline = PipelineConfig.model_validate(_read_yaml(configs / "pipeline.yaml"))
    niches = NichesFile.model_validate(_read_yaml(configs / "niches.yaml")).niches
    styles = StylesFile.model_validate(_read_yaml(configs / "styles.yaml")).styles
    voices = VoicesFile.model_validate(_read_yaml(configs / "voices.yaml")).voices
    specs = PlatformSpecsFile.model_validate(_read_yaml(configs / "platforms_specs.yaml")).platforms
    accounts = PlatformsFile.model_validate(_read_yaml(configs / "platforms.yaml")).accounts
    channel_configs = ChannelsFile.model_validate(_read_yaml(configs / "channels.yaml")).channels
    evaluation = _read_yaml(configs / "evaluation.yaml")
    improvement = _read_yaml(configs / "improvement.yaml")

    for niche_id, niche in niches.items():
        if niche.default_style not in styles and niche.default_style != "cinematic_story":
            raise ConfigError(f"Niche '{niche_id}' references unknown style '{niche.default_style}'")
        if niche.default_style == "cinematic_story" and "forged_story" not in styles:
            raise ConfigError(f"Niche '{niche_id}' references unknown style '{niche.default_style}'")
        if niche.default_voice not in voices:
            raise ConfigError(f"Niche '{niche_id}' references unknown voice '{niche.default_voice}'")
        for platform in niche.default_platforms:
            if platform not in specs:
                raise ConfigError(f"Niche '{niche_id}' references unknown platform '{platform}'")

    for platform_id in accounts:
        if platform_id not in specs:
            raise ConfigError(f"Account '{platform_id}' has no matching platform spec")

    channels = {
        channel_id: _channel_from_config(channel_id, config, niches, styles, voices, specs)
        for channel_id, config in channel_configs.items()
    }

    return ConfigCatalog(
        root=repo_root,
        pipeline=pipeline,
        niches=niches,
        styles=styles,
        voices=voices,
        platform_specs=specs,
        platform_accounts=accounts,
        channels=channels,
        evaluation=evaluation,
        improvement=improvement,
    )


def load_content_profiles(root: Path) -> dict[str, dict[int, ContentProfileConfig]]:
    """Read the optional profile library. It stays out of load_catalog, which live runs use."""
    path = root / "configs" / "content_profiles.yaml"
    if not path.exists():
        return {}
    return ContentProfilesFile.model_validate(_read_yaml(path)).profiles


def load_platform_profiles(root: Path) -> dict[str, dict[int, PlatformProfileConfig]]:
    """Read the optional platform profile library, which live runs also never load."""
    path = root / "configs" / "platform_profiles.yaml"
    if not path.exists():
        return {}
    return PlatformProfilesFile.model_validate(_read_yaml(path)).profiles


def _channel_from_config(
    channel_id: str,
    config: ChannelConfig,
    niches: dict[str, NicheConfig],
    styles: dict[str, StyleConfig],
    voices: dict[str, VoiceConfig],
    specs: dict[str, PlatformSpec],
) -> Channel:
    if config.niche not in niches:
        raise ConfigError(f"Channel '{channel_id}' references unknown niche '{config.niche}'")
    if config.style != "auto" and config.style not in styles and config.style != "cinematic_story":
        known = ", ".join(sorted(styles))
        raise ConfigError(f"Channel '{channel_id}' references unknown style '{config.style}'. Known: {known}")
    if config.style == "cinematic_story" and "forged_story" not in styles:
        raise ConfigError(f"Channel '{channel_id}' references unknown style '{config.style}'")
    for style_id in config.allowed_styles:
        if style_id not in styles and style_id != "cinematic_story":
            raise ConfigError(f"Channel '{channel_id}' allowed style '{style_id}' is unknown")
    if config.style_variation and not config.allowed_styles:
        raise ConfigError(f"Channel '{channel_id}' enables style variation without allowed_styles")
    if config.voice not in voices:
        raise ConfigError(f"Channel '{channel_id}' references unknown voice '{config.voice}'")
    for platform in config.platforms:
        if platform not in specs:
            raise ConfigError(f"Channel '{channel_id}' references unknown platform '{platform}'")
    return Channel(
        channel_id=channel_id,
        enabled=config.enabled,
        display_name=config.display_name,
        handle=config.handle,
        niche_id=config.niche,
        platforms=tuple(config.platforms),
        style="forged_story" if config.style == "cinematic_story" else config.style,
        voice=config.voice,
        style_variation=config.style_variation,
        allowed_styles=tuple(
            "forged_story" if style_id == "cinematic_story" else style_id for style_id in config.allowed_styles
        ),
        cost_mode=config.cost_mode,
        cost_cap_usd=config.cost_cap_usd,
        count=config.count,
        max_per_day=config.cadence.max_per_day,
        source=ChannelSource(
            strategy=config.source.strategy,
            reference_dir=config.source.reference_dir,
            path=config.source.path,
            url=config.source.url,
            fixture=config.source.fixture,
        ),
        secrets=ChannelSecrets(
            prefix=config.secrets.prefix,
            fallback_unprefixed=config.secrets.fallback_unprefixed,
        ),
        require_approval=config.require_approval,
        content=_content_from_config(config.content),
    )


def _content_from_config(config: ChannelContentConfig) -> ChannelContent:
    return ChannelContent(
        profiles=tuple(ProfileSelection(profile_id=item.id, version=item.version) for item in config.profiles),
        preferences=ContentPreferences(
            language=config.language,
            profanity=config.profanity,
            target_length_sec=config.target_length_sec,
            target_cost_usd=config.target_cost_usd,
        ),
        min_length_sec=config.min_length_sec,
        max_length_sec=config.max_length_sec,
        platform_overrides=tuple(
            (platform, ContentPreferences(**item.model_dump())) for platform, item in config.platform_overrides.items()
        ),
        platform_profiles=tuple(
            (platform, ProfileSelection(profile_id=item.id, version=item.version))
            for platform, item in config.platform_profiles.items()
        ),
    )
