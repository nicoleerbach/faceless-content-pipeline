from __future__ import annotations

import json
from pathlib import Path

from faceless_pipeline.analytics.domain.model import RunLedgerEntry
from faceless_pipeline.analytics.domain.ports import RunLedgerRepository
from faceless_pipeline.orchestration.handoff import HandoffDocument


class RecordRun:
    def __init__(self, ledger: RunLedgerRepository) -> None:
        self.ledger = ledger

    def execute(self, handoff: HandoffDocument, destination: Path) -> RunLedgerEntry:
        video_paths = {}
        publish_urls = {}
        if handoff.production:
            video_paths = {
                platform: cut.video_path for platform, cut in handoff.production.cuts.items()
            }
        if handoff.publish:
            receipts = json.loads(Path(handoff.publish.receipts_path).read_text(encoding="utf-8"))
            publish_urls = {
                item["platform"]: item["url"] or ""
                for item in receipts
                if item.get("url")
            }
        entry = RunLedgerEntry(
            run_id=handoff.run_id,
            niche=handoff.niche,
            platforms=handoff.platforms,
            topic_title=handoff.research.selected_title if handoff.research else "",
            status=handoff.status,
            dry_run=handoff.dry_run,
            video_paths=video_paths,
            publish_urls=publish_urls,
            reused_clips=len(handoff.assets.reused_clip_ids) if handoff.assets else 0,
            generated_clips=len(handoff.assets.generated_clip_ids) if handoff.assets else 0,
            script_text=_script_text(handoff),
            sources=_sources(handoff),
            gate_results=_gates(handoff),
            evaluation_scores=_evaluation_scores(handoff),
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(entry.__dict__, indent=2) + "\n", encoding="utf-8")
        self.ledger.append(entry)
        return entry


def _script_text(handoff: HandoffDocument) -> str:
    if not handoff.script:
        return ""
    for name in handoff.platforms:
        path = handoff.script.scripts.get(name)
        if not path:
            continue
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        return " ".join(beat.get("text", "") for beat in payload.get("beats") or [])
    return ""


def _sources(handoff: HandoffDocument) -> list[dict]:
    if not handoff.research:
        return []
    brief = json.loads(Path(handoff.research.brief_path).read_text(encoding="utf-8"))
    for topic in brief.get("topics") or []:
        if topic.get("topic_id") == brief.get("selected_topic_id"):
            return list(topic.get("sources") or [])
    return []


def _evaluation_scores(handoff: HandoffDocument) -> list[dict]:
    if not handoff.evaluation:
        return []
    payload = json.loads(Path(handoff.evaluation.report_path).read_text(encoding="utf-8"))
    return list(payload.get("checks") or [])


def _gates(handoff: HandoffDocument) -> list[dict]:
    if not handoff.quality:
        return []
    payload = json.loads(Path(handoff.quality.report_path).read_text(encoding="utf-8"))
    return list(payload.get("results") or [])
