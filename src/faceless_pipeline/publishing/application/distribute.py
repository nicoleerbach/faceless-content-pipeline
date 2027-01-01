from __future__ import annotations

import json
from pathlib import Path

from faceless_pipeline.config.schemas import PlatformAccountConfig, PlatformSpec
from faceless_pipeline.publishing.application.acl import plan_from_cut
from faceless_pipeline.publishing.domain.model import UploadReceipt
from faceless_pipeline.publishing.domain.ports import ChannelPublisher
from faceless_pipeline.shared_kernel.identity import PlatformId


class DistributeCuts:
    def __init__(self, publishers: dict[str, ChannelPublisher]) -> None:
        self.publishers = publishers

    def execute(
        self,
        *,
        platforms: list[str],
        cuts: dict[str, Path],
        scripts: dict[str, dict],
        accounts: dict[str, PlatformAccountConfig],
        specs: dict[str, PlatformSpec],
        dry_run: bool,
        destination: Path,
        contains_synthetic_media: bool = False,
        review_mode: bool = False,
    ) -> list[UploadReceipt]:
        receipts: list[UploadReceipt] = []
        for platform_id in platforms:
            account = accounts[platform_id]
            publisher = self.publishers.get(platform_id)
            if publisher is None:
                receipts.append(
                    UploadReceipt(
                        platform_id=PlatformId(platform_id),
                        status="skipped",
                        remote_id=None,
                        url=None,
                        dry_run=dry_run,
                        detail="No publisher adapter is registered for this platform yet.",
                    )
                )
                continue
            if not account.enabled and not dry_run:
                receipts.append(
                    UploadReceipt(
                        platform_id=PlatformId(platform_id),
                        status="skipped",
                        remote_id=None,
                        url=None,
                        dry_run=False,
                        detail="Platform account is disabled in configs/platforms.yaml.",
                    )
                )
                continue
            plan = plan_from_cut(
                platform_id=platform_id,
                video_path=cuts[platform_id],
                script_payload=scripts[platform_id],
                account=account,
                spec=specs[platform_id],
                dry_run=dry_run or not account.enabled,
                contains_synthetic_media=contains_synthetic_media,
                held_for_review=review_mode,
            )
            plan.ensure_ready()
            receipt = publisher.publish(plan)
            if review_mode and receipt.status in {"published", "dry_run"}:
                receipt = UploadReceipt(
                    platform_id=receipt.platform_id,
                    status="held_for_review",
                    remote_id=receipt.remote_id,
                    url=receipt.url,
                    dry_run=receipt.dry_run,
                    detail="Uploaded private and waiting for approval before it can go public.",
                )
            receipts.append(receipt)

        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = [
            {
                "platform": receipt.platform_id.value,
                "status": receipt.status,
                "remote_id": receipt.remote_id,
                "url": receipt.url,
                "dry_run": receipt.dry_run,
                "detail": receipt.detail,
                "contains_synthetic_media": contains_synthetic_media,
            }
            for receipt in receipts
        ]
        destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return receipts
