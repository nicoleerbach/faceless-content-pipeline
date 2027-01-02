"""C2.3: publication authorization is bound to current artifacts and rules."""

import hashlib
import json
from dataclasses import replace

import pytest

from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.infrastructure.publication_checks import LocalPublicationArtifacts
from faceless_pipeline.publishing.application.acl import PublicationFormatLimits
from faceless_pipeline.publishing.application.binding import (
    fingerprint,
    publication_binding,
    report_binding,
    rules_fingerprint,
)
from faceless_pipeline.publishing.application.eligibility import (
    ArtifactEvidence,
    EligibilityInput,
    EvaluationEvidence,
    LiveRules,
    PublicationDraft,
    PublicationEligibility,
    QualityEvidence,
)
from faceless_pipeline.publishing.domain.model import PublicationPlan
from faceless_pipeline.shared_kernel.identity import PlatformId


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Rules:
    def __init__(self, plan):
        self.plan = plan
        self.rubric_value = {"judge": {"min_score": 0.6}}
        self.quality = {"threshold": 0.8}
        self.live = LiveRules(True, {"youtube_shorts": 15}, True, False, "@Channel", plan)
        self.live_reads = 0

    def open(self):
        return self

    def rubric(self):
        return self.rubric_value

    def rules_sha256(self):
        return rules_fingerprint(self.quality, self.rubric())

    def live_rules(self, draft):
        self.live_reads += 1
        return self.live


@pytest.fixture
def case(tmp_path, repo_root):
    video, pack, script = (tmp_path / name for name in ("video.mp4", "pack.json", "script.json"))
    video.write_bytes(b"video")
    pack.write_text(json.dumps({"inputs_sha256": "pack"}))
    script.write_text(json.dumps({"title": "Title"}))
    spec = load_catalog(repo_root).spec("youtube_shorts")
    plan = PublicationPlan(
        PlatformId("youtube_shorts"),
        video,
        "Title",
        "Description",
        (),
        "private",
        False,
        None,
        False,
        held_for_review=True,
        account="youtube:channel:@Channel",
        account_handle="@Channel",
        video_sha256=sha(video),
    )
    rules = Rules(plan)
    looked_at = [sha(video), sha(pack), sha(script), spec.model_dump(mode="json")]
    quality_path, evaluation_path = tmp_path / "quality.json", tmp_path / "evaluation.json"
    quality_path.write_text(
        json.dumps(
            {
                "destinations": {
                    "youtube_shorts": {
                        "passed": True,
                        "evidence": fingerprint(looked_at),
                    }
                }
            }
        )
    )
    evaluation_path.write_text(json.dumps({"passed": True}))
    binding = report_binding(publication_binding(plan, rules.rules_sha256()), sha(evaluation_path))
    evaluation = EvaluationEvidence(
        evaluation_path, True, False, fingerprint([looked_at, rules.rubric()]), binding, False
    )
    limits = PublicationFormatLimits(spec.hashtag_limit, spec.title_max_chars, spec.description_max_chars)
    draft = PublicationDraft("youtube_shorts", video, script, limits, False, False, True, 20)
    artifacts = ArtifactEvidence(
        video,
        pack,
        script,
        script,
        spec.model_dump(mode="json"),
        QualityEvidence(quality_path, True, False),
        evaluation,
    )
    return EligibilityInput(plan, draft, artifacts), rules, PublicationEligibility(LocalPublicationArtifacts(), rules)


def test_bound_evidence_authorizes_only_the_current_destination(case):
    data, rules, service = case
    result = service.assess(data)
    assert result.decision.eligible and not result.decision.recheck
    assert result.min_length_sec == {"youtube_shorts": 15}
    assert rules.live_reads == 1


@pytest.mark.parametrize("artifact", ["video", "pack", "script", "report"])
def test_changed_artifacts_require_fresh_checks(case, artifact):
    data, _, service = case
    path = data.artifacts.evaluation.path if artifact == "report" else getattr(data.artifacts, artifact)
    path.write_text('{"passed": true, "changed": true}')
    result = service.assess(data).decision
    assert not result.eligible and result.recheck


def test_legacy_single_destination_passes_without_bindings_never_authorize(case):
    data, _, service = case
    data.artifacts.quality.path.write_text(json.dumps({"passed": True}))
    legacy = replace(data.artifacts.evaluation, evidence_sha256=None, binding={}, legacy_single=True)
    result = service.assess(replace(data, artifacts=replace(data.artifacts, evaluation=legacy))).decision
    assert not result.eligible and result.recheck
    assert any("earlier version" in reason for reason in result.reasons)
    assert any("does not cover" in reason for reason in result.reasons)


def test_missing_report_requires_recheck(case):
    data, _, service = case
    data.artifacts.evaluation.path.unlink()
    decision = service.assess(data).decision
    assert not decision.eligible and decision.recheck
    assert "it has no evaluation of its own" in decision.reasons


def test_current_approval_account_and_privacy_rules_are_not_overridden(case):
    data, rules, service = case
    rules.live = replace(
        rules.live,
        require_approval=True,
        account_enabled=False,
        account_changed=True,
        channel_handle="@Other",
        min_length_sec={"youtube_shorts": 25},
        current_plan=replace(data.plan, privacy="private"),
    )
    draft = replace(data.draft, held_for_review=False)
    plan = replace(data.plan, privacy="public")
    decision = service.assess(replace(data, draft=draft, plan=plan)).decision
    assert not decision.eligible
    text = "; ".join(decision.reasons)
    for reason in (
        "requires approval",
        "below the required",
        "disabled",
        "account changed",
        "channel is now",
        "only private",
    ):
        assert reason in text


def test_dry_run_does_not_read_live_rules(case):
    data, rules, service = case
    data = replace(data, draft=replace(data.draft, dry_run=True))
    assert service.assess(data).decision.eligible
    assert rules.live_reads == 0


@pytest.mark.parametrize(
    ("provider", "dry_run", "is_upload", "refused"),
    [
        ("voice", True, False, False),
        ("youtube_upload", True, True, True),
        ("youtube_upload", False, True, False),
        ("tiktok_upload", False, True, True),
    ],
)
def test_upload_target_is_owned_by_publishing(provider, dry_run, is_upload, refused):
    target = PublicationEligibility.upload_target(provider, ["youtube_shorts"], dry_run)
    assert target.is_upload is is_upload
    assert bool(target.refusal) is refused
