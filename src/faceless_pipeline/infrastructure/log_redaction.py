from __future__ import annotations

import logging
import os
import re

SECRET_ENV_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CLIENT_ID")
BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)


class RedactingFilter(logging.Filter):
    """Drop secret values and bearer tokens from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_text(record.getMessage())
        record.args = ()
        return True


def install_log_redaction() -> None:
    redactor = RedactingFilter()
    root = logging.getLogger()
    if not any(isinstance(item, RedactingFilter) for item in root.filters):
        root.addFilter(redactor)
    for handler in root.handlers:
        if not any(isinstance(item, RedactingFilter) for item in handler.filters):
            handler.addFilter(redactor)


def redact_text(text: str) -> str:
    redacted = BEARER_RE.sub(r"\1[redacted]", text)
    for name, value in os.environ.items():
        if not value or len(value) < 8:
            continue
        if any(marker in name.upper() for marker in SECRET_ENV_MARKERS):
            redacted = redacted.replace(value, "[redacted]")
    return redacted
