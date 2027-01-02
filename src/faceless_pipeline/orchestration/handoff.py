"""Published language between bounded contexts.

The handoff stays lean: paths and metadata only. Heavy content lives in
run artifacts that each stage loads for itself.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from faceless_pipeline.shared_kernel.credentials import credential_problem
from faceless_pipeline.shared_kernel.errors import ResumeRefused, RunPaused
from faceless_pipeline.shared_kernel.safe_errors import holds_environment_secret, scrub_text

# Without these a resume would have to guess whether to pay or post, for whom, and from where.
NEEDED_TO_RESUME = ("dry_run", "review_mode", "status", "target_length_sec")

StageName = Literal[
    "created",
    "research_complete",
    "script_complete",
    "assets_complete",
    "production_complete",
    "evaluation_complete",
    "partially_complete",
    "destinations_blocked",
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
    reference_failures: dict[str, str] = Field(default_factory=dict)


class AssetHandoff(BaseModel):
    pack_path: str
    voiceover_path: str
    captions_path: str
    clip_paths: list[str]
    reused_clip_ids: list[str] = Field(default_factory=list)
    generated_clip_ids: list[str] = Field(default_factory=list)
    # The asset pack of each destination. Those with the same inputs name the same one. The paths
    # above are the first destination's. Empty for older runs, whose one pack serves every destination.
    packs: dict[str, str] = Field(default_factory=dict)

    def pack_for(self, platform: str) -> str:
        return self.packs[platform] if self.packs else self.pack_path


class ProductionCutHandoff(BaseModel):
    video_path: str
    thumbnail_path: str
    duration_sec: float
    # The asset pack this cut was made from. Empty for older runs.
    pack_sha256: str = ""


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
    # The destinations with a blocking failure. The report has each one's own results.
    failed: list[str] = Field(default_factory=list)
    # Explicitly distinguishes a shared gate from the aggregate of destination checks.
    shared_passed: bool | None = None


class EvaluationHandoff(BaseModel):
    report_path: str
    markdown_path: str
    passed: bool
    retry_stage: str = ""
    # Each destination's own report, and the destinations that failed. Empty for older runs.
    reports: dict[str, str] = Field(default_factory=dict)
    failed: list[str] = Field(default_factory=list)
    # The stage each failed destination goes back to. retry_stage is the earliest of them.
    retry_stages: dict[str, str] = Field(default_factory=dict)
    # A digest of what each destination's result was based on. A pass counts only while it still matches.
    evidence: dict[str, str] = Field(default_factory=dict)
    # What each result may be used to publish: platform, account, cut, metadata, rules and report.
    # Empty for older runs; publication requires fresh bound evidence.
    bindings: dict[str, dict[str, str]] = Field(default_factory=dict)
    shared_passed: bool | None = None
    failure_details: dict[str, str] = Field(default_factory=dict)
    # None means an older handoff with only the run-wide eval_retried flag.
    retried: list[str] | None = None
    retrying: list[str] | None = None


class PlanHandoff(BaseModel):
    """Names the saved plan. Its path is relative to the run folder, so a run can move."""

    model_config = ConfigDict(extra="forbid")

    path: str
    sha256: str


class HandoffDocument(BaseModel):
    schema_version: str = "1.0"
    run_id: str
    niche: str
    platforms: list[str]
    style: str
    voice: str
    cost_mode: str
    # Strict, because a text such as "false" must never turn into a live run.
    dry_run: StrictBool
    target_length_sec: float | None = None
    count_index: int = 1
    topic: str = ""
    channel: str = ""
    status: StageName = "created"
    # A dry run shorter than its minimum length. It shows the idea and can never stand for a publishable video.
    preview: bool = False
    # None for runs started before plans were saved.
    plan: PlanHandoff | None = None
    research: ResearchHandoff | None = None
    script: ScriptHandoff | None = None
    assets: AssetHandoff | None = None
    production: ProductionHandoff | None = None
    publish: PublishHandoff | None = None
    analytics: AnalyticsHandoff | None = None
    quality: QualityHandoff | None = None
    evaluation: EvaluationHandoff | None = None
    eval_retried: bool = False
    review_mode: StrictBool = False
    palette: dict[str, str] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class HandoffStore:
    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self.path = run_dir / "handoff.json"

    def write(self, document: HandoffDocument) -> None:
        payload = document.to_json()
        payload["errors"] = [scrub_text(item) for item in payload["errors"]]
        # Errors are scrubbed. Anything else is used later, so changing it silently would be wrong.
        unsafe = [name for name, value in payload.items() if _holds_credential({name: value})]
        if unsafe:
            names = scrub_text(", ".join(unsafe))
            raise RunPaused(f"The handoff is not saved, because its {names} contains a credential")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def read(self) -> HandoffDocument:
        return self._validated(self._payload())

    def read_to_resume(self) -> HandoffDocument:
        """Refuses a handoff that leaves out how the run was executed, instead of assuming a default."""
        payload = self._payload()
        missing = [name for name in NEEDED_TO_RESUME if name not in payload]
        if missing:
            raise ResumeRefused(f"The handoff does not say its {', '.join(missing)}, so the run cannot be resumed")
        return self._validated(payload)

    def _payload(self) -> dict[str, Any]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (ValueError, RecursionError):
            payload = None
        if not isinstance(payload, dict):
            raise ResumeRefused("The handoff is not readable JSON")
        return payload

    @staticmethod
    def _validated(payload: dict[str, Any]) -> HandoffDocument:
        try:
            return HandoffDocument.model_validate(payload)
        except ValidationError as exc:
            # Pydantic's own message quotes the input, which could hold a secret.
            names = sorted({str(item["loc"][0]) for item in exc.errors()})
        raise ResumeRefused(f"The handoff has missing or unclear values: {', '.join(names)}")

    def exists(self) -> bool:
        return self.path.exists()


def _holds_credential(value: Any) -> bool:
    """Looks at every text in the value, including the names in a mapping."""
    if isinstance(value, str):
        return holds_environment_secret(value) or credential_problem(value) is not None
    if isinstance(value, dict):
        return any(_holds_credential(item) for pair in value.items() for item in pair)
    return isinstance(value, list) and any(_holds_credential(item) for item in value)
