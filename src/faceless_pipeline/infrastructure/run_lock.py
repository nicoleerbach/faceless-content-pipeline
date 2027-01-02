"""Keeps two processes from working on the same run at once."""

from __future__ import annotations

import fcntl
from pathlib import Path
from typing import IO

from faceless_pipeline.shared_kernel.errors import ResumeRefused


class RunLock:
    """The operating system frees the lock when the process ends, so a crash leaves none behind."""

    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self._file: IO[str] | None = None

    def acquire(self) -> None:
        if self._file is not None:
            return
        file = (self.run_dir / ".lock").open("a", encoding="utf-8")
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            file.close()
            raise ResumeRefused(f"Run {self.run_dir.name} is already being worked on") from None
        self._file = file

    def __enter__(self) -> RunLock:
        return self

    def __exit__(self, *_: object) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None
