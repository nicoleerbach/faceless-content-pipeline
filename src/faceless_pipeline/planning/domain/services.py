from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from faceless_pipeline.planning.domain.model import (
    ChannelBrief,
    ContentSettings,
    LengthRange,
    Limits,
    PlanRejected,
)

# A channel always names its own voice, so a profile voice would be ignored.
PROFILE_SETTINGS = frozenset({"style", "language", "profanity", "target_length_sec", "target_cost_usd"})
PLATFORM_PROFILE_SETTINGS = frozenset({"language", "profanity", "target_length_sec"})
# Style and cost belong to the episode that every destination shares.
PLATFORM_SETTINGS = frozenset({"voice", "language", "profanity", "target_length_sec"})
# What one run may choose for itself. It applies to every destination of that run.
REQUEST_SETTINGS = frozenset({"style", "voice", "target_length_sec"})


def require_allowed(origin: str, settings: ContentSettings, allowed: frozenset[str]) -> None:
    refused = sorted(settings.declared().keys() - allowed)
    if refused:
        raise PlanRejected(f"{origin} cannot set {', '.join(refused)}. Allowed: {', '.join(sorted(allowed))}")


def layer_settings(*layers: ContentSettings) -> ContentSettings:
    merged = ContentSettings()
    for layer in layers:
        merged = merged.overridden_by(layer)
    return merged


def require_no_weaker(proposed: Limits, mandatory: Iterable[Limits]) -> None:
    """Refuse a looser length limit outright, rather than ignoring it."""
    for rule in mandatory:
        floor, ceiling = rule.min_length_sec, rule.max_length_sec
        if None not in (proposed.min_length_sec, floor) and proposed.min_length_sec < floor:
            raise PlanRejected(
                f"{proposed.origin} allows {proposed.min_length_sec:g}s but {rule.origin} requires at least {floor:g}s"
            )
        if None not in (proposed.max_length_sec, ceiling) and proposed.max_length_sec > ceiling:
            raise PlanRejected(
                f"{proposed.origin} allows {proposed.max_length_sec:g}s but {rule.origin} allows at most {ceiling:g}s"
            )


def intersect_length(platform_id: str, limits: Iterable[Limits]) -> LengthRange:
    limits = tuple(limits)
    floors = [(item.min_length_sec, item.origin) for item in limits if item.min_length_sec is not None]
    ceilings = [(item.max_length_sec, item.origin) for item in limits if item.max_length_sec is not None]
    if not floors or not ceilings:
        raise PlanRejected(f"No complete length range for '{platform_id}'")
    (floor, floor_origin), (ceiling, ceiling_origin) = max(floors), min(ceilings)
    if floor > ceiling:
        raise PlanRejected(
            f"Length rules conflict for '{platform_id}': {floor_origin} requires at least {floor:g}s "
            f"but {ceiling_origin} allows at most {ceiling:g}s"
        )
    return LengthRange(min_sec=floor, max_sec=ceiling)


def intersect_cost(limits: Iterable[Limits]) -> float:
    caps = [item.max_cost_usd for item in limits if item.max_cost_usd is not None]
    if not caps:
        raise PlanRejected("No cost cap is configured")
    return min(caps)


def resolve_target_length(
    platform_id: str, *, requested: float | None, preferred: float, allowed: LengthRange
) -> float:
    """A requested length must fit. A platform preference is a hint and bends to fit."""
    if requested is None:
        return min(max(preferred, allowed.min_sec), allowed.max_sec)
    if not allowed.min_sec <= requested <= allowed.max_sec:
        raise PlanRejected(
            f"Target length for '{platform_id}' is {requested:g}s, outside the allowed "
            f"{allowed.min_sec:g}-{allowed.max_sec:g}s"
        )
    return requested


def require_affordable(target_cost_usd: float | None, max_cost_usd: float) -> None:
    if target_cost_usd is not None and target_cost_usd > max_cost_usd:
        raise PlanRejected(f"Target cost ${target_cost_usd:.2f} exceeds the ${max_cost_usd:.2f} cap")


def require_same_language(platform_id: str, *, voice: str, voice_language: str, language: str) -> None:
    if voice_language.split("-")[0].lower() != language.split("-")[0].lower():
        raise PlanRejected(
            f"Voice for '{platform_id}' does not match its language: {voice} speaks {voice_language}, not {language}"
        )


def require_destinations(channel: ChannelBrief, destinations: tuple[str, ...]) -> None:
    if not destinations:
        raise PlanRejected("A plan needs at least one destination")
    repeated = repeated_names(destinations)
    if repeated:
        raise PlanRejected(f"Destination {repeated} is requested more than once")
    unowned = [item for item in destinations if item not in channel.platforms]
    if unowned:
        raise PlanRejected(f"Channel '{channel.channel_id}' has no destination {', '.join(unowned)}")


def repeated_names(names: Iterable[str]) -> str:
    return ", ".join(name for name, count in Counter(names).items() if count > 1)
