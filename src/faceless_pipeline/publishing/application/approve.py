from __future__ import annotations

from faceless_pipeline.publishing.domain.model import UploadReceipt
from faceless_pipeline.publishing.domain.ports import ChannelPublisher
from faceless_pipeline.shared_kernel.errors import InvariantViolation


class ApprovePublication:
    def __init__(self, publishers: dict[str, ChannelPublisher]) -> None:
        self.publishers = publishers

    def execute(self, *, platform_id: str, video_id: str) -> UploadReceipt:
        if not video_id.strip():
            raise InvariantViolation("Approval needs a video id")
        publisher = self.publishers.get(platform_id)
        if publisher is None:
            raise InvariantViolation(f"No publisher is registered for {platform_id}")
        return publisher.set_privacy(video_id.strip(), "public")
