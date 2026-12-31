from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from faceless_pipeline.improvement.domain.model import VariantRecord
from faceless_pipeline.improvement.domain.services import ExperimentPlanner


class RecordVariant:
    def execute(
        self,
        *,
        record: VariantRecord,
        channel_dir: Path,
        max_levers: int,
    ) -> dict:
        channel_dir.mkdir(parents=True, exist_ok=True)
        variants_path = channel_dir / "variants.jsonl"
        previous = _read_jsonl(variants_path)
        baseline = None
        if previous:
            from faceless_pipeline.improvement.domain.model import VariantRecord as Record

            last = previous[-1]
            baseline = Record(
                run_id=str(last.get("run_id") or ""),
                channel=record.channel,
                video_id=str(last.get("video_id") or ""),
                topic=str(last.get("topic") or ""),
                hook_type=str(last.get("hook_type") or ""),
                hook_line=str(last.get("hook_line") or ""),
                length_sec=float(last.get("length_sec") or 0.0),
                style_id=str(last.get("style_id") or ""),
                cut_pace_sec=float(last.get("cut_pace_sec") or 0.0),
                type_size=int(last.get("type_size") or 0),
                palette=str(last.get("palette") or ""),
                voice=str(last.get("voice") or ""),
                music=str(last.get("music") or ""),
                posting_time=str(last.get("posting_time") or ""),
                title_pattern=str(last.get("title_pattern") or ""),
                thumbnail_pattern=str(last.get("thumbnail_pattern") or ""),
                eval_score=last.get("eval_score"),
                levers=dict(last.get("levers") or {}),
            )
        experiment = ExperimentPlanner().plan(current=record, baseline=baseline, max_levers=max_levers)
        with variants_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record.as_dict()) + "\n")
        payload = {"variant": record.as_dict(), "experiment": experiment.as_dict() if experiment else None}
        if experiment:
            with (channel_dir / "experiments.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({**experiment.as_dict(), "logged_at": datetime.now(UTC).isoformat()}) + "\n")
        return payload


def build_variant(
    *,
    run_id: str,
    channel: str,
    video_id: str,
    topic: str,
    hook_line: str,
    length_sec: float,
    style_id: str,
    cut_pace_sec: float,
    type_size: int,
    palette: str,
    voice: str,
    music: str,
    title: str,
    eval_score: float | None,
) -> VariantRecord:
    hook_type = _hook_type(hook_line)
    posting_time = datetime.now(UTC).isoformat()
    levers = {
        "topic": topic,
        "hook_type": hook_type,
        "length_sec": round(length_sec, 1),
        "style_id": style_id,
        "cut_pace_sec": cut_pace_sec,
        "type_size": type_size,
        "palette": palette,
        "voice": voice,
        "music": music,
        "posting_hour": datetime.now(UTC).strftime("%H"),
        "title_pattern": "topic_title" if title else "untitled",
    }
    return VariantRecord(
        run_id=run_id,
        channel=channel,
        video_id=video_id,
        topic=topic,
        hook_type=hook_type,
        hook_line=hook_line,
        length_sec=length_sec,
        style_id=style_id,
        cut_pace_sec=cut_pace_sec,
        type_size=type_size,
        palette=palette,
        voice=voice,
        music=music,
        posting_time=posting_time,
        title_pattern=levers["title_pattern"],
        thumbnail_pattern="style_frame",
        eval_score=eval_score,
        levers=levers,
    )


def _hook_type(line: str) -> str:
    text = line.strip()
    if text.endswith("?"):
        return "question"
    if any(char.isdigit() for char in text):
        return "number"
    if len(text.split()) <= 6:
        return "short_statement"
    return "statement"


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
