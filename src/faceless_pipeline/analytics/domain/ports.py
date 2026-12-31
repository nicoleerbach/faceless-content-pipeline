from __future__ import annotations

from typing import Protocol

from faceless_pipeline.analytics.domain.model import RunLedgerEntry
from faceless_pipeline.analytics.domain.warehouse import WarehouseRecord


class RunLedgerRepository(Protocol):
    def append(self, entry: RunLedgerEntry) -> None:
        ...

    def recent(self, limit: int = 50) -> list[RunLedgerEntry]:
        ...


class WarehouseStore(Protocol):
    def append(self, records: list[WarehouseRecord]) -> None:
        ...

    def read_records(self) -> list[dict]:
        ...
