#!/usr/bin/env python3
"""CLI entrypoint: python pipeline.py --niche curious_facts --platforms youtube_shorts --count 1"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from faceless_pipeline.interfaces.cli import command  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(command())
