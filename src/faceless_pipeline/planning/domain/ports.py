from __future__ import annotations

from typing import Protocol

from faceless_pipeline.planning.domain.model import (
    ChannelBrief,
    DestinationRules,
    PlatformProfile,
    Profile,
    ProfileRef,
    StyleRules,
)
from faceless_pipeline.planning.domain.resolved import PlanReference, ResolvedPlan


class PlanningCatalog(Protocol):
    """Configured choices. Every lookup raises when the name is unknown."""

    def channel(self, channel_id: str, *, video_index: int) -> ChannelBrief: ...

    def profile(self, ref: ProfileRef) -> Profile: ...

    def platform_profile(self, ref: ProfileRef) -> PlatformProfile: ...

    def style(self, style_id: str) -> StyleRules: ...

    def destination(self, platform_id: str) -> DestinationRules: ...

    def voice_language(self, voice_id: str) -> str: ...


class PlanStore(Protocol):
    """Saved plans of one run. A saved plan is never changed, only followed by another."""

    def save(self, plan: ResolvedPlan) -> PlanReference: ...

    def load(self, reference: PlanReference) -> ResolvedPlan: ...
