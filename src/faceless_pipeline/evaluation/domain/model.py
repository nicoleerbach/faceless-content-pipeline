from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class EvalCheck:
    name: str
    passed: bool
    score: float
    detail: str
    stage: str


@dataclass
class EvaluationReport:
    """Aggregate: pre-publish scores for one finished cut."""

    run_id: str
    channel: str
    style: str
    checks: list[EvalCheck] = field(default_factory=list)
    judge_rationale: str = ""
    retry_stage: str = ""
    passed: bool = False

    def add(self, check: EvalCheck) -> None:
        self.checks.append(check)

    def finalize(self) -> None:
        self.passed = all(check.passed for check in self.checks)
        failed = [check for check in self.checks if not check.passed]
        if not failed:
            self.retry_stage = ""
            return
        weakest = min(failed, key=lambda check: check.score)
        self.retry_stage = weakest.stage

    def as_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "channel": self.channel,
            "style": self.style,
            "passed": self.passed,
            "retry_stage": self.retry_stage,
            "judge_rationale": self.judge_rationale,
            "checks": [
                {
                    "name": check.name,
                    "passed": check.passed,
                    "score": check.score,
                    "detail": check.detail,
                    "stage": check.stage,
                }
                for check in self.checks
            ],
        }


@dataclass(frozen=True, slots=True)
class PublishedMetrics:
    video_id: str
    window: str
    views: float | None = None
    average_view_duration_sec: float | None = None
    average_view_percentage: float | None = None
    swipe_away_rate: float | None = None
    likes: float | None = None
    subscribers_gained: float | None = None
    status: str = "ok"
    detail: str = ""
