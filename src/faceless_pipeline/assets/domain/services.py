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
        recent_counts: dict[str, int] | None = None,
        max_across_recent: int = 2,
        min_line_match: float = 0.34,
        used_counts: dict[str, int] | None = None,
    ) -> BrollClip | None:
        recent_counts = recent_counts or {}
        used_counts = used_counts or {clip_id: 1 for clip_id in already_used}
        ranked = sorted(library.clips, key=lambda clip: clip.matches(need), reverse=True)
        for clip in ranked:
            if used_counts.get(clip.clip_id, 0) >= max_reuse:
                continue
            if recent_counts.get(clip.clip_id, 0) >= max_across_recent:
                continue
            score = clip.matches(need)
            if score >= max(threshold, min_line_match):
                return clip
        return None
