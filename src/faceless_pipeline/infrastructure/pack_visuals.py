"""Visual providers for style packs: one photo still per beat, cut out and treated.

Live runs generate a black-and-white photo on a chroma-green background with
the Higgsfield API (Muse Image 2.0 by default, as in the video the look was
copied from), key it out, apply the pack's photo treatment and save the cutout
next to the clip. The library keeps the
cutout with the clip, so later videos can reuse it the way they reuse b-roll.
Dry runs draw a stand-in so layouts and timing can be checked without a key.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import subprocess
import time
import uuid
from pathlib import Path

import httpx
from PIL import Image

from faceless_pipeline.assets.domain.cost import CostBudget
from faceless_pipeline.assets.domain.model import BrollClip, VisualNeed
from faceless_pipeline.infrastructure.cinematic_visuals import _higgsfield_token
from faceless_pipeline.shared_kernel.media import Duration, FrameSize
from faceless_pipeline.stylepacks.imaging import draw_stand_in, remove_background, treat
from faceless_pipeline.stylepacks.model import StylePack

logger = logging.getLogger(__name__)


def cutout_sidecar(clip_path: Path) -> Path:
    return clip_path.with_suffix(".cutout.png")


def image_prompt(pack: StylePack, need: VisualNeed) -> str:
    haystack = " ".join([need.query, need.overlay_text, " ".join(need.tags)])
    topic = pack.palette.for_topic(haystack)
    subject = need.query.strip() or need.visual_prompt.strip() or "the object"
    return pack.images.prompt.format(subject=subject, accent_detail=topic.accent_detail)


class PackStillProvider:
    name = "pack_still"

    def __init__(self, pack: StylePack, budget: CostBudget | None = None) -> None:
        self.pack = pack
        self.budget = budget

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        token = _higgsfield_token()
        if not token:
            return None
        cost = self.pack.images.cost_usd
        if self.budget and not self.budget.can_spend(cost):
            return None
        prompt = image_prompt(self.pack, need)
        raw = higgsfield_still(
            token,
            prompt,
            model=self.pack.images.model,
            aspect_ratio=self.pack.images.aspect_ratio,
            resolution=self.pack.images.resolution,
        )
        if raw is None:
            return None
        if self.budget:
            self.budget.record(provider="higgsfield_image", amount=cost, detail=f"pack still: {need.query}")
        image = Image.open(io.BytesIO(raw))
        topic = self.pack.palette.for_topic(" ".join([need.query, " ".join(need.tags)]))
        cutout = treat(remove_background(image), self.pack.images.treatment, topic.accent)
        return _clip_from_cutout(cutout, need, destination_dir, frame, prompt, source=self.name, realistic_ai=True)


class PackPlaceholderProvider:
    name = "pack_placeholder"

    def __init__(self, pack: StylePack) -> None:
        self.pack = pack

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        topic = self.pack.palette.for_topic(" ".join([need.query, " ".join(need.tags)]))
        seed = int(hashlib.sha1(need.query.encode("utf-8")).hexdigest()[:6], 16)
        cutout = draw_stand_in(need.query, topic.accent, seed=seed)
        return _clip_from_cutout(cutout, need, destination_dir, frame, need.query, source=self.name, realistic_ai=False)


def _clip_from_cutout(
    cutout: Image.Image,
    need: VisualNeed,
    destination_dir: Path,
    frame: FrameSize,
    prompt: str,
    *,
    source: str,
    realistic_ai: bool,
) -> BrollClip:
    destination_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(f"{source}|{prompt}".encode()).hexdigest()[:10]
    video_path = destination_dir / f"packstill_{digest}.mp4"
    cutout_path = cutout_sidecar(video_path)
    cutout.save(cutout_path)
    board = Image.new("RGB", (frame.width, frame.height), (255, 255, 255))
    fitted = cutout.copy()
    fitted.thumbnail((frame.width - 80, frame.height - 80))
    board.paste(fitted, ((frame.width - fitted.width) // 2, (frame.height - fitted.height) // 2), fitted)
    still = destination_dir / f"packstill_{digest}.png"
    board.save(still)
    seconds = max(need.duration.seconds, 1.0)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-i",
            str(still),
            "-t",
            f"{seconds:.3f}",
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(video_path),
        ],
        check=True,
        capture_output=True,
    )
    return BrollClip(
        clip_id=f"{source.replace('_', '-')}-{digest}",
        path=video_path,
        tags=tuple((need.query + " " + " ".join(need.tags)).lower().split()),
        duration=Duration(seconds),
        frame=frame,
        source=source,
        realistic_ai=realistic_ai,
        line_match_score=1.0,
    )


_DONE = {"completed"}
_STOPPED = {"failed", "nsfw", "canceled", "cancelled"}


def higgsfield_still(
    token: str,
    prompt: str,
    *,
    model: str = "meta/muse-image-2.0/text-to-image",
    aspect_ratio: str = "1:1",
    resolution: str = "1k",
    timeout_sec: float = 240.0,
    poll_sec: float = 3.0,
    client: httpx.Client | None = None,
) -> bytes | None:
    """Make one still with the Higgsfield API and return the image bytes.

    The API queues the request, so this polls the status URL until the image is
    ready. Failed or blocked requests are not charged and return None, which
    lets the pipeline fall through to its next visual source.
    """

    base = (os.getenv("HIGGSFIELD_BASE_URL", "").strip() or "https://api.higgsfield.ai").rstrip("/")
    headers = {
        "Authorization": f"Key {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    own_client = client is None
    http = client or httpx.Client(timeout=60.0)
    try:
        submitted = http.post(
            f"{base}/{model.strip('/')}",
            headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
            json={"prompt": prompt, "aspect_ratio": aspect_ratio, "resolution": resolution},
        )
        submitted.raise_for_status()
        payload = submitted.json()
        status_url = payload.get("status_url") or (
            f"{base}/requests/{payload['request_id']}/status" if payload.get("request_id") else ""
        )
        deadline = time.monotonic() + timeout_sec
        while True:
            status = str(payload.get("status") or "").lower()
            if status in _DONE:
                url = _image_url(payload)
                return http.get(url, timeout=60.0).content if url else None
            if status in _STOPPED:
                logger.warning("Higgsfield still ended as %s", status)
                return None
            if not status_url or time.monotonic() > deadline:
                logger.warning("Higgsfield still timed out")
                return None
            time.sleep(poll_sec)
            polled = http.get(status_url, headers=headers)
            polled.raise_for_status()
            payload = polled.json()
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        logger.warning("Higgsfield still failed: %s", exc)
        return None
    finally:
        if own_client:
            http.close()


def _image_url(payload: dict) -> str | None:
    images = payload.get("images") or []
    if images and isinstance(images[0], dict) and images[0].get("url"):
        return str(images[0]["url"])
    image = payload.get("image")
    if isinstance(image, dict) and image.get("url"):
        return str(image["url"])
    return None
