"""Recognizes credentials by their form. Problems are described without quoting the value."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlsplit

URL_IN_TEXT = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://[^\s<>\"']+")
SECRET_NAME = re.compile(
    r"token|secret|passw|signature|credential|authorization|key$|^(auth|sig|pwd|pass|jwt|sid|session|sessionid|appid)$"
)
# Private feed addresses carry an opaque hex value under a harmless name.
HEX_SECRET = re.compile(r"[0-9a-fA-F]{32,}")
KNOWN_SECRET = re.compile(
    r"\b(AKIA[0-9A-Z]{16}|AIza[\w\-]{35}|gh[opsu]_\w{20,}|github_pat_\w{20,}|(sk|xai)-[\w\-]{20,}"
    r"|xox[abprs]-[\w\-]{10,}|GOCSPX-[\w\-]{10,}|ya29\.[\w\-]{20,}|eyJ[\w\-]{8,}\.eyJ[\w\-]{8,})"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)


def credential_problem(text: str) -> str | None:
    """Recognizable credentials in any text. Fields that hold an address are checked harder."""
    if KNOWN_SECRET.search(text):
        return "contains a credential"
    for url in URL_IN_TEXT.findall(text):
        try:
            parts = urlsplit(url)
        except ValueError:
            return "contains an unreadable address"
        if "@" in parts.netloc:
            return "contains an address with a user name or password"
        for name, value in parse_qsl(re.sub("[;?]", "&", f"{parts.query}&{parts.fragment}"), keep_blank_values=True):
            if SECRET_NAME.search(re.sub(r"[^a-z0-9]", "", name.lower())) or HEX_SECRET.fullmatch(value):
                return "contains an address with a credential in its parameters"
    return None
