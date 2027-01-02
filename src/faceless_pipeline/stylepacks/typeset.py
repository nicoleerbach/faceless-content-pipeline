"""Headline type: light setup words with one big italic hero word inline."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

STOPWORDS = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "by", "it", "is", "its"}


@dataclass(frozen=True)
class TextRun:
    text: str
    role: str  # "setup" or "hero"
    font_path: str
    size: int
    variation: str
    x: int
    baseline: int
    box: tuple[int, int, int, int]


@dataclass(frozen=True)
class TextLayout:
    runs: tuple[TextRun, ...]
    box: tuple[int, int, int, int]
    hero_text: str


@lru_cache(maxsize=256)
def load_font(path: str, size: int, variation: str = "") -> ImageFont.FreeTypeFont:
    """Load a font; ``variation`` is a named instance ("Bold Italic") or axes ("wght=300,opsz=32")."""

    font = ImageFont.truetype(path, size)
    if not variation:
        return font
    try:
        if "=" in variation:
            wanted = {}
            for part in variation.split(","):
                key, _, value = part.partition("=")
                wanted[key.strip().lower()] = float(value)
            tags = {"weight": "wght", "optical size": "opsz", "width": "wdth", "slant": "slnt", "italic": "ital"}
            values = []
            for axis in font.get_variation_axes():
                name = axis["name"].decode() if isinstance(axis["name"], bytes) else str(axis["name"])
                tag = tags.get(name.lower(), name.lower())
                values.append(wanted.get(tag, axis.get("default", axis["minimum"])))
            font.set_variation_by_axes(values)
        else:
            font.set_variation_by_name(variation)
    except (OSError, ValueError, KeyError):
        pass
    return font


def split_hero(text: str, hero: str) -> tuple[list[str], str, list[str]]:
    """Return the words before the hero, the hero word(s) and the words after."""

    words = text.split()
    wanted = [_norm(part) for part in hero.split() if _norm(part)]
    if wanted:
        for index in range(len(words) - len(wanted) + 1):
            window = [_norm(word) for word in words[index : index + len(wanted)]]
            if window == wanted:
                hero_words = words[index : index + len(wanted)]
                hero_words[-1] = hero_words[-1].rstrip(".,;:!")
                return words[:index], " ".join(hero_words), words[index + len(wanted) :]
    for index in range(len(words) - 1, -1, -1):
        token = _norm(words[index])
        if token and token not in STOPWORDS:
            return words[:index], words[index].rstrip(".,;:!"), words[index + 1 :]
    return [], text.strip(), []


def layout_headline(
    *,
    text: str,
    hero: str,
    setup_font: Path,
    setup_size: int,
    setup_min: int,
    hero_font: Path,
    hero_size: int,
    hero_min: int,
    hero_variation: str,
    width: int,
    top: int,
    bottom: int,
    margin: int,
    max_words_per_line: int,
    line_gap: float = 1.12,
    setup_variation: str = "",
) -> TextLayout:
    before, hero_text, after = split_hero(text, hero)
    max_width = width - 2 * margin
    band = bottom - top
    s_size, h_size = setup_size, hero_size
    for _ in range(40):
        layout = _try_layout(
            before,
            hero_text,
            after,
            setup_font,
            s_size,
            hero_font,
            h_size,
            hero_variation,
            width,
            top,
            max_width,
            max_words_per_line,
            line_gap,
            setup_variation,
        )
        height = layout.box[3] - layout.box[1]
        widest = layout.box[2] - layout.box[0]
        if height <= band and widest <= max_width:
            return layout
        if h_size > hero_min:
            h_size = max(hero_min, int(h_size * 0.92))
        elif s_size > setup_min:
            s_size = max(setup_min, int(s_size * 0.92))
        else:
            return layout
    return layout


def _try_layout(
    before: list[str],
    hero_text: str,
    after: list[str],
    setup_font: Path,
    s_size: int,
    hero_font: Path,
    h_size: int,
    hero_variation: str,
    width: int,
    top: int,
    max_width: int,
    max_words: int,
    line_gap: float,
    setup_variation: str = "",
) -> TextLayout:
    s_font = load_font(str(setup_font), s_size, setup_variation)
    h_font = load_font(str(hero_font), h_size, hero_variation)
    while _width(hero_text, h_font) > max_width and h_size > 40:
        h_size = int(h_size * 0.92)
        h_font = load_font(str(hero_font), h_size, hero_variation)
    gap = int(s_size * 0.32)
    hero_line = [("hero", hero_text)]
    # Words that lead straight into the hero ("Since 1872", "Up to 10,000") join its line.
    lead: list[str] = []
    for word in reversed(before):
        if word[-1:] in ".,;:!?" or len(lead) == 2:
            break
        lead.insert(0, word)
    # Only when the setup would wrap anyway: "Then it dries for" stays whole on its line.
    fits_one_line = len(before) <= max_words and _width(" ".join(before), s_font) <= max_width
    if lead and len(lead) < len(before) and not fits_one_line:
        lead_text = " ".join(lead)
        tail_text = " ".join(after) if 0 < len(after) <= 2 else ""
        needed = _width(lead_text, s_font) + gap + _width(hero_text, h_font)
        if tail_text:
            needed += gap + _width(tail_text, s_font)
        if needed <= max_width:
            hero_line.insert(0, ("setup", lead_text))
            before = before[: len(before) - len(lead)]
    wrapped = _wrap(before, s_font, max_width, max_words)
    lines: list[list[tuple[str, str]]] = [[("setup", line)] for line in wrapped]
    tail = after
    if after:
        rest = " ".join(after)
        used = sum(_width(part, h_font if role == "hero" else s_font) + gap for role, part in hero_line)
        if len(after) <= 2 and used + _width(rest, s_font) <= max_width:
            hero_line.append(("setup", rest))
            tail = []
    lines.append(hero_line)
    lines.extend([[("setup", line)] for line in _wrap(tail, s_font, max_width, max_words)])

    runs: list[TextRun] = []
    cursor = top
    s_ascent, s_descent = s_font.getmetrics()
    h_ascent, h_descent = h_font.getmetrics()
    for line in lines:
        has_hero = any(role == "hero" for role, _ in line)
        ascent = h_ascent if has_hero else s_ascent
        descent = h_descent if has_hero else s_descent
        # Tighten the italic display face: its metrics carry a lot of air.
        if has_hero:
            ascent = int(ascent * 0.80)
            descent = int(descent * 0.55)
        baseline = cursor + ascent
        widths = [_width(part, h_font if role == "hero" else s_font) for role, part in line]
        total = sum(widths) + gap * (len(line) - 1)
        x = (width - total) // 2
        for (role, part), part_width in zip(line, widths, strict=True):
            font = h_font if role == "hero" else s_font
            box = _ink_box(part, font, x, baseline)
            runs.append(
                TextRun(
                    text=part,
                    role=role,
                    font_path=str(hero_font if role == "hero" else setup_font),
                    size=h_size if role == "hero" else s_size,
                    variation=hero_variation if role == "hero" else setup_variation,
                    x=x,
                    baseline=baseline,
                    box=box,
                )
            )
            x += part_width + gap
        cursor = baseline + descent + int((line_gap - 1.0) * (s_size if not has_hero else s_size))
    x0 = min(run.box[0] for run in runs)
    y0 = min(run.box[1] for run in runs)
    x1 = max(run.box[2] for run in runs)
    y1 = max(run.box[3] for run in runs)
    return TextLayout(runs=tuple(runs), box=(x0, y0, x1, y1), hero_text=hero_text)


def _wrap(words: list[str], font: ImageFont.FreeTypeFont, max_width: int, max_words: int) -> list[str]:
    """Break words into balanced lines, preferring breaks after punctuation."""

    if not words:
        return []
    count = len(words)
    widths: dict[tuple[int, int], int] = {}

    def width_of(start: int, end: int) -> int:
        key = (start, end)
        if key not in widths:
            widths[key] = _width(" ".join(words[start:end]), font)
        return widths[key]

    best: dict[int, tuple[float, list[int]]] = {count: (0.0, [])}
    for start in range(count - 1, -1, -1):
        options = []
        for end in range(start + 1, min(count, start + max_words) + 1):
            line_width = width_of(start, end)
            if line_width > max_width and end > start + 1:
                break
            rest_cost, rest_breaks = best[end]
            slack = (max_width - line_width) / max_width
            cost = 1.0 + slack * slack * 2.0
            if end < count and words[end - 1][-1:] not in ".,;:!?":
                cost += 0.35
            if end - start == 1 and end < count:
                cost += 0.6
            options.append((cost + rest_cost, [end] + rest_breaks))
        best[start] = min(options, key=lambda item: item[0])
    lines, cursor = [], 0
    for end in best[0][1]:
        lines.append(" ".join(words[cursor:end]))
        cursor = end
    return lines


def _width(text: str, font: ImageFont.FreeTypeFont) -> int:
    return int(ImageDraw.Draw(Image.new("L", (4, 4))).textlength(text, font=font))


def _ink_box(text: str, font: ImageFont.FreeTypeFont, x: int, baseline: int) -> tuple[int, int, int, int]:
    left, top, right, bottom = font.getbbox(text, anchor="ls")
    return (x + left, baseline + top, x + right, baseline + bottom)


def _norm(word: str) -> str:
    return re.sub(r"[^0-9a-z]", "", word.lower())


def numeric_value(text: str) -> int | None:
    digits = re.sub(r"[^0-9]", "", text)
    if not digits or len(digits) > 9:
        return None
    if re.search(r"[a-zA-Z]", text):
        return None
    return int(digits)


def format_like(template: str, value: int) -> str:
    """Show ``value`` with the same thousands separator style as ``template``."""

    return f"{value:,}" if "," in template else str(value)
