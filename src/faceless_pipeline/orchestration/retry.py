from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import TypeVar

from faceless_pipeline.shared_kernel.safe_errors import safe_detail

T = TypeVar("T")
logger = logging.getLogger(__name__)


def with_retries(operation: Callable[[], T], *, attempts: int, backoff_sec: float, label: str) -> T:
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception as exc:  # noqa: BLE001 - orchestrator retries any stage failure
            last_error = exc
            if not getattr(exc, "retryable", True):
                logger.error("%s failed and will not be retried: %s", label, safe_detail(exc))
                raise
            logger.warning("%s failed on attempt %s/%s: %s", label, attempt, attempts, safe_detail(exc))
            if attempt < attempts:
                time.sleep(backoff_sec * attempt)
    assert last_error is not None
    raise last_error
