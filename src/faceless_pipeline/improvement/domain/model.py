from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class VariantRecord:
    run_id: str
    channel: str
    video_id: str
    topic: str
    hook_type: str
    hook_line: str
    length_sec: float
    style_id: str
    cut_pace_sec: float
    type_size: int
    palette: str
    voice: str
    music: str
    posting_time: str
    title_pattern: str
    thumbnail_pattern: str
    eval_score: float | None
    levers: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "channel": self.channel,
            "video_id": self.video_id,
            "topic": self.topic,
            "hook_type": self.hook_type,
            "hook_line": self.hook_line,
            "length_sec": self.length_sec,
            "style_id": self.style_id,
            "cut_pace_sec": self.cut_pace_sec,
            "type_size": self.type_size,
            "palette": self.palette,
            "voice": self.voice,
            "music": self.music,
            "posting_time": self.posting_time,
            "title_pattern": self.title_pattern,
            "thumbnail_pattern": self.thumbnail_pattern,
            "eval_score": self.eval_score,
            "levers": self.levers,
        }


@dataclass(frozen=True, slots=True)
class Experiment:
    experiment_id: str
    channel: str
    run_id: str
    changed_levers: tuple[str, ...]
    hypothesis: str
    baseline: dict
    variant: dict

    def as_dict(self) -> dict:
        return {
            "experiment_id": self.experiment_id,
            "channel": self.channel,
            "run_id": self.run_id,
            "changed_levers": list(self.changed_levers),
            "hypothesis": self.hypothesis,
            "baseline": self.baseline,
            "variant": self.variant,
        }


@dataclass(frozen=True, slots=True)
class Learning:
    channel: str
    lever: str
    verdict: str
    evidence: str
    confidence: str
    sample_size: int

    def as_dict(self) -> dict:
        return {
            "channel": self.channel,
            "lever": self.lever,
            "verdict": self.verdict,
            "evidence": self.evidence,
            "confidence": self.confidence,
            "sample_size": self.sample_size,
        }


@dataclass(frozen=True, slots=True)
class Proposal:
    channel: str
    lever: str
    change: str
    reason: str
    auto_apply: bool
    within_guardrails: bool

    def as_dict(self) -> dict:
        return {
            "channel": self.channel,
            "lever": self.lever,
            "change": self.change,
            "reason": self.reason,
            "auto_apply": self.auto_apply,
            "within_guardrails": self.within_guardrails,
        }
