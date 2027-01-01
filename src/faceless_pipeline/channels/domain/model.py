from __future__ import annotations

from dataclasses import dataclass

from faceless_pipeline.shared_kernel.errors import InvariantViolation

SOURCE_STRATEGIES = (
    "reference_story",
    "topic_research",
    "document_folder",
    "rss",
    "web",
    "api",
)


@dataclass(frozen=True, slots=True)
class ChannelSource:
    strategy: str
    reference_dir: str = ""
    path: str = ""
    url: str = ""
    fixture: str = ""

    def __post_init__(self) -> None:
        if self.strategy not in SOURCE_STRATEGIES:
            raise InvariantViolation(f"Unknown source strategy: {self.strategy}")


@dataclass(frozen=True, slots=True)
class ChannelSecrets:
    prefix: str
    fallback_unprefixed: bool = False

    def __post_init__(self) -> None:
        if not self.prefix.strip():
            raise InvariantViolation("Channel secrets need a prefix")

    def env_names(self) -> dict[str, str]:
        prefix = self.prefix.strip().rstrip("_")
        return {
            "client_id": f"{prefix}_CLIENT_ID",
            "client_secret": f"{prefix}_CLIENT_SECRET",
            "refresh_token": f"{prefix}_REFRESH_TOKEN",
        }


@dataclass(frozen=True, slots=True)
class Channel:
    """Aggregate: one publishable channel and the config that binds it."""

    channel_id: str
    enabled: bool
    display_name: str
    handle: str
    niche_id: str
    platforms: tuple[str, ...]
    style: str
    voice: str
    cost_mode: str
    cost_cap_usd: float
    count: int
    max_per_day: int
    source: ChannelSource
    secrets: ChannelSecrets
    style_variation: bool = False
    allowed_styles: tuple[str, ...] = ()
    require_approval: bool = True

    def __post_init__(self) -> None:
        if not self.channel_id.strip() or not self.niche_id.strip():
            raise InvariantViolation("Channel needs an id and a niche")
        if not self.platforms:
            raise InvariantViolation("Channel needs at least one platform")
        if self.cost_cap_usd < 0 or self.count < 1 or self.max_per_day < 1:
            raise InvariantViolation("Channel cadence, count, or cost cap is invalid")
