#!/usr/bin/env python3
"""Print enabled channel ids as a JSON array for the daily workflow matrix."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from faceless_pipeline.config.loader import load_catalog  # noqa: E402


def main() -> int:
    catalog = load_catalog(ROOT)
    print(json.dumps([channel.channel_id for channel in catalog.enabled_channels()]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
