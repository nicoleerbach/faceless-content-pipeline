from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from enum import StrEnum

from faceless_pipeline.shared_kernel.errors import DomainError


class PlanRejected(DomainError):
    """Raised when the requested choices cannot form one valid plan."""


class Profanity(StrEnum):
    NONE = "none"
    MILD = "mild"
    STRONG = "strong"


def _require_finite(label: str, value: float | None, *, allow_zero: bool = False) -> None:
    if value is None:
        return
    if not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        raise PlanRejected(f"{label} must be a {'non-negative' if allow_zero else 'positive'} number, got {value}")


@dataclass(frozen=True, slots=True)
class ContentSettings:
    """One layer of choices. None means this layer leaves the choice to another."""

    style: str | None = None
    voice: str | None = None
    language: str | None = None
    profanity: Profanity | None = None
    target_length_sec: float | None = None
    target_cost_usd: float | None = None

    def __post_init__(self) -> None:
        _require_finite("target_length_sec", self.target_length_sec)
        _require_finite("target_cost_usd", self.target_cost_usd)

    def declared(self) -> dict[str, object]:
        values = {item.name: getattr(self, item.name) for item in fields(self)}
        return {name: value for name, value in values.items() if value is not None}

    def overridden_by(self, other: ContentSettings) -> ContentSettings:
        return replace(self, **other.declared())


@dataclass(frozen=True, slots=True)
class Limits:
    """Mandatory rules from one origin. They only ever narrow a plan."""

    origin: str
    min_length_sec: float | None = None
    max_length_sec: float | None = None
    max_cost_usd: float | None = None

    def __post_init__(self) -> None:
        _require_finite(f"{self.origin} min_length_sec", self.min_length_sec)
        _require_finite(f"{self.origin} max_length_sec", self.max_length_sec)
        _require_finite(f"{self.origin} max_cost_usd", self.max_cost_usd, allow_zero=True)


@dataclass(frozen=True, slots=True)
class ProfileRef:
    profile_id: str
    version: int


@dataclass(frozen=True, slots=True)
class Profile:
    """One published version of a reusable set of creative choices."""

    ref: ProfileRef
    settings: ContentSettings
    limits: Limits


@dataclass(frozen=True, slots=True)
class PlatformProfile:
    """One published version of reusable choices for a single platform."""

    ref: ProfileRef
    platform_id: str
    settings: ContentSettings
    limits: Limits


@dataclass(frozen=True, slots=True)
class PlannedSource:
    strategy: str
    reference_dir: str = ""
    path: str = ""
    url: str = ""
    fixture: str = ""


@dataclass(frozen=True, slots=True)
class ChannelBrief:
    """What planning needs to know about a channel, without its credentials."""

    channel_id: str
    niche_id: str
    source: PlannedSource
    platforms: tuple[str, ...]
    cost_mode: str
    require_approval: bool
    defaults: ContentSettings
    settings: ContentSettings
    limits: tuple[Limits, ...]
    profiles: tuple[ProfileRef, ...] = ()
    platform_profiles: Mapping[str, ProfileRef] = field(default_factory=dict)
    platform_overrides: Mapping[str, ContentSettings] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class StyleRules:
    style_id: str
    limits: Limits


@dataclass(frozen=True, slots=True)
class DestinationRules:
    preferred_length_sec: float
    limits: Limits


@dataclass(frozen=True, slots=True)
class LengthRange:
    min_sec: float
    max_sec: float


@dataclass(frozen=True, slots=True)
class DestinationPlan:
    platform_id: str
    voice: str
    language: str
    profanity: Profanity
    target_length_sec: float
    length: LengthRange
    platform_profile: ProfileRef | None


@dataclass(frozen=True, slots=True)
class CurrentRules:
    """What a saved plan must obey now: the stricter of its own limits and today's."""

    max_cost_usd: float
    require_approval: bool
    min_length_sec: Mapping[str, float]


@dataclass(frozen=True, slots=True)
class ContentPlan:
    """Aggregate: every choice for one episode, shared parts first.

    The cost figures cover the whole episode, not each destination.
    """

    channel_id: str
    niche_id: str
    source: PlannedSource
    profiles: tuple[ProfileRef, ...]
    style: str
    cost_mode: str
    require_approval: bool
    max_cost_usd: float
    target_cost_usd: float | None
    destinations: tuple[DestinationPlan, ...]
