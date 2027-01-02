"""Anti-corruption: production cuts and script copy become publication plans."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from faceless_pipeline.config.schemas import PlatformAccountConfig
from faceless_pipeline.publishing.domain.model import PublicationPlan
from faceless_pipeline.shared_kernel.identity import PlatformId


class PublicationFormat(Protocol):
    @property
    def hashtag_limit(self) -> int: ...

    @property
    def title_max_chars(self) -> int: ...

    @property
    def description_max_chars(self) -> int: ...


@dataclass(frozen=True)
class PublicationFormatLimits:
    hashtag_limit: int
    title_max_chars: int
    description_max_chars: int


def plan_from_cut(
    *,
    platform_id: str,
    video_path: Path,
    script_payload: dict,
    account: PlatformAccountConfig,
    spec: PublicationFormat,
    dry_run: bool,
    contains_synthetic_media: bool = False,
    held_for_review: bool = False,
) -> PublicationPlan:
    hashtags = list(account.hashtags) + list(script_payload.get("hashtags") or [])
    hashtags = hashtags[: spec.hashtag_limit]
    tag_text = " ".join(f"#{tag.lstrip('#')}" for tag in hashtags)
    title = account.title_template.format(topic_title=script_payload.get("title", "Untitled"))
    title = title[: spec.title_max_chars]
    description = account.description_template.format(
        hook=script_payload.get("hook", ""),
        cta=script_payload.get("cta", ""),
        hashtags=tag_text,
        channel_name=account.channel_name,
        channel_handle=account.channel_handle,
    )[: spec.description_max_chars]
    return PublicationPlan(
        platform_id=PlatformId(platform_id),
        video_path=video_path,
        title=title,
        description=description,
        tags=tuple(hashtags),
        privacy="private" if held_for_review else account.privacy,
        made_for_kids=account.made_for_kids,
        category_id=account.category_id,
        dry_run=dry_run,
        contains_synthetic_media=contains_synthetic_media,
        held_for_review=held_for_review,
        account=f"{account.publisher}:{account.channel_label}:{account.channel_handle}",
        account_handle=account.channel_handle,
        # Empty when the file is missing, which ensure_ready reports.
        video_sha256=hashlib.sha256(video_path.read_bytes()).hexdigest() if video_path.is_file() else "",
    )
