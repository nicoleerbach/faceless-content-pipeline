"""Shared kernel: identifiers and values used across bounded contexts."""

from faceless_pipeline.shared_kernel.cost_mode import CostMode
from faceless_pipeline.shared_kernel.errors import DomainError, InvariantViolation
from faceless_pipeline.shared_kernel.identity import (
    NicheId,
    PlatformId,
    RunId,
    StyleId,
    TopicId,
    VoiceId,
)
from faceless_pipeline.shared_kernel.media import AspectRatio, Duration, FrameSize

__all__ = [
    "AspectRatio",
    "CostMode",
    "DomainError",
    "Duration",
    "FrameSize",
    "InvariantViolation",
    "NicheId",
    "PlatformId",
    "RunId",
    "StyleId",
    "TopicId",
    "VoiceId",
]
