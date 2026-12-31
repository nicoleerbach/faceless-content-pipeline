from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from faceless_pipeline.shared_kernel.errors import InvariantViolation
from faceless_pipeline.shared_kernel.identity import PlatformId


@dataclass(frozen=True, slots=True)
class PublicationPlan:
    platform_id: PlatformId
    video_path: Path
    title: str
    description: str
    tags: tuple[str, ...]
    privacy: str
    made_for_kids: bool
    category_id: str | None
    dry_run: bool
    contains_synthetic_media: bool = False
    held_for_review: bool = False

    def ensure_ready(self) -> None:
        if not self.video_path.exists():
            raise InvariantViolation(f"Video is missing: {self.video_path}")
        if not self.title.strip():
            raise InvariantViolation("Publication title cannot be empty")


@dataclass(frozen=True, slots=True)
class UploadReceipt:
    platform_id: PlatformId
    status: str
    remote_id: str | None
    url: str | None
    dry_run: bool
    detail: str = ""


@dataclass
class DistributionBatch:
    receipts: list[UploadReceipt] = field(default_factory=list)
