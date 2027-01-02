from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from faceless_pipeline.publishing.application.acl import PublicationFormatLimits
from faceless_pipeline.publishing.application.binding import fingerprint, publication_binding, report_binding
from faceless_pipeline.publishing.domain.eligibility import (
    EvaluationProof,
    EvidenceFacts,
    QualityProof,
    RuleFacts,
    UploadTarget,
    decide,
    evidence_problems,
    rule_problems,
    upload_target,
)
from faceless_pipeline.publishing.domain.model import EligibilityDecision, PublicationPlan
from faceless_pipeline.shared_kernel.safe_errors import scrub_text


@dataclass(frozen=True)
class PublicationDraft:
    platform: str
    video_path: Path
    script_path: Path
    spec: PublicationFormatLimits
    dry_run: bool
    synthetic: bool
    held_for_review: bool
    duration_sec: float


@dataclass(frozen=True)
class QualityEvidence:
    path: Path
    passed: bool
    failed: bool
    shared_passed: bool | None = None


@dataclass(frozen=True)
class EvaluationEvidence:
    path: Path | None
    passed: bool
    failed: bool
    evidence_sha256: str | None
    binding: dict[str, str]
    legacy_single: bool
    shared_passed: bool | None = None


@dataclass(frozen=True)
class ArtifactEvidence:
    video: Path
    pack: Path
    script: Path
    legacy_script: Path
    spec: dict
    quality: QualityEvidence | None
    evaluation: EvaluationEvidence | None


@dataclass(frozen=True)
class EligibilityInput:
    plan: PublicationPlan
    draft: PublicationDraft
    artifacts: ArtifactEvidence


@dataclass(frozen=True)
class LiveRules:
    require_approval: bool
    min_length_sec: dict[str, float]
    account_enabled: bool
    account_changed: bool
    channel_handle: str
    current_plan: PublicationPlan


class PublicationArtifacts(Protocol):
    def read_json(self, path: Path) -> dict: ...

    def is_file(self, path: Path) -> bool: ...

    def sha256(self, path: Path) -> str: ...


class RulesSnapshot(Protocol):
    def rubric(self) -> dict: ...

    def rules_sha256(self) -> str: ...

    def live_rules(self, draft: PublicationDraft) -> LiveRules: ...


class PublicationRules(Protocol):
    def open(self) -> RulesSnapshot: ...


@dataclass(frozen=True)
class EligibilityResult:
    decision: EligibilityDecision
    min_length_sec: dict[str, float] | None = None


class PublicationEligibility:
    """Coordinates current config and artifact reads; policy decisions stay in Publishing's domain."""

    def __init__(self, artifacts: PublicationArtifacts, rules: PublicationRules) -> None:
        self.artifacts = artifacts
        self.rules = rules

    @staticmethod
    def upload_target(provider: str, platforms: list[str], dry_run: bool) -> UploadTarget:
        return upload_target(provider, platforms, dry_run)

    def assess(self, data: EligibilityInput) -> EligibilityResult:
        evidence: list[str] = []
        rules: list[str] = []
        floors = None
        try:
            current = self.rules.open()
            try:
                evidence = self._evidence(data, current)
            except (OSError, ValueError, KeyError, AttributeError) as exc:
                evidence = [f"its checks are unreadable ({type(exc).__name__})"]
            if not data.draft.dry_run:
                live = current.live_rules(data.draft)
                floors = live.min_length_sec
                rules = rule_problems(
                    RuleFacts(
                        require_approval=live.require_approval,
                        held_for_review=data.draft.held_for_review,
                        platform=data.draft.platform,
                        duration_sec=data.draft.duration_sec,
                        minimum_sec=floors[data.draft.platform],
                        account_enabled=live.account_enabled,
                        account_changed=live.account_changed,
                        account_handle=data.plan.account_handle,
                        channel_handle=live.channel_handle,
                        planned=data.plan,
                        current=live.current_plan,
                    )
                )
        except Exception as exc:  # noqa: BLE001 - unreadable current rules must fail closed
            rules = [scrub_text(f"today's rules could not be confirmed: {exc}")]
        return EligibilityResult(decide(data.plan, evidence, rules), floors)

    def _evidence(self, data: EligibilityInput, current: RulesSnapshot) -> list[str]:
        artifacts, platform = data.artifacts, data.draft.platform
        quality, evaluation = artifacts.quality, artifacts.evaluation
        if quality is None or evaluation is None:
            return evidence_problems(EvidenceFacts(checks_present=False))
        video_hash = self.artifacts.sha256(artifacts.video)
        pack_hash = self.artifacts.sha256(artifacts.pack)
        script = (
            artifacts.script
            if self.artifacts.read_json(artifacts.pack).get("inputs_sha256")
            else artifacts.legacy_script
        )
        looked_at = [video_hash, pack_hash, self.artifacts.sha256(script), artifacts.spec]
        checks = self.artifacts.read_json(quality.path)
        own = (checks.get("destinations") or {}).get(platform) or (checks if evaluation.legacy_single else None)
        quality_proof = QualityProof(own.get("passed") is True, own.get("evidence")) if own is not None else None
        path = evaluation.path
        proof = None
        expected = None
        if path is not None and self.artifacts.is_file(path):
            report = self.artifacts.read_json(path)
            proof = EvaluationProof(report.get("passed") is True, evaluation.evidence_sha256, evaluation.binding)
            expected = report_binding(
                publication_binding(data.plan, current.rules_sha256()), self.artifacts.sha256(path)
            )
        return evidence_problems(
            EvidenceFacts(
                checks_present=True,
                quality=quality_proof,
                quality_passed=quality.passed,
                quality_failed=quality.failed,
                quality_shared_passed=quality.shared_passed,
                evaluation=proof,
                evaluation_passed=evaluation.passed,
                evaluation_failed=evaluation.failed,
                evaluation_shared_passed=evaluation.shared_passed,
                expected_quality_sha256=fingerprint(looked_at),
                expected_evaluation_sha256=fingerprint([looked_at, current.rubric()]),
                expected_binding=expected,
            )
        )

    def synthetic_for(self, path: Path | None, platform: str, fallback: bool) -> bool:
        if path is None:
            return False
        try:
            own = (self.artifacts.read_json(path).get("destinations") or {}).get(platform) or {}
        except (OSError, ValueError):
            own = {}
        return bool(own.get("contains_synthetic_media", fallback))
