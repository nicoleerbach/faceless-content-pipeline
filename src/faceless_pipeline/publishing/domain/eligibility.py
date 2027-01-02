from __future__ import annotations

from dataclasses import dataclass

from faceless_pipeline.publishing.domain.model import (
    UPLOAD_SUFFIX,
    EligibilityDecision,
    PublicationPlan,
    upload_provider,
)


@dataclass(frozen=True)
class QualityProof:
    passed: bool
    evidence_sha256: str | None


@dataclass(frozen=True)
class EvaluationProof:
    passed: bool
    evidence_sha256: str | None
    binding: dict[str, str]


@dataclass(frozen=True)
class EvidenceFacts:
    checks_present: bool
    quality: QualityProof | None = None
    quality_passed: bool = False
    quality_failed: bool = False
    quality_shared_passed: bool | None = None
    evaluation: EvaluationProof | None = None
    evaluation_passed: bool = False
    evaluation_failed: bool = False
    evaluation_shared_passed: bool | None = None
    expected_quality_sha256: str = ""
    expected_evaluation_sha256: str = ""
    expected_binding: dict[str, str] | None = None


@dataclass(frozen=True)
class RuleFacts:
    require_approval: bool
    held_for_review: bool
    platform: str
    duration_sec: float
    minimum_sec: float
    account_enabled: bool
    account_changed: bool
    account_handle: str
    channel_handle: str
    planned: PublicationPlan
    current: PublicationPlan


def evidence_problems(facts: EvidenceFacts) -> list[str]:
    """A pass authorizes only the exact destination, artifacts, rules and report checked."""
    if not facts.checks_present:
        return ["it has no finished checks"]
    problems = []
    if facts.quality is None:
        problems.append("it has no quality result of its own")
    elif (
        not facts.quality.passed or facts.quality_failed or facts.quality_shared_passed is False
        or not (facts.quality_passed or facts.quality_shared_passed is True)
    ):
        problems.append("its quality checks did not pass")
    elif facts.quality.evidence_sha256 != facts.expected_quality_sha256:
        problems.append("its quality result is for an earlier version")

    if facts.evaluation is None:
        return [*problems, "it has no evaluation of its own"]
    if (
        not facts.evaluation.passed or facts.evaluation_failed or facts.evaluation_shared_passed is False
        or not (facts.evaluation_passed or facts.evaluation_shared_passed is True)
    ):
        return [*problems, "its evaluation did not pass"]
    if facts.evaluation.evidence_sha256 != facts.expected_evaluation_sha256:
        problems.append("its evaluation is for an earlier version")
    expected = facts.expected_binding or {}
    changed = [
        name.removesuffix("_sha256") for name, value in expected.items() if facts.evaluation.binding.get(name) != value
    ]
    if changed:
        problems.append(f"its evaluation does not cover the current {', '.join(changed)}")
    return problems


def privacy_rank(privacy: str) -> int:
    return {"private": 0, "unlisted": 1}.get(privacy, 2)


def rule_problems(facts: RuleFacts) -> list[str]:
    """Apply today's mandatory release rules without reading config or artifacts."""
    problems = []
    if facts.require_approval and not facts.held_for_review:
        problems.append("the channel now requires approval. Resume to upload it held")
    if not facts.duration_sec >= facts.minimum_sec:
        problems.append(f"{facts.platform} lasts {facts.duration_sec:.2f}s, below the required {facts.minimum_sec:g}s")
    if not facts.account_enabled:
        problems.append("its account is disabled")
    if facts.account_changed:
        problems.append("its configured account changed")
    if not facts.account_handle:
        problems.append("its account has no handle to confirm")
    elif facts.channel_handle and facts.channel_handle != facts.account_handle:
        problems.append(f"it is for {facts.account_handle}, but the channel is now {facts.channel_handle}")
    changed = facts.planned.differs_from(facts.current.identity())
    if changed:
        names = ", ".join(name.removesuffix("_sha256") for name in changed)
        problems.append(f"it no longer has the current {names}")
    if privacy_rank(facts.planned.privacy) > privacy_rank(facts.current.privacy):
        problems.append(f"it would be {facts.planned.privacy}, but only {facts.current.privacy} is allowed now")
    return problems


def decide(plan: PublicationPlan, evidence: list[str], rules: list[str]) -> EligibilityDecision:
    return EligibilityDecision(plan, (*evidence, *rules), recheck=bool(evidence))


@dataclass(frozen=True)
class UploadTarget:
    is_upload: bool
    platform: str | None = None
    refusal: str = ""


def upload_target(provider: str, platforms: list[str], dry_run: bool) -> UploadTarget:
    if not provider.endswith(UPLOAD_SUFFIX):
        return UploadTarget(False)
    platform = next((name for name in platforms if upload_provider(name) == provider), None)
    if platform is None:
        return UploadTarget(True, refusal=f"Stopped before {provider}: it is not a destination of this run")
    if dry_run:
        return UploadTarget(True, platform, "Stopped before the upload: a dry run is never uploaded")
    return UploadTarget(True, platform)
