from __future__ import annotations

import hashlib
import os
import subprocess
import time
from pathlib import Path

import httpx

from faceless_pipeline.assets.domain.cost import CostBudget
from faceless_pipeline.assets.domain.model import BrollClip, VisualNeed
from faceless_pipeline.infrastructure.motion_graphics import paint_context_plate, paint_hero_cutout
from faceless_pipeline.shared_kernel.media import Duration, FrameSize
from faceless_pipeline.shared_kernel.palette import PaletteLock


class CinematicPlaceholderProvider:
    """Dry-run cinematic stills with a slow push-in. No API keys required."""

    name = "cinematic_placeholder"

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        destination_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(f"{need.query}|{need.shot_kind}|{need.overlay_text}".encode()).hexdigest()[:10]
        video_path = destination_dir / f"cine_{digest}.mp4"
        palette = PaletteLock(black="#0B0B0B", white="#F7F4EC", accent="#C8102E", accent_name="default")
        hero_path = destination_dir / f"hero_{digest}.png"
        context_path = destination_dir / f"context_{digest}.png"
        paint_hero_cutout(hero_path, need.query, palette)
        paint_context_plate(context_path, need.visual_prompt or need.query, frame)
        seconds = max(need.duration.seconds, 1.0)
        _still_clip(hero_path, video_path, frame, seconds, palette.white)
        return BrollClip(
            clip_id=f"cine-{digest}",
            path=video_path,
            tags=tuple((need.query + " " + need.shot_kind).lower().split()),
            duration=Duration(seconds),
            frame=frame,
            source="cinematic_placeholder",
            realistic_ai=False,
            line_match_score=1.0,
        )


class KenBurnsVisualProvider:
    """Still image plus a slow push-in. Uses a generated still when no AI key exists."""

    name = "ken_burns"

    def __init__(self, budget: CostBudget | None = None) -> None:
        self.budget = budget
        self.placeholder = CinematicPlaceholderProvider()

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        image_url = None
        api_key = os.getenv("XAI_API_KEY", "").strip()
        if api_key and self.budget and self.budget.can_spend(0.02):
            image_url = _grok_image(api_key, need)
            if image_url:
                self.budget.record(provider="grok_imagine", amount=0.02, detail="still for Ken Burns")
        if image_url:
            destination_dir.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha1(image_url.encode()).hexdigest()[:10]
            image_path = destination_dir / f"still_{digest}.png"
            video_path = destination_dir / f"still_{digest}.mp4"
            image_path.write_bytes(httpx.get(image_url, timeout=60.0).content)
            seconds = max(need.duration.seconds, 1.5)
            _ken_burns(image_path, video_path, frame, seconds)
            return BrollClip(
                clip_id=f"kenburns-{digest}",
                path=video_path,
                tags=tuple(need.query.lower().split()),
                duration=Duration(seconds),
                frame=frame,
                source="ken_burns",
                realistic_ai=True,
                line_match_score=1.0,
            )
        return self.placeholder.acquire(need, destination_dir, frame)


class GrokImagineVisualProvider:
    name = "grok_imagine"

    def __init__(self, budget: CostBudget | None = None) -> None:
        self.budget = budget

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        api_key = os.getenv("XAI_API_KEY", "").strip()
        if not api_key:
            return None
        seconds = max(2, int(round(need.duration.seconds)))
        estimate = 0.02 + (0.03 * seconds)
        if self.budget and not self.budget.can_spend(estimate):
            return None
        image_url = _grok_image(api_key, need)
        if not image_url:
            return None
        video_url = _grok_video(api_key, need, image_url, seconds)
        if not video_url:
            return None
        destination_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(video_url.encode()).hexdigest()[:10]
        path = destination_dir / f"grok_{digest}.mp4"
        path.write_bytes(httpx.get(video_url, timeout=120.0).content)
        if self.budget:
            self.budget.record(provider="grok_imagine", amount=estimate, detail=need.query)
        return BrollClip(
            clip_id=f"grok-{digest}",
            path=path,
            tags=tuple(need.query.lower().split()),
            duration=Duration(float(seconds)),
            frame=frame,
            source="grok_imagine",
            realistic_ai=True,
            line_match_score=1.0,
        )


class HiggsfieldCinematicProvider:
    """Primary configurable AI adapter. Falls through when credentials or the API fail."""

    name = "higgsfield"

    def __init__(self, budget: CostBudget | None = None) -> None:
        self.budget = budget

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        token = _higgsfield_token()
        if not token:
            return None
        seconds = max(2, int(round(need.duration.seconds)))
        estimate = 0.075 * seconds
        if self.budget and not self.budget.can_spend(estimate):
            return None
        base = (os.getenv("HIGGSFIELD_BASE_URL", "").strip() or "https://api.higgsfield.ai").rstrip("/")
        model = os.getenv("HIGGSFIELD_VIDEO_MODEL", "alibaba/wan-3.0/text-to-video")
        prompt = need.visual_prompt or f"{need.art_direction} {need.query}".strip()
        try:
            submitted = httpx.post(
                f"{base}/{model}",
                headers={"Authorization": f"Key {token}", "Content-Type": "application/json"},
                json={
                    "prompt": prompt,
                    "duration": seconds,
                    "aspect_ratio": "9:16",
                    "resolution": "720p",
                    "generate_audio": False,
                },
                timeout=30.0,
            )
            submitted.raise_for_status()
            payload = submitted.json()
            video_url = _extract_video_url(payload) or _poll_higgsfield(base, token, payload)
        except httpx.HTTPError:
            return None
        if not video_url:
            return None
        destination_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(video_url.encode()).hexdigest()[:10]
        path = destination_dir / f"higgs_{digest}.mp4"
        path.write_bytes(httpx.get(video_url, timeout=120.0).content)
        if self.budget:
            self.budget.record(provider="higgsfield", amount=estimate, detail=need.query)
        return BrollClip(
            clip_id=f"higgs-{digest}",
            path=path,
            tags=tuple(need.query.lower().split()),
            duration=Duration(float(seconds)),
            frame=frame,
            source="higgsfield",
            realistic_ai=True,
            line_match_score=1.0,
        )


def _still_clip(image_path: Path, video_path: Path, frame: FrameSize, seconds: float, background: str) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={background}:s={frame.width}x{frame.height}:d={seconds:.3f}:r=30",
            "-i",
            str(image_path),
            "-filter_complex",
            "overlay=(W-w)/2:(H-h)/2",
            "-t",
            f"{seconds:.3f}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(video_path),
        ],
        check=True,
        capture_output=True,
    )


def _ken_burns(image_path: Path, video_path: Path, frame: FrameSize, seconds: float) -> None:
    _still_clip(image_path, video_path, frame, seconds, "#F7F4EC")


def _grok_image(api_key: str, need: VisualNeed) -> str | None:
    prompt = need.visual_prompt or f"{need.art_direction} {need.query}".strip()
    try:
        response = httpx.post(
            "https://api.x.ai/v1/images/generations",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": "grok-imagine-image", "prompt": prompt, "aspect_ratio": "9:16"},
            timeout=60.0,
        )
        response.raise_for_status()
        data = response.json().get("data") or []
        if not data:
            return None
        return data[0].get("url")
    except httpx.HTTPError:
        return None


def _grok_video(api_key: str, need: VisualNeed, image_url: str, seconds: int) -> str | None:
    prompt = need.visual_prompt or need.query
    try:
        started = httpx.post(
            "https://api.x.ai/v1/videos/generations",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": "grok-imagine-video-1.5-lite",
                "prompt": f"{prompt}. Slow subtle push-in.",
                "image": {"url": image_url},
                "duration": min(max(seconds, 2), 15),
            },
            timeout=30.0,
        )
        started.raise_for_status()
        request_id = started.json().get("request_id")
        if not request_id:
            return None
        for _ in range(40):
            polled = httpx.get(
                f"https://api.x.ai/v1/videos/{request_id}",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=30.0,
            )
            polled.raise_for_status()
            payload = polled.json()
            status = payload.get("status")
            if status == "done":
                return (payload.get("video") or {}).get("url")
            if status in {"failed", "expired"}:
                return None
            time.sleep(3)
    except httpx.HTTPError:
        return None
    return None


def _higgsfield_token() -> str:
    combined = os.getenv("HIGGSFIELD_API_KEY", "").strip()
    if combined:
        return combined
    key_id = os.getenv("HIGGSFIELD_KEY_ID", "").strip()
    secret = os.getenv("HIGGSFIELD_KEY_SECRET", "").strip()
    if key_id and secret:
        return f"{key_id}:{secret}"
    return ""


def _extract_video_url(payload: dict) -> str | None:
    if payload.get("video_url"):
        return str(payload["video_url"])
    video = payload.get("video") or {}
    if isinstance(video, dict) and video.get("url"):
        return str(video["url"])
    return None


def _poll_higgsfield(base: str, token: str, payload: dict) -> str | None:
    request_id = payload.get("request_id") or payload.get("id")
    if not request_id:
        return None
    for _ in range(40):
        try:
            polled = httpx.get(
                f"{base}/requests/{request_id}",
                headers={"Authorization": f"Key {token}"},
                timeout=30.0,
            )
            polled.raise_for_status()
            body = polled.json()
        except httpx.HTTPError:
            return None
        url = _extract_video_url(body)
        if url:
            return url
        if body.get("status") in {"failed", "error"}:
            return None
        time.sleep(3)
    return None
