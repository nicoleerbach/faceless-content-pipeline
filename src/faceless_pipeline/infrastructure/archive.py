from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path


class JsonlScriptArchive:
    def __init__(self, path: Path) -> None:
        self.path = path

    def past_topics(self) -> list[str]:
        return [item["topic_title"] for item in self._rows() if item.get("topic_title")]

    def past_scripts(self) -> list[str]:
        return [item["script_text"] for item in self._rows() if item.get("script_text")]

    def remember(self, *, run_id: str, topic_title: str, script_text: str, sources: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "run_id": run_id,
            "topic_title": topic_title,
            "script_text": script_text,
            "sources": sources,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")

    def _rows(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]


class JsonClipUsageLedger:
    def __init__(self, path: Path) -> None:
        self.path = path

    def recent_counts(self, window: int) -> dict[str, int]:
        rows = self._rows()[-window:]
        counts: dict[str, int] = {}
        for row in rows:
            for clip_id in row.get("clip_ids") or []:
                counts[clip_id] = counts.get(clip_id, 0) + 1
        return counts

    def record(self, *, run_id: str, clip_ids: list[str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "run_id": run_id,
            "clip_ids": clip_ids,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")

    def posts_on(self, day: str) -> int:
        return sum(1 for row in self._rows() if str(row.get("recorded_at", "")).startswith(day) and row.get("counted"))

    def _rows(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]


class JsonCadenceLedger:
    def __init__(self, path: Path) -> None:
        self.path = path

    def count_for_day(self, day: str, channel_id: str = "") -> int:
        if not self.path.exists():
            return 0
        count = 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("day") != day:
                continue
            if channel_id and row.get("channel_id") != channel_id:
                continue
            count += 1
        return count

    def has(self, run_id: str) -> bool:
        if not self.path.exists():
            return False
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return any(json.loads(line).get("run_id") == run_id for line in lines if line.strip())

    def record(self, *, day: str, run_id: str, channel_id: str = "") -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"day": day, "run_id": run_id, "channel_id": channel_id}) + "\n")
