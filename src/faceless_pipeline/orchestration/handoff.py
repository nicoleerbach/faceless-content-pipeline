"""Published language between bounded contexts.

The handoff stays lean: paths and metadata only. Heavy content lives in
run artifacts that each stage loads for itself.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

StageName = Literal[
    "created",
    "research_complete",
    "script_complete",
    "assets_complete",
    "production_complete",
    "evaluation_complete",
    "publish_complete",
    "logged",
    "held_for_review",
    "failed",
]


class ResearchHandoff(BaseModel):
    brief_path: str
    selected_topic_id: str
    selected_title: str
    topic_count: int


class ScriptHandoff(BaseModel):
    scripts: dict[str, str]
    word_counts: dict[str, int]


class AssetHandoff(BaseModel):
    pack_path: str
    voiceover_path: str
    captions_path: str
    clip_paths: list[str]
    reused_clip_ids: list[str] = Field(default_factory=list)
    generated_clip_ids: list[str] = Field(default_factory=list)


class ProductionCutHandoff(BaseModel):
    video_path: str
    thumbnail_path: str
    duration_sec: float
    # Style pack renders: the render's own evidence file (scenes, motion checks, stills).
    evidence_path: str = ""


class ProductionHandoff(BaseModel):
    cuts: dict[str, ProductionCutHandoff]


class PublishHandoff(BaseModel):
    receipts_path: str
    statuses: dict[str, str]


class AnalyticsHandoff(BaseModel):
    ledger_path: str


class QualityHandoff(BaseModel):
    report_path: str
    passed: bool
    contains_synthetic_media: bool = False


class EvaluationHandoff(BaseModel):
    report_path: str
    markdown_path: str
    passed: bool
    retry_stage: str = ""


class HandoffDocument(BaseModel):
    schema_version: str = "1.0"
    run_id: str
    niche: str
    platforms: list[str]
    style: str
    voice: str
    cost_mode: str
    dry_run: bool
    target_length_sec: float | None = None
    count_index: int = 1
    topic: str = ""
    channel: str = ""
    status: StageName = "created"
    research: ResearchHandoff | None = None
    script: ScriptHandoff | None = None
    assets: AssetHandoff | None = None
    production: ProductionHandoff | None = None
    publish: PublishHandoff | None = None
    analytics: AnalyticsHandoff | None = None
    quality: QualityHandoff | None = None
    evaluation: EvaluationHandoff | None = None
    eval_retried: bool = False
    review_mode: bool = False
    palette: dict[str, str] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class HandoffStore:
    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self.path = run_dir / "handoff.json"

    def write(self, document: HandoffDocument) -> None:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(document.to_json(), indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def read(self) -> HandoffDocument:
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        return HandoffDocument.model_validate(payload)

    def exists(self) -> bool:
        return self.path.exists()
