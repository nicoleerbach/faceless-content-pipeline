from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from faceless_pipeline.quality.application.assess_destination import DestinationQualityResult
from faceless_pipeline.quality.domain.model import GateResult, QualityReport, SourceCitation


@dataclass(frozen=True)
class DestinationAssessment:
    platform: str
    primary: bool
    too_short: bool
    evidence: str
    assessment: DestinationQualityResult


@dataclass(frozen=True)
class QualityReportInput:
    run_id: str
    sources: list[SourceCitation]
    script_text: str
    topic_title: str
    preview: bool
    short_detail: str
    destinations: list[DestinationAssessment]


@dataclass(frozen=True)
class QualityReportResult:
    report: QualityReport
    destinations: dict[str, dict]
    contains_synthetic_media: bool


def write_quality_report(data: QualityReportInput, path: Path) -> QualityReportResult:
    report = QualityReport(
        run_id=data.run_id, sources=data.sources, script_text=data.script_text, topic_title=data.topic_title
    )
    short = data.short_detail
    if data.preview:
        short = f"Preview only, not publishable: {short or 'planned below the minimum length'}"
    report.add(
        GateResult("minimum_length", not short, short or "Every finished cut is long enough", blocking=not data.preview)
    )
    destinations: dict[str, dict] = {}
    for destination in data.destinations:
        assessment = destination.assessment
        destinations[destination.platform] = {
            "passed": not destination.too_short
            and all(item.passed or not item.blocking for item in assessment.results),
            "contains_synthetic_media": assessment.contains_synthetic_media,
            "evidence": destination.evidence,
            "results": [asdict(item) for item in assessment.results],
            "vision_reviews": assessment.reviews,
        }
        for result in assessment.results:
            prefix = "" if destination.primary else f"{destination.platform}: "
            report.add(replace(result, name=prefix + result.name, detail=prefix + result.detail))
    needs = any(item["contains_synthetic_media"] for item in destinations.values())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "run_id": report.run_id,
                "passed": report.passed,
                "preview": data.preview,
                "shared_passed": True,
                "topic_title": report.topic_title,
                "script_text": report.script_text,
                "sources": [asdict(source) for source in report.sources],
                "results": [asdict(result) for result in report.results],
                "contains_synthetic_media": needs,
                "destinations": destinations,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return QualityReportResult(report, destinations, needs)
