"""C2.4 acceptance: destination failures must not authorize or block their peers."""

from pathlib import Path

import pytest
import yaml

from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.quality.application.assess_destination import DestinationQualityResult
from faceless_pipeline.quality.domain.model import GateResult
from faceless_pipeline.shared_kernel.errors import PublishIncomplete, QualityGateFailed
from test_destination_assets import CHANNEL, SHORTS, TIKTOK
from test_destination_assets import own_words as own_words  # noqa: PLC0414 - shared fixture
from test_destination_assets import paid as paid  # noqa: PLC0414 - shared fixture
from test_destination_assets import root as root  # noqa: PLC0414 - shared fixture
from test_destination_assets import stories as stories  # noqa: PLC0414 - shared fixture
from test_destination_publishing import (
    BOTH,
    REFUSED,
    FakePublisher,
    again,
    legacy,
    rows,
    run,
    statuses,
)
from test_destination_publishing import world as world  # noqa: PLC0414 - shared fixture
from test_run_plans import edit

QUALITY = PipelineOrchestrator._quality
THIRD = "third_feed"


@pytest.fixture
def isolated(world, paid, monkeypatch):
    world.fail_quality = set()
    world.assessed = []
    world.paid = paid

    def assess(self, handoff, run_dir, platform, selected, sources, reviews):
        world.assessed.append(platform)
        return DestinationQualityResult(
            [GateResult("fixture_quality", platform not in world.fail_quality, f"quality {platform}")],
            platform in world.synthetic,
            None,
        )

    monkeypatch.setattr(PipelineOrchestrator, "_quality", QUALITY)
    monkeypatch.setattr(PipelineOrchestrator, "_assess_destination", assess)
    return world


def test_all_destinations_succeed(isolated):
    store = run(isolated)
    assert store.read().status == "logged"
    assert isolated.uploads() == BOTH
    assert statuses(store) == dict.fromkeys(BOTH, "published")


@pytest.mark.parametrize("failed", BOTH)
@pytest.mark.parametrize("gate", ["quality", "evaluation"])
def test_one_destination_fails_while_the_other_publishes_and_resumes(isolated, failed, gate):
    good = next(name for name in BOTH if name != failed)
    failures = isolated.fail_quality if gate == "quality" else isolated.fail_evaluation
    failures.add(failed)
    store = run(isolated, error=PublishIncomplete)
    assert store.read().status == "partially_complete"
    assert isolated.uploads() == [good]
    assert statuses(store)[good] == "published"
    before = store.read()
    receipt = rows(store)[good]
    bought = isolated.paid.bought()
    failures.clear()
    isolated.assessed.clear()
    isolated.evaluated.clear()
    again(isolated, store)
    assert store.read().status == "logged"
    assert isolated.uploads() == [good, failed]
    assert rows(store)[good] == receipt
    assert good not in isolated.assessed and good not in isolated.evaluated
    assert isolated.paid.bought() == bought
    assert store.read().evaluation.bindings[good] == before.evaluation.bindings[good]


def test_upload_failure_does_not_repeat_a_confirmed_upload(isolated):
    isolated.at["send", TIKTOK] = REFUSED
    store = run(isolated, error=PublishIncomplete)
    assert store.read().status == "partially_complete"
    assert statuses(store)[SHORTS] == "published"
    receipt = rows(store)[SHORTS]
    bought = isolated.paid.bought()
    isolated.at.clear()
    isolated.sent.clear()
    again(isolated, store)
    assert isolated.uploads() == [TIKTOK]
    assert rows(store)[SHORTS] == receipt
    assert isolated.paid.bought() == bought


def test_multiple_independent_failures_do_not_cross_authorize(isolated):
    isolated.fail_quality = {SHORTS}
    isolated.fail_evaluation = {TIKTOK}
    store = run(isolated, error=PublishIncomplete)
    assert store.read().status == "destinations_blocked"
    assert isolated.sent == []
    assert not any(row["eligible"] for row in rows(store, "eligibility").values())


def test_shared_missing_pack_blocks_every_dependent_destination(isolated, monkeypatch):
    quality = PipelineOrchestrator._quality

    def break_shared(self, handoff, run_dir, store):
        shared = handoff.assets.pack_for(SHORTS)
        handoff.assets.packs = dict.fromkeys(BOTH, shared)
        Path(shared).unlink()
        return quality(self, handoff, run_dir, store)

    monkeypatch.setattr(PipelineOrchestrator, "_quality", break_shared)
    store = run(isolated, error=PublishIncomplete)
    assert store.read().status == "destinations_blocked"
    assert isolated.sent == []


def test_interruption_after_one_upload_resumes_without_repeating_it(isolated):
    isolated.at["prepare", TIKTOK] = KeyboardInterrupt()
    store = run(isolated, error=KeyboardInterrupt)
    assert isolated.uploads() == [SHORTS]
    isolated.at.clear()
    isolated.sent.clear()
    isolated.assessed.clear()
    isolated.evaluated.clear()
    again(isolated, store)
    assert isolated.uploads() == [TIKTOK]
    assert SHORTS not in isolated.assessed and SHORTS not in isolated.evaluated
    assert statuses(store) == dict.fromkeys(BOTH, "published")


def test_exhausted_evaluation_retry_still_publishes_the_other_destination(isolated):
    isolated.fail_evaluation = {TIKTOK}
    store = run(isolated, error=PublishIncomplete)
    assert store.read().status == "partially_complete"
    assert isolated.uploads() == [SHORTS]
    assert isolated.evaluated.count(TIKTOK) == 2
    assert isolated.evaluated.count(SHORTS) == 1
    bought = isolated.paid.bought()
    isolated.fail_evaluation.clear()
    isolated.sent.clear()
    again(isolated, store)
    assert isolated.uploads() == [TIKTOK]
    assert isolated.paid.bought() == bought


@pytest.mark.parametrize("order", [(SHORTS, TIKTOK), (TIKTOK, SHORTS)])
def test_platform_order_does_not_choose_the_winner(isolated, order):
    isolated.fail_quality = {SHORTS}
    store = run(isolated, "--platforms", ",".join(order), error=PublishIncomplete)
    assert store.read().status == "partially_complete"
    assert isolated.uploads() == [TIKTOK]
    assert statuses(store)[SHORTS] == "blocked"


def test_three_destinations_one_quality_one_evaluation_failure(isolated, monkeypatch):
    config = isolated.root / "configs"
    specs = yaml.safe_load((config / "platforms_specs.yaml").read_text())
    accounts = yaml.safe_load((config / "platforms.yaml").read_text())
    edit(isolated.root, "platforms_specs", {"platforms": {THIRD: specs["platforms"][SHORTS]}})
    account = {**accounts["accounts"][SHORTS], "enabled": True, "channel_handle": "@FixtureStories"}
    edit(isolated.root, "platforms", {"accounts": {THIRD: account}})
    edit(isolated.root, "channels", {"channels": {CHANNEL: {"platforms": [SHORTS, TIKTOK, THIRD]}}})
    build = cli.build_services

    def services(*args, **kwargs):
        made = build(*args, **kwargs)
        made.distribute.publishers[THIRD] = FakePublisher(THIRD, made.journal, isolated)
        return made

    monkeypatch.setattr(cli, "build_services", services)
    isolated.fail_quality = {SHORTS}
    isolated.fail_evaluation = {TIKTOK}
    store = run(isolated, error=PublishIncomplete)
    assert store.read().status == "partially_complete"
    assert isolated.uploads() == [THIRD]
    assert statuses(store)[THIRD] == "published"
    assert statuses(store)[SHORTS] == statuses(store)[TIKTOK] == "blocked"


def test_single_destination_quality_failure_keeps_existing_behavior(isolated):
    isolated.fail_quality = {SHORTS}
    store = run(isolated, "--platforms", SHORTS, error=QualityGateFailed, match="quality")
    assert store.read().status == "failed"
    assert isolated.sent == []


def test_legacy_unbound_evidence_cannot_authorize_another_destination(isolated):
    from test_destination_publishing import HANDLE, account_rule

    account_rule(channel_handle=HANDLE)(isolated.root, TIKTOK)
    store = run(isolated)
    legacy(store)
    isolated.sent.clear()
    isolated.evaluated.clear()
    again(isolated, store, error=PublishIncomplete)
    assert isolated.sent == []
    again(isolated, store)
    assert isolated.uploads() == BOTH
    assert isolated.evaluated == BOTH


def test_invalidated_shared_pack_never_reuploads_a_completed_destination(isolated, monkeypatch):
    production = PipelineOrchestrator._production

    def share_pack(self, handoff, run_dir, store):
        handoff.assets.packs[TIKTOK] = handoff.assets.pack_for(SHORTS)
        return production(self, handoff, run_dir, store)

    monkeypatch.setattr(PipelineOrchestrator, "_production", share_pack)
    isolated.at["send", TIKTOK] = REFUSED
    store = run(isolated, error=PublishIncomplete)
    handoff = store.read()
    assert handoff.assets.pack_for(SHORTS) == handoff.assets.pack_for(TIKTOK)
    shared = Path(handoff.assets.pack_for(SHORTS))
    original = shared.read_bytes()
    shared.unlink()
    isolated.at.clear()
    isolated.sent.clear()
    again(isolated, store, error=PublishIncomplete)
    assert isolated.sent == []
    shared.write_bytes(original)
    again(isolated, store)
    assert isolated.uploads() == [TIKTOK]


def test_reference_quality_failure_is_destination_specific(isolated, monkeypatch):
    from dataclasses import replace

    from faceless_pipeline.quality.application.assess_reference import AssessReference

    gate = PipelineOrchestrator._reference_gate
    calls = []

    def reference_mode(self, handoff, run_dir, store):
        settings = self.settings
        niche = settings.niche
        self.settings = replace(settings, niche=niche.model_copy(update={
            "script": niche.script.model_copy(update={"mode": "reference_story"}), "reference_dir": "",
        }))
        try:
            return gate(self, handoff, run_dir, store)
        finally:
            self.settings = settings

    def check(self, data):
        calls.append(data)
        return GateResult("reference_fidelity", len(calls) != 2, "reference mismatch")

    monkeypatch.setattr(PipelineOrchestrator, "_reference_gate", reference_mode)
    monkeypatch.setattr(AssessReference, "execute", check)
    store = run(isolated, error=PublishIncomplete)
    assert store.read().status == "partially_complete"
    assert isolated.uploads() == [SHORTS]
    assert statuses(store)[TIKTOK] == "blocked"
    assert TIKTOK not in store.read().assets.packs
    assert TIKTOK not in store.read().production.cuts


def test_retry_budget_is_per_destination_across_resumes(isolated, monkeypatch):
    isolated.fail_evaluation = {SHORTS}
    isolated.fail_quality = {TIKTOK}
    store = run(isolated, error=PublishIncomplete)
    assert store.read().status == "destinations_blocked"
    assert isolated.evaluated.count(SHORTS) == 2
    isolated.fail_evaluation.clear()
    isolated.fail_quality = {SHORTS}
    isolated.evaluated.clear()
    evaluate = PipelineOrchestrator._evaluate_destination
    attempts = []

    def transient(self, handoff, run_dir, platform):
        if platform == TIKTOK:
            attempts.append(platform)
            if len(attempts) == 1:
                isolated.fail_evaluation.add(platform)
                try:
                    return evaluate(self, handoff, run_dir, platform)
                finally:
                    isolated.fail_evaluation.remove(platform)
        return evaluate(self, handoff, run_dir, platform)

    monkeypatch.setattr(PipelineOrchestrator, "_evaluate_destination", transient)
    again(isolated, store, error=PublishIncomplete)
    assert attempts == [TIKTOK, TIKTOK]
    assert isolated.uploads() == [TIKTOK]
    assert store.read().status == "partially_complete"


def test_missing_local_copy_does_not_erase_a_confirmed_receipt(isolated):
    isolated.fail_quality = {TIKTOK}
    store = run(isolated, error=PublishIncomplete)
    handoff = store.read()
    receipt = rows(store)[SHORTS]
    Path(handoff.production.cuts[SHORTS].video_path).unlink()
    isolated.fail_quality.clear()
    isolated.sent.clear()
    again(isolated, store)
    assert isolated.uploads() == [TIKTOK]
    assert rows(store)[SHORTS] == receipt


def test_disabled_retry_does_not_block_an_independent_destination(isolated):
    edit(isolated.root, "evaluation", {"defaults": {"retry": {"enabled": False}}})
    isolated.fail_evaluation = {TIKTOK}
    store = run(isolated, error=PublishIncomplete)
    assert store.read().status == "partially_complete"
    assert isolated.uploads() == [SHORTS]
    assert isolated.evaluated.count(TIKTOK) == 1


def test_missing_completed_pack_does_not_erase_receipt_or_spend(isolated):
    isolated.fail_quality = {TIKTOK}
    store = run(isolated, error=PublishIncomplete)
    handoff = store.read()
    receipt = rows(store)[SHORTS]
    bought = isolated.paid.bought()
    Path(handoff.assets.pack_for(SHORTS)).unlink()
    isolated.fail_quality.clear()
    isolated.sent.clear()
    again(isolated, store)
    assert isolated.uploads() == [TIKTOK]
    assert rows(store)[SHORTS] == receipt
    assert isolated.paid.bought() == bought
    assert store.read().status == "logged"


def test_missing_one_script_cannot_block_an_independent_destination(isolated, monkeypatch):
    production = PipelineOrchestrator._production

    def remove_script(self, handoff, run_dir, store):
        handoff = production(self, handoff, run_dir, store)
        Path(handoff.script.scripts[SHORTS]).unlink()
        return handoff

    monkeypatch.setattr(PipelineOrchestrator, "_production", remove_script)
    store = run(isolated, error=PublishIncomplete)
    assert store.read().status == "partially_complete"
    assert isolated.uploads() == [TIKTOK]
    assert statuses(store)[SHORTS] == "blocked"


def test_missing_completed_script_preserves_its_receipt_on_resume(isolated):
    isolated.fail_quality = {TIKTOK}
    store = run(isolated, error=PublishIncomplete)
    receipt = rows(store)[SHORTS]
    Path(store.read().script.scripts[SHORTS]).unlink()
    isolated.fail_quality.clear()
    isolated.sent.clear()
    again(isolated, store)
    assert isolated.uploads() == [TIKTOK]
    assert rows(store)[SHORTS] == receipt
    assert store.read().status == "logged"


def test_missing_reference_script_blocks_only_its_destination(isolated, monkeypatch):
    from dataclasses import replace

    from faceless_pipeline.quality.application.assess_reference import AssessReference

    monkeypatch.setattr(AssessReference, "execute", lambda self, data: GateResult("reference_fidelity", True, "ok"))
    reference_gate = PipelineOrchestrator._reference_gate
    script = PipelineOrchestrator._script

    def remove_script(self, handoff, run_dir, store):
        handoff = script(self, handoff, run_dir, store)
        Path(handoff.script.scripts[SHORTS]).unlink()
        return handoff

    def reference_mode(self, handoff, run_dir, store):
        settings = self.settings
        niche = settings.niche
        self.settings = replace(settings, niche=niche.model_copy(update={
            "script": niche.script.model_copy(update={"mode": "reference_story"}), "reference_dir": "",
        }))
        try:
            return reference_gate(self, handoff, run_dir, store)
        finally:
            self.settings = settings

    monkeypatch.setattr(PipelineOrchestrator, "_script", remove_script)
    monkeypatch.setattr(PipelineOrchestrator, "_reference_gate", reference_mode)
    store = run(isolated, error=PublishIncomplete)
    assert isolated.uploads() == [TIKTOK]
    assert statuses(store)[SHORTS] == "blocked"
    assert SHORTS not in store.read().assets.packs
