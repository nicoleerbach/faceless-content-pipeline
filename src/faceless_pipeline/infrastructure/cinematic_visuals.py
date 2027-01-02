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
from faceless_pipeline.infrastructure.operation_journal import Operation, OperationJournal, was_refused
from faceless_pipeline.shared_kernel.media import Duration, FrameSize
from faceless_pipeline.shared_kernel.palette import PaletteLock

GROK_STILL_USD = 0.02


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

    def __init__(self, budget: CostBudget | None = None, journal: OperationJournal | None = None) -> None:
        self.budget = budget
        self.journal = journal or OperationJournal()
        self.placeholder = CinematicPlaceholderProvider()

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        api_key = os.getenv("XAI_API_KEY", "").strip()
        image_path = self._still(api_key, need, destination_dir) if api_key and self.budget else None
        if image_path is None:
            return self.placeholder.acquire(need, destination_dir, frame)
        video_path = image_path.with_suffix(".mp4")
        seconds = max(need.duration.seconds, 1.5)
        _ken_burns(image_path, video_path, frame, seconds)
        return BrollClip(
            clip_id=f"kenburns-{image_path.stem.removeprefix('still_')}",
            path=video_path,
            tags=tuple(need.query.lower().split()),
            duration=Duration(seconds),
            frame=frame,
            source="ken_burns",
            realistic_ai=True,
            line_match_score=1.0,
        )

    def _still(self, api_key: str, need: VisualNeed, destination_dir: Path) -> Path | None:
        operation = self.journal.operation("grok_still", {"prompt": _prompt(need)})
        if operation.result:
            path = destination_dir / f"still_{operation.result['digest']}.png"
            operation.restore(path)
            return path
        if not self.budget.can_spend(GROK_STILL_USD):
            return None
        operation.start(GROK_STILL_USD)
        image_url = _grok_image(api_key, need, operation, self.budget)
        if not image_url:
            return None
        digest = hashlib.sha1(image_url.encode()).hexdigest()[:10]
        path = _download(image_url, destination_dir / f"still_{digest}.png", operation)
        operation.complete(GROK_STILL_USD, {"digest": digest}, path)
        self.budget.record(provider="grok_imagine", amount=GROK_STILL_USD, detail="still for Ken Burns")
        return path


class GrokImagineVisualProvider:
    name = "grok_imagine"

    def __init__(self, budget: CostBudget | None = None, journal: OperationJournal | None = None) -> None:
        self.budget = budget
        self.journal = journal or OperationJournal()

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        api_key = os.getenv("XAI_API_KEY", "").strip()
        if not api_key:
            return None
        seconds = max(2, int(round(need.duration.seconds)))
        estimate = GROK_STILL_USD + (0.03 * seconds)
        operation = self.journal.operation("grok_imagine", {"prompt": _prompt(need), "seconds": seconds})
        if operation.result:
            digest = operation.result["digest"]
            path = destination_dir / f"grok_{digest}.mp4"
            operation.restore(path)
        else:
            if self.budget and not self.budget.can_spend(estimate):
                return None
            operation.start(estimate)
            image_url = _grok_image(api_key, need, operation, self.budget)
            if not image_url:
                return None
            video_url = _grok_video(api_key, need, image_url, seconds, operation, self.budget, estimate)
            if not video_url:
                return None
            digest = hashlib.sha1(video_url.encode()).hexdigest()[:10]
            path = _download(video_url, destination_dir / f"grok_{digest}.mp4", operation)
            operation.complete(estimate, {"digest": digest}, path)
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


def higgsfield_video_model() -> str:
    return os.getenv("HIGGSFIELD_VIDEO_MODEL", "alibaba/wan-3.0/text-to-video")


def higgsfield_address() -> str:
    return os.getenv("HIGGSFIELD_BASE_URL", "https://api.higgsfield.ai").rstrip("/")


class HiggsfieldCinematicProvider:
    """Primary configurable AI adapter. Falls through when credentials or the API fail."""

    name = "higgsfield"

    def __init__(self, budget: CostBudget | None = None, journal: OperationJournal | None = None) -> None:
        self.budget = budget
        self.journal = journal or OperationJournal()
        # A resumed run sets the model it was planned with.
        self.model = higgsfield_video_model()

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        token = higgsfield_token()
        if not token:
            return None
        seconds = max(2, int(round(need.duration.seconds)))
        estimate = 0.075 * seconds
        prompt = _prompt(need)
        operation = self.journal.operation(
            "higgsfield", {"model": self.model, "prompt": prompt, "seconds": seconds}
        )
        if operation.result:
            digest = operation.result["digest"]
            path = destination_dir / f"higgs_{digest}.mp4"
            operation.restore(path)
        else:
            if self.budget and not self.budget.can_spend(estimate):
                return None
            operation.start(estimate)
            video_url = self._generate(token, prompt, seconds, operation, estimate)
            if not video_url:
                return None
            digest = hashlib.sha1(video_url.encode()).hexdigest()[:10]
            path = _download(video_url, destination_dir / f"higgs_{digest}.mp4", operation)
            operation.complete(estimate, {"digest": digest}, path)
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

    def _generate(
        self, token: str, prompt: str, seconds: int, operation: Operation, estimate: float
    ) -> str | None:
        base = higgsfield_address()
        payload = _submit(
            f"{base}/{self.model}",
            operation,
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
        if payload is None:
            return None
        video_url = _extract_video_url(payload)
        request_id = payload.get("request_id") or payload.get("id")
        if video_url:
            return video_url
        if not request_id:
            raise operation.unclear()
        for _ in range(40):
            body = _poll(f"{base}/requests/{request_id}", operation, {"Authorization": f"Key {token}"})
            video_url = _extract_video_url(body)
            if video_url:
                return video_url
            if body.get("status") in {"failed", "error"}:
                _settle_failure(operation, self.budget, "higgsfield", estimate)
                return None
            time.sleep(3)
        raise operation.unclear()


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


def _prompt(need: VisualNeed) -> str:
    return need.visual_prompt or f"{need.art_direction} {need.query}".strip()


def _submit(url: str, operation: Operation, *, spent_usd: float = 0.0, **request) -> dict | None:
    """None means the provider certainly refused. Any other trouble leaves the operation open."""
    try:
        response = httpx.post(url, **request)
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        if was_refused(exc):
            operation.fail(spent_usd)
            return None
        raise operation.unclear() from None
    if not isinstance(payload, dict):
        raise operation.unclear()
    return payload


def _poll(url: str, operation: Operation, headers: dict[str, str]) -> dict:
    try:
        response = httpx.get(url, headers=headers, timeout=30.0)
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        raise operation.unclear() from None
    if not isinstance(payload, dict):
        raise operation.unclear()
    return payload


def _download(url: str, path: Path, operation: Operation) -> Path:
    try:
        response = httpx.get(url, timeout=120.0)
        response.raise_for_status()
    except httpx.HTTPError:
        raise operation.unclear() from None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(response.content)
    return path


def _settle_failure(operation: Operation, budget: CostBudget | None, provider: str, amount: float) -> None:
    """Counted as spent, because providers do not say here whether a failure was charged."""
    operation.fail(amount)
    if budget:
        budget.record(provider=provider, amount=amount, detail="failed generation")


def _grok_image(api_key: str, need: VisualNeed, operation: Operation, budget: CostBudget | None) -> str | None:
    payload = _submit(
        "https://api.x.ai/v1/images/generations",
        operation,
        headers={"Authorization": f"Bearer {api_key}"},
        json={"model": "grok-imagine-image", "prompt": _prompt(need), "aspect_ratio": "9:16"},
        timeout=60.0,
    )
    if payload is None:
        return None
    data = payload.get("data") or []
    image_url = data[0].get("url") if data else None
    if not image_url:
        _settle_failure(operation, budget, "grok_imagine", GROK_STILL_USD)
    return image_url


def _grok_video(
    api_key: str,
    need: VisualNeed,
    image_url: str,
    seconds: int,
    operation: Operation,
    budget: CostBudget | None,
    estimate: float,
) -> str | None:
    headers = {"Authorization": f"Bearer {api_key}"}
    started = _submit(
        "https://api.x.ai/v1/videos/generations",
        operation,
        spent_usd=GROK_STILL_USD,
        headers=headers,
        json={
            "model": "grok-imagine-video-1.5-lite",
            "prompt": f"{need.visual_prompt or need.query}. Slow subtle push-in.",
            "image": {"url": image_url},
            "duration": min(max(seconds, 2), 15),
        },
        timeout=30.0,
    )
    if started is None:
        # The still was delivered and paid for. Only the video was refused.
        if budget:
            budget.record(provider="grok_imagine", amount=GROK_STILL_USD, detail="still of a refused video")
        return None
    request_id = started.get("request_id")
    if not request_id:
        raise operation.unclear()
    for _ in range(40):
        payload = _poll(f"https://api.x.ai/v1/videos/{request_id}", operation, headers)
        status = payload.get("status")
        if status == "done":
            video_url = (payload.get("video") or {}).get("url")
            if not video_url:
                raise operation.unclear()
            return video_url
        if status in {"failed", "expired"}:
            _settle_failure(operation, budget, "grok_imagine", estimate)
            return None
        time.sleep(3)
    raise operation.unclear()


def higgsfield_token() -> str:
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
