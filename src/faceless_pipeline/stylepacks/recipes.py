"""Scene recipes: the animation each scene plays under its headline.

A recipe draws one frame of a scene from the local time ``t``. It gets the
scene's cutout photo, the locked palette and the subject area, and reports the
box its finished drawing fills so the layout checks can test it against the
text. Recipes are generic: any pack can list any of them, and a new look adds
a recipe here only when none of these fit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw, ImageFont

Box = tuple[int, int, int, int]


@dataclass
class SceneContext:
    width: int
    height: int
    duration: float
    beat: float
    cutout: Image.Image
    background_role: str
    colors: dict[str, tuple[int, int, int]]
    region: Box
    seed: int
    value: int | None = None
    hero_text: str = ""
    label_font: str = ""
    scale: float = 1.0
    cache: dict = field(default_factory=dict)

    def ink_on_background(self) -> tuple[int, int, int]:
        if self.background_role == "paper":
            return self.colors["ink"]
        return self.readable_on(self.colors[self.background_role])

    def readable_on(self, fill: tuple[int, int, int]) -> tuple[int, int, int]:
        """Paper on a dark or saturated fill, ink on a light one such as pencil yellow."""

        return readable_on(fill, self.colors["paper"], self.colors["ink"])

    def pop_color(self) -> tuple[int, int, int]:
        """The product colour to draw with: the core colour on paper, a readable colour on colored fields."""

        if self.background_role == "paper":
            return self.colors["accent"]
        return self.readable_on(self.colors[self.background_role])

    def fitted(self, key: str, max_w: int, max_h: int) -> Image.Image:
        cache_key = (key, max_w, max_h, self.scale)
        if cache_key not in self.cache:
            image = self.cutout
            factor = min(max_w * self.scale / image.width, max_h * self.scale / image.height)
            size = (max(1, int(image.width * factor)), max(1, int(image.height * factor)))
            self.cache[cache_key] = image.resize(size, Image.Resampling.LANCZOS)
        return self.cache[cache_key]


def _luminance(rgb: tuple[int, int, int]) -> float:
    channels = []
    for value in rgb:
        c = value / 255.0
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def readable_on(
    fill: tuple[int, int, int], paper: tuple[int, int, int], ink: tuple[int, int, int], min_ratio: float = 3.0
) -> tuple[int, int, int]:
    """Paper when it clears ``min_ratio`` on ``fill``, else ink, else whichever contrasts more."""

    def ratio(a, b):
        high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
        return (high + 0.05) / (low + 0.05)

    if ratio(paper, fill) >= min_ratio:
        return paper
    return ink if ratio(ink, fill) >= ratio(paper, fill) else paper


def ease_out_cubic(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def ease_out_back(x: float, overshoot: float = 1.6) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 + (overshoot + 1) * (x - 1) ** 3 + overshoot * (x - 1) ** 2


def ease_in_quad(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x


def _paste(canvas: Image.Image, image: Image.Image, x: int, y: int, alpha: float = 1.0) -> None:
    if alpha <= 0:
        return
    if alpha < 1:
        image = image.copy()
        image.putalpha(image.getchannel("A").point(lambda value, a=alpha: int(value * a)))
    canvas.paste(image, (int(x), int(y)), image)


def _paste_below(canvas: Image.Image, image: Image.Image, x: int, y: int, top: int) -> None:
    """Paste only the part below ``top`` so moving art never crosses the headline."""

    if y >= top:
        _paste(canvas, image, x, y)
        return
    cut = top - y
    if cut >= image.height:
        return
    _paste(canvas, image.crop((0, cut, image.width, image.height)), x, top)


def _scaled(image: Image.Image, factor: float) -> Image.Image:
    factor = max(factor, 0.01)
    return image.resize(
        (max(1, int(image.width * factor)), max(1, int(image.height * factor))), Image.Resampling.BILINEAR
    )


class Recipe:
    name = "recipe"
    # True when the recipe's items may pass behind the headline.
    crosses_text = False
    # True when moving copies fill the space under the headline, so no gap is measured.
    fills_by_motion = False

    def draw(self, canvas: Image.Image, ctx: SceneContext, t: float) -> None:
        raise NotImplementedError

    def settled_box(self, ctx: SceneContext) -> Box:
        raise NotImplementedError

    def events(self, ctx: SceneContext) -> list[tuple[float, str]]:
        return []


class HeroDrop(Recipe):
    """The object drops into place with a small bounce, from just under the headline."""

    name = "hero_drop"

    def _rest(self, ctx: SceneContext) -> tuple[Image.Image, int, int]:
        x0, y0, x1, y1 = ctx.region
        image = ctx.fitted("hero", int((x1 - x0) * 1.15), int((y1 - y0) * 0.97))
        # Any space left over goes mostly below, so the photo sits close under the headline.
        return image, (ctx.width - image.width) // 2, y0 + int(((y1 - y0) - image.height) * 0.25)

    def draw(self, canvas, ctx, t):
        image, x, rest_y = self._rest(ctx)
        top = ctx.region[1]
        start = top - image.height
        progress = ease_out_back(t / 0.42, 1.2)
        y = start + (rest_y - start) * progress
        _paste_below(canvas, image, x, int(y), top - 24)

    def settled_box(self, ctx):
        image, x, y = self._rest(ctx)
        return (x, y, x + image.width, y + image.height)

    def events(self, ctx):
        return [(0.3, "land")]


class HandReveal(Recipe):
    """The photo rises from the bottom edge and stays anchored there."""

    name = "hand_reveal"

    def _rest(self, ctx):
        x0, y0, x1, y1 = ctx.region
        # Fill the height under the headline; a wide photo may run past the side edges a little.
        image = ctx.fitted("hand", int(ctx.width * 1.32), int((ctx.height - y0) * 1.0))
        return image, (ctx.width - image.width) // 2, ctx.height - image.height + int(image.height * 0.03)

    def draw(self, canvas, ctx, t):
        image, x, rest_y = self._rest(ctx)
        progress = ease_out_cubic(t / 0.5)
        y = ctx.height + (rest_y - ctx.height) * progress
        _paste(canvas, image, x, int(y))

    def settled_box(self, ctx):
        image, x, y = self._rest(ctx)
        return (max(0, x), y, min(ctx.width, x + image.width), min(ctx.height, y + image.height))


class AccentDisc(Recipe):
    """A big accent disc with a ring of stitch chevrons, the photo rising over it."""

    name = "accent_disc"

    def draw(self, canvas, ctx, t):
        x0, y0, x1, y1 = ctx.region
        cx, cy = ctx.width // 2, y0 + int((y1 - y0) * 0.5)
        radius = int(min(x1 - x0, y1 - y0) * 0.45 * ctx.scale)
        grow = ease_out_back(t / 0.36, 1.4)
        draw = ImageDraw.Draw(canvas)
        r = int(radius * grow)
        if r > 2:
            draw.ellipse(
                (cx - r, cy - r, cx + r, cy + r),
                fill=ctx.colors["accent"] if ctx.background_role != "accent" else ctx.readable_on(ctx.colors["accent"]),
            )
        ring = int(radius * 1.2)
        count = 84
        shown = int(count * min(1.0, t / max(ctx.duration * 0.45, 0.1)))
        spin = t * 0.25
        for index in range(shown):
            angle = 2 * math.pi * index / count + spin
            _chevron(
                draw,
                cx + ring * math.cos(angle),
                cy + ring * math.sin(angle),
                angle + math.pi / 2,
                int(28 * ctx.scale),
                ctx.pop_color(),
                width=max(3, int(6 * ctx.scale)),
            )
        HandReveal().draw(canvas, ctx, max(0.0, t - 0.12))

    def settled_box(self, ctx):
        box = HandReveal().settled_box(ctx)
        x0, y0, x1, y1 = ctx.region
        cy = y0 + int((y1 - y0) * 0.5)
        ring = int(min(x1 - x0, y1 - y0) * 0.45 * ctx.scale * 1.16) + 20
        return (min(box[0], ctx.width // 2 - ring), min(box[1], cy - ring), max(box[2], ctx.width // 2 + ring), box[3])


class TickRing(Recipe):
    """Radial ticks fill in clockwise around the object, like a dial."""

    name = "tick_ring"

    def _geometry(self, ctx):
        x0, y0, x1, y1 = ctx.region
        cx, cy = ctx.width // 2, y0 + int((y1 - y0) * 0.42)
        radius = int(min(x1 - x0, y1 - y0) * 0.40 * ctx.scale)
        return cx, cy, radius

    def draw(self, canvas, ctx, t):
        cx, cy, radius = self._geometry(ctx)
        draw = ImageDraw.Draw(canvas)
        count = 40
        shown = int(count * min(1.0, t / max(ctx.duration * 0.55, 0.1)))
        for index in range(shown):
            angle = -math.pi / 2 + 2 * math.pi * index / count
            inner, outer = radius * 0.82, radius * 1.02
            draw.line(
                (
                    cx + inner * math.cos(angle),
                    cy + inner * math.sin(angle),
                    cx + outer * math.cos(angle),
                    cy + outer * math.sin(angle),
                ),
                fill=ctx.pop_color(),
                width=12,
            )
        image = ctx.fitted("dial", int(radius * 1.6), int(radius * 1.6))
        pop = ease_out_back(t / 0.3, 1.3)
        scaled = _scaled(image, 0.6 + 0.4 * pop)
        _paste(canvas, scaled, cx - scaled.width // 2, cy - scaled.height // 2)

    def settled_box(self, ctx):
        cx, cy, radius = self._geometry(ctx)
        outer = int(radius * 1.02) + 6
        return (cx - outer, cy - outer, cx + outer, cy + outer)


class TileGrid(Recipe):
    """Copies of the object fill the lower frame row by row: a sense of quantity."""

    name = "tile_grid"

    def _tiles(self, ctx):
        x0, y0, x1, y1 = ctx.region
        size = int(62 * ctx.scale)
        gap = int(size * 0.1)
        step = size + gap
        cols = ctx.width // step + 2
        rows = (ctx.height - y0) // step + 1
        offset_x = (ctx.width - cols * step) // 2
        return size, step, cols, rows, offset_x, y0

    def draw(self, canvas, ctx, t):
        size, step, cols, rows, offset_x, top = self._tiles(ctx)
        tile = ctx.fitted("tile", size, size)
        fill_time = max(ctx.duration * 0.45, 0.3)
        for row in range(rows):
            appear = fill_time * row / max(rows, 1)
            if t < appear:
                break
            local = min(1.0, (t - appear) / 0.1)
            scaled = tile if local >= 1 else _scaled(tile, 0.5 + 0.5 * local)
            for col in range(cols):
                x = offset_x + col * step + (step - scaled.width) // 2
                y = top + row * step + (step - scaled.height) // 2
                _paste(canvas, scaled, x, y)

    def settled_box(self, ctx):
        size, step, cols, rows, offset_x, top = self._tiles(ctx)
        return (0, top, ctx.width, ctx.height)


class RainPile(Recipe):
    """Many small copies rain down and pile up at the bottom."""

    name = "rain_pile"
    crosses_text = True
    # Copies keep falling through the space above the heap, so it is never empty paper.
    fills_by_motion = True

    def _plan(self, ctx):
        if "rain" in ctx.cache:
            return ctx.cache["rain"]
        rng = np.random.default_rng(ctx.seed)
        size = int(150 * ctx.scale)
        items = []
        # A loose heap: fuller in the middle, scattered at the edges.
        # The heap rises most of the way up to the headline, so the frame stays full (issue #35).
        peak = (ctx.height - ctx.region[1]) * 0.86
        for _ in range(84):
            x = int(rng.uniform(-size * 0.3, ctx.width - size * 0.7))
            centre = 1 - abs((x + size / 2) / ctx.width - 0.5) * 1.2
            height = max(peak - size, size) * (0.3 + 0.7 * max(centre, 0.15))
            y = int(ctx.height - size * 0.7 - rng.uniform(0, height))
            items.append((x, y, float(rng.uniform(0.0, 1.0)) + (ctx.height - y) / ctx.height * 0.6))
        airborne = [
            (int(rng.integers(-size // 3, ctx.width - size // 2)), float(rng.uniform(0, 1.6))) for _ in range(16)
        ]
        ctx.cache["rain"] = (size, items, airborne)
        return ctx.cache["rain"]

    def draw(self, canvas, ctx, t):
        size, items, airborne = self._plan(ctx)
        tile = ctx.fitted("rain", size, size)
        text_bottom = ctx.region[1]
        for x, rest_y, start in sorted(items, key=lambda item: -item[1]):
            if t < start:
                continue
            fall = ease_in_quad((t - start) / 0.55)
            y = -size + (rest_y + size) * fall
            _paste(canvas, tile, x, int(y), _fade_in_text_band(y, size, text_bottom))
        cycle = 1.6
        for x, phase in airborne:
            local = ((t + phase) % cycle) / cycle
            y = -size + (ctx.height * 0.8) * local
            _paste(canvas, tile, x, int(y), _fade_in_text_band(y, size, text_bottom) * min(1.0, t / 0.2))

    def settled_box(self, ctx):
        size, items, _ = self._plan(ctx)
        top = min(item[1] for item in items)
        return (0, top, ctx.width, ctx.height)

    def events(self, ctx):
        return [(0.55, "land")]


class CountUp(Recipe):
    """The hero number counts up while the object pops in below it."""

    name = "count_up"

    def draw(self, canvas, ctx, t):
        HeroDrop().draw(canvas, ctx, t)

    def settled_box(self, ctx):
        return HeroDrop().settled_box(ctx)

    def events(self, ctx):
        return HeroDrop().events(ctx)

    def counter_value(self, ctx: SceneContext, t: float) -> int | None:
        if ctx.value is None:
            return None
        progress = ease_out_cubic(t / max(ctx.duration * 0.4, 0.2))
        return int(round(ctx.value * progress))


class DayRow(Recipe):
    """A row of day circles pops in under a large photo of the object.

    A week shows seven circles, M to S. A line about two to six days (the hero
    number, or a word like "three") shows that many numbered circles instead,
    drawn larger, so the count on screen matches the line.
    """

    name = "day_row"
    labels = ("M", "T", "W", "T", "F", "S", "S")

    def _labels(self, ctx) -> tuple[str, ...]:
        days = ctx.value if ctx.value is not None else _WORD_NUMBERS.get(ctx.hero_text.strip().lower())
        if days is not None and 2 <= int(days) <= 6:
            return tuple(str(day) for day in range(1, int(days) + 1))
        return self.labels

    def _geometry(self, ctx):
        x0, y0, x1, y1 = ctx.region
        count = len(self._labels(ctx))
        diameter = int(min(112 * 7 / count, 200) * ctx.scale)
        gap = int(diameter * 0.16)
        total = count * diameter + (count - 1) * gap
        left = (ctx.width - total) // 2
        # A count of days puts the circles low, with the photo filling the space above them.
        share = 0.80
        y = y0 + int((y1 - y0) * share)
        return diameter, gap, left, y

    def draw(self, canvas, ctx, t):
        labels = self._labels(ctx)
        diameter, gap, left, y = self._geometry(ctx)
        draw = ImageDraw.Draw(canvas)
        font = _label_font(ctx, int(diameter * 0.44))
        circle = ctx.colors["accent"] if ctx.background_role != "accent" else ctx.readable_on(ctx.colors["accent"])
        letter = ctx.readable_on(circle)
        step = ctx.beat * 0.5 * 7 / len(labels)
        for index, label in enumerate(labels):
            appear = index * step
            if t < appear:
                continue
            grow = ease_out_back((t - appear) / 0.2, 1.5)
            r = int(diameter / 2 * grow)
            cx = left + index * (diameter + gap) + diameter // 2
            cy = y + diameter // 2
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=circle)
            if grow > 0.8:
                draw.text((cx, cy), label, font=font, fill=letter, anchor="mm")
        photo, px, py = self._photo(ctx, y)
        rise = ease_out_cubic(t / 0.35)
        _paste(canvas, photo, px, py + int((1 - rise) * 60), alpha=rise)

    def _photo(self, ctx, y):
        """The photo stands large above the circles and fills the frame (issue #35).

        It no longer rolls small across them: most objects (a mixer, a kiln) don't roll.
        """

        x0, y0, x1, _ = ctx.region
        photo = ctx.fitted("stand", int((x1 - x0) * 0.9 / ctx.scale), int(max(y - y0 - 36, 80) / ctx.scale))
        return photo, (ctx.width - photo.width) // 2, y - 28 - photo.height

    def settled_box(self, ctx):
        count = len(self._labels(ctx))
        diameter, gap, left, y = self._geometry(ctx)
        photo, px, py = self._photo(ctx, y)
        row_right = left + count * diameter + (count - 1) * gap
        return (min(left, px), py, max(row_right, px + photo.width), y + diameter)


_WORD_NUMBERS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}


class Stamp(Recipe):
    """The object sits still, then a round stamp slams onto it."""

    name = "stamp"

    def draw(self, canvas, ctx, t):
        HeroDrop().draw(canvas, ctx, t)
        slam_at = ctx.beat * 2
        if t < slam_at:
            return
        x0, y0, x1, y1 = HeroDrop().settled_box(ctx)
        progress = ease_out_cubic((t - slam_at) / 0.16)
        scale = 2.2 - 1.2 * progress
        stamp = self._stamp(ctx)
        scaled = _scaled(stamp, scale)
        cx, cy = x1 - (x1 - x0) // 4, y1 - (y1 - y0) // 4
        _paste(canvas, scaled, cx - scaled.width // 2, cy - scaled.height // 2, min(1.0, progress * 1.4))

    def _stamp(self, ctx):
        if "stamp" in ctx.cache:
            return ctx.cache["stamp"]
        size = int(360 * ctx.scale)
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        color = ctx.pop_color() + (235,)
        draw.ellipse((8, 8, size - 8, size - 8), outline=color, width=12)
        draw.ellipse((34, 34, size - 34, size - 34), outline=color, width=4)
        word = (ctx.hero_text or "official").upper()[:10]
        font = _label_font(ctx, max(28, int(size * 0.62 / max(len(word), 4))))
        draw.text((size // 2, size // 2), word, font=font, fill=color, anchor="mm")
        image = image.rotate(-14, resample=Image.Resampling.BICUBIC, expand=True)
        ctx.cache["stamp"] = image
        return image

    def settled_box(self, ctx):
        return HeroDrop().settled_box(ctx)

    def events(self, ctx):
        return [(0.3, "land"), (ctx.beat * 2 + 0.1, "land")]


class Layers(Recipe):
    """Rings grow out around the object one per beat: layers building up."""

    name = "layers"

    def draw(self, canvas, ctx, t):
        x0, y0, x1, y1 = ctx.region
        cx, cy = ctx.width // 2, y0 + int((y1 - y0) * 0.45)
        count = ctx.value if ctx.value and 2 <= ctx.value <= 8 else 4
        base = int(min(x1 - x0, y1 - y0) * 0.22 * ctx.scale)
        step = int(base * 0.32)
        draw = ImageDraw.Draw(canvas)
        colors = [ctx.pop_color(), ctx.ink_on_background()]
        for index in range(count - 1, -1, -1):
            appear = index * ctx.beat
            if t < appear:
                continue
            grow = ease_out_back((t - appear) / 0.25, 1.2)
            r = int((base + step * (index + 1)) * grow)
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=colors[index % 2], width=14)
        image = ctx.fitted("core", int(base * 2.5 / ctx.scale), int(base * 2.5 / ctx.scale))
        _paste(canvas, image, cx - image.width // 2, cy - image.height // 2)

    def settled_box(self, ctx):
        x0, y0, x1, y1 = ctx.region
        cx, cy = ctx.width // 2, y0 + int((y1 - y0) * 0.45)
        count = ctx.value if ctx.value and 2 <= ctx.value <= 8 else 4
        base = int(min(x1 - x0, y1 - y0) * 0.22 * ctx.scale)
        r = base + int(base * 0.32) * count + 8
        return (cx - r, cy - r, cx + r, cy + r)


def _chevron(draw: ImageDraw.ImageDraw, x: float, y: float, angle: float, size: float, color, width: int = 4) -> None:
    tip = (x + size * 0.5 * math.cos(angle), y + size * 0.5 * math.sin(angle))
    back = angle + math.pi
    left = (x + size * 0.6 * math.cos(back - 0.9), y + size * 0.6 * math.sin(back - 0.9))
    right = (x + size * 0.6 * math.cos(back + 0.9), y + size * 0.6 * math.sin(back + 0.9))
    draw.line((left, tip, right), fill=color, width=width, joint="curve")


def _fade_in_text_band(y: float, size: int, text_bottom: int) -> float:
    """Items crossing the headline go see-through so the words stay readable."""

    return 0.3 if y < text_bottom else 1.0


def _label_font(ctx: SceneContext, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(ctx.label_font, size)
    except OSError:
        return ImageFont.load_default()


RECIPES: dict[str, Recipe] = {
    recipe.name: recipe
    for recipe in (
        HeroDrop(),
        HandReveal(),
        AccentDisc(),
        TickRing(),
        TileGrid(),
        RainPile(),
        CountUp(),
        DayRow(),
        Stamp(),
        Layers(),
    )
}


def suggest_recipe(text: str, recipes: tuple[str, ...], previous: str = "") -> str:
    """Pick a recipe from the words when the script did not choose a valid one."""

    from faceless_pipeline.scripting.domain.scene_plan import suggest_layout

    meant = suggest_layout(text, recipes, previous)
    if meant:
        return meant
    for recipe in recipes:
        if recipe != previous:
            return recipe
    return recipes[0]
