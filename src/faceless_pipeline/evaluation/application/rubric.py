from __future__ import annotations

from copy import deepcopy


def merge_rubric(defaults: dict, channel_override: dict | None, style_override: dict | None) -> dict:
    merged = deepcopy(defaults)
    for override in (style_override or {}, channel_override or {}):
        for section, values in override.items():
            if isinstance(values, dict):
                merged.setdefault(section, {}).update(values)
            else:
                merged[section] = values
    return merged
