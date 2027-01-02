from __future__ import annotations

from dataclasses import dataclass

from faceless_pipeline.quality.domain.model import GateResult
from faceless_pipeline.quality.domain.ports import TextSimilarity
from faceless_pipeline.quality.domain.reference_fidelity import ReferenceFidelityPolicy


@dataclass(frozen=True)
class ReferenceQualityInput:
    beats: list[dict]
    reference: dict
    transcript: str = ""


class AssessReference:
    def __init__(self, similarity: TextSimilarity, policy: ReferenceFidelityPolicy) -> None:
        self.similarity = similarity
        self.policy = policy

    def execute(self, data: ReferenceQualityInput) -> GateResult:
        return self.policy.evaluate(
            beats=data.beats, reference=data.reference, transcript=data.transcript, similarity=self.similarity
        )
