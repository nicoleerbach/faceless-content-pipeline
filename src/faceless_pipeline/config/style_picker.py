from __future__ import annotations

from faceless_pipeline.channels.domain.model import Channel
from faceless_pipeline.config.loader import ConfigError
from faceless_pipeline.config.schemas import NicheConfig, StyleConfig


def choose_style(
    *,
    channel: Channel | None,
    niche: NicheConfig,
    styles: dict[str, StyleConfig],
    locked_style: str = "",
    video_index: int = 1,
    requested_style: str | None = None,
) -> str:
    if requested_style:
        return _require_style(requested_style, styles)
    if channel and channel.style_variation:
        allowed = [_require_style(style_id, styles) for style_id in channel.allowed_styles]
        return allowed[(video_index - 1) % len(allowed)]
    if channel and channel.style != "auto":
        return _require_style(channel.style, styles)
    if locked_style:
        return _require_style(locked_style, styles)
    if channel and channel.style == "auto":
        return best_fit_style(niche, styles)
    return _require_style(niche.default_style, styles)


def best_fit_style(niche: NicheConfig, styles: dict[str, StyleConfig]) -> str:
    niche_tags = {tag.lower() for tag in (niche.tags or niche.keywords)}
    ranked = sorted(
        styles,
        key=lambda style_id: (
            -len(niche_tags & {tag.lower() for tag in styles[style_id].tags}),
            style_id,
        ),
    )
    if not ranked:
        raise ConfigError("Style library is empty")
    return ranked[0]


def _require_style(style_id: str, styles: dict[str, StyleConfig]) -> str:
    resolved = "forged_story" if style_id == "cinematic_story" else style_id
    if resolved not in styles:
        known = ", ".join(sorted(styles))
        raise ConfigError(f"Unknown style '{style_id}'. Known: {known}")
    return resolved
