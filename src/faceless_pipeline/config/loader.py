from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from faceless_pipeline.config.schemas import (
    NicheConfig,
    NichesFile,
    PipelineConfig,
    PlatformAccountConfig,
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

    def niche(self, niche_id: str) -> NicheConfig:
        try:
            return self.niches[niche_id]
        except KeyError as exc:
            known = ", ".join(sorted(self.niches))
            raise ConfigError(f"Unknown niche '{niche_id}'. Known: {known}") from exc

    def style(self, style_id: str) -> StyleConfig:
        try:
            return self.styles[style_id]
        except KeyError as exc:
            raise ConfigError(f"Unknown style '{style_id}'") from exc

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

    for niche_id, niche in niches.items():
        if niche.default_style not in styles:
            raise ConfigError(f"Niche '{niche_id}' references unknown style '{niche.default_style}'")
        if niche.default_voice not in voices:
            raise ConfigError(f"Niche '{niche_id}' references unknown voice '{niche.default_voice}'")
        for platform in niche.default_platforms:
            if platform not in specs:
                raise ConfigError(f"Niche '{niche_id}' references unknown platform '{platform}'")

    for platform_id in accounts:
        if platform_id not in specs:
            raise ConfigError(f"Account '{platform_id}' has no matching platform spec")

    return ConfigCatalog(
        root=repo_root,
        pipeline=pipeline,
        niches=niches,
        styles=styles,
        voices=voices,
        platform_specs=specs,
        platform_accounts=accounts,
    )
