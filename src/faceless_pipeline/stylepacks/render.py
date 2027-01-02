"""The shared motion-graphics engine: renders a style pack's video on a beat grid.

Order of work, so problems are caught before the slow part:
1. Build each scene (cutout, headline layout, recipe, colors).
2. Render one settled still per scene and check the layout: text inside the
   safe area, text clear of the picture, enough contrast. Scenes that fail are
   shrunk and checked again.
3. Render a mid-motion still per scene and measure how much moving artwork
   sits behind the words.
4. Render every frame to video.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from faceless_pipeline.stylepacks.beat_grid import BeatGrid
from faceless_pipeline.stylepacks.imaging import draw_stand_in, prepare_cutout
from faceless_pipeline.stylepacks.model import StylePack, TopicPalette
from faceless_pipeline.stylepacks.recipes import (
    RECIPES,
    CountUp,
    SceneContext,
    ease_out_back,
    readable_on,
    suggest_recipe,
)
from faceless_pipeline.stylepacks.typeset import (
    TextLayout,
    format_like,
    layout_headline,
    load_font,
    numeric_value,
)

SAFE_TOP = 190
SAFE_BOTTOM = 420
SAFE_SIDE = 64
MIN_CONTRAST = 3.0
MAX_TEXT_CLUTTER = 0.22
# Largest band of empty paper allowed between the headline and the picture, as a share of the height.
MAX_HEADLINE_GAP = 0.10


@dataclass
class SceneState:
    index: int
    text: str
    hero: str
    recipe_name: str
    background_role: str
    layout: TextLayout
    context: SceneContext
    start: float
    duration: float
    hero_at: float
    setup_color: tuple[int, int, int]
    hero_color: tuple[int, int, int]
    issues: list[str] = field(default_factory=list)
    layers: dict = field(default_factory=dict)


@dataclass
class PackRender:
    video_path: Path
    events: list[tuple[float, str]]
    manifest: list[dict]
    stills: list[Path]
    report: dict


def hex_rgb(color: str) -> tuple[int, int, int]:
    raw = color.lstrip("#")
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)


def contrast_ratio(left: tuple[int, int, int], right: tuple[int, int, int]) -> float:
    def luminance(rgb):
        channels = []
        for value in rgb:
            c = value / 255.0
            channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    a, b = luminance(left), luminance(right)
    high, low = max(a, b), min(a, b)
    return (high + 0.05) / (low + 0.05)


def article_for(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def build_scenes(
    *,
    pack: StylePack,
    scenes: list[dict],
    palette: TopicPalette,
    grid: BeatGrid,
    width: int,
    height: int,
    work_dir: Path,
) -> list[SceneState]:
    colors = {role: hex_rgb(palette.fill(role)) for role in ("paper", "ink", "accent", "second")}
    # Shapes and the accent field use the product's core colour; words on paper use the text accent.
    colors["accent_text"] = hex_rgb(palette.accent)
    states: list[SceneState] = []
    previous = ""
    for index, scene in enumerate(scenes):
        slot = grid.slots[index]
        text = str(scene.get("text") or "").strip()
        hero = str(scene.get("impact_word") or "")
        role = pack.palette.background_pattern[index % len(pack.palette.background_pattern)]
        recipe_name = str(scene.get("layout") or "")
        if recipe_name not in pack.recipes or recipe_name == previous:
            recipe_name = suggest_recipe(text, pack.recipes, previous)
        previous = recipe_name
        layout = _layout(pack, text, hero, width)
        if role == "paper":
            setup_color, hero_color = colors["ink"], colors["accent_text"]
        else:
            field_text = readable_on(colors[role], colors["paper"], colors["ink"])
            setup_color = hero_color = field_text
        # The picture starts right under the headline as set, not under the tallest possible headline.
        region_top = layout.box[3] + 44
        cutout = _scene_cutout(pack, scene, palette, work_dir, index)
        value = scene.get("counter_value")
        if value is None:
            value = numeric_value(layout.hero_text)
        seed = int(hashlib.sha1(f"{index}|{text}".encode()).hexdigest()[:8], 16)
        context = SceneContext(
            width=width,
            height=height,
            duration=slot.duration,
            beat=grid.beat_sec,
            cutout=cutout,
            background_role=role,
            colors=colors,
            region=(SAFE_SIDE, region_top, width - SAFE_SIDE, height - 80),
            seed=seed,
            value=int(value) if value is not None else None,
            hero_text=layout.hero_text,
            label_font=str(pack.font_path(pack.chrome.font or pack.type.setup)),
        )
        # The hero word pops on the cut itself, so the line never reads half-finished.
        hero_at = 0.0
        states.append(
            SceneState(
                index=index,
                text=text,
                hero=layout.hero_text,
                recipe_name=recipe_name,
                background_role=role,
                layout=layout,
                context=context,
                start=slot.start,
                duration=slot.duration,
                hero_at=hero_at,
                setup_color=setup_color,
                hero_color=hero_color,
            )
        )
    return states


def _layout(pack: StylePack, text: str, hero: str, width: int) -> TextLayout:
    t = pack.type
    return layout_headline(
        text=text,
        hero=hero,
        setup_font=pack.font_path(t.setup),
        setup_size=t.setup.size,
        setup_min=t.setup.min_size,
        hero_font=pack.font_path(t.hero),
        hero_size=t.hero.size,
        hero_min=t.hero.min_size,
        hero_variation=t.hero.variation,
        width=width,
        top=t.text_top,
        bottom=t.text_bottom,
        margin=t.side_margin,
        max_words_per_line=t.max_setup_words_per_line,
        line_gap=t.setup.line_gap,
        setup_variation=t.setup.variation,
    )


def _scene_cutout(pack: StylePack, scene: dict, palette: TopicPalette, work_dir: Path, index: int) -> Image.Image:
    destination = work_dir / "cutouts" / f"scene_{index:02d}.png"
    for key in ("hero_path", "subject_path"):
        source = Path(str(scene.get(key) or ""))
        if source.is_file():
            return Image.open(prepare_cutout(source, destination, pack.images.treatment, palette.core_color)).convert(
                "RGBA"
            )
    clip = Path(str(scene.get("clip_path") or ""))
    if clip.is_file() and clip.suffix.lower() in {".mp4", ".mov", ".webm"}:
        still = work_dir / "cutouts" / f"scene_{index:02d}_source.png"
        if not still.exists():
            still.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["ffmpeg", "-y", "-ss", "0.1", "-i", str(clip), "-frames:v", "1", str(still)],
                check=True,
                capture_output=True,
            )
        if still.exists():
            return Image.open(prepare_cutout(still, destination, pack.images.treatment, palette.core_color)).convert("RGBA")
    subject = str(scene.get("hero_object") or scene.get("context_prompt") or "object")
    subject = f"{subject} {scene.get('context_prompt') or ''} {scene.get('text') or ''}"
    return draw_stand_in(subject, palette.core_color, seed=index)


def draw_frame(
    pack: StylePack,
    state: SceneState,
    local: float,
    overall: float,
    total: int,
    object_name: str,
    grain: np.ndarray | None,
) -> Image.Image:
    ctx = state.context
    width, height = ctx.width, ctx.height
    canvas = Image.new("RGBA", (width, height), ctx.colors[state.background_role] + (255,))
    recipe = RECIPES[state.recipe_name]
    if recipe.crosses_text:
        recipe.draw(canvas, ctx, local)
        _draw_text(canvas, state, local)
    else:
        _draw_text(canvas, state, local)
        recipe.draw(canvas, ctx, local)
    _draw_chrome(canvas, pack, state, overall, total, object_name)
    frame = canvas.convert("RGB")
    if grain is not None:
        array = np.asarray(frame).astype(np.int16) + grain
        frame = Image.fromarray(np.clip(array, 0, 255).astype(np.uint8), "RGB")
    return frame


def _draw_text(canvas: Image.Image, state: SceneState, local: float) -> None:
    setup_layer = _run_layer(state, "setup")
    if setup_layer is not None:
        image, x, y = setup_layer
        fade = min(1.0, local / 0.14)
        rise = int((1 - fade) * 26)
        _blit(canvas, image, x, y + rise, fade)
    if local < state.hero_at:
        return
    hero_local = local - state.hero_at
    hero = _hero_layer(state, local)
    if hero is None:
        return
    image, x, y = hero
    grow = ease_out_back(hero_local / 0.24, 1.7)
    scale = 0.55 + 0.45 * grow
    if abs(scale - 1.0) > 0.01:
        scaled = image.resize(
            (max(1, int(image.width * scale)), max(1, int(image.height * scale))), Image.Resampling.BILINEAR
        )
        x += (image.width - scaled.width) // 2
        y += (image.height - scaled.height) // 2
        image = scaled
    _blit(canvas, image, x, y, min(1.0, hero_local / 0.08))


def _run_layer(state: SceneState, role: str):
    if role in state.layers:
        return state.layers[role]
    runs = [run for run in state.layout.runs if run.role == role]
    if not runs:
        state.layers[role] = None
        return None
    x0 = min(run.box[0] for run in runs) - 8
    y0 = min(run.box[1] for run in runs) - 8
    x1 = max(run.box[2] for run in runs) + 8
    y1 = max(run.box[3] for run in runs) + 8
    layer = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for run in runs:
        font = load_font(run.font_path, run.size, run.variation)
        draw.text((run.x - x0, run.baseline - y0), run.text, font=font, fill=state.setup_color, anchor="ls")
    state.layers[role] = (layer, x0, y0)
    return state.layers[role]


def _hero_layer(state: SceneState, local: float):
    run = next((item for item in state.layout.runs if item.role == "hero"), None)
    if run is None:
        return None
    text = run.text
    recipe = RECIPES[state.recipe_name]
    if isinstance(recipe, CountUp):
        value = recipe.counter_value(state.context, local - state.hero_at)
        target = numeric_value(run.text)
        if value is not None and target is not None and value < target:
            text = format_like(run.text, value)
    key = ("hero", text)
    if key in state.layers:
        return state.layers[key]
    font = load_font(run.font_path, run.size, run.variation)
    x0, y0, x1, y1 = run.box
    pad = 24
    layer = Image.new("RGBA", (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    # Keep the number's right edge where the final number ends, so counting never shifts the line.
    full_width = draw.textlength(run.text, font=font)
    now_width = draw.textlength(text, font=font)
    draw.text(
        (run.x - x0 + pad + (full_width - now_width), run.baseline - y0 + pad),
        text,
        font=font,
        fill=state.hero_color,
        anchor="ls",
    )
    state.layers[key] = (layer, x0 - pad, y0 - pad)
    return state.layers[key]


def _blit(canvas: Image.Image, image: Image.Image, x: int, y: int, alpha: float) -> None:
    if alpha <= 0:
        return
    if alpha < 1:
        image = image.copy()
        image.putalpha(image.getchannel("A").point(lambda value, a=alpha: int(value * a)))
    canvas.paste(image, (int(x), int(y)), image)


def _draw_chrome(
    canvas: Image.Image, pack: StylePack, state: SceneState, overall: float, total: int, object_name: str
) -> None:
    chrome = pack.chrome
    if not chrome.header and not chrome.counter and chrome.progress_kind == "none":
        return
    ctx = state.context
    draw = ImageDraw.Draw(canvas)
    text_color = ctx.ink_on_background()
    font = load_font(str(pack.font_path(chrome.font or pack.type.setup)), (chrome.font or pack.type.setup).size)
    left, right = SAFE_SIDE + 8, ctx.width - SAFE_SIDE - 8
    if chrome.header:
        header = chrome.header.format(object=object_name, a_object=f"{article_for(object_name)} {object_name}")
        draw.text((left, chrome.header_y), header, font=font, fill=text_color, anchor="ls")
    if chrome.counter:
        draw.text((right, chrome.header_y), f"{state.index + 1} / {total}", font=font, fill=text_color, anchor="rs")
    if chrome.progress_kind == "chevrons":
        count = chrome.progress_count
        step = (right - left) / count
        filled = int(round(count * min(max(overall, 0.0), 1.0)))
        if state.background_role == "paper":
            on = ctx.colors.get("accent_text", ctx.colors["accent"])
        elif state.background_role == "accent":
            on = ctx.readable_on(ctx.colors["accent"])
        else:
            on = ctx.colors["accent"]
        off = tuple(
            int(c * 0.35 + b * 0.65) for c, b in zip(text_color, ctx.colors[state.background_role], strict=True)
        )
        size = chrome.progress_size
        for index in range(count):
            x = left + index * step + step / 2
            y = chrome.progress_y
            color = on if index < filled else off
            draw.line(
                ((x - size * 0.22, y - size * 0.4), (x + size * 0.22, y), (x - size * 0.22, y + size * 0.4)),
                fill=color,
                width=max(4, size // 6),
                joint="curve",
            )


def chrome_box(pack: StylePack, width: int) -> dict:
    top = pack.chrome.header_y - (pack.chrome.font or pack.type.setup).size - 4
    bottom = pack.chrome.progress_y + pack.chrome.progress_size
    return {"x0": SAFE_SIDE, "y0": top, "x1": width - SAFE_SIDE, "y1": bottom, "role": "chrome"}


def check_scene(state: SceneState, width: int, height: int) -> list[str]:
    issues = []
    x0, y0, x1, y1 = state.layout.box
    if x0 < SAFE_SIDE or y0 < SAFE_TOP or x1 > width - SAFE_SIDE or y1 > height - SAFE_BOTTOM:
        issues.append("text leaves the safe area")
    sx0, sy0, sx1, sy1 = RECIPES[state.recipe_name].settled_box(state.context)
    if x0 < sx1 and x1 > sx0 and y0 < sy1 and y1 > sy0:
        issues.append("text overlaps the picture")
    background = state.context.colors[state.background_role]
    if (
        contrast_ratio(state.setup_color, background) < MIN_CONTRAST
        or contrast_ratio(state.hero_color, background) < MIN_CONTRAST
    ):
        issues.append("text contrast is too low")
    return issues


def headline_gap(state: SceneState) -> float:
    """Share of the frame height left empty between the headline and the settled picture."""

    recipe = RECIPES[state.recipe_name]
    if recipe.fills_by_motion:
        return 0.0
    top = recipe.settled_box(state.context)[1]
    return max(0.0, top - state.layout.box[3]) / state.context.height


def text_clutter(frame: Image.Image, state: SceneState) -> float:
    """Share of the headline box covered by artwork rather than paper or type."""

    x0, y0, x1, y1 = state.layout.box
    crop = np.asarray(frame.crop((x0, y0, x1, y1))).astype(np.int16)
    background = np.array(state.context.colors[state.background_role], dtype=np.int16)
    colors = [background, np.array(state.setup_color, dtype=np.int16), np.array(state.hero_color, dtype=np.int16)]
    distance = np.min(np.stack([np.abs(crop - color).sum(axis=2) for color in colors]), axis=0)
    return float((distance > 90).mean())


def render_pack_video(
    *,
    pack: StylePack,
    scenes: list[dict],
    palette: TopicPalette,
    grid: BeatGrid,
    width: int,
    height: int,
    destination: Path,
    work_dir: Path,
    object_name: str,
) -> PackRender:
    work_dir.mkdir(parents=True, exist_ok=True)
    states = build_scenes(
        pack=pack, scenes=scenes, palette=palette, grid=grid, width=width, height=height, work_dir=work_dir
    )
    grain = _grain(width, height, pack.grain)
    total = len(states)
    stills_dir = work_dir / "stills"
    stills_dir.mkdir(parents=True, exist_ok=True)
    stills: list[Path] = []
    checks: list[dict] = []
    for state in states:
        for _attempt in range(4):
            state.issues = check_scene(state, width, height)
            if not state.issues:
                break
            state.context.scale *= 0.86
            state.context.cache.clear()
        settle = min(state.duration - 0.05, max(0.9, state.duration * 0.72))
        still = draw_frame(pack, state, settle, (state.start + settle) / grid.total_sec, total, object_name, grain)
        path = stills_dir / f"scene_{state.index:02d}.png"
        still.save(path)
        stills.append(path)
        clutter = 0.0
        for step, motion_at in enumerate((0.1, 0.22, min(state.duration * 0.35, 0.8))):
            moving = draw_frame(
                pack, state, motion_at, (state.start + motion_at) / grid.total_sec, total, object_name, grain
            )
            if step == 1:
                moving.save(stills_dir / f"scene_{state.index:02d}_motion.png")
            clutter = max(clutter, text_clutter(moving, state))
        checks.append(
            {
                "scene": state.index + 1,
                "recipe": state.recipe_name,
                "background": state.background_role,
                "issues": list(state.issues),
                "scale": round(state.context.scale, 3),
                "mid_motion_text_clutter": round(clutter, 3),
                "mid_motion_ok": clutter <= MAX_TEXT_CLUTTER,
                "headline_gap": round(headline_gap(state), 3),
                "fills_frame": headline_gap(state) <= MAX_HEADLINE_GAP,
            }
        )
    _contact_sheet(stills, stills_dir / "contact_sheet.jpg")
    events = _events(pack, states)
    _encode(pack, states, grid, width, height, destination, object_name, grain)
    manifest = [_manifest_entry(pack, state, width) for state in states]
    report = {
        "pack": pack.pack_id,
        "grid": {
            "bpm": grid.bpm,
            "music_start_sec": grid.music_start,
            "total_sec": grid.total_sec,
            "scenes": [{"start": slot.start, "end": slot.end, "beats": slot.beats} for slot in grid.slots],
        },
        "checks": checks,
        "layout_ok": all(not item["issues"] for item in checks),
        "mid_motion_ok": all(item["mid_motion_ok"] for item in checks),
    }
    (work_dir / "pack_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (work_dir / "pack_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return PackRender(video_path=destination, events=events, manifest=manifest, stills=stills, report=report)


def _events(pack: StylePack, states: list[SceneState]) -> list[tuple[float, str]]:
    mapping = {"land": pack.sfx.land, "hero": pack.sfx.hero_pop, "cut": pack.sfx.cut}
    events: list[tuple[float, str]] = []
    for state in states:
        if mapping["cut"] and state.index > 0:
            events.append((state.start, mapping["cut"]))
        if mapping["hero"]:
            events.append((state.start + state.hero_at, mapping["hero"]))
        for local, kind in RECIPES[state.recipe_name].events(state.context):
            effect = mapping.get(kind, kind)
            if effect and local < state.duration:
                events.append((state.start + local, effect))
    return sorted(events)


def _manifest_entry(pack: StylePack, state: SceneState, width: int) -> dict:
    x0, y0, x1, y1 = state.layout.box
    sx0, sy0, sx1, sy1 = RECIPES[state.recipe_name].settled_box(state.context)
    background = state.context.colors[state.background_role]
    return {
        "text": state.text,
        "beat_text": state.text,
        "recipe": state.recipe_name,
        "text_boxes": [{"x0": x0, "y0": y0, "x1": x1, "y1": y1, "role": "title"}],
        "subject_boxes": [{"x0": sx0, "y0": sy0, "x1": sx1, "y1": sy1, "role": "subject"}],
        "graphic_boxes": [chrome_box(pack, width)],
        "contrast_ratios": [
            round(contrast_ratio(state.setup_color, background), 2),
            round(contrast_ratio(state.hero_color, background), 2),
        ],
        "start_sec": state.start,
        "end_sec": state.start + state.duration,
    }


def _encode(pack, states, grid, width, height, destination, object_name, grain) -> None:
    fps = pack.fps
    frames = int(round(grid.total_sec * fps))
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        str(destination),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert process.stdin is not None
    try:
        total = len(states)
        for index in range(frames):
            seconds = index / fps
            slot = grid.slot_at(seconds)
            state = states[slot.index]
            frame = draw_frame(pack, state, seconds - state.start, seconds / grid.total_sec, total, object_name, grain)
            process.stdin.write(frame.tobytes())
        process.stdin.close()
        stderr = process.stderr.read() if process.stderr else b""
        if process.wait() != 0:
            raise RuntimeError(stderr.decode("utf-8", errors="replace")[-2000:])
    finally:
        if process.poll() is None:
            process.kill()


def _grain(width: int, height: int, amount: float) -> np.ndarray | None:
    if amount <= 0:
        return None
    rng = np.random.default_rng(1872)
    noise = rng.standard_normal((height, width)).astype(np.float32) * (amount * 255)
    return np.repeat(noise[..., None], 3, axis=2).astype(np.int16)


def _contact_sheet(paths: list[Path], destination: Path, columns: int = 4) -> None:
    if not paths:
        return
    thumb_w, thumb_h = 270, 480
    rows = (len(paths) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * thumb_w, rows * thumb_h), (12, 12, 12))
    for index, path in enumerate(paths):
        image = Image.open(path).convert("RGB").resize((thumb_w, thumb_h))
        sheet.paste(image, ((index % columns) * thumb_w, (index // columns) * thumb_h))
    sheet.save(destination, quality=88)
