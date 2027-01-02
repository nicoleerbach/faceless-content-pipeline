"""C2.2: exercise the new application ports and offline composition."""

from dataclasses import dataclass

from faceless_pipeline.evaluation.domain.services import ScriptEvalPolicy
from faceless_pipeline.infrastructure import composition
from faceless_pipeline.infrastructure.eval_judge import HeuristicJudge


@dataclass
class FidelityResult:
    passed: bool
    detail: str


class Fidelity:
    def __init__(self):
        self.calls = []

    def evaluate(self, **request):
        self.calls.append(request)
        return FidelityResult(False, "Reference mismatch")


def test_evaluation_uses_its_reference_port_only_when_required():
    fidelity = Fidelity()
    similarity = object()
    beats = [{"text": "A claim"}]
    policy = ScriptEvalPolicy()
    skipped = policy.evaluate(beats=beats, reference={}, similarity=similarity, rubric={}, fidelity=fidelity)
    assert skipped.passed and not fidelity.calls
    failed = policy.evaluate(
        beats=beats, reference={"beats": ["reference"]}, similarity=similarity, rubric={}, fidelity=fidelity
    )
    assert not failed.passed and failed.detail == "Reference mismatch" and failed.stage == "script"
    assert fidelity.calls == [{"beats": beats, "reference": {"beats": ["reference"]}, "similarity": similarity}]


def test_offline_composition_cannot_construct_a_live_judge(workspace, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("An offline composition must not construct a live judge")

    monkeypatch.setattr(composition, "LlmJudge", forbidden)
    services = composition.build_services(workspace, dry_run=True, niche_id="object_origins")
    # Even a contradictory caller flag must not upgrade the offline composition.
    evaluation = services.evaluate_destination(dry_run=False, planned_model="unused")
    assert isinstance(evaluation.cut.judge, HeuristicJudge)


def test_quality_report_preserves_preview_and_destination_evidence(tmp_path):
    import json

    from faceless_pipeline.quality.application.assess_destination import DestinationQualityResult
    from faceless_pipeline.quality.application.report_run import (
        DestinationAssessment,
        QualityReportInput,
        write_quality_report,
    )
    from faceless_pipeline.quality.domain.model import GateResult

    result = write_quality_report(
        QualityReportInput(
            run_id="run",
            sources=[],
            script_text="Script",
            topic_title="Topic",
            preview=True,
            short_detail="",
            destinations=[
                DestinationAssessment(
                    "first",
                    True,
                    False,
                    "a",
                    DestinationQualityResult([GateResult("facts", True, "Supported")], False, None),
                ),
                DestinationAssessment(
                    "second",
                    False,
                    False,
                    "b",
                    DestinationQualityResult([GateResult("visual", False, "Mismatch")], True, [{"score": 0.5}]),
                ),
            ],
        ),
        tmp_path / "quality" / "report.json",
    )
    payload = json.loads((tmp_path / "quality" / "report.json").read_text())
    assert not result.report.passed
    assert payload["results"][0]["blocking"] is False
    assert payload["results"][0]["detail"].startswith("Preview only")
    assert payload["results"][2]["name"] == "second: visual"
    assert payload["destinations"]["first"]["evidence"] == "a"
    assert not payload["destinations"]["second"]["passed"]
    assert payload["contains_synthetic_media"] is True
    assert payload["destinations"]["second"]["vision_reviews"] == [{"score": 0.5}]
