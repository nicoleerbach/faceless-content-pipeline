from __future__ import annotations

import json
from pathlib import Path

from faceless_pipeline.improvement.domain.model import Experiment
from faceless_pipeline.improvement.domain.services import BaselineComparer, NextExperimentPolicy


class ReviewChannel:
    def execute(
        self,
        *,
        channel: str,
        channel_dir: Path,
        metrics: list[dict],
        config: dict,
    ) -> dict:
        experiments = _read_jsonl(channel_dir / "experiments.jsonl")
        learnings = []
        comparer = BaselineComparer()
        for raw in experiments:
            experiment = Experiment(
                experiment_id=str(raw.get("experiment_id") or ""),
                channel=channel,
                run_id=str(raw.get("run_id") or ""),
                changed_levers=tuple(raw.get("changed_levers") or []),
                hypothesis=str(raw.get("hypothesis") or ""),
                baseline=dict(raw.get("baseline") or {}),
                variant=dict(raw.get("variant") or {}),
            )
            learning = comparer.compare(
                channel=channel,
                experiment=experiment,
                history=metrics,
                window=int(config.get("baseline_window") or 8),
                min_sample=int(config.get("min_sample_for_verdict") or 3),
                noise_band=dict(config.get("noise_band") or {}),
            )
            learnings.append(learning.as_dict())
        channel_dir.mkdir(parents=True, exist_ok=True)
        (channel_dir / "learnings.json").write_text(json.dumps(learnings, indent=2) + "\n", encoding="utf-8")
        proposal = NextExperimentPolicy().propose(
            channel=channel,
            learnings=[
                __import__("faceless_pipeline.improvement.domain.model", fromlist=["Learning"]).Learning(
                    channel=item["channel"],
                    lever=item["lever"],
                    verdict=item["verdict"],
                    evidence=item["evidence"],
                    confidence=item["confidence"],
                    sample_size=int(item["sample_size"]),
                )
                for item in learnings
            ],
            guardrails=dict(config.get("guardrails") or {}),
            locked=list(config.get("locked_levers") or []),
        )
        applied = None
        recommendation = proposal.as_dict()
        if proposal.auto_apply and proposal.within_guardrails:
            applied = proposal.as_dict()
            (channel_dir / "applied.json").write_text(json.dumps(applied, indent=2) + "\n", encoding="utf-8")
        else:
            (channel_dir / "recommendation.json").write_text(
                json.dumps(recommendation, indent=2) + "\n",
                encoding="utf-8",
            )
        report = _weekly_report(channel, metrics, experiments, learnings, proposal.as_dict())
        (channel_dir / "weekly.md").write_text(report, encoding="utf-8")
        return {"learnings": learnings, "proposal": proposal.as_dict(), "applied": applied}


def _weekly_report(
    channel: str,
    metrics: list[dict],
    experiments: list[dict],
    learnings: list[dict],
    proposal: dict,
) -> str:
    scored = [row for row in metrics if row.get("average_view_percentage") is not None]
    trend = "not enough scored videos"
    if len(scored) >= 2:
        delta = float(scored[-1]["average_view_percentage"]) - float(scored[0]["average_view_percentage"])
        trend = f"{delta:+.1f} points from the first scored video to the latest"
    lines = [
        f"# Weekly improvement report: {channel}",
        "",
        f"Performance trend: {trend}.",
        f"Experiments run: {len(experiments)}.",
        "",
        "## Verdicts",
        "",
    ]
    if not learnings:
        lines.append("No experiment has a verdict yet.")
    for item in learnings:
        lines.append(
            f"- {item['lever']}: {item['verdict']} "
            f"({item['confidence']} confidence, n={item['sample_size']}). {item['evidence']}"
        )
    lines.extend(
        [
            "",
            "## Next experiment",
            "",
            f"- {proposal['lever']}: {proposal['change']}. {proposal['reason']}",
            f"- Auto-apply: {'yes' if proposal['auto_apply'] else 'no, needs approval'}.",
            "",
        ]
    )
    return "\n".join(lines)


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
