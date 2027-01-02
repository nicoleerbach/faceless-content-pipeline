"""Photo cutouts for style packs: background removal and the pack's photo treatment."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

logger = logging.getLogger(__name__)
_REMBG_SESSION = None


def remove_background(image: Image.Image, *, tolerance: int = 38, soften_edges: bool = False) -> Image.Image:
    """Return an RGBA cutout with the background made transparent.

    An image that already has transparency is kept. A chroma-green background
    (how style pack stills are generated) is keyed out directly. Otherwise the
    optional ``rembg`` model is used when installed, and a flood fill from the
    border when it is not.
    """

    rgba = image.convert("RGBA")
    alpha = np.asarray(rgba.getchannel("A"))
    if alpha.min() < 250:
        return trim(rgba)
    if _green_border(rgba):
        keyed = _green_key(rgba)
        return trim(soften_cut_edges(keyed) if soften_edges else keyed)
    model = _rembg_cutout(rgba)
    if model is not None:
        return trim(model)
    return trim(_flood_cutout(rgba, tolerance))


def _rembg_cutout(image: Image.Image) -> Image.Image | None:
    global _REMBG_SESSION
    try:
        from rembg import new_session, remove  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - optional dependency
        return None
    try:
        if _REMBG_SESSION is None:
            _REMBG_SESSION = new_session("u2net")
        result = remove(image, session=_REMBG_SESSION)
        return result.convert("RGBA")
    except Exception as exc:  # noqa: BLE001 - fall back to the flood fill
        logger.warning("rembg cutout failed, using flood fill: %s", exc)
        return None


def _green_border(image: Image.Image) -> bool:
    rgb = np.asarray(image.convert("RGB")).astype(np.int16)
    border = np.concatenate([rgb[0, :], rgb[-1, :], rgb[:, 0], rgb[:, -1]])
    red, green, blue = np.median(border, axis=0)
    return green > 90 and green - max(red, blue) > 50


def _green_key(image: Image.Image) -> Image.Image:
    """Key out a green screen, including green seen through gaps, and remove spill."""

    rgb = np.asarray(image.convert("RGB")).astype(np.float32)
    red, green, blue = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    dominance = green - np.maximum(red, blue)
    alpha = np.clip(1.0 - (dominance - 18.0) / 40.0, 0.0, 1.0)
    # Pull leftover green out of edge pixels so the B&W treatment stays clean.
    spill = np.clip(dominance, 0, None)
    rgb[..., 1] = green - spill * 0.85
    out = np.concatenate([np.clip(rgb, 0, 255), (alpha * 255)[..., None]], axis=2).astype(np.uint8)
    keyed = Image.fromarray(out, "RGBA")
    soft = keyed.getchannel("A").filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
    keyed.putalpha(soft)
    return keyed


def _flood_cutout(image: Image.Image, tolerance: int) -> Image.Image:
    rgb = np.asarray(image.convert("RGB")).astype(np.int16)
    height, width, _ = rgb.shape
    border = np.concatenate([rgb[0, :], rgb[-1, :], rgb[:, 0], rgb[:, -1]])
    key = np.median(border, axis=0)
    distance = np.abs(rgb - key).sum(axis=2)
    like = np.where(distance <= tolerance, 255, 0).astype(np.uint8)
    mask = Image.fromarray(like, "L")
    step = max(1, min(width, height) // 64)
    for x in range(0, width, step):
        for y in (0, height - 1):
            if mask.getpixel((x, y)) == 255:
                ImageDraw.floodfill(mask, (x, y), 128)
    for y in range(0, height, step):
        for x in (0, width - 1):
            if mask.getpixel((x, y)) == 255:
                ImageDraw.floodfill(mask, (x, y), 128)
    background = np.asarray(mask) == 128
    alpha = np.where(background, 0, 255).astype(np.uint8)
    alpha_image = Image.fromarray(alpha, "L").filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.0))
    result = image.copy()
    result.putalpha(alpha_image)
    return result


def soften_cut_edges(image: Image.Image, *, share: float = 0.12, touch: float = 0.02) -> Image.Image:
    """Fade out a subject that the generator cut off at the frame's edge.

    A sleeve or object cut by the picture's edge ends in a hard straight line,
    which floats in mid-air once the cutout is placed on the paper. Where the
    subject touches an edge, its last stretch fades to transparent instead.
    """

    rgba = image.convert("RGBA")
    alpha = np.asarray(rgba.getchannel("A")).astype(np.float32)
    height, width = alpha.shape
    rows, cols = max(int(height * share), 1), max(int(width * share), 1)
    if (alpha[-1, :] > 128).mean() > touch:
        alpha[-rows:, :] *= np.linspace(1.0, 0.0, rows)[:, None]
    if (alpha[0, :] > 128).mean() > touch:
        alpha[:rows, :] *= np.linspace(0.0, 1.0, rows)[:, None]
    if (alpha[:, 0] > 128).mean() > touch:
        alpha[:, :cols] *= np.linspace(0.0, 1.0, cols)[None, :]
    if (alpha[:, -1] > 128).mean() > touch:
        alpha[:, -cols:] *= np.linspace(1.0, 0.0, cols)[None, :]
    rgba.putalpha(Image.fromarray(np.clip(alpha, 0, 255).astype(np.uint8), "L"))
    return rgba


def trim(image: Image.Image, pad: int = 4) -> Image.Image:
    box = image.getchannel("A").point(lambda value: 255 if value > 12 else 0).getbbox()
    if not box:
        return image
    x0, y0, x1, y1 = box
    return image.crop((max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad, image.width), min(y1 + pad, image.height)))


def treat(image: Image.Image, treatment: str, accent_hex: str) -> Image.Image:
    if treatment == "grayscale_keep_accent":
        return grayscale_keep_accent(image, accent_hex)
    if treatment == "grayscale":
        return grayscale_keep_accent(image, accent_hex, keep=False)
    return image.convert("RGBA")


def grayscale_keep_accent(image: Image.Image, accent_hex: str, *, keep: bool = True) -> Image.Image:
    """Black-and-white photo with only the accent color left in.

    Pixels close to the accent hue and saturated enough keep their color, the
    rest become a contrasty gray. This holds the one-pop-of-color rule even
    when a generator adds stray color.
    """

    rgba = np.asarray(image.convert("RGBA")).astype(np.float32) / 255.0
    rgb, alpha = rgba[..., :3], rgba[..., 3:]
    luma = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    gray = np.clip((luma - 0.5) * 1.18 + 0.5, 0.0, 1.0)
    out = np.repeat(gray[..., None], 3, axis=2)
    if keep:
        hue, sat, val = _hsv(rgb)
        target, _, _ = _hsv(np.array([[_rgb(accent_hex)]], dtype=np.float32) / 255.0)
        delta = np.abs(((hue - float(target[0, 0]) + 0.5) % 1.0) - 0.5)
        weight = (
            np.clip((0.06 - delta) / 0.03, 0.0, 1.0)
            * np.clip((sat - 0.28) / 0.2, 0.0, 1.0)
            * np.clip(val / 0.25, 0.0, 1.0)
        )
        out = out * (1 - weight[..., None]) + rgb * weight[..., None]
    merged = np.concatenate([out, alpha], axis=2)
    return Image.fromarray((merged * 255).astype(np.uint8), "RGBA")


def _hsv(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    high = rgb.max(axis=-1)
    low = rgb.min(axis=-1)
    delta = high - low + 1e-6
    red, green, blue = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    hue = (
        np.where(
            high == red,
            ((green - blue) / delta) % 6,
            np.where(high == green, (blue - red) / delta + 2, (red - green) / delta + 4),
        )
        / 6.0
    )
    sat = np.where(high > 0, (high - low) / (high + 1e-6), 0)
    return hue % 1.0, sat, high


def _rgb(color: str) -> tuple[int, int, int]:
    raw = color.lstrip("#")
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)


def prepare_cutout(source: Path, destination: Path, treatment: str, accent_hex: str) -> Path:
    """Cut out and treat a still once, then reuse the PNG."""

    if destination.exists():
        return destination
    image = Image.open(source)
    cut = remove_background(image)
    treated = treat(cut, treatment, accent_hex)
    destination.parent.mkdir(parents=True, exist_ok=True)
    treated.save(destination)
    return destination


def draw_stand_in(subject: str, accent_hex: str, size: int = 900, seed: int = 0) -> Image.Image:
    """Dry-run stand-in: a shaded black-and-white object with an accent detail.

    It only marks where a generated photo would go, so layouts and timing can
    be checked without an image key.
    """

    scale = 4
    big = size * scale
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    name = subject.lower()
    rng = np.random.default_rng(seed)
    if any(word in name for word in ("hand", "hands", "sew", "sewer", "worker")):
        # Two rounded forearms rising from the bottom edge.
        for side in (-1, 1):
            cx = big // 2 + side * big // 5
            draw.rounded_rectangle(
                (cx - big // 9, big // 3, cx + big // 9, big), radius=big // 10, fill=(92, 92, 92, 255)
            )
            draw.ellipse((cx - big // 7, big // 4, cx + big // 7, big // 2), fill=(128, 128, 128, 255))
        draw.ellipse(
            (big // 2 - big // 6, big // 3 - big // 8, big // 2 + big // 6, big // 3 + big // 5),
            fill=(236, 236, 232, 255),
        )
    else:
        for ring in range(40, 0, -1):
            low, span = (18, 90) if "black" in name or "rubber" in name else (70, 180)
            shade = int(low + span * (1 - ring / 40) ** 0.7)
            radius = int(big * 0.46 * ring / 40)
            offset = int(big * 0.06 * (1 - ring / 40))
            draw.ellipse(
                (
                    big // 2 - radius - offset,
                    big // 2 - radius - offset,
                    big // 2 + radius - offset,
                    big // 2 + radius - offset,
                ),
                fill=(shade, shade, shade - 4, 255),
            )
    accent = _rgb(accent_hex) + (255,)
    if "yarn" in name or "wool" in name:
        for _ in range(60):
            angle = rng.uniform(0, np.pi)
            dx, dy = np.cos(angle) * big * 0.44, np.sin(angle) * big * 0.44
            draw.line((big / 2 - dx, big / 2 - dy, big / 2 + dx, big / 2 + dy), fill=(60, 60, 60, 160), width=scale * 3)
    elif not any(word in name for word in ("hand", "hands", "sew", "sewer", "worker", "pill", "cork", "core")):
        for side in (-1, 1):
            cx = big // 2 + side * int(big * 0.2)
            draw.arc(
                (cx - big // 4, big // 8, cx + big // 4, big - big // 8),
                110 if side < 0 else -70,
                250 if side < 0 else 70,
                fill=accent,
                width=scale * 7,
            )
            for step in range(12):
                y = int(big * 0.2 + step * big * 0.05)
                x = cx + int(side * -big * 0.035 * np.sin(np.pi * step / 11))
                draw.line((x - scale * 10, y, x + scale * 10, y + scale * 6), fill=accent, width=scale * 4)
    small = image.resize((size, size), Image.Resampling.LANCZOS)
    noise = (rng.standard_normal((size, size)) * 10).astype(np.int16)
    arr = np.asarray(small).astype(np.int16)
    arr[..., :3] = np.clip(arr[..., :3] + noise[..., None], 0, 255)
    return trim(Image.fromarray(arr.astype(np.uint8), "RGBA"))
