"""The one way an adapter sends a video, so each destination of a run gets at most one."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import TypeVar

import httpx

from faceless_pipeline.infrastructure.operation_journal import OperationJournal, was_refused
from faceless_pipeline.publishing.domain.model import PublicationPlan, upload_provider
from faceless_pipeline.shared_kernel.errors import ExternalOperationBlocked, PublishSafetyCheckFailed

Session = TypeVar("Session")


def upload_once(
    journal: OperationJournal,
    plan: PublicationPlan,
    *,
    account_id: str,
    prepare: Callable[[], Session],
    send: Callable[[bytes, Session], str],
) -> str:
    """Returns the id of the video. A repeat returns the same id, and anything different is refused.

    `prepare` may be repeated and must not create a video. `account_id` is the account that the
    platform says is signed in.
    """
    video = plan.video_path.read_bytes()
    digest = hashlib.sha256(video).hexdigest()
    sent = {**plan.identity(), "video_sha256": digest, "account_id": account_id, "privacy": plan.privacy}
    journal.begin_attempt("upload")
    operation = journal.operation(upload_provider(plan.platform_id.value), {})
    if operation.result:
        # Older records have only the cut. Privacy may be changed by a person afterwards.
        recorded = operation.result
        changed = [name for name in sent if name != "privacy" and name in recorded and recorded[name] != sent[name]]
        if "video_sha256" in changed:
            raise ExternalOperationBlocked(
                f"This run already uploaded a different cut as {recorded['video_id']}. "
                "Start a new run to post another one."
            )
        if changed:
            raise ExternalOperationBlocked(
                f"This run already uploaded {recorded['video_id']} with a different {' and '.join(changed)}. "
                "It is not posted again."
            )
        return recorded["video_id"]
    if plan.video_sha256 and plan.video_sha256 != digest:
        raise PublishSafetyCheckFailed("Upload stopped before sending: the cut changed after it was approved.")
    session = prepare()
    operation.start(0.0)
    try:
        video_id = send(video, session)
        if not isinstance(video_id, str) or not video_id:
            raise ValueError("no video id")
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError) as exc:
        if was_refused(exc):
            operation.fail(0.0)
            raise
        raise operation.unclear() from None
    operation.complete(0.0, {"video_id": video_id, **sent})
    return video_id
