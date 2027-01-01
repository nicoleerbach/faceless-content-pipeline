from __future__ import annotations

import json
from pathlib import Path

from faceless_pipeline.analytics.domain.warehouse import WarehouseRecord, project_index, schema_manifest


class JsonWarehouseStore:
    """Platform-neutral JSON warehouse under runs/warehouse/."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.schema_path = root / "schema.json"
        self.records_path = root / "records.jsonl"
        self.index_path = root / "index.json"

    def append(self, records: list[WarehouseRecord]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.schema_path.write_text(json.dumps(schema_manifest(), indent=2) + "\n", encoding="utf-8")
        with self.records_path.open("a", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record.as_dict()) + "\n")
        index = project_index(self.read_records())
        self.index_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")

    def read_records(self) -> list[dict]:
        if not self.records_path.exists():
            return []
        lines = self.records_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]
