from __future__ import annotations

from faceless_pipeline.assets.domain.model import BrollClip, BrollLibrary, VisualNeed


class LibraryFirstMatcher:
    """Prefer reusable library clips before any paid or generated source."""

    def choose(
        self,
        library: BrollLibrary,
        need: VisualNeed,
        *,
        threshold: float,
        already_used: set[str],
        max_reuse: int,
    ) -> BrollClip | None:
        if len(already_used) >= max_reuse:
            return None
        ranked = sorted(library.clips, key=lambda clip: clip.matches(need), reverse=True)
        for clip in ranked:
            if clip.clip_id in already_used:
                continue
            if clip.matches(need) >= threshold:
                return clip
        return None
