from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4


def _require_slug(value: str, label: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{label} cannot be empty")
    return cleaned


@dataclass(frozen=True, slots=True)
class RunId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _require_slug(self.value, "RunId"))

    @classmethod
    def new(cls, niche: str) -> RunId:
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        suffix = uuid4().hex[:6]
        niche_token = "".join(ch for ch in niche.lower() if ch.isalnum())[:8] or "run"
        return cls(f"{stamp}-{niche_token}-{suffix}")

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class NicheId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _require_slug(self.value, "NicheId"))

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class PlatformId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _require_slug(self.value, "PlatformId"))

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class StyleId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _require_slug(self.value, "StyleId"))

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class VoiceId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _require_slug(self.value, "VoiceId"))

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class TopicId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _require_slug(self.value, "TopicId"))

    def __str__(self) -> str:
        return self.value
