"""Measure a music track's tempo and first downbeat before adding it to a style pack.

Usage:
    python scripts/check_music_track.py path/to/track.mp3 [--expect-bpm 120]

Prints the measured BPM, downbeat and length. With --expect-bpm it exits with
an error when the track is more than 1 BPM off, so a track that drifted from
its prompt never reaches a style pack's music index.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from faceless_pipeline.stylepacks.music import estimate_bpm  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("track", type=Path)
    parser.add_argument("--expect-bpm", type=float, default=None)
    args = parser.parse_args()
    result = estimate_bpm(args.track)
    print(json.dumps(result, indent=2))
    if args.expect_bpm is not None and (result["bpm"] is None or abs(result["bpm"] - args.expect_bpm) > 1.0):
        print(f"Tempo {result['bpm']} is not {args.expect_bpm} BPM", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
