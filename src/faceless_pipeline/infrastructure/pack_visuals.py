"""Visual providers for style packs: one photo still per beat, cut out and treated.

Live runs ask the Higgsfield API (Muse Image 2.0, $0.01 a still) for a black-and-white
photo scene on a chroma-green background. With a style reference, each still goes
through Muse's edit endpoint with a frame of the loved video, so the photos copy its
style. The cutout keeps only the topic's core colour (red stitches, pencil yellow).
With an LLM key, each cutout is checked against its line before it is used and a
weak one is made once more. Dry runs draw a stand-in so layouts and timing can be
checked without a key.
"""

from __future__ import annotations

import base64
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


BOTTOM_ANCHORED = {"hand_reveal", "accent_disc"}
# Layouts whose photo has to fill the tall space under the headline, and how wide it may be.
TALL_LAYOUTS = {"hand_reveal", "accent_disc", "hero_drop", "count_up", "stamp"}
MAX_WIDE_RATIO = 1.25


def _topic(pack: StylePack, need: VisualNeed):
    """The video's topic decides the colours; one line's words only decide when the topic names none."""

    if need.topic:
        topic = pack.palette.for_topic(need.topic)
        if topic.name != "default":
            return topic
    return pack.palette.for_topic(" ".join([need.query, need.overlay_text, " ".join(need.tags)]))


def image_prompt(pack: StylePack, need: VisualNeed) -> str:
    topic = _topic(pack, need)
    subject = need.query.strip() or need.visual_prompt.strip() or "the object"
    if need.layout in BOTTOM_ANCHORED:
        framing = (
            "Tall portrait composition: the subject is large and fills the picture from near the top down to "
            "the bottom. Hands or forearms may enter from the bottom edge; nothing else touches the edges."
        )
    else:
        framing = (
            "Tall portrait composition: the subject is large and fills most of the picture from top to bottom, "
            "and all of it fits inside the frame with a "
            "green margin on every side: nothing is cut off by the edges. If hands are shown, show them whole, "
            "ending at the shirt cuffs."
        )
    return pack.images.prompt.format(
        subject=subject,
        accent_detail=topic.accent_detail,
        core_name=topic.core_name,
        product=topic.name if topic.name != "default" else "object",
        framing=framing,
    )


class PackStillProvider:
    """One photo still per beat from the Higgsfield API, in the pack's look.

    With a style reference, every still goes through Muse's edit endpoint with a
    frame from the loved video, so the generator copies its photo style. With an
    LLM, each cutout is checked against its line and the topic's core colour
    before it is used, and a weak one is made again (``images.review``).
    """

    name = "pack_still"

    def __init__(self, pack: StylePack, budget: CostBudget | None = None, reviewer=None) -> None:
        self.pack = pack
        self.budget = budget
        self.reviewer = reviewer
        self._style_url: str | None = None
        self.reviews: list[dict] = []

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        token = _higgsfield_token()
        if not token:
            return None
        topic = _topic(self.pack, need)
        prompt = image_prompt(self.pack, need)
        best: tuple[float, Image.Image] | None = None
        attempts = 1 + max(0, self.pack.images.max_remakes if self.reviewer else 0)
        for attempt in range(attempts):
            cost = self.pack.images.cost_usd
            if self.budget and not self.budget.can_spend(cost):
                break
            style_url = self._style_reference_url(token)
            attempt_prompt = prompt
            if attempt > 0 and self.reviews and self.reviews[-1].get("problem"):
                attempt_prompt = f"{prompt} Fix this problem from the last try: {self.reviews[-1]['problem']}"
            raw = higgsfield_still(
                token,
                attempt_prompt,
                model=self.pack.images.style_model if style_url else self.pack.images.model,
                aspect_ratio=self.pack.images.aspect_ratio,
                resolution=self.pack.images.resolution,
                image_urls=[style_url] if style_url else None,
            )
            if raw is None:
                break
            if self.budget:
                self.budget.record(provider="higgsfield_image", amount=cost, detail=f"pack still: {need.query}")
            keyed = remove_background(Image.open(io.BytesIO(raw)), soften_edges=need.layout not in BOTTOM_ANCHORED)
            cutout = treat(keyed, self.pack.images.treatment, topic.core_color)
            if self.reviewer is None:
                best = (1.0, cutout)
                break
            verdict = self.reviewer.review(
                cutout, line=need.overlay_text or need.query, subject=need.query, topic=topic
            )
            verdict.update({"query": need.query, "attempt": attempt + 1})
            if need.layout in TALL_LAYOUTS and cutout.width > cutout.height * MAX_WIDE_RATIO:
                # A wide picture leaves empty paper above or below it in the tall frame (issue #35).
                verdict["score"] = min(float(verdict["score"]), 0.6)
                verdict["problem"] = (
                    "The picture is too wide for the tall frame: make the subject tall, filling the picture "
                    "from top to bottom."
                )
            self.reviews.append(verdict)
            logger.info(
                "Picture check %s (try %d): %.2f %s",
                need.query[:60],
                attempt + 1,
                verdict["score"],
                verdict.get("problem", ""),
            )
            if best is None or verdict["score"] > best[0]:
                best = (verdict["score"], cutout)
            if verdict["score"] >= self.pack.images.review_min_score:
                break
        if best is None:
            return None
        return _clip_from_cutout(best[1], need, destination_dir, frame, prompt, source=self.name, realistic_ai=True)

    def _style_reference_url(self, token: str) -> str:
        """Upload the pack's style frame once per run and reuse its URL."""

        if self._style_url is not None:
            return self._style_url
        self._style_url = ""
        if not self.pack.images.style_reference:
            return ""
        path = self.pack.root / self.pack.images.style_reference
        if not path.is_file():
            logger.warning("Style reference %s is missing; stills use the prompt alone", path)
            return ""
        image = Image.open(path).convert("RGB")
        x0, y0, x1, y1 = self.pack.images.style_crop
        w, h = image.size
        image = image.crop((int(w * x0), int(h * y0), int(w * x1), int(h * y1)))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=92)
        self._style_url = upload_input_image(token, buffer.getvalue(), "image/jpeg") or ""
        return self._style_url


class StillReviewer:
    """Claude (or whichever LLM key answers) looks at one cutout before it goes into the video."""

    def __init__(self, client) -> None:
        self.client = client

    def review(self, cutout: Image.Image, *, line: str, subject: str, topic) -> dict:
        board = Image.new("RGB", cutout.size, (241, 231, 214))
        board.paste(cutout, (0, 0), cutout)
        board.thumbnail((768, 768))
        buffer = io.BytesIO()
        board.save(buffer, format="JPEG", quality=88)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        prompt = (
            "This is one picture for a vertical how-it's-made Short, shown as a cutout on cream paper. "
            f'On-screen line: "{line}". Intended picture: "{subject}". '
            f"The product's core colour is {topic.core_name} ({topic.accent_detail}); everything else should be "
            "black and white. Judge only the picture. Score 0 to 1: would a viewer instantly see what this step "
            "is? Lower the score for an unrecognisable lump or bar, a subject that is small or floating with a "
            "hard cropped edge in mid-air, extra or malformed hands or fingers, a missing core colour where the "
            "subject should have it, stray colour, or text. Return JSON only: "
            '{"score": number, "problem": "one short sentence, empty if none"}.'
        )
        try:
            from faceless_pipeline.infrastructure.llm import _parse_json_object

            content = self.client.chat(
                [
                    {"role": "system", "content": "Return valid JSON only."},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}},
                        ],
                    },
                ],
                temperature=0,
            )
            data = _parse_json_object(content)
            return {"score": float(data.get("score") or 0.0), "problem": str(data.get("problem") or "")}
        except Exception as exc:  # noqa: BLE001 - a failed check must not stop the run
            logger.warning("Picture check unavailable: %s", exc)
            return {"score": 1.0, "problem": "check unavailable"}


class PackPlaceholderProvider:
    name = "pack_placeholder"

    def __init__(self, pack: StylePack) -> None:
        self.pack = pack

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        topic = _topic(self.pack, need)
        seed = int(hashlib.sha1(need.query.encode("utf-8")).hexdigest()[:6], 16)
        cutout = draw_stand_in(need.query, topic.core_color, seed=seed)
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
    image_urls: list[str] | None = None,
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
            json={
                "prompt": prompt,
                "aspect_ratio": aspect_ratio,
                "resolution": resolution,
                **({"image_urls": image_urls} if image_urls else {}),
            },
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


def upload_input_image(token: str, data: bytes, content_type: str, client: httpx.Client | None = None) -> str | None:
    """Upload bytes through the API's presigned upload and return the public URL to pass as an input.

    Higgsfield API: POST /files/generate-upload-url, then PUT the bytes to upload_url
    with upload_headers (never the API key). The upload URL lasts an hour.
    """

    base = (os.getenv("HIGGSFIELD_BASE_URL", "").strip() or "https://api.higgsfield.ai").rstrip("/")
    own_client = client is None
    http = client or httpx.Client(timeout=60.0)
    try:
        created = http.post(
            f"{base}/files/generate-upload-url",
            headers={"Authorization": f"Key {token}", "Content-Type": "application/json"},
            json={"content_type": content_type},
        )
        created.raise_for_status()
        payload = created.json()
        headers = dict(payload.get("upload_headers") or {})
        headers.setdefault("Content-Type", content_type)
        put = http.put(str(payload["upload_url"]), headers=headers, content=data)
        put.raise_for_status()
        return str(payload["public_url"])
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        logger.warning("Style reference upload failed: %s", exc)
        return None
    finally:
        if own_client:
            http.close()

