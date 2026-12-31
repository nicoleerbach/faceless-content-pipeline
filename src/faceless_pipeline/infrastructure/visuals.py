from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import httpx

from faceless_pipeline.assets.domain.model import BrollClip, VisualNeed
from faceless_pipeline.shared_kernel.media import Duration, FrameSize


class ProceduralVisualProvider:
    """Last-resort generator that paints a vertical clip with ffmpeg."""

    name = "procedural"

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        destination_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(need.query.encode("utf-8")).hexdigest()[:10]
        path = destination_dir / f"proc_{digest}.mp4"
        color = _color_for(need.query)
        seconds = max(need.duration.seconds, 2.0)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s={frame.width}x{frame.height}:d={seconds}:r=30",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=0:duration={seconds}",
                "-shortest",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(path),
            ],
            check=True,
            capture_output=True,
        )
        return BrollClip(
            clip_id=f"proc-{digest}",
            path=path,
            tags=tuple(need.query.lower().split()),
            duration=Duration(seconds),
            frame=frame,
            source="procedural",
        )


class PexelsVisualProvider:
    name = "pexels"

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        api_key = os.getenv("PEXELS_API_KEY", "").strip()
        if not api_key:
            return None
        response = httpx.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": api_key},
            params={"query": need.query, "orientation": "portrait", "per_page": 5},
            timeout=30.0,
        )
        response.raise_for_status()
        videos = response.json().get("videos") or []
        if not videos:
            return None
        files = sorted(
            videos[0].get("video_files") or [],
            key=lambda item: abs(int(item.get("height") or 0) - frame.height),
        )
        if not files:
            return None
        url = files[0]["link"]
        destination_dir.mkdir(parents=True, exist_ok=True)
        path = destination_dir / f"pexels_{videos[0]['id']}.mp4"
        media = httpx.get(url, timeout=60.0)
        media.raise_for_status()
        path.write_bytes(media.content)
        duration = float(videos[0].get("duration") or need.duration.seconds)
        return BrollClip(
            clip_id=f"pexels-{videos[0]['id']}",
            path=path,
            tags=tuple(need.query.lower().split()),
            duration=Duration(max(duration, 1.0)),
            frame=frame,
            source="pexels",
        )


class PixabayVisualProvider:
    name = "pixabay"

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        api_key = os.getenv("PIXABAY_API_KEY", "").strip()
        if not api_key:
            return None
        response = httpx.get(
            "https://pixabay.com/api/videos/",
            params={"key": api_key, "q": need.query, "per_page": 5},
            timeout=30.0,
        )
        response.raise_for_status()
        hits = response.json().get("hits") or []
        if not hits:
            return None
        videos = hits[0].get("videos") or {}
        chosen = videos.get("medium") or videos.get("small") or videos.get("tiny")
        if not chosen:
            return None
        destination_dir.mkdir(parents=True, exist_ok=True)
        path = destination_dir / f"pixabay_{hits[0]['id']}.mp4"
        media = httpx.get(chosen["url"], timeout=60.0)
        media.raise_for_status()
        path.write_bytes(media.content)
        duration = float(hits[0].get("duration") or need.duration.seconds)
        tags = tuple(tag.strip() for tag in str(hits[0].get("tags", need.query)).split(","))
        return BrollClip(
            clip_id=f"pixabay-{hits[0]['id']}",
            path=path,
            tags=tags,
            duration=Duration(max(duration, 1.0)),
            frame=frame,
            source="pixabay",
        )


class DiagramVisualProvider:
    """Labeled diagram cards for explainer niches."""

    name = "diagram"

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        from PIL import Image, ImageDraw, ImageFont

        destination_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(f"{need.query}|{need.overlay_text}".encode()).hexdigest()[:10]
        image_path = destination_dir / f"diagram_{digest}.png"
        video_path = destination_dir / f"diagram_{digest}.mp4"
        image = Image.new("RGB", (frame.width, frame.height), "#0E1A24")
        draw = ImageDraw.Draw(image)
        try:
            title_font = ImageFont.truetype(
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 54
            )
            body_font = ImageFont.truetype(
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 36
            )
        except OSError:
            title_font = ImageFont.load_default()
            body_font = title_font
        draw.rounded_rectangle((80, 420, frame.width - 80, 980), radius=36, outline="#7FDBDA", width=6)
        draw.ellipse((frame.width // 2 - 90, 520, frame.width // 2 + 90, 700), outline="#F4C95D", width=8)
        draw.line((frame.width // 2, 700, frame.width // 2, 860), fill="#F4C95D", width=8)
        label = need.overlay_text or need.query
        draw.text((120, 460), need.query[:40], fill="#7FDBDA", font=title_font)
        wrapped = _wrap_label(label, width=36)
        draw.multiline_text((120, 860), wrapped, fill="#FFFFFF", font=body_font, spacing=8)
        image.save(image_path)
        seconds = max(need.duration.seconds, 2.0)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                str(image_path),
                "-t",
                f"{seconds:.3f}",
                "-vf",
                f"scale={frame.width}:{frame.height},fps=30",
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
            clip_id=f"diagram-{digest}",
            path=video_path,
            tags=tuple(need.query.lower().split()),
            duration=Duration(seconds),
            frame=frame,
            source="diagram",
            realistic_ai=False,
            line_match_score=1.0,
        )


class HiggsfieldVisualProvider:
    """Optional AI generator. Live calls stay behind this port."""

    name = "higgsfield"

    def acquire(self, need: VisualNeed, destination_dir: Path, frame: FrameSize) -> BrollClip | None:
        api_key = os.getenv("HIGGSFIELD_API_KEY", "").strip()
        base_url = os.getenv("HIGGSFIELD_BASE_URL", "").strip()
        if not api_key or not base_url:
            return None
        # The public Higgsfield HTTP contract is not pinned here. Returning None
        # keeps the fallback chain moving until a verified adapter is filled in.
        return None


def _wrap_label(text: str, width: int) -> str:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) > width and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return "\n".join(lines[:3])


def _color_for(query: str) -> str:
    palette = ["0x1B3A4B", "0x3D2B1F", "0x1F3D2B", "0x3B1F3D", "0x2B2F3A"]
    return palette[sum(ord(ch) for ch in query) % len(palette)]
