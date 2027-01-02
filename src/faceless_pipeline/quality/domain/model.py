from __future__ import annotations

from dataclasses import dataclass, field

from faceless_pipeline.shared_kernel.errors import InvariantViolation


@dataclass(frozen=True, slots=True)
class SourceCitation:
    source_id: str
    title: str
    url: str
    publisher: str
    snippet: str

    def __post_init__(self) -> None:
        if not self.source_id.strip() or not self.url.strip() or not self.snippet.strip():
            raise InvariantViolation("A source citation needs an id, URL, and supporting snippet")


@dataclass(frozen=True, slots=True)
class GateResult:
    name: str
    passed: bool
    detail: str
    score: float | None = None
    # A failure that is only reported, because the run can never be published.
    blocking: bool = True


@dataclass
class QualityReport:
    """Aggregate: every gate result for one run."""

    run_id: str
    results: list[GateResult] = field(default_factory=list)
    sources: list[SourceCitation] = field(default_factory=list)
    script_text: str = ""
    topic_title: str = ""

    def add(self, result: GateResult) -> None:
        self.results.append(result)

    @property
    def passed(self) -> bool:
        return not self.blocking_failures()

    def blocking_failures(self) -> list[GateResult]:
        return [result for result in self.results if not result.passed and result.blocking]
