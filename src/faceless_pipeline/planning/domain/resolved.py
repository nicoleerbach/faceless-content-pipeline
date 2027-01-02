"""The plan a run keeps: every choice as a value, so nothing is looked up again."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from faceless_pipeline.planning.domain.model import ContentPlan, PlanRejected
from faceless_pipeline.planning.domain.services import require_affordable, resolve_target_length

DIGEST = re.compile(r"[0-9a-f]{64}")


class PlanArtifactRejected(PlanRejected):
    """Raised when a saved plan, or its reference, cannot be trusted or understood.

    Never retried: the same bytes would be refused again.
    """

    retryable = False


@dataclass(frozen=True, slots=True)
class PlanReference:
    """Names one saved plan, relative to its run folder, and fixes its exact content."""

    path: str
    sha256: str

    def __post_init__(self) -> None:
        if not DIGEST.fullmatch(self.sha256) or self.path != f"plans/{self.sha256}.json":
            raise PlanArtifactRejected("Plan reference does not name a saved plan of this run")

    @classmethod
    def of_digest(cls, sha256: str) -> PlanReference:
        return cls(path=f"plans/{sha256}.json", sha256=sha256)


@dataclass(frozen=True, slots=True)
class Snapshot:
    """Settings copied out of config. Held as text, so no holder can edit them."""

    text: str

    @classmethod
    def of(cls, values: Mapping[str, Any]) -> Snapshot:
        # Key order is kept because some settings are matched in order.
        return cls(json.dumps(values, ensure_ascii=False, allow_nan=False))

    def values(self) -> dict[str, Any]:
        return json.loads(self.text)


@dataclass(frozen=True, slots=True)
class ExecutionChoices:
    """How the run was started. Model names only, never keys. Service addresses are digests."""

    dry_run: bool
    hold_for_review: bool
    video_index: int = 1
    topic: str = ""
    dry_run_length_sec: float | None = None
    llm_model: str | None = None
    higgsfield_model: str | None = None
    llm_address_sha256: str | None = None
    higgsfield_address_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class SpeechStep:
    """One voice provider to try. A local model is pinned by its content."""

    provider: str
    model_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderRoute:
    """The providers this run may use, in order. Settled once from style, mode and available keys."""

    visuals: tuple[str, ...]
    research: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CostPolicy:
    """What the plan's cost mode meant when the plan was made."""

    allow_ai_generation: bool
    prefer_stock: bool
    reuse_threshold: float


@dataclass(frozen=True, slots=True)
class PromptTexts:
    research: str
    script: str


@dataclass(frozen=True, slots=True)
class DestinationSettings:
    platform_id: str
    voice: Snapshot
    spec: Snapshot
    account: Snapshot
    speech: tuple[SpeechStep, ...]


@dataclass(frozen=True, slots=True)
class ResolvedPlan:
    """Aggregate: a content plan plus the settings its names stood for."""

    run_id: str
    content: ContentPlan
    execution: ExecutionChoices
    cost_policy: CostPolicy
    providers: ProviderRoute
    prompts: PromptTexts
    niche: Snapshot
    style: Snapshot
    destinations: tuple[DestinationSettings, ...]

    def __post_init__(self) -> None:
        content, execution = self.content, self.execution
        planned = [item.platform_id for item in content.destinations]
        if not planned or len(set(planned)) != len(planned):
            raise PlanArtifactRejected("A plan needs at least one destination, each named once")
        if [item.platform_id for item in self.destinations] != planned:
            raise PlanArtifactRejected("Settings do not match the planned destinations")
        for item in content.destinations:
            _require_positive(f"'{item.platform_id}' minimum length", item.length.min_sec)
            _require_positive(f"'{item.platform_id}' maximum length", item.length.max_sec)
            if item.length.min_sec > item.length.max_sec:
                raise PlanArtifactRejected(f"The length range for '{item.platform_id}' is reversed")
            resolve_target_length(
                item.platform_id,
                requested=item.target_length_sec,
                preferred=item.target_length_sec,
                allowed=item.length,
            )
        refs = (*content.profiles, *(item.platform_profile for item in content.destinations))
        if any(ref is not None and ref.version < 1 for ref in refs):
            raise PlanArtifactRejected("Profile versions must be pinned whole numbers from 1")
        if not math.isfinite(content.max_cost_usd) or content.max_cost_usd < 0:
            raise PlanArtifactRejected("max_cost_usd must be a non-negative number")
        if content.target_cost_usd is not None:
            _require_positive("target_cost_usd", content.target_cost_usd)
        require_affordable(content.target_cost_usd, content.max_cost_usd)
        if content.require_approval and not execution.hold_for_review:
            raise PlanArtifactRejected("A plan that requires approval must hold for review")
        if execution.dry_run != (execution.dry_run_length_sec is not None):
            raise PlanArtifactRejected("dry_run_length_sec belongs to dry runs, and every dry run needs one")
        if execution.dry_run_length_sec is not None:
            _require_positive("dry_run_length_sec", execution.dry_run_length_sec)
        if execution.video_index < 1:
            raise PlanArtifactRejected("video_index starts at 1")
        for name, digest in (
            ("llm_address_sha256", execution.llm_address_sha256),
            ("higgsfield_address_sha256", execution.higgsfield_address_sha256),
            *(("speech model_sha256", step.model_sha256) for item in self.destinations for step in item.speech),
        ):
            if digest is not None and not DIGEST.fullmatch(digest):
                raise PlanArtifactRejected(f"{name} must be a SHA-256 digest")
        if (execution.llm_model is None) != (execution.llm_address_sha256 is None):
            raise PlanArtifactRejected("A language model needs its address digest, and only then")
        if not self.providers.visuals or not all(item.speech for item in self.destinations):
            raise PlanArtifactRejected("A plan needs at least one visual and one voice provider")
        if any((step.provider == "piper") != bool(step.model_sha256) for d in self.destinations for step in d.speech):
            raise PlanArtifactRejected("A local voice, and only a local voice, needs its model digest")
        if not 0 <= self.cost_policy.reuse_threshold <= 1:
            raise PlanArtifactRejected("reuse_threshold must be between 0 and 1")

    @property
    def is_preview(self) -> bool:
        """A dry run shorter than some destination's minimum. It can never stand for a publishable video."""
        length = self.execution.dry_run_length_sec
        return length is not None and any(length < item.length.min_sec for item in self.content.destinations)


def _require_positive(label: str, value: float) -> None:
    if not math.isfinite(value) or value <= 0:
        raise PlanArtifactRejected(f"{label} must be a positive number")
