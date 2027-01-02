"""Restore or save private media around a run.

    python scripts/private_media.py pull    # before a run
    python scripts/private_media.py push    # after a run
    python scripts/private_media.py check   # prove the storage key works

When storage isn't set up yet, pull and push print a note and do nothing, so
runs still work with stand-ins. check fails instead, so a setup mistake shows.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from faceless_pipeline.infrastructure.private_media import (  # noqa: E402
    build_store,
    load_config,
    pull_all,
    push_all,
)


def main(argv: list[str]) -> int:
    action = argv[1] if len(argv) > 1 else ""
    if action not in {"pull", "push", "check"}:
        print(__doc__)
        return 2
    root = ROOT
    config = load_config(root)
    store = build_store(config)
    if store is None:
        print(f"Private media ({config.backend}) is not set up; {action} skipped.")
        return 1 if action == "check" else 0
    try:
        if action == "check":
            print(f"PASS: {store.check()}")
        elif action == "pull":
            print(f"Restored from {store.name}: {', '.join(pull_all(root, store, config)) or 'nothing'}")
        else:
            print(f"Saved to {store.name}: {', '.join(push_all(root, store, config)) or 'nothing'}")
    except subprocess.CalledProcessError as exc:
        # The AWS CLI's error text never contains the secret key, but keep it short.
        print(f"FAIL: storage {action} failed: {(exc.stderr or '').strip()[:400]}")
        return 1
    except RuntimeError as exc:
        print(f"FAIL: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
