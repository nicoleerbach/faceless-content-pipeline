from __future__ import annotations

import json
from pathlib import Path

from faceless_pipeline.evaluation.domain.ports import AnalyticsReader


class EvaluatePublished:
    def __init__(self, analytics: AnalyticsReader) -> None:
        self.analytics = analytics

    def execute(self, *, publications: list[dict], destination: Path, feedback_path: Path) -> list[dict]:
        rows: list[dict] = []
        for item in publications:
            video_id = str(item.get("video_id") or "")
            if not video_id:
                continue
            for window in ("48h", "7d"):
                metrics = self.analytics.fetch(video_id=video_id, window=window)
                rows.append(
                    {
                        "run_id": item.get("run_id"),
                        "platform": item.get("platform"),
                        "channel_id": item.get("channel_id"),
                        "video_id": video_id,
                        "window": window,
                        "status": metrics.status,
                        "detail": metrics.detail,
                        "views": metrics.views,
                        "average_view_duration_sec": metrics.average_view_duration_sec,
                        "average_view_percentage": metrics.average_view_percentage,
                        "swipe_away_rate": metrics.swipe_away_rate,
                        "likes": metrics.likes,
                        "subscribers_gained": metrics.subscribers_gained,
                        "pre_publish_score": item.get("pre_publish_score"),
                        "topic_title": item.get("topic_title"),
                        "hook": item.get("hook"),
                    }
                )
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row) + "\n")
        feedback_path.write_text(json.dumps(_feedback(rows), indent=2) + "\n", encoding="utf-8")
        return rows


def _feedback(rows: list[dict]) -> dict:
    scored = [row for row in rows if row.get("views") is not None]
    scored.sort(key=lambda row: float(row.get("views") or 0.0), reverse=True)
    leaders = [
        {
            "topic_title": row.get("topic_title"),
            "hook": row.get("hook"),
            "views": row.get("views"),
            "average_view_percentage": row.get("average_view_percentage"),
            "pre_publish_score": row.get("pre_publish_score"),
        }
        for row in scored[:5]
    ]
    return {
        "sample_size": len(scored),
        "leaders": leaders,
        "note": "Use these hooks and topics as research and scripting hints. No scripts or tokens are stored.",
    }
