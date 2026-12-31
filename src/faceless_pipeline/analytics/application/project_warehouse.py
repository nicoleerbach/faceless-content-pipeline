from __future__ import annotations

from faceless_pipeline.analytics.domain.ports import WarehouseStore
from faceless_pipeline.analytics.domain.warehouse import WarehouseRecord, make_record


class ProjectWarehouse:
    """Append dashboard-ready facts and refresh the drill-down index."""

    def __init__(self, store: WarehouseStore) -> None:
        self.store = store

    def append(self, records: list[WarehouseRecord]) -> None:
        if not records:
            return
        for record in records:
            record.validate()
        self.store.append(records)

    def record_run(
        self,
        *,
        platform: str,
        channel_id: str,
        video_id: str,
        run_id: str,
        variant: dict | None = None,
        evaluation: dict | None = None,
        cost: dict | None = None,
        experiment: dict | None = None,
    ) -> None:
        records: list[WarehouseRecord] = []
        common = {
            "platform": platform,
            "channel_id": channel_id,
            "video_id": video_id,
            "run_id": run_id,
        }
        if variant is not None:
            records.append(make_record(record_type="variant", payload=_variant_payload(variant), **common))
        if evaluation is not None:
            records.append(make_record(record_type="eval", payload=_eval_payload(evaluation), **common))
        if cost is not None:
            records.append(make_record(record_type="cost", payload=_cost_payload(cost), **common))
        if experiment is not None:
            records.append(make_record(record_type="experiment", payload=_experiment_payload(experiment), **common))
        self.append(records)

    def record_snapshots(self, rows: list[dict]) -> None:
        records = []
        for row in rows:
            video_id = str(row.get("video_id") or "")
            platform = str(row.get("platform") or "")
            channel_id = str(row.get("channel_id") or "")
            if not video_id or not platform or not channel_id:
                continue
            records.append(
                make_record(
                    record_type="analytics_snapshot",
                    platform=platform,
                    channel_id=channel_id,
                    video_id=video_id,
                    run_id=str(row.get("run_id") or ""),
                    payload=_snapshot_payload(row),
                )
            )
        self.append(records)

    def record_learnings(self, rows: list[dict]) -> None:
        records = []
        for row in rows:
            video_id = str(row.get("video_id") or "")
            platform = str(row.get("platform") or "")
            channel_id = str(row.get("channel_id") or "")
            if not video_id or not platform or not channel_id:
                continue
            records.append(
                make_record(
                    record_type="learning",
                    platform=platform,
                    channel_id=channel_id,
                    video_id=video_id,
                    run_id=str(row.get("run_id") or ""),
                    payload=_learning_payload(row),
                )
            )
        self.append(records)


def _variant_payload(variant: dict) -> dict:
    return {
        "topic": variant.get("topic"),
        "hook_type": variant.get("hook_type"),
        "hook_line": variant.get("hook_line"),
        "length_sec": variant.get("length_sec"),
        "style_id": variant.get("style_id"),
        "cut_pace_sec": variant.get("cut_pace_sec"),
        "type_size": variant.get("type_size"),
        "palette": variant.get("palette"),
        "voice": variant.get("voice"),
        "music": variant.get("music"),
        "posting_time": variant.get("posting_time"),
        "title_pattern": variant.get("title_pattern"),
        "thumbnail_pattern": variant.get("thumbnail_pattern"),
        "eval_score": variant.get("eval_score"),
        "levers": dict(variant.get("levers") or {}),
    }


def _eval_payload(report: dict) -> dict:
    checks = []
    for item in report.get("checks") or []:
        checks.append(
            {
                "name": item.get("name"),
                "passed": item.get("passed"),
                "score": item.get("score"),
                "detail": item.get("detail"),
                "stage": item.get("stage"),
            }
        )
    scores = [float(item.get("score") or 0.0) for item in checks]
    return {
        "style": report.get("style"),
        "passed": report.get("passed"),
        "retry_stage": report.get("retry_stage"),
        "judge_rationale": report.get("judge_rationale"),
        "score": (sum(scores) / len(scores)) if scores else None,
        "checks": checks,
    }


def _cost_payload(cost: dict) -> dict:
    entries = []
    for item in cost.get("entries") or []:
        entries.append(
            {
                "provider": item.get("provider"),
                "amount_usd": item.get("amount_usd"),
                "detail": item.get("detail"),
            }
        )
    return {
        "spent_usd": cost.get("spent_usd"),
        "cap_usd": cost.get("cap_usd"),
        "entries": entries,
    }


def _experiment_payload(experiment: dict) -> dict:
    return {
        "experiment_id": experiment.get("experiment_id"),
        "changed_levers": list(experiment.get("changed_levers") or []),
        "hypothesis": experiment.get("hypothesis"),
        "baseline": dict(experiment.get("baseline") or {}),
        "variant": dict(experiment.get("variant") or {}),
    }


def _snapshot_payload(row: dict) -> dict:
    return {
        "window": row.get("window"),
        "status": row.get("status"),
        "detail": row.get("detail"),
        "views": row.get("views"),
        "average_view_duration_sec": row.get("average_view_duration_sec"),
        "average_view_percentage": row.get("average_view_percentage"),
        "swipe_away_rate": row.get("swipe_away_rate"),
        "likes": row.get("likes"),
        "subscribers_gained": row.get("subscribers_gained"),
        "pre_publish_score": row.get("pre_publish_score"),
    }


def _learning_payload(row: dict) -> dict:
    return {
        "experiment_id": row.get("experiment_id"),
        "lever": row.get("lever"),
        "verdict": row.get("verdict"),
        "evidence": row.get("evidence"),
        "confidence": row.get("confidence"),
        "sample_size": row.get("sample_size"),
    }
