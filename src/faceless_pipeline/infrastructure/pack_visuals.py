"""Visual providers for style packs: one photo still per beat, cut out and treated.

Live runs generate a black-and-white photo on a plain white background with
Grok Imagine (the key the pipeline already has), cut it out, apply the pack's
photo treatment and save the cutout next to the clip. The library keeps the
cutout with the clip, so later videos can reuse it the way they reuse b-roll.
Dry runs draw a stand-in so layouts and timing can be checked without a key.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import subprocess
from pathlib import Path

import httpx
from PIL import Image

from faceless_pipeline.assets.domain.cost import CostBudget
from faceless_pipeline.assets.domain.model import BrollClip, VisualNeed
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
        api_key = os.getenv("XAI_API_KEY", "").strip()
        if not api_key:
            return None
        cost = self.pack.images.cost_usd
        if self.budget and not self.budget.can_spend(cost):
            return None
        prompt = image_prompt(self.pack, need)
        raw = _grok_still(api_key, prompt, self.pack.images.aspect_ratio)
        if raw is None:
            return None
        if self.budget:
            self.budget.record(provider="grok_imagine", amount=cost, detail=f"pack still: {need.query}")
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


def _grok_still(api_key: str, prompt: str, aspect_ratio: str) -> bytes | None:
    try:
        response = httpx.post(
            "https://api.x.ai/v1/images/generations",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": "grok-imagine-image", "prompt": prompt, "aspect_ratio": aspect_ratio},
            timeout=90.0,
        )
        response.raise_for_status()
        data = response.json().get("data") or []
        if not data:
            return None
        url = data[0].get("url")
        if not url:
            return None
        return httpx.get(url, timeout=60.0).content
    except httpx.HTTPError as exc:
        logger.warning("Grok still failed: %s", exc)
        return None
