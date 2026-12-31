from __future__ import annotations

from pathlib import Path
from typing import Protocol

from faceless_pipeline.publishing.domain.model import PublicationPlan, UploadReceipt


class ChannelPublisher(Protocol):
    platform_id: str

    def publish(self, plan: PublicationPlan) -> UploadReceipt:
        ...

    def set_privacy(self, video_id: str, privacy: str) -> UploadReceipt:
        ...


class ReceiptStore(Protocol):
    def save(self, receipts: list[UploadReceipt], destination: Path) -> Path:
        ...
