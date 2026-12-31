from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass
class RunLedgerEntry:
    """Aggregate: one completed or failed run, stored for later ranking."""

    run_id: str
    niche: str
    platforms: list[str]
    topic_title: str
    status: str
    dry_run: bool
    video_paths: dict[str, str] = field(default_factory=dict)
    publish_urls: dict[str, str] = field(default_factory=dict)
    reused_clips: int = 0
    generated_clips: int = 0
    recorded_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    script_text: str = ""
    sources: list[dict] = field(default_factory=list)
    gate_results: list[dict] = field(default_factory=list)
    evaluation_scores: list[dict] = field(default_factory=list)
