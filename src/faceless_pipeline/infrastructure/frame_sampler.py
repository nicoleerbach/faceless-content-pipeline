from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageFont, ImageStat

from faceless_pipeline.infrastructure.brand_frames import fonts_dir
from faceless_pipeline.production.domain.layout import subject_band, text_band


def extract_frame(video_path: Path, destination: Path, timestamp: float) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{max(timestamp, 0):.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            str(destination),
        ],
        check=True,
        capture_output=True,
    )
    return destination


def extract_subject_still(clip_path: Path, destination: Path) -> Path:
    return extract_frame(clip_path, destination, 0.2)


def sample_beat_frames(
    *,
    video_path: Path,
    beat_count: int,
    duration: float,
    destination_dir: Path,
) -> list[Path]:
    destination_dir.mkdir(parents=True, exist_ok=True)
    count = max(beat_count, 1)
    frames: list[Path] = []
    for index in range(count):
        stamp = min(duration - 0.05, max(0.05, (index + 0.5) * duration / count))
        frames.append(extract_frame(video_path, destination_dir / f"beat_{index:02d}.jpg", stamp))
    return frames


def write_contact_sheet(frames: list[Path], destination: Path, columns: int = 4) -> Path:
    if not frames:
        raise ValueError("Contact sheet needs at least one frame")
    images = [Image.open(path).convert("RGB") for path in frames]
    thumb_w, thumb_h = 270, 480
    cols = min(columns, len(images))
    rows = (len(images) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * thumb_w, rows * thumb_h), (12, 12, 12))
    for index, image in enumerate(images):
        thumb = image.resize((thumb_w, thumb_h))
        sheet.paste(thumb, ((index % cols) * thumb_w, (index // cols) * thumb_h))
    destination.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(destination, quality=85)
    return destination


def measure_frame_layout(image_path: Path, scene: dict) -> dict:
    image = Image.open(image_path).convert("RGB")
    width, height = image.size
    text = text_band(width)
    subject = subject_band(width, height)
    text_boxes = [
        {"x0": text.x0, "y0": text.y0, "x1": text.x1, "y1": text.y1, "role": "title"},
    ]
    subject_boxes = [
        {"x0": subject.x0, "y0": subject.y0, "x1": subject.x1, "y1": subject.y1, "role": "subject"},
    ]
    contrast = _contrast_ratio(image, text)
    return {
        "text_boxes": text_boxes,
        "subject_boxes": subject_boxes,
        "graphic_boxes": list(scene.get("graphic_boxes") or []),
        "contrast_ratios": [contrast],
        "beat_text": str(scene.get("text") or ""),
    }


def _contrast_ratio(image: Image.Image, band) -> float:
    crop = image.crop((band.x0, band.y0, band.x1, band.y1))
    gray = crop.convert("L")
    stat = ImageStat.Stat(gray)
    mean = float(stat.mean[0]) / 255.0
    # Dark text on a light band, or light text on a dark band, both count as contrast
    # against the band's own luminance extremes.
    extrema = gray.getextrema()
    low = extrema[0] / 255.0
    high = extrema[1] / 255.0
    light = max(high, mean)
    dark = min(low, mean)
    return (light + 0.05) / (dark + 0.05)


def caption_font() -> ImageFont.ImageFont:
    path = fonts_dir() / "Inter-ExtraBold.ttf"
    try:
        return ImageFont.truetype(str(path), 48)
    except OSError:
        return ImageFont.load_default()
