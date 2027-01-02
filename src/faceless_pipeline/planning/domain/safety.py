"""What may be written into a plan. Problems are described without quoting the value."""

from __future__ import annotations

import re
import unicodedata
from pathlib import PurePosixPath, PureWindowsPath
from urllib.parse import unquote, urlsplit

from faceless_pipeline.shared_kernel.credentials import credential_problem

PUBLIC_HOST = re.compile(r"([a-z0-9]([a-z0-9\-]*[a-z0-9])?\.)+[a-z]{2,}", re.IGNORECASE)
WORD_BREAK = re.compile(r"[-_.,+'()!:@~ ]+")
LETTERS = re.compile(r"[a-z]{1,20}|[A-Z]{1,6}|[A-Za-z]?[a-z]?([A-Z][a-z]{2,19}){1,4}")
LETTERS_AND_DIGITS = re.compile(r"[A-Za-z]?[a-z]{0,7}[0-9]{1,6}|[0-9]{1,4}[a-z]{1,3}")
UNPRONOUNCEABLE = re.compile(r"[bcdfghjklmnpqrstvwxz]{6}", re.IGNORECASE)
SECRET_FOLDER = re.compile(r"(api|access|private|secret)?(key|token)|secret|password|auth|signature|credentials?")


def path_problem(value: str) -> str | None:
    """A stored path must mean the same thing on any machine, inside the repository."""
    if not value:
        return None
    if "\\" in value or not value.isprintable():
        return "contains a character that is not portable"
    if PurePosixPath(value).is_absolute() or PureWindowsPath(value).drive or value.startswith("~"):
        return "must be relative to the repository"
    if ".." in PurePosixPath(value).parts:
        return "must stay inside the repository"
    return None


def url_problem(value: str, public_id_url: re.Pattern[str] | None = None) -> str | None:
    """A field that holds one address must be a recognizably public web address.

    `public_id_url` names whole addresses whose opaque part is a public identifier.
    """
    if not value:
        return None
    if public_id_url and public_id_url.fullmatch(value):
        return credential_problem(value)
    if not value.isprintable() or " " in value:
        return "contains a space or control character"
    try:
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            return "must be a full http or https address"
    except ValueError:
        return "is not a readable address"
    problem = credential_problem(value)
    if problem:
        return problem
    if not PUBLIC_HOST.fullmatch(parts.netloc):
        return "must name a public host, without a port"
    if parts.query or parts.fragment:
        return "has a query or fragment that is not a known public form"
    # A registered domain is public. What stands before it may not be.
    if any(_is_opaque(label) for label in parts.netloc.split(".")[:-2]):
        return "has a host name that could hide a credential"
    segments = [part for part in unquote(parts.path).split("/") if part]
    if any(_is_opaque(part) for part in segments) or any(
        SECRET_FOLDER.fullmatch(re.sub(r"[-_.]", "", part.lower())) for part in segments[:-1]
    ):
        return "has a path that could hide a credential"
    return None


def _is_opaque(segment: str) -> bool:
    """True unless every part reads as a word, a short number or a short code such as mp3."""
    accentless = "".join(char for char in unicodedata.normalize("NFKD", segment) if not unicodedata.combining(char))
    words = [word for word in WORD_BREAK.split(accentless) if word]
    codes = [word for word in words if not LETTERS.fullmatch(word) and not re.fullmatch(r"[0-9]{1,10}", word)]
    return (
        len(codes) > 2
        or not all(LETTERS_AND_DIGITS.fullmatch(word) for word in codes)
        or sum(char.isdigit() for char in accentless) > 10
        or any(UNPRONOUNCEABLE.search(word) for word in words)
    )
