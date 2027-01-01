from __future__ import annotations

from dataclasses import dataclass

SAFE_TOP = 190
SAFE_BOTTOM = 420
SAFE_SIDE = 64
TEXT_BAND_TOP = 210
TEXT_BAND_BOTTOM = 620
SUBJECT_BAND_TOP = 660
SUBJECT_BAND_BOTTOM_INSET = 440


@dataclass(frozen=True, slots=True)
class Box:
    x0: int
    y0: int
    x1: int
    y1: int
    role: str = ""

    def overlaps(self, other: Box) -> bool:
        return self.x0 < other.x1 and self.x1 > other.x0 and self.y0 < other.y1 and self.y1 > other.y0

    def inside(self, outer: Box) -> bool:
        return self.x0 >= outer.x0 and self.y0 >= outer.y0 and self.x1 <= outer.x1 and self.y1 <= outer.y1

    def as_dict(self) -> dict[str, int | str]:
        return {"x0": self.x0, "y0": self.y0, "x1": self.x1, "y1": self.y1, "role": self.role}


def safe_box(width: int, height: int) -> Box:
    return Box(SAFE_SIDE, SAFE_TOP, width - SAFE_SIDE, height - SAFE_BOTTOM, "safe")


def text_band(width: int) -> Box:
    return Box(SAFE_SIDE, TEXT_BAND_TOP, width - SAFE_SIDE, TEXT_BAND_BOTTOM, "text")


def subject_band(width: int, height: int) -> Box:
    return Box(SAFE_SIDE, SUBJECT_BAND_TOP, width - SAFE_SIDE, height - SUBJECT_BAND_BOTTOM_INSET, "subject")


def boxes_overlap(left: dict, right: dict) -> bool:
    return Box(**{key: left[key] for key in ("x0", "y0", "x1", "y1")}).overlaps(
        Box(**{key: right[key] for key in ("x0", "y0", "x1", "y1")})
    )
