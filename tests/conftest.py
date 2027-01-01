import shutil
import socket
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

PROVIDER_ENV = (
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "ELEVENLABS_API_KEY",
    "HIGGSFIELD_API_KEY",
    "HIGGSFIELD_KEY_ID",
    "HIGGSFIELD_KEY_SECRET",
    "PEXELS_API_KEY",
    "PIXABAY_API_KEY",
    "XAI_API_KEY",
    "YOUTUBE_API_KEY",
    "REVIEW_AGE_RECIPIENT",
    "REVIEW_AGE_RECIPIENT_VAR",
    "GITHUB_STEP_SUMMARY",
)
YOUTUBE_PREFIXES = ("YOUTUBE", "YOUTUBE_FORGED_STORY", "YOUTUBE_CURIOUS_DESK")


@pytest.fixture
def repo_root() -> Path:
    return ROOT


@pytest.fixture
def offline(monkeypatch):
    """Clear provider credentials and fail the test if anything reaches for the network.

    Attempts are also checked at teardown, because the pipeline swallows many
    provider errors and would otherwise hide a blocked call behind a fallback.
    """
    for name in PROVIDER_ENV:
        monkeypatch.delenv(name, raising=False)
    for prefix in YOUTUBE_PREFIXES:
        for suffix in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"):
            monkeypatch.delenv(f"{prefix}_{suffix}", raising=False)
    monkeypatch.setenv("FACELESS_TTS", "mock")
    attempts: list[str] = []

    def deny(*args, **kwargs):
        attempts.append(repr(args[-1]) if args else "unknown")
        raise OSError("Network access is denied in offline tests")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    yield attempts
    assert attempts == []


@pytest.fixture
def workspace(tmp_path, offline) -> Path:
    """A disposable repository root, so runs and edited YAML never touch the checkout."""
    work = tmp_path / "workspace"
    work.mkdir()
    for name in ("configs", "prompts", "references"):
        shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("*.local.txt"))
    (work / "runs").mkdir()
    return work
