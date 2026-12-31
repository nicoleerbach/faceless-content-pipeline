from __future__ import annotations

from faceless_pipeline.quality.domain.model import GateResult, SourceCitation
from faceless_pipeline.quality.domain.ports import TextSimilarity


class FactSupportPolicy:
    def evaluate(
        self,
        *,
        beats: list[dict],
        sources: list[SourceCitation],
        overlap_threshold: float,
        similarity: TextSimilarity,
    ) -> GateResult:
        by_id = {source.source_id: source for source in sources}
        if not sources:
            return GateResult("fact_support", False, "Research recorded no sources for this topic.")
        unsupported: list[str] = []
        for beat in beats:
            if beat.get("role") == "cta":
                continue
            claim = str(beat.get("claim") or beat.get("text") or "").strip()
            source_ids = [str(item) for item in beat.get("source_ids") or []]
            if not source_ids:
                unsupported.append(claim or "untitled claim")
                continue
            cited = [by_id[source_id] for source_id in source_ids if source_id in by_id]
            if not cited:
                unsupported.append(claim or "untitled claim")
                continue
            support = max(similarity.score(claim, source.snippet) for source in cited)
            if support < overlap_threshold:
                unsupported.append(claim)
        if unsupported:
            preview = "; ".join(unsupported[:3])
            return GateResult(
                "fact_support",
                False,
                f"Unsupported claims: {preview}",
                score=0.0,
            )
        return GateResult("fact_support", True, "Every factual beat cites a supporting source.", score=1.0)


class NoveltyPolicy:
    def evaluate(
        self,
        *,
        text: str,
        past_texts: list[str],
        threshold: float,
        similarity: TextSimilarity,
        gate_name: str,
    ) -> GateResult:
        if not past_texts:
            return GateResult(gate_name, True, "No past scripts to compare.", score=0.0)
        best = max(similarity.score(text, past) for past in past_texts)
        if best >= threshold:
            return GateResult(
                gate_name,
                False,
                f"Too similar to a past item (score {best:.2f} >= {threshold:.2f}).",
                score=best,
            )
        return GateResult(gate_name, True, f"Highest past similarity {best:.2f}.", score=best)


class VisualVarietyPolicy:
    def evaluate(
        self,
        *,
        clip_ids: list[str],
        recent_counts: dict[str, int],
        max_per_video: int,
        max_across_recent: int,
        line_match_scores: list[float],
        min_line_match: float,
    ) -> GateResult:
        counts: dict[str, int] = {}
        for clip_id in clip_ids:
            counts[clip_id] = counts.get(clip_id, 0) + 1
        overused_in_video = [clip_id for clip_id, count in counts.items() if count > max_per_video]
        if overused_in_video:
            return GateResult(
                "visual_variety",
                False,
                f"Clip reused too often in this video: {', '.join(overused_in_video)}",
            )
        overused_recently = [
            clip_id
            for clip_id in counts
            if recent_counts.get(clip_id, 0) + counts[clip_id] > max_across_recent
        ]
        if overused_recently:
            return GateResult(
                "visual_variety",
                False,
                f"Clip reused too often across recent videos: {', '.join(overused_recently)}",
            )
        weak = [score for score in line_match_scores if score < min_line_match]
        if weak:
            return GateResult(
                "visual_variety",
                False,
                "One or more lines were paired with poorly matching footage.",
                score=min(line_match_scores) if line_match_scores else 0.0,
            )
        return GateResult("visual_variety", True, "Clip reuse and line matching stayed within policy.")


class DisclosurePolicy:
    REALISTIC_AI_SOURCES = {"higgsfield", "runway", "kling", "luma"}

    def needs_disclosure(self, clip_sources: list[str], realistic_flags: list[bool]) -> bool:
        if any(realistic_flags):
            return True
        return any(source.lower() in self.REALISTIC_AI_SOURCES for source in clip_sources)

    def evaluate(self, *, needs_disclosure: bool, disclosure_set: bool) -> GateResult:
        if needs_disclosure and not disclosure_set:
            return GateResult(
                "ai_disclosure",
                False,
                "Realistic AI visuals require an upload disclosure flag.",
            )
        if needs_disclosure:
            return GateResult("ai_disclosure", True, "Upload will disclose realistic synthetic visuals.")
        return GateResult("ai_disclosure", True, "No realistic AI visuals in this cut.")


class CadencePolicy:
    def evaluate(self, *, posted_today: int, max_per_day: int) -> GateResult:
        if posted_today >= max_per_day:
            return GateResult(
                "cadence",
                False,
                f"Daily cap reached ({posted_today}/{max_per_day}).",
            )
        return GateResult("cadence", True, f"{posted_today}/{max_per_day} posts already counted today.")
