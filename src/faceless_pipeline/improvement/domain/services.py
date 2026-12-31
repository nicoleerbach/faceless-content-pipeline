from __future__ import annotations

from statistics import median

from faceless_pipeline.improvement.domain.model import Experiment, Learning, Proposal, VariantRecord

TRACKED_LEVERS = (
    "topic",
    "hook_type",
    "length_sec",
    "style_id",
    "cut_pace_sec",
    "type_size",
    "palette",
    "voice",
    "music",
    "posting_hour",
    "title_pattern",
)


class ExperimentPlanner:
    def plan(self, *, current: VariantRecord, baseline: VariantRecord | None, max_levers: int) -> Experiment | None:
        if baseline is None:
            return None
        changed = [lever for lever in TRACKED_LEVERS if current.levers.get(lever) != baseline.levers.get(lever)]
        if not changed:
            return None
        limited = tuple(changed[:max_levers])
        hypothesis = _hypothesis(limited, current, baseline)
        return Experiment(
            experiment_id=f"{current.channel}-{current.run_id}",
            channel=current.channel,
            run_id=current.run_id,
            changed_levers=limited,
            hypothesis=hypothesis,
            baseline={lever: baseline.levers.get(lever) for lever in limited},
            variant={lever: current.levers.get(lever) for lever in limited},
        )


class BaselineComparer:
    def compare(
        self,
        *,
        channel: str,
        experiment: Experiment,
        history: list[dict],
        window: int,
        min_sample: int,
        noise_band: dict,
    ) -> Learning:
        recent = [
            row
            for row in history
            if row.get("channel") == channel and row.get("average_view_percentage") is not None
        ]
        recent = recent[-window:]
        sample = len(recent)
        if sample < min_sample:
            return Learning(
                channel=channel,
                lever=", ".join(experiment.changed_levers),
                verdict="inconclusive",
                evidence=f"Only {sample} scored videos in the rolling baseline. Need {min_sample}.",
                confidence="low",
                sample_size=sample,
            )
        baseline_pct = median(float(row["average_view_percentage"]) for row in recent)
        current = next((row for row in reversed(recent) if row.get("run_id") == experiment.run_id), None)
        if current is None:
            return Learning(
                channel=channel,
                lever=", ".join(experiment.changed_levers),
                verdict="pending",
                evidence="No post-publish percentage viewed yet.",
                confidence="low",
                sample_size=sample,
            )
        delta = float(current["average_view_percentage"]) - baseline_pct
        band = float(noise_band.get("average_view_percentage") or 3.0)
        if abs(delta) <= band:
            verdict = "noise"
            confidence = "low"
        elif delta > 0:
            verdict = "helped"
            confidence = "medium" if sample >= min_sample + 2 else "low"
        else:
            verdict = "hurt"
            confidence = "medium" if sample >= min_sample + 2 else "low"
        levers = ", ".join(experiment.changed_levers)
        return Learning(
            channel=channel,
            lever=levers,
            verdict=verdict,
            evidence=(
                f"{levers} moved percentage viewed by {delta:.1f} points versus the "
                f"rolling baseline of {baseline_pct:.1f}. Noise band is {band:.1f}."
            ),
            confidence=confidence,
            sample_size=sample,
        )


class NextExperimentPolicy:
    def propose(self, *, channel: str, learnings: list[Learning], guardrails: dict, locked: list[str]) -> Proposal:
        hurt = next((item for item in reversed(learnings) if item.verdict == "hurt"), None)
        helped = next((item for item in reversed(learnings) if item.verdict == "helped"), None)
        if hurt and hurt.lever.split(", ")[0] not in locked:
            lever = hurt.lever.split(", ")[0]
            return _proposal(channel, lever, "revert toward the baseline", hurt.evidence, guardrails, locked)
        if helped and helped.lever.split(", ")[0] not in locked:
            lever = helped.lever.split(", ")[0]
            return _proposal(channel, lever, "repeat the changed value", helped.evidence, guardrails, locked)
        return Proposal(
            channel=channel,
            lever="hook_type",
            change="try one shorter hook",
            reason="No confident learning yet. Change one lever only.",
            auto_apply=False,
            within_guardrails=False,
        )


def rolling_baseline(records: list[VariantRecord], window: int) -> VariantRecord | None:
    if not records:
        return None
    return records[-window:][0] if len(records) <= window else records[-window]


def _hypothesis(levers: tuple[str, ...], current: VariantRecord, baseline: VariantRecord) -> str:
    parts = []
    for lever in levers:
        parts.append(f"{lever} {baseline.levers.get(lever)} -> {current.levers.get(lever)}")
    joined = "; ".join(parts)
    if "hook_type" in levers or "length_sec" in levers:
        return f"{joined}. Expect a higher percentage viewed if the opening is easier to stay with."
    return f"{joined}. Expect the rolling percentage viewed to move if this lever matters."


def _proposal(
    channel: str,
    lever: str,
    change: str,
    reason: str,
    guardrails: dict,
    locked: list[str],
) -> Proposal:
    within = lever in guardrails and lever not in locked
    return Proposal(
        channel=channel,
        lever=lever,
        change=change,
        reason=reason,
        auto_apply=within,
        within_guardrails=within,
    )
