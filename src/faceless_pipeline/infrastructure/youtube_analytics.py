from __future__ import annotations

import os

import httpx

from faceless_pipeline.evaluation.domain.model import PublishedMetrics
from faceless_pipeline.infrastructure.youtube import _refresh_access_token

METRICS = (
    "views,averageViewDuration,averageViewPercentage,likes,subscribersGained"
)


class YoutubeAnalyticsReader:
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

    def fetch(self, *, video_id: str, window: str) -> PublishedMetrics:
        if not all(os.getenv(name, "").strip() for name in (self.client_id_env, self.refresh_token_env)):
            return PublishedMetrics(
                video_id=video_id,
                window=window,
                status="skipped",
                detail="YouTube credentials are missing.",
            )
        try:
            token = _refresh_access_token(
                client_id_env=self.client_id_env,
                client_secret_env=self.client_secret_env,
                refresh_token_env=self.refresh_token_env,
            )
            response = httpx.get(
                "https://youtubeanalytics.googleapis.com/v2/reports",
                params={
                    "ids": "channel==MINE",
                    "metrics": METRICS,
                    "filters": f"video=={video_id}",
                    "startDate": "2005-01-01",
                    "endDate": "2099-01-01",
                },
                headers={"Authorization": f"Bearer {token}"},
                timeout=30.0,
            )
            if response.status_code in {401, 403}:
                return PublishedMetrics(
                    video_id=video_id,
                    window=window,
                    status="skipped_missing_scope",
                    detail="YouTube Analytics scope is missing or not approved.",
                )
            response.raise_for_status()
            rows = response.json().get("rows") or []
            if not rows:
                return PublishedMetrics(video_id=video_id, window=window, status="empty", detail="No analytics rows.")
            values = rows[0]
            return PublishedMetrics(
                video_id=video_id,
                window=window,
                views=_num(values, 0),
                average_view_duration_sec=_num(values, 1),
                average_view_percentage=_num(values, 2),
                likes=_num(values, 3),
                subscribers_gained=_num(values, 4),
                swipe_away_rate=None,
                detail="Swipe-away rate is not exposed by this Analytics report.",
            )
        except Exception as exc:  # noqa: BLE001 - degrade instead of failing the scheduled eval
            return PublishedMetrics(
                video_id=video_id,
                window=window,
                status="skipped",
                detail=f"Analytics request failed: {exc.__class__.__name__}",
            )


def _num(values: list, index: int) -> float | None:
    if index >= len(values) or values[index] is None:
        return None
    return float(values[index])
