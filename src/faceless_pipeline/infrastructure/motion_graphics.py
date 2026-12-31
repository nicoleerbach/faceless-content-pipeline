"""Forged Story motion-graphics renderer: flat fields, grayscale context, glossy hero, huge type."""

from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from faceless_pipeline.infrastructure.brand_frames import fonts_dir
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
    hero_cache: dict[str, Image.Image] = {}
    context_cache: dict[str, Image.Image] = {}
    try:
        written = 0
        for index, scene in enumerate(scenes):
            start_frame = written
            end_frame = total_frames if index == len(scenes) - 1 else min(total_frames, start_frame + scene_frames)
            events.append((start_frame / fps, "whoosh"))
            hero = _hero_image(scene, palette, hero_cache)
            context = _context_image(scene, frame, context_cache)
            for frame_index in range(start_frame, end_frame):
                local = frame_index - start_frame
                image, pop_events = _draw_frame(
                    scene=scene,
                    palette=palette,
                    frame=frame,
                    hero=hero,
                    context=context,
                    local_frame=local,
                    scene_frames=max(end_frame - start_frame, 1),
                    font_root=font_root,
                    time_sec=frame_index / fps,
                    alignment=alignment or [],
                )
                if local == 0:
                    events.extend((frame_index / fps, kind) for kind in pop_events)
                process.stdin.write(image.tobytes())
                written += 1
        if written == 0:
            blank = Image.new("RGB", (frame.width, frame.height), palette.white)
        else:
            blank = image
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


def paint_hero_cutout(path: Path, hero_object: str, palette: PaletteLock) -> None:
    image = _draw_hero(hero_object, palette)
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
    hero: Image.Image,
    context: Image.Image,
    local_frame: int,
    scene_frames: int,
    font_root: Path,
    time_sec: float,
    alignment: list[dict],
) -> tuple[Image.Image, list[str]]:
    background = palette.fill(str(scene.get("background") or "white"))
    image = Image.new("RGB", (frame.width, frame.height), background)
    if scene.get("graphic") != "grid":
        context_layer = context.copy()
        image.paste(context_layer, (0, 420), context_layer)
    graphic = str(scene.get("graphic") or "none")
    events: list[str] = []
    if graphic == "circle":
        _draw_circle(image, palette, str(scene.get("background") or "white"))
        events.append("click")
    if graphic == "grid":
        _draw_grid(image, hero, local_frame)
        events.append("click")
    if graphic == "counter":
        _draw_counter(image, scene, palette, local_frame, scene_frames, font_root)
        events.append("click")
    if graphic not in {"grid", "counter"}:
        _paste_hero(image, hero, scene, local_frame, scene_frames)
        if str(scene.get("motion") or "pop") in {"drop", "rise", "slide"} and local_frame == 4:
            events.append("thud")
    _draw_type(image, scene, palette, font_root, time_sec, alignment, local_frame)
    events.append("click")
    return image, events


def _paste_hero(image: Image.Image, hero: Image.Image, scene: dict, local_frame: int, scene_frames: int) -> None:
    motion = str(scene.get("motion") or "pop")
    progress = min(1.0, local_frame / 8) if motion != "pop" else 1.0
    eased = 1 - (1 - progress) ** 3
    rest_x = (image.width - hero.width) // 2
    rest_y = 1040
    x, y = rest_x, rest_y
    if motion == "drop":
        y = int(-hero.height + (rest_y + hero.height) * eased)
    elif motion == "rise":
        y = int(image.height - (image.height - rest_y) * eased)
    elif motion == "slide":
        x = int(-hero.width + (rest_x + hero.width) * eased)
    if motion != "pop" and progress < 1:
        blur = hero.copy()
        for trail in range(1, 4):
            ghost = blur.copy()
            ghost.putalpha(ghost.getchannel("A").point(lambda value, t=trail: int(value * (0.28 / t))))
            image.paste(ghost, (x, y - trail * 18 if motion == "drop" else y), ghost)
    image.paste(hero, (x, y), hero)


def _draw_circle(image: Image.Image, palette: PaletteLock, background: str) -> None:
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    cx, cy, radius = image.width // 2, 1300, 390
    fill = palette.white if background == "accent" else palette.accent
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=_rgba(fill, 255))
    image.paste(Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB"))


def _draw_grid(image: Image.Image, hero: Image.Image, local_frame: int) -> None:
    thumb = hero.resize((168, 168))
    cols, rows = 5, 6
    visible = min(cols * rows, 5 + local_frame // 2)
    start_x = (image.width - cols * 190) // 2
    start_y = 680
    for index in range(visible):
        col, row = index % cols, index // cols
        image.paste(thumb, (start_x + col * 190, start_y + row * 180), thumb)


def _draw_counter(
    image: Image.Image,
    scene: dict,
    palette: PaletteLock,
    local_frame: int,
    scene_frames: int,
    font_root: Path,
) -> None:
    target = int(scene.get("counter_value") or 108)
    progress = min(1.0, local_frame / max(scene_frames * 0.7, 1))
    value = int(target * progress)
    draw = ImageDraw.Draw(image)
    font = _font(font_root / "Inter-SemiBold.ttf", 220)
    fill = palette.white if scene.get("background") != "white" else palette.black
    draw.text((image.width // 2, 1240), str(value), font=font, fill=fill, anchor="mm")


def _draw_type(
    image: Image.Image,
    scene: dict,
    palette: PaletteLock,
    font_root: Path,
    time_sec: float,
    alignment: list[dict],
    local_frame: int,
) -> None:
    words = str(scene.get("text") or "").split()
    if not words:
        return
    visible = _visible_word_count(words, time_sec, alignment, local_frame)
    shown = words[:visible]
    if not shown:
        return
    impact = str(scene.get("impact_word") or shown[-1]).strip(".").lower()
    setup_font = _font(font_root / "Inter-SemiBold.ttf", 118)
    impact_font = _font(font_root / "GreatVibes-Regular.ttf", 248)
    background = str(scene.get("background") or "white")
    setup_fill = palette.black if background == "white" else palette.white
    impact_fill = palette.accent if background != "accent" else palette.white
    draw = ImageDraw.Draw(image)
    setup_words = [word for word in shown if word.strip(".").lower() != impact]
    impact_shown = any(word.strip(".").lower() == impact for word in shown)
    y = 260
    if setup_words:
        for line in _wrap_setup(" ".join(setup_words), setup_font, image.width - 120):
            draw.text((image.width // 2, y), line, font=setup_font, fill=setup_fill, anchor="mm")
            y += 130
        y += 40
    if impact_shown:
        draw.text((image.width // 2, y), impact, font=impact_font, fill=impact_fill, anchor="mm")


def _visible_word_count(words: list[str], time_sec: float, alignment: list[dict], local_frame: int) -> int:
    if alignment:
        spoken = [item for item in alignment if item["start"] <= time_sec + 0.02]
        # Count how many of this beat's words have been spoken by matching order locally.
        return min(len(words), max(1, local_frame // 8 + 1, min(len(spoken), len(words))))
    return min(len(words), local_frame // 8 + 1)


def _hero_image(scene: dict, palette: PaletteLock, cache: dict[str, Image.Image]) -> Image.Image:
    key = str(scene.get("hero_path") or scene.get("hero_object") or "object")
    if key in cache:
        return cache[key]
    path = scene.get("hero_path")
    if path and Path(path).exists() and scene.get("hero_source") in {"grok_imagine", "higgsfield"}:
        image = Image.open(path).convert("RGBA")
    else:
        image = _draw_hero(str(scene.get("hero_object") or "object"), palette)
    cache[key] = image
    return image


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


def _draw_hero(hero_object: str, palette: PaletteLock) -> Image.Image:
    image = Image.new("RGBA", (640, 640), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    name = hero_object.lower()
    if "pencil" in name:
        draw.rounded_rectangle((286, 50, 354, 590), radius=14, fill=(232, 196, 92, 255))
        draw.polygon([(286, 50), (354, 50), (320, 10)], fill=(232, 214, 180, 255))
        draw.rectangle((286, 530, 354, 590), fill=_rgba(palette.accent, 255))
        return image
    if "guitar" in name or "string" in name:
        draw.rounded_rectangle((304, 24, 336, 616), radius=12, fill=(206, 206, 206, 255))
        draw.line((320, 24, 320, 616), fill=_rgba(palette.accent, 255), width=5)
        return image
    if "soda" in name or "can" in name:
        draw.rounded_rectangle((170, 70, 470, 590), radius=48, fill=(214, 218, 224, 255))
        draw.rectangle((170, 250, 470, 400), fill=_rgba(palette.accent, 255))
        draw.ellipse((170, 42, 470, 118), fill=(236, 238, 242, 255))
        draw.ellipse((210, 58, 300, 96), fill=(255, 255, 255, 80))
        return image
    draw.ellipse((40, 40, 600, 600), fill=(246, 246, 242, 255))
    draw.ellipse((130, 100, 280, 230), fill=(255, 255, 255, 255))
    stitch = _rgba(palette.accent, 255)
    draw.arc((110, 80, 370, 560), 200, 340, fill=stitch, width=10)
    draw.arc((270, 80, 530, 560), 200, 340, fill=stitch, width=10)
    for y in range(150, 520, 32):
        draw.line((188, y, 210, y + 12), fill=stitch, width=5)
        draw.line((430, y, 452, y + 12), fill=stitch, width=5)
    return image.filter(ImageFilter.SMOOTH)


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
    draw.text((120, 40), prompt[:42], fill=(90, 90, 90, 90))
    return image


def _wrap_setup(text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    dummy = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    lines = [words[0]]
    for word in words[1:]:
        trial = f"{lines[-1]} {word}"
        if dummy.textlength(trial, font=font) <= max_width:
            lines[-1] = trial
        else:
            lines.append(word)
    return lines[:3]


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default()


def _rgba(color: str, alpha: int) -> tuple[int, int, int, int]:
    raw = color.lstrip("#")
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), alpha
