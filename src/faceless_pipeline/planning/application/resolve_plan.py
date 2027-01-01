from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping

from faceless_pipeline.planning.domain.model import (
    ChannelBrief,
    ContentPlan,
    ContentSettings,
    DestinationPlan,
    Limits,
    PlanRejected,
    PlatformProfile,
    Profanity,
    Profile,
    ProfileRef,
)
from faceless_pipeline.planning.domain.ports import PlanningCatalog
from faceless_pipeline.planning.domain.services import (
    PLATFORM_PROFILE_SETTINGS,
    PLATFORM_SETTINGS,
    PROFILE_SETTINGS,
    intersect_cost,
    intersect_length,
    layer_settings,
    require_affordable,
    require_allowed,
    require_no_weaker,
    require_same_language,
    resolve_target_length,
)


class ResolveContentPlan:
    """Use case: settle every content choice before any provider is called.

    Settings layer in order: defaults, creative profiles as listed, platform
    profile, channel, channel's platform override. Limits never layer. All of
    them apply, whichever origin is strictest.

    Requested profiles replace the channel's own selection and nothing else.
    """

    def __init__(self, catalog: PlanningCatalog) -> None:
        self.catalog = catalog

    def execute(
        self,
        *,
        channel_id: str,
        destinations: tuple[str, ...],
        video_index: int = 1,
        creative_profiles: Iterable[ProfileRef] | None = None,
        platform_profiles: Mapping[str, ProfileRef] | None = None,
    ) -> ContentPlan:
        """Omitted profiles fall back to the channel's. An empty creative list means none."""
        channel = self.catalog.channel(channel_id, video_index=video_index)
        _check_destinations(channel, destinations)
        requested = dict(platform_profiles or {})
        stray = sorted(requested.keys() - set(destinations))
        if stray:
            raise PlanRejected(f"Platform profiles name destinations that were not requested: {', '.join(stray)}")
        refs = channel.profiles if creative_profiles is None else tuple(creative_profiles)
        platform_refs = {**channel.platform_profiles, **requested}
        for platform_id, override in channel.platform_overrides.items():
            require_allowed(f"Platform override '{platform_id}'", override, PLATFORM_SETTINGS)
        profiles = self._profiles(refs)

        reusable = layer_settings(
            ContentSettings(profanity=Profanity.NONE),
            channel.defaults,
            *(profile.settings for profile in profiles),
        )
        shared = layer_settings(reusable, channel.settings)
        if shared.style is None:
            raise PlanRejected(f"Channel '{channel_id}' resolves no style")
        style = self.catalog.style(shared.style)
        limits = (*channel.limits, *(profile.limits for profile in profiles), style.limits)
        max_cost = intersect_cost(limits)
        require_affordable(shared.target_cost_usd, max_cost)

        return ContentPlan(
            channel_id=channel.channel_id,
            niche_id=channel.niche_id,
            source=channel.source,
            profiles=refs,
            style=style.style_id,
            cost_mode=channel.cost_mode,
            require_approval=channel.require_approval,
            max_cost_usd=max_cost,
            target_cost_usd=shared.target_cost_usd,
            destinations=tuple(
                self._destination(platform_id, channel, reusable, limits, platform_refs.get(platform_id))
                for platform_id in destinations
            ),
        )

    def _profiles(self, refs: tuple[ProfileRef, ...]) -> list[Profile]:
        repeated = _repeated(ref.profile_id for ref in refs)
        if repeated:
            raise PlanRejected(f"Profile {repeated} is selected more than once")
        profiles = [self.catalog.profile(ref) for ref in refs]
        for profile in profiles:
            require_allowed(f"Profile '{profile.ref.profile_id}'", profile.settings, PROFILE_SETTINGS)
        return profiles

    def _platform_profile(self, ref: ProfileRef, platform_id: str) -> PlatformProfile:
        profile = self.catalog.platform_profile(ref)
        if profile.platform_id != platform_id:
            raise PlanRejected(
                f"Platform profile '{ref.profile_id}' version {ref.version} is for "
                f"'{profile.platform_id}', not '{platform_id}'"
            )
        require_allowed(f"Platform profile '{ref.profile_id}'", profile.settings, PLATFORM_PROFILE_SETTINGS)
        return profile

    def _destination(
        self,
        platform_id: str,
        channel: ChannelBrief,
        reusable: ContentSettings,
        limits: tuple[Limits, ...],
        profile_ref: ProfileRef | None,
    ) -> DestinationPlan:
        rules = self.catalog.destination(platform_id)
        limits = (*limits, rules.limits)
        layers = [reusable]
        if profile_ref is not None:
            profile = self._platform_profile(profile_ref, platform_id)
            require_no_weaker(profile.limits, (rules.limits, *channel.limits))
            limits = (*limits, profile.limits)
            layers.append(profile.settings)
        settings = layer_settings(
            *layers, channel.settings, channel.platform_overrides.get(platform_id, ContentSettings())
        )
        if settings.voice is None or settings.language is None or settings.profanity is None:
            raise PlanRejected(f"Destination '{platform_id}' resolves no voice, language or profanity setting")
        allowed = intersect_length(platform_id, limits)
        require_same_language(
            platform_id,
            voice=settings.voice,
            voice_language=self.catalog.voice_language(settings.voice),
            language=settings.language,
        )
        return DestinationPlan(
            platform_id=platform_id,
            voice=settings.voice,
            language=settings.language,
            profanity=settings.profanity,
            target_length_sec=resolve_target_length(
                platform_id,
                requested=settings.target_length_sec,
                preferred=rules.preferred_length_sec,
                allowed=allowed,
            ),
            length=allowed,
            platform_profile=profile_ref,
        )


def _check_destinations(channel: ChannelBrief, destinations: tuple[str, ...]) -> None:
    if not destinations:
        raise PlanRejected("A plan needs at least one destination")
    repeated = _repeated(destinations)
    if repeated:
        raise PlanRejected(f"Destination {repeated} is requested more than once")
    unowned = [item for item in destinations if item not in channel.platforms]
    if unowned:
        raise PlanRejected(f"Channel '{channel.channel_id}' has no destination {', '.join(unowned)}")


def _repeated(names: Iterable[str]) -> str:
    return ", ".join(name for name, count in Counter(names).items() if count > 1)
