#!/usr/bin/env python3
"""Write a public run summary with status and cost only. No media and no scripts."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    runs = ROOT / "runs"
    destination = ROOT / "public-summaries"
    destination.mkdir(parents=True, exist_ok=True)
    written = 0
    if runs.exists():
        for handoff_path in sorted(runs.glob("*/handoff.json")):
            summary = _summary(handoff_path)
            out = destination / f"{summary['run_id']}.json"
            out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
            written += 1
    print(f"wrote {written} public summaries")
    return 0


def _summary(handoff_path: Path) -> dict:
    handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
    pack_path = handoff_path.parent / "assets" / "pack.json"
    spent = 0.0
    cap = None
    if pack_path.exists():
        pack = json.loads(pack_path.read_text(encoding="utf-8"))
        spent = float(pack.get("spent_usd") or 0.0)
        cap = pack.get("cap_usd")
    quality = handoff.get("quality") or {}
    return {
        "run_id": handoff.get("run_id"),
        "channel": handoff.get("channel") or "",
        "niche": handoff.get("niche"),
        "status": handoff.get("status"),
        "dry_run": bool(handoff.get("dry_run")),
        "style": handoff.get("style"),
        "quality_passed": quality.get("passed"),
        "spent_usd": spent,
        "cap_usd": cap,
    }


if __name__ == "__main__":
    raise SystemExit(main())
