"""Remembers every paid request and upload of a run, so none is repeated blindly.

One line is written to operations.jsonl before a request is sent and another once its
outcome is known. An operation without an outcome may have been paid for or posted,
so nothing continues until a person has settled it. Requests are kept as digests only.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from faceless_pipeline.shared_kernel.errors import ExternalOperationBlocked

JOURNAL = "operations.jsonl"
SETTLED = ("completed", "failed")


def was_refused(error: Exception) -> bool:
    """True only when the provider certainly did not accept the request."""
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        return 400 <= code < 500 and code not in {408, 409}
    return isinstance(error, httpx.ConnectError | httpx.ConnectTimeout | httpx.PoolTimeout)


class Operation:
    def __init__(self, journal: OperationJournal, operation_id: str, provider: str, record: dict[str, Any]) -> None:
        self._journal = journal
        self.operation_id = operation_id
        self.provider = provider
        self._file = record.get("file")
        # What an earlier identical request returned. None means it still has to be made.
        self.result: dict[str, Any] | None = record.get("result") if record.get("event") == "completed" else None

    def start(self, amount_usd: float) -> None:
        """Call this last before sending. Today's rules are checked first, and a refusal leaves no record."""
        if self._journal.before_start:
            self._journal.before_start(self.provider, amount_usd)
        self._write("started", amount_usd)

    def complete(self, amount_usd: float, result: dict[str, Any], file: Path | None = None) -> None:
        """Keeps its own copy of the file, because stages overwrite and move theirs."""
        kept = self._journal.keep(self.operation_id, file) if file else None
        self._write("completed", amount_usd, result=result, file=kept)

    def fail(self, amount_usd: float) -> None:
        """A certain failure. The amount is what it may still have cost."""
        self._write("failed", amount_usd)

    def unclear(self) -> ExternalOperationBlocked:
        return ExternalOperationBlocked(
            f"Operation {self.operation_id} at {self.provider} was sent but has no recorded outcome. It may have "
            f"been paid for or posted. Check with the provider, then record the outcome in {JOURNAL}."
        )

    def restore(self, destination: Path) -> None:
        self._journal.restore(self.operation_id, self._file, destination)

    def _write(self, event: str, amount_usd: float, **details: Any) -> None:
        self._journal.append(
            {
                "event": event,
                "id": self.operation_id,
                "provider": self.provider,
                "amount_usd": round(amount_usd, 4),
                **{name: value for name, value in details.items() if value is not None},
            }
        )


class OperationJournal:
    """One journal serves a process and is pointed at each run in turn. Unbound, it keeps nothing on disk."""

    def __init__(self) -> None:
        self.run_dir: Path | None = None
        # Given the provider and the most it may cost. Raises when the request may not be sent now.
        self.before_start: Callable[[str, float], None] | None = None
        self.records: dict[str, dict[str, Any]] = {}
        self.spent_usd = 0.0
        self.begin_attempt()

    def bind(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self.records = {}
        self.spent_usd = 0.0
        self.begin_attempt()
        path = run_dir / JOURNAL
        if not path.exists():
            return
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                self._apply(json.loads(line))
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ExternalOperationBlocked(
                f"{JOURNAL} is damaged, so what this run has paid for or posted is unknown. Repair it first."
            ) from None

    def begin_attempt(self, label: str = "") -> None:
        """Identical requests replay in order. A new label asks for new results on purpose."""
        self.label = label
        self._seen: Counter[str] = Counter()

    def operation(self, provider: str, request: dict[str, Any]) -> Operation:
        text = json.dumps([provider, self.label, request], sort_keys=True)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]
        self._seen[digest] += 1
        operation_id = f"{digest}-{self._seen[digest]}"
        record = self.records.get(operation_id, {})
        operation = Operation(self, operation_id, provider, record)
        if record.get("event") == "started":
            raise operation.unclear()
        return operation

    def require_settled(self) -> None:
        for operation_id, record in self.records.items():
            if record["event"] == "started":
                raise Operation(self, operation_id, record["provider"], record).unclear()

    def completed(self, provider: str) -> bool:
        return self.result(provider) is not None

    def result(self, provider: str) -> dict[str, Any] | None:
        """What this provider's completed operation returned."""
        return next(
            (
                item.get("result") or {}
                for item in self.records.values()
                if item["event"] == "completed" and item["provider"] == provider
            ),
            None,
        )

    def append(self, record: dict[str, Any]) -> None:
        if self.run_dir is not None:
            self.run_dir.mkdir(parents=True, exist_ok=True)
            with (self.run_dir / JOURNAL).open("a", encoding="utf-8") as file:
                file.write(json.dumps(record, allow_nan=False) + "\n")
                file.flush()
                os.fsync(file.fileno())
        self._apply(record)

    def keep(self, operation_id: str, file: Path) -> dict[str, str] | None:
        if self.run_dir is None:
            return None
        kept = self.run_dir / "operations" / f"{operation_id}{file.suffix}"
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, kept)
        return {"name": kept.name, "sha256": _digest(kept)}

    def restore(self, operation_id: str, file: dict[str, str] | None, destination: Path) -> None:
        kept = self.run_dir / "operations" / Path(file["name"]).name if self.run_dir and file else None
        if kept is None or not kept.is_file() or _digest(kept) != file["sha256"]:
            raise ExternalOperationBlocked(
                f"The file of paid operation {operation_id} is missing or changed. It is not bought again."
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(kept, destination)

    def _apply(self, record: dict[str, Any]) -> None:
        operation_id, event, amount = record["id"], record["event"], record["amount_usd"]
        earlier = self.records.get(operation_id)
        if event not in ("started", *SETTLED) or not isinstance(record["provider"], str):
            raise ValueError(event)
        if isinstance(amount, bool) or not math.isfinite(amount) or amount < 0:
            raise ValueError("amount_usd")
        # Each outcome follows its own start, and a completed operation never starts again.
        if (event in SETTLED) != (earlier is not None and earlier["event"] == "started") or (
            event == "started" and earlier is not None and earlier["event"] != "failed"
        ):
            raise ValueError(event)
        self.records[operation_id] = record
        if event in SETTLED:
            self.spent_usd += amount


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
