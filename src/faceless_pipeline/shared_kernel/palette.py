from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PaletteLock:
    """Three-color lock for one video: black, white, and one accent."""

    black: str
    white: str
    accent: str
    accent_name: str

    def as_dict(self) -> dict[str, str]:
        return {
            "black": self.black,
            "white": self.white,
            "accent": self.accent,
            "accent_name": self.accent_name,
        }

    def fill(self, name: str) -> str:
        if name == "accent":
            return self.accent
        if name == "white":
            return self.white
        return self.black


def lock_palette(
    *,
    topic_title: str,
    keywords: list[str] | tuple[str, ...],
    black: str,
    white: str,
    default_accent: str,
    accents: dict[str, str],
) -> PaletteLock:
    haystack = f"{topic_title} {' '.join(keywords)}".lower()
    for name, color in accents.items():
        if name.lower() in haystack:
            return PaletteLock(black=black, white=white, accent=color, accent_name=name)
    return PaletteLock(black=black, white=white, accent=default_accent, accent_name="default")
