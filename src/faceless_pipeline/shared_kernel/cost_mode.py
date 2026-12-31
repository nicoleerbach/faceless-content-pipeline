from enum import StrEnum


class CostMode(StrEnum):
    LIBRARY_FIRST = "library_first"
    BALANCED = "balanced"
    QUALITY = "quality"
