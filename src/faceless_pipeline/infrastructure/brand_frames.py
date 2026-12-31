"""Procedural Forged Story plates, title cards, and branded end frames."""

from __future__ import annotations

import hashlib
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from faceless_pipeline.shared_kernel.media import FrameSize

CHARCOAL = (11, 12, 16)
WARM_IRON = (22, 18, 15)
OFFWHITE = (243, 230, 212)
EMBER = (232, 93, 4)
DEEP_EMBER = (154, 52, 18)


def fonts_dir(explicit: Path | None = None) -> Path:
    candidates = []
    if explicit is not None:
        candidates.append(explicit)
    candidates.extend(
        [
            Path.cwd() / "assets" / "fonts",
            Path(__file__).resolve().parents[3] / "assets" / "fonts",
        ]
    )
    for candidate in candidates:
        if (candidate / "PlayfairDisplay-Regular.ttf").exists():
            return candidate
    return candidates[0]


def paint_placeholder(path: Path, frame: FrameSize, *, query: str, shot_kind: str, overlay_text: str = "") -> None:
    if shot_kind == "title_card":
        paint_title_card(path, frame, overlay_text or query)
        return
    if shot_kind == "end_card":
        paint_end_card(path, frame)
        return
    seed = int(hashlib.sha1(f"{query}|{shot_kind}".encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    image = _gradient_plate(frame, rng)
    _add_macro_texture(image, rng, shot_kind)
    _add_ember_rim(image, rng)
    image = image.filter(ImageFilter.GaussianBlur(radius=0.6))
    image.save(path)


def paint_title_card(path: Path, frame: FrameSize, line: str) -> None:
    image = Image.new("RGB", (frame.width, frame.height), EMBER)
    draw = ImageDraw.Draw(image, "RGBA")
    rng = random.Random(line)
    for _ in range(1800):
        x = rng.randint(0, frame.width - 1)
        y = rng.randint(0, frame.height - 1)
        shade = rng.randint(0, 40)
        draw.point((x, y), fill=(154 + shade // 4, 52, 18, 70))
    _vignette(image, strength=0.45)
    draw = ImageDraw.Draw(image)
    label = _font("Inter-Medium.ttf", 22)
    headline = _font("PlayfairDisplay-SemiBold.ttf", 72)
    _draw_tracked(draw, "FORGED STORY", (frame.width // 2, 220), label, OFFWHITE, tracking=4, anchor="mm")
    draw.line((frame.width // 2 - 90, 268, frame.width // 2 + 90, 268), fill=OFFWHITE, width=2)
    wrapped = _wrap_line(line.strip() or "Forged Story", headline, frame.width - 180)
    draw.multiline_text(
        (frame.width // 2, frame.height // 2 - 20),
        wrapped,
        font=headline,
        fill=OFFWHITE,
        anchor="mm",
        align="center",
        spacing=12,
    )
    image.save(path)


def paint_end_card(path: Path, frame: FrameSize) -> None:
    image = _gradient_plate(frame, random.Random(7))
    _add_macro_texture(image, random.Random(11), "macro")
    _vignette(image, strength=0.55)
    draw = ImageDraw.Draw(image)
    wordmark = _font("PlayfairDisplay-Regular.ttf", 64)
    label = _font("Inter-Medium.ttf", 24)
    draw.text(
        (frame.width // 2, frame.height // 2 - 24),
        "Forged Story",
        font=wordmark,
        fill=OFFWHITE,
        anchor="mm",
    )
    _draw_tracked(
        draw,
        "@FORGEDSTORY",
        (frame.width // 2, frame.height // 2 + 48),
        label,
        EMBER,
        tracking=3,
        anchor="mm",
    )
    image.save(path)


def _gradient_plate(frame: FrameSize, rng: random.Random) -> Image.Image:
    image = Image.new("RGB", (frame.width, frame.height), CHARCOAL)
    pixels = image.load()
    warm_shift = rng.randint(0, 10)
    for y in range(frame.height):
        t = y / max(frame.height - 1, 1)
        red = int(CHARCOAL[0] + (WARM_IRON[0] - CHARCOAL[0]) * t + warm_shift)
        green = int(CHARCOAL[1] + (WARM_IRON[1] - CHARCOAL[1]) * t)
        blue = int(CHARCOAL[2] + (WARM_IRON[2] - CHARCOAL[2]) * (1 - t) * 0.4)
        for x in range(frame.width):
            pixels[x, y] = (red, green, blue)
    return image


def _add_macro_texture(image: Image.Image, rng: random.Random, shot_kind: str) -> None:
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    width, height = image.size
    cx = width // 2 + rng.randint(-40, 40)
    cy = int(height * 0.46) + rng.randint(-30, 30)
    radius = 280 if shot_kind != "wide" else 360
    for ring in range(radius, 40, -8):
        alpha = 18 + (radius - ring) // 8
        tone = 48 + rng.randint(0, 18)
        draw.ellipse((cx - ring, cy - ring, cx + ring, cy + ring), outline=(tone, tone - 6, tone - 10, alpha), width=3)
    fiber = 70 if shot_kind in {"macro", "slowmo", "object"} else 36
    for _ in range(fiber):
        x = rng.randint(80, width - 80)
        y = rng.randint(240, height - 360)
        length = rng.randint(40, 180)
        angle = rng.random() * math.pi
        x2 = int(x + math.cos(angle) * length)
        y2 = int(y + math.sin(angle) * length)
        draw.line((x, y, x2, y2), fill=(210, 190, 160, 28), width=1)
    image.paste(Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB"))


def _add_ember_rim(image: Image.Image, rng: random.Random) -> None:
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    width, height = image.size
    glow_x = rng.randint(width // 4, 3 * width // 4)
    glow_y = rng.randint(height // 3, 2 * height // 3)
    for radius, alpha in ((220, 28), (140, 40), (70, 55)):
        draw.ellipse(
            (glow_x - radius, glow_y - radius, glow_x + radius, glow_y + radius),
            fill=(232, 93, 4, alpha),
        )
    blurred = overlay.filter(ImageFilter.GaussianBlur(radius=28))
    image.paste(Image.alpha_composite(image.convert("RGBA"), blurred).convert("RGB"))


def _vignette(image: Image.Image, strength: float) -> None:
    overlay = Image.new("L", image.size, 0)
    draw = ImageDraw.Draw(overlay)
    width, height = image.size
    draw.ellipse((-80, -40, width + 80, height + 40), fill=int(255 * (1 - strength)))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=80))
    dark = Image.new("RGB", image.size, CHARCOAL)
    image.paste(Image.composite(image, dark, overlay))


def _font(filename: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = fonts_dir() / filename
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default()


def _wrap_line(text: str, font: ImageFont.ImageFont, max_width: int) -> str:
    words = text.split()
    if not words:
        return text
    lines = [words[0]]
    dummy = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    for word in words[1:]:
        trial = f"{lines[-1]} {word}"
        if dummy.textlength(trial, font=font) <= max_width:
            lines[-1] = trial
        else:
            lines.append(word)
    return "\n".join(lines[:2])


def _draw_tracked(
    draw: ImageDraw.ImageDraw,
    text: str,
    xy: tuple[int, int],
    font,
    fill,
    tracking: int,
    anchor: str,
) -> None:
    widths = [draw.textlength(char, font=font) for char in text]
    total = sum(widths) + tracking * max(len(text) - 1, 0)
    x = xy[0] - total / 2 if "m" in anchor else xy[0]
    y = xy[1]
    for char, width in zip(text, widths, strict=True):
        draw.text((x, y), char, font=font, fill=fill, anchor="lm" if "m" in anchor else "lt")
        x += width + tracking
