"""Forged Story motion-graphics renderer: layout library, huge type, varied placeholders."""

from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from faceless_pipeline.infrastructure.brand_frames import fonts_dir
from faceless_pipeline.infrastructure.frame_sampler import extract_subject_still
from faceless_pipeline.production.domain.layout import (
    subject_band,
    text_band,
)
from faceless_pipeline.shared_kernel.media import FrameSize
from faceless_pipeline.shared_kernel.palette import PaletteLock


def render_motion_picture(
    *,
    scenes: list[dict],
    palette: PaletteLock,
    frame: FrameSize,
    duration: float,
    destination: Path,
    fonts: Path | None = None,
    setup_font_file: str = "Inter-ExtraBold.ttf",
    impact_font_file: str = "GreatVibes-Regular.ttf",
    setup_font_size: int = 156,
    impact_font_size: int = 360,
    alignment: list[dict] | None = None,
) -> list[tuple[float, str]]:
    fps = 30
    total_frames = max(int(duration * fps), fps)
    scene_frames = max(total_frames // max(len(scenes), 1), int(fps * 1.0))
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{frame.width}x{frame.height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(destination),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert process.stdin is not None
    events: list[tuple[float, str]] = []
    font_root = fonts_dir(fonts)
    context_cache: dict[str, Image.Image] = {}
    last_image: Image.Image | None = None
    try:
        written = 0
        for index, scene in enumerate(scenes):
            start_frame = written
            end_frame = total_frames if index == len(scenes) - 1 else min(total_frames, start_frame + scene_frames)
            events.append((start_frame / fps, "whoosh"))
            context = _context_image(scene, frame, context_cache)
            for frame_index in range(start_frame, end_frame):
                local = frame_index - start_frame
                image, pop_events = _draw_frame(
                    scene=scene,
                    palette=palette,
                    frame=frame,
                    context=context,
                    local_frame=local,
                    scene_frames=max(end_frame - start_frame, 1),
                    font_root=font_root,
                    setup_font_file=setup_font_file,
                    impact_font_file=impact_font_file,
                    setup_font_size=setup_font_size,
                    impact_font_size=impact_font_size,
                    beat_index=index,
                )
                if local == 0:
                    events.extend((frame_index / fps, kind) for kind in pop_events)
                process.stdin.write(image.tobytes())
                last_image = image
                written += 1
        blank = last_image or Image.new("RGB", (frame.width, frame.height), palette.white)
        while written < total_frames:
            process.stdin.write(blank.tobytes())
            written += 1
        process.stdin.close()
        stderr = process.stderr.read() if process.stderr else b""
        code = process.wait()
        if code != 0:
            raise RuntimeError(stderr.decode("utf-8", errors="replace")[-2000:])
    finally:
        if process.poll() is None:
            process.kill()
    return events


def layout_manifest(scenes: list[dict], frame: FrameSize) -> list[dict]:
    text = text_band(frame.width)
    subject = subject_band(frame.width, frame.height)
    manifests = []
    for scene in scenes:
        manifests.append(
            {
                "text": scene.get("text") or "",
                "text_boxes": [
                    {"x0": text.x0, "y0": text.y0, "x1": text.x1, "y1": text.y1, "role": "title"}
                ],
                "subject_boxes": []
                if str(scene.get("layout") or "") == "text_card"
                else [
                    {
                        "x0": subject.x0,
                        "y0": subject.y0,
                        "x1": subject.x1,
                        "y1": subject.y1,
                        "role": "subject",
                    }
                ],
                "graphic_boxes": [],
            }
        )
    return manifests


def paint_hero_cutout(path: Path, hero_object: str, palette: PaletteLock, variant: str = "hero") -> None:
    image = _draw_hero(hero_object, palette, variant=variant)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def paint_context_plate(path: Path, prompt: str, frame: FrameSize) -> None:
    image = _draw_context(prompt, frame)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def cutout_solid_background(source: Path, destination: Path) -> None:
    image = Image.open(source).convert("RGBA")
    pixels = image.load()
    width, height = image.size
    corners = [pixels[0, 0], pixels[width - 1, 0], pixels[0, height - 1], pixels[width - 1, height - 1]]
    key = tuple(sum(channel[i] for channel in corners) // 4 for i in range(3))
    for y in range(height):
        for x in range(width):
            red, green, blue, alpha = pixels[x, y]
            if abs(red - key[0]) + abs(green - key[1]) + abs(blue - key[2]) < 48:
                pixels[x, y] = (red, green, blue, 0)
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination)


def _draw_frame(
    *,
    scene: dict,
    palette: PaletteLock,
    frame: FrameSize,
    context: Image.Image,
    local_frame: int,
    scene_frames: int,
    font_root: Path,
    setup_font_file: str,
    impact_font_file: str,
    setup_font_size: int,
    impact_font_size: int,
    beat_index: int,
) -> tuple[Image.Image, list[str]]:
    layout = str(scene.get("layout") or "context_hero")
    background_name = str(scene.get("background") or "white")
    if layout == "text_card":
        background_name = "accent"
    image = Image.new("RGB", (frame.width, frame.height), palette.fill(background_name))
    events: list[str] = ["click"]
    hero = _subject_image(scene, palette, layout, beat_index)
    if layout != "text_card":
        _paste_subject(image, hero, str(scene.get("motion") or "pop"), local_frame)
        if str(scene.get("motion") or "pop") in {"drop", "rise", "slide"} and local_frame == 4:
            events.append("thud")
    _draw_type(
        image,
        scene,
        palette,
        font_root,
        layout,
        setup_font_file,
        impact_font_file,
        setup_font_size,
        impact_font_size,
    )
    return image, events


def _variant_for_layout(layout: str, beat_index: int) -> str:
    variants = {
        "closeup": "closeup",
        "exploded": "parts",
        "split": "materials",
        "grid": "hero",
        "drop_through": "angle",
        "hero_circle": "hero",
        "context_hero": "hero" if beat_index % 2 == 0 else "angle",
    }
    return variants.get(layout, "hero")


def _paste_hero(
    image: Image.Image,
    hero: Image.Image,
    motion: str,
    local_frame: int,
    rest_y: int,
) -> None:
    progress = min(1.0, local_frame / 8) if motion != "pop" else 1.0
    eased = 1 - (1 - progress) ** 3
    rest_x = (image.width - hero.width) // 2
    x, y = rest_x, rest_y
    if motion == "drop":
        y = int(-hero.height + (rest_y + hero.height) * eased)
    elif motion == "rise":
        y = int(image.height - (image.height - rest_y) * eased)
    elif motion == "slide":
        x = int(-hero.width + (rest_x + hero.width) * eased)
    if motion != "pop" and progress < 1:
        _paste_blur_trail(image, hero, x, y, motion)
    image.paste(hero, (x, y), hero)


def _paste_drop_through(image: Image.Image, hero: Image.Image, local_frame: int) -> None:
    progress = min(1.0, local_frame / 16)
    eased = 1 - (1 - progress) ** 3
    x = (image.width - hero.width) // 2
    rest_y = 1080
    y = int(-hero.height + (rest_y + hero.height) * eased)
    if progress < 1:
        _paste_blur_trail(image, hero, x, y, "drop")
    image.paste(hero, (x, y), hero)


def _paste_closeup(image: Image.Image, hero: Image.Image) -> None:
    crop = hero.resize((980, 980))
    left = (crop.width - image.width) // 2
    top = 180
    cropped = crop.crop((max(left, 0), top, max(left, 0) + image.width, top + 1100))
    canvas = Image.new("RGBA", image.size, (0, 0, 0, 0))
    canvas.paste(cropped, (0, 620), cropped)
    image.paste(Image.alpha_composite(image.convert("RGBA"), canvas).convert("RGB"))


def _paste_blur_trail(image: Image.Image, hero: Image.Image, x: int, y: int, motion: str) -> None:
    for trail in range(1, 5):
        ghost = hero.copy()
        ghost.putalpha(ghost.getchannel("A").point(lambda value, t=trail: int(value * (0.30 / t))))
        offset = trail * 28
        gx = x - offset if motion == "slide" else x
        gy = y - offset if motion == "drop" else y + offset if motion == "rise" else y
        image.paste(ghost, (gx, gy), ghost)


def _draw_circle(image: Image.Image, palette: PaletteLock, background: str) -> None:
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    cx, cy, radius = image.width // 2, 1360, 400
    fill = palette.white if background == "accent" else palette.accent
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=_rgba(fill, 255))
    image.paste(Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB"))


def _draw_grid(image: Image.Image, hero: Image.Image, local_frame: int) -> None:
    thumb = hero.resize((168, 168))
    cols, rows = 5, 6
    visible = min(cols * rows, 5 + local_frame // 2)
    start_x = (image.width - cols * 190) // 2
    start_y = 760
    for index in range(visible):
        col, row = index % cols, index // cols
        image.paste(thumb, (start_x + col * 190, start_y + row * 170), thumb)


def _draw_counter(
    image: Image.Image,
    scene: dict,
    palette: PaletteLock,
    local_frame: int,
    scene_frames: int,
    font_root: Path,
    setup_font_file: str,
) -> None:
    target = int(scene.get("counter_value") or 108)
    progress = min(1.0, local_frame / max(scene_frames * 0.7, 1))
    value = int(target * progress)
    draw = ImageDraw.Draw(image)
    font = _font(font_root / setup_font_file, 280)
    fill = palette.white if scene.get("background") != "white" else palette.black
    draw.text((image.width // 2, 1280), str(value), font=font, fill=fill, anchor="mm")


def _draw_exploded(image: Image.Image, scene: dict, palette: PaletteLock, local_frame: int) -> None:
    parts = _draw_parts(str(scene.get("hero_object") or "object"), palette)
    spread = min(1.0, local_frame / 10)
    centers = [(220, 1240), (540, 1080), (860, 1240)]
    for part, (cx, cy) in zip(parts, centers, strict=True):
        y = int(cy + (1 - spread) * 80)
        image.paste(part, (cx - part.width // 2, y - part.height // 2), part)


def _draw_split(image: Image.Image, hero: Image.Image, context: Image.Image, palette: PaletteLock) -> None:
    top = 820
    left = Image.new("RGB", (image.width // 2, image.height - top), palette.white)
    right = Image.new("RGB", (image.width - image.width // 2, image.height - top), palette.black)
    context_layer = context.resize((image.width, image.height))
    left_crop = context_layer.crop((0, top, left.width, image.height))
    left.paste(left_crop, (0, 0), left_crop)
    small = _scaled(hero, 0.62)
    right.paste(small, ((right.width - small.width) // 2, 180), small)
    image.paste(left, (0, top))
    image.paste(right, (left.width, top))
    draw = ImageDraw.Draw(image)
    draw.rectangle((left.width - 6, top, left.width + 6, image.height), fill=palette.accent)


def _draw_type(
    image: Image.Image,
    scene: dict,
    palette: PaletteLock,
    font_root: Path,
    layout: str,
    setup_font_file: str,
    impact_font_file: str,
    setup_font_size: int,
    impact_font_size: int,
) -> None:
    words = str(scene.get("text") or "").split()
    if not words:
        return
    impact = str(scene.get("impact_word") or words[-1]).strip(".").lower()
    background = "accent" if layout == "text_card" else str(scene.get("background") or "white")
    setup_fill = palette.black if background == "white" else palette.white
    impact_fill = palette.accent if background != "accent" else palette.white
    draw = ImageDraw.Draw(image)
    setup_words = words
    band = text_band(image.width)
    max_width = band.x1 - band.x0
    setup_size = min(setup_font_size, 92)
    impact_size = min(impact_font_size, 168)
    lines = _fit_lines(setup_words, font_root / setup_font_file, setup_size, max_width)
    y = band.y0 + 56
    for line, font in lines:
        draw.text((image.width // 2, y), line, font=font, fill=setup_fill, anchor="mm")
        y += 88
    impact_font = _fit_font(font_root / impact_font_file, impact, impact_size, max_width)
    impact_y = y + 36
    if impact_y + 70 <= band.y1:
        draw.text((image.width // 2, impact_y), impact, font=impact_font, fill=impact_fill, anchor="mm")


def _fit_lines(
    words: list[str],
    font_path: Path,
    size: int,
    max_width: int,
) -> list[tuple[str, ImageFont.ImageFont]]:
    if not words:
        return []
    lines: list[tuple[str, ImageFont.ImageFont]] = []
    cursor = 0
    while cursor < len(words):
        taken = min(3, len(words) - cursor)
        while taken > 1:
            candidate = " ".join(words[cursor : cursor + taken])
            font = _font(font_path, size)
            if _text_width(candidate, font) <= max_width:
                break
            taken -= 1
        candidate = " ".join(words[cursor : cursor + taken])
        font = _fit_font(font_path, candidate, size, max_width)
        lines.append((candidate, font))
        cursor += taken
    return lines


def _fit_font(font_path: Path, text: str, size: int, max_width: int) -> ImageFont.ImageFont:
    current = size
    font = _font(font_path, current)
    while current > 72 and _text_width(text, font) > max_width:
        current -= 8
        font = _font(font_path, current)
    return font


def _text_width(text: str, font: ImageFont.ImageFont) -> float:
    dummy = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    return float(dummy.textlength(text, font=font))


def _context_image(scene: dict, frame: FrameSize, cache: dict[str, Image.Image]) -> Image.Image:
    key = str(scene.get("context_path") or scene.get("context_prompt") or "context")
    if key in cache:
        return cache[key]
    path = scene.get("context_path")
    if path and Path(path).exists():
        image = Image.open(path).convert("RGBA")
    else:
        image = _draw_context(str(scene.get("context_prompt") or "factory"), frame)
    cache[key] = image
    return image


def _subject_image(scene: dict, palette: PaletteLock, layout: str, beat_index: int) -> Image.Image:
    photo = _load_photographic_subject(scene)
    if photo is not None:
        return photo
    return _draw_hero(
        str(scene.get("hero_object") or "object"),
        palette,
        variant=_variant_for_layout(layout, beat_index),
    )


def _load_photographic_subject(scene: dict) -> Image.Image | None:
    for key in ("hero_path", "subject_path"):
        path = Path(str(scene.get(key) or ""))
        if path.is_file():
            return Image.open(path).convert("RGBA")
    clip = Path(str(scene.get("clip_path") or ""))
    if clip.is_file() and clip.suffix.lower() in {".mp4", ".mov", ".webm"}:
        still = clip.with_suffix(".subject.jpg")
        if not still.exists():
            extract_subject_still(clip, still)
        if still.exists():
            return Image.open(still).convert("RGBA")
    return None


def _paste_subject(image: Image.Image, hero: Image.Image, motion: str, local_frame: int) -> None:
    band = subject_band(image.width, image.height)
    fitted = _fit_inside(hero, band.x1 - band.x0, band.y1 - band.y0)
    rest_x = band.x0 + ((band.x1 - band.x0) - fitted.width) // 2
    rest_y = band.y0 + ((band.y1 - band.y0) - fitted.height) // 2
    progress = min(1.0, local_frame / 8) if motion != "pop" else 1.0
    eased = 1 - (1 - progress) ** 3
    x, y = rest_x, rest_y
    if motion == "drop":
        y = int(band.y0 - fitted.height + (rest_y - (band.y0 - fitted.height)) * eased)
        y = max(band.y0, min(y, rest_y))
    elif motion == "rise":
        y = int(band.y1 - (band.y1 - rest_y) * eased)
        y = max(rest_y, min(y, band.y1 - fitted.height))
    elif motion == "slide":
        x = int(band.x0 - fitted.width + (rest_x - (band.x0 - fitted.width)) * eased)
        x = max(band.x0, min(x, rest_x))
    image.paste(fitted, (x, y), fitted)


def _fit_inside(image: Image.Image, max_width: int, max_height: int) -> Image.Image:
    scale = min(max_width / max(image.width, 1), max_height / max(image.height, 1), 1.0)
    if image.width > max_width or image.height > max_height:
        scale = min(max_width / image.width, max_height / image.height)
    width = max(1, int(image.width * scale))
    height = max(1, int(image.height * scale))
    return image.resize((width, height))


def _draw_hero(hero_object: str, palette: PaletteLock, variant: str = "hero") -> Image.Image:
    image = Image.new("RGBA", (640, 640), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    name = hero_object.lower()
    if variant == "parts":
        return _draw_parts(hero_object, palette)[0]
    if "pencil" in name:
        draw.rounded_rectangle((286, 50, 354, 590), radius=14, fill=(232, 196, 92, 255))
        draw.polygon([(286, 50), (354, 50), (320, 10)], fill=(232, 214, 180, 255))
        draw.rectangle((286, 530, 354, 590), fill=_rgba(palette.accent, 255))
    elif "guitar" in name or "string" in name:
        draw.rounded_rectangle((304, 24, 336, 616), radius=12, fill=(206, 206, 206, 255))
        draw.line((320, 24, 320, 616), fill=_rgba(palette.accent, 255), width=5)
    elif "soda" in name or "can" in name:
        draw.rounded_rectangle((170, 70, 470, 590), radius=48, fill=(214, 218, 224, 255))
        draw.rectangle((170, 250, 470, 400), fill=_rgba(palette.accent, 255))
        draw.ellipse((170, 42, 470, 118), fill=(236, 238, 242, 255))
    else:
        draw.ellipse((40, 40, 600, 600), fill=(246, 246, 242, 255))
        draw.ellipse((130, 100, 280, 230), fill=(255, 255, 255, 255))
        stitch = _rgba(palette.accent, 255)
        draw.arc((110, 80, 370, 560), 200, 340, fill=stitch, width=10)
        draw.arc((270, 80, 530, 560), 200, 340, fill=stitch, width=10)
        for y in range(150, 520, 32):
            draw.line((188, y, 210, y + 12), fill=stitch, width=5)
            draw.line((430, y, 452, y + 12), fill=stitch, width=5)
    image = image.filter(ImageFilter.SMOOTH)
    if variant == "angle":
        image = image.rotate(18, expand=True, resample=Image.Resampling.BICUBIC)
    if variant == "closeup":
        image = image.resize((980, 980))
    if variant == "materials":
        image = _scaled(image, 0.8)
    return image


def _draw_parts(hero_object: str, palette: PaletteLock) -> list[Image.Image]:
    parts = []
    specs = [
        ((220, 220), (210, 168, 120, 255), "ellipse"),
        ((260, 180), (236, 228, 214, 255), "arc"),
        ((240, 240), (236, 228, 214, 255), "cover"),
    ]
    if "pencil" in hero_object.lower():
        specs = [
            ((180, 180), (80, 80, 80, 255), "ellipse"),
            ((220, 80), (232, 196, 92, 255), "cover"),
            ((160, 160), _rgba(palette.accent, 255), "ellipse"),
        ]
    for size, color, kind in specs:
        part = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(part)
        if kind == "ellipse":
            draw.ellipse((8, 8, size[0] - 8, size[1] - 8), fill=color)
        elif kind == "arc":
            draw.arc((10, 10, size[0] - 10, size[1] - 10), 200, 340, fill=color, width=14)
        else:
            draw.rounded_rectangle((8, 8, size[0] - 8, size[1] - 8), radius=28, fill=color)
        parts.append(part)
    return parts


def _draw_context(prompt: str, frame: FrameSize) -> Image.Image:
    image = Image.new("RGBA", (frame.width, frame.height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    ink = (48, 48, 48, 190)
    draw.arc((80, 80, 1000, 700), 200, 340, fill=ink, width=3)
    draw.rectangle((180, 260, 900, 268), fill=ink)
    for index in range(7):
        x = 160 + index * 110
        draw.ellipse((x, 300, x + 70, 370), outline=ink, width=3)
        draw.line((x + 35, 370, x + 35, 520), fill=ink, width=2)
    return image


def _scaled(image: Image.Image, factor: float) -> Image.Image:
    width = max(1, int(image.width * factor))
    height = max(1, int(image.height * factor))
    return image.resize((width, height))


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        fallback = path.with_name("Inter-SemiBold.ttf")
        try:
            return ImageFont.truetype(str(fallback), size)
        except OSError:
            return ImageFont.load_default()


def _rgba(color: str, alpha: int) -> tuple[int, int, int, int]:
    raw = color.lstrip("#")
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), alpha
