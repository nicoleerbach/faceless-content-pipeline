from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from faceless_pipeline.shared_kernel.errors import InvariantViolation
from faceless_pipeline.shared_kernel.identity import PlatformId

UPLOAD_SUFFIX = "_upload"
# Existing journals use this name, so it stays.
EARLIER_NAMES = {"youtube_shorts": "youtube_upload"}


def upload_provider(platform_id: str) -> str:
    """The journal name of one destination's upload. No two destinations share one."""
    return EARLIER_NAMES.get(platform_id, f"{platform_id}{UPLOAD_SUFFIX}")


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
    # Which configured account this is for, and the handle the sign-in must belong to.
    account: str = ""
    account_handle: str = ""
    video_sha256: str = ""

    def ensure_ready(self) -> None:
        if not self.video_path.exists():
            raise InvariantViolation(f"Video is missing: {self.video_path}")
        if not self.title.strip():
            raise InvariantViolation("Publication title cannot be empty")

    @property
    def metadata_sha256(self) -> str:
        """What viewers and the platform are told. Privacy is a release rule and is checked on its own."""
        shown = [
            self.title,
            self.description,
            list(self.tags),
            self.made_for_kids,
            self.category_id,
            self.contains_synthetic_media,
        ]
        return hashlib.sha256(json.dumps(shown).encode("utf-8")).hexdigest()

    def identity(self) -> dict[str, str]:
        """What a check, a decision, an upload and a receipt must all agree on."""
        return {
            "platform": self.platform_id.value,
            "account": self.account,
            "video_sha256": self.video_sha256,
            "metadata_sha256": self.metadata_sha256,
        }

    def differs_from(self, recorded: Mapping[str, Any]) -> list[str]:
        """The parts of a recorded identity that are not this publication's. Older records have fewer parts."""
        return [name for name, value in self.identity().items() if name in recorded and recorded[name] != value]


@dataclass(frozen=True, slots=True)
class EligibilityDecision:
    """Whether one destination's publication may go out now. It says nothing about any other destination."""

    publication: PublicationPlan
    reasons: tuple[str, ...] = ()
    # True when its evidence is missing, stale or failed, so the checks have to be made again first.
    recheck: bool = False

    @property
    def eligible(self) -> bool:
        return not self.reasons


@dataclass(frozen=True, slots=True)
class UploadReceipt:
    platform_id: PlatformId
    status: str
    remote_id: str | None
    url: str | None
    dry_run: bool
    detail: str = ""
