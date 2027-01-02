"""What may be saved about an error. Provider errors can quote keys, signed addresses and response text."""

from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

from faceless_pipeline.shared_kernel.errors import DomainError

SECRET_ENV_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CLIENT_ID")
BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=\-]+", re.IGNORECASE)
ADDRESS_RE = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)


def redact_text(text: str) -> str:
    """Hides bearer tokens and the values of secret environment variables."""
    redacted = BEARER_RE.sub(r"\1[redacted]", text)
    for value in _environment_secrets():
        redacted = redacted.replace(value, "[redacted]")
    return redacted


def holds_environment_secret(text: str) -> bool:
    return any(value in text for value in _environment_secrets())


def _environment_secrets() -> list[str]:
    """Shorter values are left out, because they would also match ordinary words. The longest comes first."""
    values = {
        value.strip()
        for name, value in os.environ.items()
        if any(marker in name.upper() for marker in SECRET_ENV_MARKERS) and len(value.strip()) >= 8
    }
    return sorted(values, key=len, reverse=True)


def scrub_text(text: str) -> str:
    """Also reduces every address to its host, because the rest of it may be a signature."""
    return redact_text(ADDRESS_RE.sub(_host_only, text))


def safe_detail(error: BaseException) -> str:
    """Our own errors keep their message, scrubbed. Any other keeps only its type and HTTP status."""
    if isinstance(error, DomainError):
        return scrub_text(str(error))
    code = getattr(getattr(error, "response", None), "status_code", None)
    return f"{type(error).__name__} {code}" if isinstance(code, int) else type(error).__name__


def _host_only(match: re.Match[str]) -> str:
    try:
        host = urlsplit(match.group()).hostname
    except ValueError:
        host = None
    return f"[address at {host}]" if host else "[address]"
