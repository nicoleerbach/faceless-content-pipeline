"""Quality policies for a render's own evidence (style pack renders).

Production writes the evidence; these policies decide whether it is enough.
Missing or incomplete evidence never passes, because a passing report can
lead to automatic publishing.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from faceless_pipeline.quality.domain.model import GateResult


class MotionReadabilityPolicy:
    """Every scene needs explicit proof that its headline stays readable while it moves."""

    name = "pack_motion"

    def evaluate(self, *, scene_count: int, checks: Sequence[dict[str, Any]]) -> GateResult:
        if scene_count <= 0:
            return GateResult(self.name, False, "The render reported no scenes, so motion was not checked.")
        by_scene: dict[int, dict[str, Any]] = {}
        for item in checks:
            try:
                by_scene[int(item["scene"])] = item
            except (KeyError, TypeError, ValueError):
                continue
        missing = [index for index in range(1, scene_count + 1) if index not in by_scene]
        if missing:
            return GateResult(self.name, False, f"No motion check for scene {', '.join(map(str, missing))}.")
        unmeasured = [index for index, item in sorted(by_scene.items()) if item.get("mid_motion_ok") is None]
        if unmeasured:
            return GateResult(self.name, False, f"Motion was not measured in scene {', '.join(map(str, unmeasured))}.")
        cluttered = [index for index, item in sorted(by_scene.items()) if item.get("mid_motion_ok") is not True]
        if cluttered:
            scenes = ", ".join(map(str, cluttered))
            return GateResult(self.name, False, f"Moving artwork covers the headline mid-motion in scene {scenes}.")
        return GateResult(self.name, True, f"Headlines stay readable while all {scene_count} scenes animate.")


class FrameFillPolicy:
    """The picture fills the space under the headline: no big band of empty paper between them (issue #35)."""

    name = "pack_fill"

    def evaluate(self, *, scene_count: int, checks: Sequence[dict[str, Any]]) -> GateResult:
        if scene_count <= 0:
            return GateResult(self.name, False, "The render reported no scenes, so frame fill was not checked.")
        by_scene: dict[int, dict[str, Any]] = {}
        for item in checks:
            try:
                by_scene[int(item["scene"])] = item
            except (KeyError, TypeError, ValueError):
                continue
        unmeasured = [index for index in range(1, scene_count + 1) if by_scene.get(index, {}).get("fills_frame") is None]
        if unmeasured:
            return GateResult(self.name, False, f"Frame fill was not measured in scene {', '.join(map(str, unmeasured))}.")
        gaps = [index for index, item in sorted(by_scene.items()) if item.get("fills_frame") is not True]
        if gaps:
            scenes = ", ".join(map(str, gaps))
            return GateResult(self.name, False, f"Empty space between the headline and the picture in scene {scenes}.")
        return GateResult(self.name, True, f"The picture fills the space under the headline in all {scene_count} scenes.")


class StyleReferencePolicy:
    """A pack that declares reference frames can't quietly skip the style match in a live run."""

    name = "style_reference"

    def evaluate(self, *, declared: int, available: int, dry_run: bool, human_review: bool = False) -> GateResult:
        if declared == 0 or available > 0:
            return GateResult(self.name, True, f"{available} of {declared} reference frames available.")
        if human_review and not dry_run:
            # A person looks before anything goes public, so say so plainly instead of blocking.
            return GateResult(
                self.name,
                True,
                "Style match skipped: reference frames are missing. Check the look by eye before publishing.",
            )
        if dry_run:
            return GateResult(
                self.name, True, "Reference frames are private and absent; style match skipped in a dry run."
            )
        return GateResult(
            self.name,
            False,
            "The style pack's reference frames are missing, so the style match can't run. Restore private media first.",
        )
