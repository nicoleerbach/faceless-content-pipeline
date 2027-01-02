from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from faceless_pipeline.config.schemas import PlatformAccountConfig, PlatformSpec
from faceless_pipeline.publishing.application.acl import plan_from_cut
from faceless_pipeline.publishing.domain.model import EligibilityDecision, PublicationPlan, UploadReceipt
from faceless_pipeline.publishing.domain.ports import ChannelPublisher
from faceless_pipeline.shared_kernel.errors import (
    ExternalOperationBlocked,
    PublishIncomplete,
    PublishSafetyCheckFailed,
    RunPaused,
)
from faceless_pipeline.shared_kernel.identity import PlatformId
from faceless_pipeline.shared_kernel.safe_errors import safe_detail, scrub_text

# Nothing is left to do for a destination with one of these.
FINISHED = {"published", "held_for_review", "dry_run", "skipped"}


def _send_once(send: Callable[[], UploadReceipt], label: str) -> UploadReceipt:
    return send()


class DistributeCuts:
    """Publishes each destination on its own evidence. What happens to one never decides another."""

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
        decide: Callable[[PublicationPlan], EligibilityDecision],
        synthetic_media: dict[str, bool] | None = None,
        unavailable: dict[str, str] | None = None,
        review_mode: bool = False,
        uploaded: Callable[[str], dict[str, Any] | None] | None = None,
        attempt: Callable[[Callable[[], UploadReceipt], str], UploadReceipt] = _send_once,
    ) -> list[UploadReceipt]:
        """`uploaded` gives the journal's record of a destination's finished upload.

        Decisions and receipts are saved after each destination, so an interruption loses none.
        Raises once every destination had its turn, if any of them is unfinished.
        """
        decisions_path = destination.with_name("eligibility.json")
        decisions = _rows(decisions_path)
        rows = _rows(destination)
        receipts: list[UploadReceipt] = []
        errors: list[Exception] = []
        for platform_id in platforms:
            plan, sent = None, None
            # A historical receipt can be recovered without a local cut. It never authorizes a send.
            record = uploaded(platform_id) if uploaded else None
            row = rows.get(platform_id) or {}
            missing = bool(unavailable and platform_id in unavailable) or (
                platform_id not in cuts or not cuts[platform_id].is_file() or platform_id not in scripts
            )
            if (
                missing and record and row.get("status") in FINISHED and not row.get("dry_run")
                and row.get("remote_id") and row["remote_id"] == record.get("video_id")
                and all(row.get(key) == record[key] for key in ("account", "video_sha256", "metadata_sha256")
                        if key in record)
            ):
                receipts.append(UploadReceipt(
                    PlatformId(platform_id), row["status"], row["remote_id"],
                    row.get("url"), False, row.get("detail", ""),
                ))
                continue
            if missing:
                reason = (unavailable or {}).get(platform_id, "its production artifacts are missing")

                errors.append(RunPaused(reason))
                receipt = _unfinished(platform_id, RunPaused(reason), record, dry_run)
                decisions[platform_id] = {"platform": platform_id, "eligible": False, "reasons": [reason]}
                rows[platform_id] = _receipt_row(receipt, None, None)
                receipts.append(receipt)
                _write(decisions_path, platforms, decisions)
                _write(destination, platforms, rows)
                continue
            try:
                plan = plan_from_cut(
                    platform_id=platform_id,
                    video_path=cuts[platform_id],
                    script_payload=scripts[platform_id],
                    account=accounts[platform_id],
                    spec=specs[platform_id],
                    dry_run=dry_run,
                    contains_synthetic_media=(synthetic_media or {}).get(platform_id, False),
                    held_for_review=review_mode,
                )
                if record is not None:
                    receipt = self._finished(plan, record, rows.get(platform_id), attempt)
                else:
                    skipped = self._skipped(platform_id, accounts[platform_id], dry_run)
                    decision = EligibilityDecision(plan, (skipped.detail,)) if skipped else decide(plan)
                    decisions[platform_id] = _decision_row(decision)
                    _write(decisions_path, platforms, decisions)
                    if skipped:
                        receipt = skipped
                    elif not decision.eligible:
                        raise RunPaused("Not eligible: " + "; ".join(decision.reasons))
                    else:
                        receipt = self._publish(plan, attempt)
                        if uploaded and not receipt.dry_run:
                            _require_recorded(receipt, uploaded(platform_id))
            except Exception as exc:  # noqa: BLE001 - one destination's failure may not stop or clear another
                errors.append(exc)
                sent = uploaded(platform_id) if uploaded else None
                receipt = _unfinished(platform_id, exc, sent, dry_run)
            receipts.append(receipt)
            earlier = rows.get(platform_id) or {}
            if not (receipt.remote_id and _is_receipt_of(earlier, plan, receipt)):
                rows[platform_id] = _receipt_row(receipt, plan, sent)
            _write(destination, platforms, rows)
        if errors:
            if len(platforms) == 1:
                raise errors[0]
            raise PublishIncomplete(
                "Not every destination is published: "
                + "; ".join(
                    f"{item.platform_id.value} {item.status} ({item.detail})"
                    for item in receipts
                    if item.status not in FINISHED
                )
            )
        return receipts

    def _skipped(self, platform_id: str, account: PlatformAccountConfig, dry_run: bool) -> UploadReceipt | None:
        if self.publishers.get(platform_id) is None:
            detail = "No publisher adapter is registered for this platform yet."
        elif not account.enabled and not dry_run:
            detail = "Platform account is disabled in configs/platforms.yaml."
        else:
            return None
        return UploadReceipt(PlatformId(platform_id), "skipped", None, None, dry_run, detail)

    def _publish(
        self, plan: PublicationPlan, attempt: Callable[[Callable[[], UploadReceipt], str], UploadReceipt]
    ) -> UploadReceipt:
        plan.ensure_ready()
        platform_id = plan.platform_id.value
        publisher = self.publishers[platform_id]
        receipt = attempt(lambda: publisher.publish(plan), f"publish {platform_id}")
        if receipt.platform_id != plan.platform_id:
            raise PublishSafetyCheckFailed(f"The publisher answered for {receipt.platform_id.value}")
        return _held(receipt) if plan.held_for_review else receipt

    def _finished(
        self,
        plan: PublicationPlan,
        record: dict[str, Any],
        row: dict[str, Any] | None,
        attempt: Callable[[Callable[[], UploadReceipt], str], UploadReceipt],
    ) -> UploadReceipt:
        """The video is up. Only its receipt may be missing, so nothing decides about it again."""
        changed = plan.differs_from(record)
        if changed:
            raise ExternalOperationBlocked(
                f"This run already uploaded {record.get('video_id')} with a different {' and '.join(changed)}. "
                "It is not posted again."
            )
        video_id = str(record.get("video_id") or "")
        if row and row.get("status") in FINISHED and row.get("remote_id") == video_id and not row.get("dry_run"):
            if not plan.differs_from(row):
                return UploadReceipt(
                    plan.platform_id, row["status"], video_id, row.get("url"), False, str(row.get("detail") or "")
                )
        if self.publishers.get(plan.platform_id.value) is not None:
            receipt = self._publish(plan, attempt)
            if not receipt.dry_run:
                _require_recorded(receipt, record)
                return receipt
        detail = "Uploaded earlier. Not checked again, because no live publisher is set up."
        receipt = UploadReceipt(plan.platform_id, "published", video_id, None, False, detail)
        return _held(receipt) if plan.held_for_review else receipt


def _held(receipt: UploadReceipt) -> UploadReceipt:
    if receipt.status not in {"published", "dry_run"}:
        return receipt
    return UploadReceipt(
        platform_id=receipt.platform_id,
        status="held_for_review",
        remote_id=receipt.remote_id,
        url=receipt.url,
        dry_run=receipt.dry_run,
        detail=(
            f"Nothing was uploaded. {receipt.detail}".strip()
            if receipt.dry_run
            else "Uploaded private and waiting for approval before it can go public."
        ),
    )


def _require_recorded(receipt: UploadReceipt, record: dict[str, Any] | None) -> None:
    if record is None or record.get("video_id") != receipt.remote_id:
        raise PublishSafetyCheckFailed(
            f"The receipt names video {receipt.remote_id}, which is not the upload this run recorded"
        )


def _unfinished(
    platform_id: str, exc: Exception, record: dict[str, Any] | None, dry_run: bool
) -> UploadReceipt:
    """Names what is known. A video that is up keeps its id, also when a later check failed."""
    if record is not None:
        status = "uploaded_unconfirmed"
    elif isinstance(exc, RunPaused):
        status = "blocked"
    elif isinstance(exc, ExternalOperationBlocked):
        status = "unclear"
    else:
        status = "failed"
    return UploadReceipt(
        platform_id=PlatformId(platform_id),
        status=status,
        remote_id=str(record.get("video_id") or "") or None if record else None,
        url=None,
        dry_run=dry_run,
        detail=safe_detail(exc),
    )


def _is_receipt_of(row: dict[str, Any], plan: PublicationPlan | None, receipt: UploadReceipt) -> bool:
    return (
        plan is not None
        and (row.get("remote_id"), row.get("status"), row.get("dry_run"))
        == (receipt.remote_id, receipt.status, receipt.dry_run)
        and not plan.differs_from(row)
        and "video_sha256" in row
    )


def _receipt_row(
    receipt: UploadReceipt, plan: PublicationPlan | None, sent: dict[str, Any] | None
) -> dict[str, Any]:
    """`sent` is given when an upload could not be confirmed. Then the row says what was sent, not what is planned."""
    identity = plan.identity() if plan else {}
    if sent is not None:
        identity = {name: sent.get(name) for name in ("account", "video_sha256", "metadata_sha256")}
    return {
        **identity,
        "platform": receipt.platform_id.value,
        "status": receipt.status,
        "remote_id": receipt.remote_id,
        "url": receipt.url,
        "dry_run": receipt.dry_run,
        "detail": scrub_text(receipt.detail),
        "contains_synthetic_media": plan.contains_synthetic_media if plan else None,
        "privacy": sent.get("privacy") if sent is not None else plan.privacy if plan else None,
    }


def _decision_row(decision: EligibilityDecision) -> dict[str, Any]:
    return {
        **decision.publication.identity(),
        "privacy": decision.publication.privacy,
        "eligible": decision.eligible,
        "reasons": list(decision.reasons),
    }


def _rows(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        return {str(row["platform"]): row for row in json.loads(path.read_text(encoding="utf-8")) if "platform" in row}
    except (ValueError, TypeError) as exc:
        raise ExternalOperationBlocked(
            f"{path.name} is damaged, so what this run has posted is unknown. Repair it first."
        ) from exc


def _write(path: Path, platforms: list[str], rows: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps([rows[name] for name in platforms if name in rows], indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)
