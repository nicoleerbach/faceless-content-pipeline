from __future__ import annotations

from typing import Protocol

from faceless_pipeline.analytics.domain.model import RunLedgerEntry


class RunLedgerRepository(Protocol):
    def append(self, entry: RunLedgerEntry) -> None:
        ...

    def recent(self, limit: int = 50) -> list[RunLedgerEntry]:
        ...
