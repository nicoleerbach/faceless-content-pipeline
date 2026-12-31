from __future__ import annotations

import json
from pathlib import Path


class JsonStyleLockStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def get(self, channel_id: str) -> str:
        return str(self._read().get(channel_id) or "")

    def lock(self, channel_id: str, style_id: str) -> None:
        payload = self._read()
        payload[channel_id] = style_id
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def _read(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        return {str(key): str(value) for key, value in payload.items()}
