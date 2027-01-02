from __future__ import annotations

from faceless_pipeline.quality.domain.model import GateResult

SAFE_TOP = 190
SAFE_BOTTOM = 420
SAFE_SIDE = 64

PLACEHOLDER_SOURCES = {"cinematic_placeholder", "procedural", "diagram", "pack_placeholder"}
PHOTOREAL_SOURCES = {"grok_imagine", "higgsfield", "ken_burns", "pexels", "pixabay", "library", "pack_still"}


class TextLayoutPolicy:
    """Fail when on-screen text leaves the safe zone or covers the subject."""

    def evaluate(
        self,
        *,
        frames: list[dict],
        width: int,
        height: int,
        min_contrast: float,
    ) -> GateResult:
        if not frames:
            return GateResult("text_layout", False, "No frames were available for the text layout gate.")
        safe = _Box(SAFE_SIDE, SAFE_TOP, width - SAFE_SIDE, height - SAFE_BOTTOM, "safe")
        for frame in frames:
            text_boxes = [_box(item) for item in frame.get("text_boxes") or []]
            blockers = [_box(item) for item in (frame.get("subject_boxes") or []) + (frame.get("graphic_boxes") or [])]
            if not text_boxes:
                return GateResult("text_layout", False, "A sampled frame has no caption or title box.")
            for text in text_boxes:
                if not text.inside(safe):
                    return GateResult(
                        "text_layout",
                        False,
                        f"Text sits outside the platform safe zone: {text.role or 'caption'}.",
                    )
                for blocker in blockers:
                    if text.overlaps(blocker):
                        return GateResult(
                            "text_layout",
                            False,
                            f"Text overlaps the {blocker.role or 'subject'} layer.",
                        )
            for ratio in frame.get("contrast_ratios") or []:
                if float(ratio) < min_contrast:
                    return GateResult(
                        "text_layout",
                        False,
                        f"Text contrast {float(ratio):.2f} is below {min_contrast:.2f}.",
                    )
        return GateResult("text_layout", True, "Captions and titles stay readable inside the safe zones.")


class SubjectRealismPolicy:
    """Live Forged Story frames must use photographic or photoreal subjects."""

    def evaluate(self, *, clips: list[dict], dry_run: bool) -> GateResult:
        if dry_run:
            return GateResult("subject_realism", True, "Dry-run may use placeholder subjects.")
        if not clips:
            return GateResult("subject_realism", False, "No visual clips were recorded for this run.")
        bad = [
            str(clip.get("source") or "unknown")
            for clip in clips
            if str(clip.get("source") or "") in PLACEHOLDER_SOURCES
            or str(clip.get("source") or "") not in PHOTOREAL_SOURCES
        ]
        if bad:
            return GateResult(
                "subject_realism",
                False,
                "Main subject is a vector or placeholder graphic: " + ", ".join(sorted(set(bad))),
            )
        return GateResult("subject_realism", True, "Every beat uses a photographic or photoreal subject.")


class VisionReviewPolicy:
    def evaluate(
        self,
        *,
        reviews: list[dict],
        min_subject: float,
        min_text: float,
        min_overall: float,
        min_style: float = 0.0,
    ) -> GateResult:
        if not reviews:
            return GateResult("vision_review", False, "Vision review returned no frame scores.")
        for review in reviews:
            if min_style > 0 and "style_score" in review and float(review.get("style_score") or 0) < min_style:
                return GateResult(
                    "vision_review",
                    False,
                    str(review.get("detail") or "A frame does not match the style pack's reference look."),
                    score=float(review.get("style_score") or 0),
                )
            subject = float(review.get("subject_score") or 0)
            text = float(review.get("text_score") or 0)
            overall = float(review.get("overall_score") or 0)
            if subject < min_subject or text < min_text or overall < min_overall:
                detail = str(review.get("detail") or "Vision review scored a frame below threshold.")
                return GateResult("vision_review", False, detail, score=min(subject, text, overall))
            if review.get("photoreal_subject") is False:
                return GateResult(
                    "vision_review",
                    False,
                    str(review.get("detail") or "Frame does not show a real or photoreal subject."),
                )
            if review.get("text_readable") is False:
                return GateResult(
                    "vision_review",
                    False,
                    str(review.get("detail") or "On-screen text is obstructed or unreadable."),
                )
        lowest = min(float(item.get("overall_score") or 0) for item in reviews)
        return GateResult("vision_review", True, "Vision review accepted every sampled frame.", score=lowest)


class _Box:
    def __init__(self, x0: int, y0: int, x1: int, y1: int, role: str = "") -> None:
        self.x0 = x0
        self.y0 = y0
        self.x1 = x1
        self.y1 = y1
        self.role = role

    def overlaps(self, other: _Box) -> bool:
        return self.x0 < other.x1 and self.x1 > other.x0 and self.y0 < other.y1 and self.y1 > other.y0

    def inside(self, outer: _Box) -> bool:
        return self.x0 >= outer.x0 and self.y0 >= outer.y0 and self.x1 <= outer.x1 and self.y1 <= outer.y1


def _box(payload: dict) -> _Box:
    return _Box(
        int(payload["x0"]),
        int(payload["y0"]),
        int(payload["x1"]),
        int(payload["y1"]),
        str(payload.get("role") or ""),
    )
