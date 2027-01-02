from __future__ import annotations

import logging

from faceless_pipeline.shared_kernel.safe_errors import redact_text, safe_detail, scrub_text

__all__ = ["RedactingFilter", "install_log_redaction", "redact_text"]


class RedactingFilter(logging.Filter):
    """Drop secret values, bearer tokens, addresses beyond their host and tracebacks from log records.

    httpx logs the full address of every request, and a traceback quotes provider errors.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        message = scrub_text(record.getMessage())
        error = record.exc_info[1] if isinstance(record.exc_info, tuple) else None
        record.msg = f"{message} ({safe_detail(error)})" if error else message
        record.args = ()
        record.exc_info = record.exc_text = record.stack_info = None
        return True


def install_log_redaction() -> None:
    redactor = RedactingFilter()
    root = logging.getLogger()
    if not any(isinstance(item, RedactingFilter) for item in root.filters):
        root.addFilter(redactor)
    for handler in root.handlers:
        if not any(isinstance(item, RedactingFilter) for item in handler.filters):
            handler.addFilter(redactor)
