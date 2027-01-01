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


class PlanningCatalog(Protocol):
    """Configured choices. Every lookup raises when the name is unknown."""

    def channel(self, channel_id: str, *, video_index: int) -> ChannelBrief: ...

    def profile(self, ref: ProfileRef) -> Profile: ...

    def platform_profile(self, ref: ProfileRef) -> PlatformProfile: ...

    def style(self, style_id: str) -> StyleRules: ...

    def destination(self, platform_id: str) -> DestinationRules: ...

    def voice_language(self, voice_id: str) -> str: ...
