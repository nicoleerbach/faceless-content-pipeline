from __future__ import annotations

import json
from pathlib import Path

from faceless_pipeline.evaluation.domain.model import EvalCheck, EvaluationReport
from faceless_pipeline.evaluation.domain.ports import MediaProbe, ReferenceFidelity, ScriptJudge, TextSimilarity
from faceless_pipeline.evaluation.domain.services import (
    CaptionEvalPolicy,
    PacingEvalPolicy,
    ScriptEvalPolicy,
    TechnicalEvalPolicy,
)


class EvaluateCut:
    def __init__(
        self, probe: MediaProbe, judge: ScriptJudge, similarity: TextSimilarity, fidelity: ReferenceFidelity
    ) -> None:
        self.probe = probe
        self.judge = judge
        self.similarity = similarity
        self.fidelity = fidelity

    def execute(
        self,
        *,
        run_id: str,
        channel: str,
        style_id: str,
        video_path: Path,
        script_payload: dict,
        scenes: list[dict],
        palette: dict,
        style: dict,
        spec: dict,
        rubric: dict,
        reference: dict,
        captions: list[dict],
        voice_duration: float,
        frame_paths: list[Path],
        destination_dir: Path,
        dry_run: bool = False,
    ) -> EvaluationReport:
        report = EvaluationReport(run_id=run_id, channel=channel, style=style_id)
        measurements = self.probe.probe(video_path)
        for check in TechnicalEvalPolicy().evaluate(
            probe=measurements,
            spec=spec,
            rubric=rubric.get("technical") or {},
            dry_run=dry_run,
        ):
            report.add(check)
        for check in CaptionEvalPolicy().evaluate(
            style=style,
            captions=captions,
            voice_duration=voice_duration,
            rubric=rubric.get("captions") or {},
        ):
            report.add(check)
        for check in PacingEvalPolicy().evaluate(
            scenes=scenes,
            palette=palette,
            rubric=rubric.get("pacing") or {},
        ):
            report.add(check)
        report.add(
            ScriptEvalPolicy().evaluate(
                beats=script_payload.get("beats") or [],
                reference=reference,
                similarity=self.similarity,
                rubric=rubric.get("script") or {},
                fidelity=self.fidelity,
            )
        )
        spoken = " ".join(str(beat.get("text") or "") for beat in script_payload.get("beats") or [])
        hook = str((script_payload.get("beats") or [{}])[0].get("text") or "")
        judged = self.judge.score(script_text=spoken, hook=hook, frame_paths=frame_paths)
        judge_score = float(judged.get("score") or 0.0)
        min_score = float((rubric.get("judge") or {}).get("min_score") or 0.55)
        report.judge_rationale = str(judged.get("rationale") or "")
        report.add(
            EvalCheck(
                "llm_judge",
                judge_score >= min_score,
                judge_score,
                report.judge_rationale,
                "script",
            )
        )
        report.finalize()
        destination_dir.mkdir(parents=True, exist_ok=True)
        (destination_dir / "report.json").write_text(json.dumps(report.as_dict(), indent=2) + "\n", encoding="utf-8")
        (destination_dir / "report.md").write_text(_markdown(report), encoding="utf-8")
        return report


def _markdown(report: EvaluationReport) -> str:
    lines = [
        f"# Evaluation for {report.run_id}",
        "",
        f"Channel: {report.channel or 'none'}",
        f"Style: {report.style}",
        f"Result: {'pass' if report.passed else 'fail'}",
        "",
        "| Check | Result | Score | Detail |",
        "|---|---|---|---|",
    ]
    for check in report.checks:
        result = "pass" if check.passed else "fail"
        detail = check.detail.replace("|", "/")
        lines.append(f"| {check.name} | {result} | {check.score:.2f} | {detail} |")
    lines.extend(["", "## Judge", "", report.judge_rationale or "No rationale.", ""])
    if report.retry_stage:
        lines.extend([f"Weakest stage: {report.retry_stage}", ""])
    return "\n".join(lines)
