from __future__ import annotations

import json
import os

import httpx

from faceless_pipeline.infrastructure.operation_journal import OperationJournal
from faceless_pipeline.infrastructure.upload_once import upload_once
from faceless_pipeline.publishing.domain.model import PublicationPlan, UploadReceipt, upload_provider
from faceless_pipeline.shared_kernel.errors import PublishSafetyCheckFailed
from faceless_pipeline.shared_kernel.identity import PlatformId

YOUTUBE_API = "https://www.googleapis.com/youtube/v3"
UPLOAD = upload_provider("youtube_shorts")


class DryRunPublisher:
    def __init__(self, platform_id: str) -> None:
        self.platform_id = platform_id

    def publish(self, plan: PublicationPlan) -> UploadReceipt:
        return UploadReceipt(
            platform_id=PlatformId(self.platform_id),
            status="dry_run",
            remote_id=f"dry-{plan.video_path.stem}",
            url=None,
            dry_run=True,
            detail=(
                f"Skipped upload of {plan.video_path.name} titled '{plan.title}'. "
                f"containsSyntheticMedia={plan.contains_synthetic_media}."
            ),
        )

    def set_privacy(self, video_id: str, privacy: str) -> UploadReceipt:
        return UploadReceipt(
            platform_id=PlatformId(self.platform_id),
            status="dry_run",
            remote_id=video_id,
            url=None,
            dry_run=True,
            detail=f"Skipped privacy change to {privacy} for {video_id}.",
        )


class YoutubePublisher:
    platform_id = "youtube_shorts"

    def __init__(
        self,
        *,
        client_id_env: str = "YOUTUBE_CLIENT_ID",
        client_secret_env: str = "YOUTUBE_CLIENT_SECRET",
        refresh_token_env: str = "YOUTUBE_REFRESH_TOKEN",
        expected_handle: str = "",
        journal: OperationJournal | None = None,
    ) -> None:
        self.journal = journal or OperationJournal()
        self.client_id_env = client_id_env
        self.client_secret_env = client_secret_env
        self.refresh_token_env = refresh_token_env
        self.expected_handle = expected_handle

    def publish(self, plan: PublicationPlan) -> UploadReceipt:
        if plan.dry_run:
            return DryRunPublisher(self.platform_id).publish(plan)
        token = _refresh_access_token(
            client_id_env=self.client_id_env,
            client_secret_env=self.client_secret_env,
            refresh_token_env=self.refresh_token_env,
        )
        channel_id = self._check_channel(token, self._handle_for(plan))

        def send(video: bytes, upload_url: str) -> str:
            uploaded = httpx.put(
                upload_url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4"},
                content=video,
                timeout=180.0,
            )
            uploaded.raise_for_status()
            return uploaded.json()["id"]

        # Opening a session creates no video. Sending the file does.
        video_id = upload_once(
            self.journal, plan, account_id=channel_id, prepare=lambda: self._open_session(token, plan), send=send
        )
        self._check_uploaded(token, video_id, plan.privacy, channel_id)
        return UploadReceipt(
            platform_id=PlatformId(self.platform_id),
            status="published",
            remote_id=video_id,
            url=f"https://youtube.com/shorts/{video_id}",
            dry_run=False,
            detail="Uploaded through the YouTube Data API.",
        )

    def _handle_for(self, plan: PublicationPlan) -> str:
        """The handle the sign-in must have. The publication and this channel's setup may not disagree."""
        planned, expected = plan.account_handle, self.expected_handle
        if planned and expected and _normalize_handle(planned) != _normalize_handle(expected):
            raise PublishSafetyCheckFailed(
                f"Upload stopped before sending: the video is for {planned}, but the channel is now {expected}."
            )
        return planned or expected

    def _open_session(self, token: str, plan: PublicationPlan) -> str:
        metadata = {
            "snippet": {
                "title": plan.title,
                "description": plan.description,
                "tags": list(plan.tags),
                "categoryId": plan.category_id or "22",
            },
            "status": {
                "privacyStatus": plan.privacy,
                "selfDeclaredMadeForKids": plan.made_for_kids,
                "containsSyntheticMedia": plan.contains_synthetic_media,
            },
        }
        init = httpx.post(
            "https://www.googleapis.com/upload/youtube/v3/videos",
            params={"uploadType": "resumable", "part": "snippet,status"},
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Type": "video/mp4",
            },
            content=json.dumps(metadata),
            timeout=30.0,
        )
        init.raise_for_status()
        return init.headers["Location"]

    def _check_channel(self, token: str, expected_handle: str) -> str:
        """Before uploading, confirm the OAuth token belongs to exactly the expected channel."""
        response = httpx.get(
            f"{YOUTUBE_API}/channels",
            params={"part": "snippet", "mine": "true"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=30.0,
        )
        response.raise_for_status()
        channels = response.json().get("items") or []
        if len(channels) != 1:
            raise PublishSafetyCheckFailed(
                f"Upload stopped before sending: the YouTube sign-in reaches {len(channels)} channels, expected one."
            )
        channel = channels[0]
        if expected_handle:
            actual = str((channel.get("snippet") or {}).get("customUrl") or "")
            if _normalize_handle(actual) != _normalize_handle(expected_handle):
                raise PublishSafetyCheckFailed(
                    f"Upload stopped before sending: the YouTube sign-in is for {actual or 'an unnamed channel'}, "
                    f"not {expected_handle}."
                )
        return str(channel.get("id") or "")

    def _check_uploaded(self, token: str, video_id: str, privacy: str, channel_id: str) -> None:
        """After uploading, confirm YouTube holds the video on the right channel with the planned privacy."""
        response = httpx.get(
            f"{YOUTUBE_API}/videos",
            params={"part": "snippet,status", "id": video_id},
            headers={"Authorization": f"Bearer {token}"},
            timeout=30.0,
        )
        response.raise_for_status()
        items = response.json().get("items") or []
        if len(items) != 1:
            raise PublishSafetyCheckFailed(
                f"Uploaded video {video_id} could not be found afterwards. Check YouTube Studio before retrying."
            )
        actual_privacy = (items[0].get("status") or {}).get("privacyStatus")
        actual_channel = (items[0].get("snippet") or {}).get("channelId")
        if actual_privacy != privacy or (channel_id and actual_channel != channel_id):
            raise PublishSafetyCheckFailed(
                f"Uploaded video {video_id} is {actual_privacy} on channel {actual_channel}, "
                f"expected {privacy} on {channel_id}. Check YouTube Studio before retrying."
            )

    def set_privacy(self, video_id: str, privacy: str) -> UploadReceipt:
        token = _refresh_access_token(
            client_id_env=self.client_id_env,
            client_secret_env=self.client_secret_env,
            refresh_token_env=self.refresh_token_env,
        )
        response = httpx.put(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "status"},
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"id": video_id, "status": {"privacyStatus": privacy}},
            timeout=30.0,
        )
        response.raise_for_status()
        return UploadReceipt(
            platform_id=PlatformId(self.platform_id),
            status="published" if privacy == "public" else privacy,
            remote_id=video_id,
            url=f"https://youtube.com/shorts/{video_id}",
            dry_run=False,
            detail=f"Set YouTube privacy to {privacy}.",
        )


def _normalize_handle(handle: str) -> str:
    return handle.strip().lstrip("@").lower()


def youtube_secrets_present(
    client_id_env: str = "YOUTUBE_CLIENT_ID",
    client_secret_env: str = "YOUTUBE_CLIENT_SECRET",
    refresh_token_env: str = "YOUTUBE_REFRESH_TOKEN",
) -> bool:
    return all(os.getenv(name, "").strip() for name in (client_id_env, client_secret_env, refresh_token_env))


def _refresh_access_token(
    *,
    client_id_env: str,
    client_secret_env: str,
    refresh_token_env: str,
) -> str:
    response = httpx.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": os.environ[client_id_env],
            "client_secret": os.environ[client_secret_env],
            "refresh_token": os.environ[refresh_token_env],
            "grant_type": "refresh_token",
        },
        timeout=30.0,
    )
    response.raise_for_status()
    return response.json()["access_token"]
