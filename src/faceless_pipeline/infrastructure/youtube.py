from __future__ import annotations

import json
import os
from pathlib import Path

import httpx

from faceless_pipeline.publishing.domain.model import PublicationPlan, UploadReceipt
from faceless_pipeline.shared_kernel.identity import PlatformId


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
    ) -> None:
        self.client_id_env = client_id_env
        self.client_secret_env = client_secret_env
        self.refresh_token_env = refresh_token_env

    def publish(self, plan: PublicationPlan) -> UploadReceipt:
        if plan.dry_run:
            return DryRunPublisher(self.platform_id).publish(plan)
        token = _refresh_access_token(
            client_id_env=self.client_id_env,
            client_secret_env=self.client_secret_env,
            refresh_token_env=self.refresh_token_env,
        )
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
        upload_url = init.headers["Location"]
        video_bytes = Path(plan.video_path).read_bytes()
        uploaded = httpx.put(
            upload_url,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4"},
            content=video_bytes,
            timeout=180.0,
        )
        uploaded.raise_for_status()
        video_id = uploaded.json()["id"]
        return UploadReceipt(
            platform_id=PlatformId(self.platform_id),
            status="published",
            remote_id=video_id,
            url=f"https://youtube.com/shorts/{video_id}",
            dry_run=False,
            detail="Uploaded through the YouTube Data API.",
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
