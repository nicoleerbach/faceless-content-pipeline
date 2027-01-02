"""Private media storage: one small module, so the backend is a setting.

The repo is public, so music, reference frames, generated stills, the b-roll
library and renders live in private storage (Cloudflare R2 by default). Runs
pull what they need before they start and push what they made after. Nothing
here knows about R2 outside ``R2Store``; a new backend is one more class.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import yaml

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FolderMapping:
    local: str
    remote: str
    pull: bool = True
    push: bool = False
    exclude: tuple[str, ...] = ()


class MediaStore(Protocol):
    name: str

    def pull(self, remote: str, local: Path) -> None: ...

    def push(self, local: Path, remote: str, exclude: tuple[str, ...] = ()) -> None: ...

    def check(self) -> str: ...


class LocalStore:
    """A folder outside the repo. Good for local runs, tests and moving files."""

    name = "local"

    def __init__(self, root: Path) -> None:
        self.root = root

    def pull(self, remote: str, local: Path) -> None:
        source = self.root / remote
        if source.is_dir():
            shutil.copytree(source, local, dirs_exist_ok=True)

    def push(self, local: Path, remote: str, exclude: tuple[str, ...] = ()) -> None:
        if local.is_dir():
            names = [pattern.rsplit("/", 1)[-1].lstrip("*") for pattern in exclude]
            ignore = shutil.ignore_patterns(".gitkeep", *[f"*{name}" for name in names])
            shutil.copytree(local, self.root / remote, dirs_exist_ok=True, ignore=ignore)

    def check(self) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        probe = self.root / ".private-media-check"
        probe.write_text("ok", encoding="utf-8")
        ok = probe.read_text(encoding="utf-8") == "ok"
        probe.unlink()
        if not ok:
            raise RuntimeError("could not read back the test file")
        return f"local folder is writable ({self.root})"


class R2Store:
    """Cloudflare R2 through its S3-compatible API, using the AWS CLI on the runner."""

    name = "r2"

    def __init__(self, *, account_id: str, access_key_id: str, secret_access_key: str, bucket: str) -> None:
        self.endpoint = f"https://{account_id}.r2.cloudflarestorage.com"
        self.bucket = bucket
        self._env = {
            **os.environ,
            "AWS_ACCESS_KEY_ID": access_key_id,
            "AWS_SECRET_ACCESS_KEY": secret_access_key,
            "AWS_DEFAULT_REGION": "auto",
            # R2 doesn't need the newer default checksums; asking only when required avoids upload errors.
            "AWS_REQUEST_CHECKSUM_CALCULATION": "when_required",
            "AWS_RESPONSE_CHECKSUM_VALIDATION": "when_required",
        }

    def _aws(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            # `s3 ls` doesn't take --only-show-errors; the copy commands do.
            ["aws", *args, "--endpoint-url", self.endpoint, *([] if "ls" in args[:2] else ["--only-show-errors"])],
            env=self._env,
            check=True,
            capture_output=True,
            text=True,
        )

    def _uri(self, remote: str) -> str:
        return f"s3://{self.bucket}/{remote.strip('/')}"

    def pull(self, remote: str, local: Path) -> None:
        local.mkdir(parents=True, exist_ok=True)
        self._aws("s3", "sync", self._uri(remote), str(local))

    def push(self, local: Path, remote: str, exclude: tuple[str, ...] = ()) -> None:
        if local.is_dir():
            flags = [flag for pattern in ("*.gitkeep", *exclude) for flag in ("--exclude", pattern)]
            self._aws("s3", "sync", str(local), self._uri(remote), *flags)

    def check(self) -> str:
        probe_key = "checks/private-media-check.txt"
        with _temp_file("ok") as path:
            self._aws("s3", "cp", str(path), self._uri(probe_key))
        listed = self._aws("s3", "ls", self._uri(probe_key)).stdout
        self._aws("s3", "rm", self._uri(probe_key))
        if "private-media-check.txt" not in listed:
            raise RuntimeError("wrote a test file but could not list it")
        return f"bucket {self.bucket!r} accepts writes, lists and deletes"


class _temp_file:
    def __init__(self, text: str) -> None:
        self.text = text

    def __enter__(self) -> Path:
        import tempfile

        handle = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
        handle.write(self.text)
        handle.close()
        self.path = Path(handle.name)
        return self.path

    def __exit__(self, *exc) -> None:
        self.path.unlink(missing_ok=True)


@dataclass(frozen=True)
class PrivateMediaConfig:
    backend: str
    folders: tuple[FolderMapping, ...]
    settings: dict


def load_config(root: Path) -> PrivateMediaConfig:
    raw = yaml.safe_load((root / "configs" / "private_media.yaml").read_text(encoding="utf-8")) or {}
    backend = str(raw.get("backend") or "none")
    folders = tuple(
        FolderMapping(
            local=str(item["local"]),
            remote=str(item["remote"]),
            pull=bool(item.get("pull", True)),
            push=bool(item.get("push", False)),
            exclude=tuple(str(pattern) for pattern in item.get("exclude") or ()),
        )
        for item in raw.get("folders") or []
    )
    return PrivateMediaConfig(backend=backend, folders=folders, settings=dict(raw.get(backend) or {}))


def build_store(config: PrivateMediaConfig) -> MediaStore | None:
    """The configured store, or None when its settings aren't available (it's then skipped)."""

    def env(key: str) -> str:
        return os.getenv(str(config.settings.get(key) or ""), "").strip()

    if config.backend == "r2":
        values = {name: env(f"{name}_env") for name in ("account_id", "access_key_id", "secret_access_key", "bucket")}
        missing = [name for name, value in values.items() if not value]
        if missing:
            logger.warning("Private media (R2) is not set up: missing %s", ", ".join(missing))
            return None
        return R2Store(**values)
    if config.backend == "local":
        folder = env("root_env")
        return LocalStore(Path(folder)) if folder else None
    return None


def pull_all(root: Path, store: MediaStore, config: PrivateMediaConfig) -> list[str]:
    done = []
    for folder in config.folders:
        if folder.pull:
            store.pull(folder.remote, root / folder.local)
            done.append(folder.local)
    return done


def push_all(root: Path, store: MediaStore, config: PrivateMediaConfig) -> list[str]:
    done = []
    for folder in config.folders:
        if folder.push and (root / folder.local).is_dir():
            store.push(root / folder.local, folder.remote, folder.exclude)
            done.append(folder.local)
    return done
