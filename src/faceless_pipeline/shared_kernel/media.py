from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Duration:
    seconds: float

    def __post_init__(self) -> None:
        if self.seconds <= 0:
            raise ValueError("Duration must be positive")

    def clamp(self, minimum: float, maximum: float) -> Duration:
        return Duration(min(max(self.seconds, minimum), maximum))


@dataclass(frozen=True, slots=True)
class AspectRatio:
    label: str

    def __post_init__(self) -> None:
        if ":" not in self.label:
            raise ValueError("Aspect ratio must look like 9:16")

    @property
    def is_vertical(self) -> bool:
        width, height = self.label.split(":", 1)
        return int(height) > int(width)


@dataclass(frozen=True, slots=True)
class FrameSize:
    width: int
    height: int

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("Frame size must be positive")

    @property
    def is_vertical(self) -> bool:
        return self.height > self.width
