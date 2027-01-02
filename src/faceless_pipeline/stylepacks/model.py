"""Style pack schema and loader."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from faceless_pipeline.shared_kernel.errors import InvariantViolation

PACKS_DIR = "style_packs"


@dataclass(frozen=True)
class PackTopic:
    accent: str
    second: str
    accent_detail: str = "the key detail"
    # The product's own colour (red stitches, pencil yellow). Pictures keep it and
    # fields and shapes use it; ``accent`` stays the darker text colour that reads on paper.
    core: str = ""
    core_name: str = ""


@dataclass(frozen=True)
class PackPalette:
    paper: str
    ink: str
    accent: str
    second: str
    background_pattern: tuple[str, ...] = ("paper",)
    topics: dict[str, PackTopic] = field(default_factory=dict)

    def for_topic(self, haystack: str) -> TopicPalette:
        lowered = haystack.lower()
        for name, topic in self.topics.items():
            if name.lower() in lowered:
                return TopicPalette(
                    name=name,
                    paper=self.paper,
                    ink=self.ink,
                    accent=topic.accent,
                    second=topic.second,
                    accent_detail=topic.accent_detail,
                    core=topic.core or topic.accent,
                    core_name=topic.core_name or "red",
                )
        return TopicPalette(
            name="default",
            paper=self.paper,
            ink=self.ink,
            accent=self.accent,
            second=self.second,
            accent_detail="the key detail",
            core=self.accent,
            core_name="red",
        )


@dataclass(frozen=True)
class TopicPalette:
    """The colors locked for one video."""

    name: str
    paper: str
    ink: str
    accent: str
    second: str
    accent_detail: str
    core: str = ""
    core_name: str = "red"

    @property
    def core_color(self) -> str:
        return self.core or self.accent

    def fill(self, role: str) -> str:
        """Background fill for a role. The accent field is painted in the product's core colour."""

        return {"paper": self.paper, "ink": self.ink, "accent": self.core_color, "second": self.second}.get(
            role, self.paper
        )


@dataclass(frozen=True)
class FontSpec:
    file: str
    size: int
    min_size: int
    variation: str = ""
    line_gap: float = 1.12


@dataclass(frozen=True)
class PackType:
    setup: FontSpec
    hero: FontSpec
    text_top: int = 230
    text_bottom: int = 640
    side_margin: int = 72
    max_setup_words_per_line: int = 4


@dataclass(frozen=True)
class PackChrome:
    header: str = ""
    counter: bool = True
    font: FontSpec | None = None
    header_y: int = 118
    progress_kind: str = "chevrons"
    progress_count: int = 36
    progress_y: int = 160
    progress_size: int = 26


@dataclass(frozen=True)
class PackTiming:
    bpm_fallback: float = 120.0
    target_sec: float = 30.0
    min_beats_per_scene: int = 4
    max_beats_per_scene: int = 6
    tail_sec: float = 1.0
    min_scenes: int = 8
    max_scenes: int = 12


@dataclass(frozen=True)
class PackImages:
    prompt: str
    aspect_ratio: str = "1:1"
    treatment: str = "grayscale_keep_accent"
    cost_usd: float = 0.01
    model: str = "meta/muse-image-2.0/text-to-image"
    resolution: str = "1k"
    # A frame from a loved video, sent with every still so the generator copies its photo style.
    style_reference: str = ""
    style_crop: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    style_model: str = "meta/muse-image-2.0/edit"
    review_min_score: float = 0.7
    max_remakes: int = 1


@dataclass(frozen=True)
class PackSfx:
    hero_pop: str = "click"
    land: str = "thud"
    cut: str = ""
    volume: float = 0.4


@dataclass(frozen=True)
class StylePack:
    pack_id: str
    display_name: str
    root: Path
    fps: int
    palette: PackPalette
    type: PackType
    chrome: PackChrome
    timing: PackTiming
    images: PackImages
    sfx: PackSfx
    recipes: tuple[str, ...]
    recipe_hints: dict[str, str]
    narration: bool
    grain: float
    music_index: Path
    script_rules: str
    references: tuple[Path, ...]
    vision_min_style: float = 0.0
    fonts_dir: Path = Path("assets/fonts")

    def font_path(self, spec: FontSpec) -> Path:
        local = self.root / "fonts" / spec.file
        return local if local.exists() else self.fonts_dir / spec.file

    def script_rules_block(self) -> str:
        lines = [
            "",
            f"Style pack: {self.display_name} ({self.pack_id}). These rules win over the layout examples above.",
            self.script_rules.strip(),
            "Scene recipes (put one in each beat's layout field):",
        ]
        for recipe in self.recipes:
            hint = self.recipe_hints.get(recipe, "")
            lines.append(f"- {recipe}: {hint}".rstrip(": "))
        return "\n".join(lines) + "\n"


def pack_root(root: Path, pack_id: str) -> Path:
    return root / PACKS_DIR / pack_id


def load_style_pack(pack_id: str, root: Path | None = None) -> StylePack:
    base = Path(root) if root is not None else Path.cwd()
    folder = pack_root(base, pack_id)
    path = folder / "pack.yaml"
    if not path.exists():
        raise InvariantViolation(f"Style pack '{pack_id}' has no pack.yaml at {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return parse_style_pack(raw, folder, base)


def parse_style_pack(raw: dict, folder: Path, base: Path) -> StylePack:
    pack_id = str(raw.get("id") or folder.name)
    palette_raw = raw.get("palette") or {}
    topics = {
        str(name): PackTopic(
            accent=str(value.get("accent") or palette_raw.get("accent")),
            second=str(value.get("second") or palette_raw.get("second")),
            accent_detail=str(value.get("accent_detail") or "the key detail"),
            core=str(value.get("core") or ""),
            core_name=str(value.get("core_name") or ""),
        )
        for name, value in (palette_raw.get("topics") or {}).items()
    }
    palette = PackPalette(
        paper=str(palette_raw["paper"]),
        ink=str(palette_raw["ink"]),
        accent=str(palette_raw["accent"]),
        second=str(palette_raw.get("second") or palette_raw["ink"]),
        background_pattern=tuple(palette_raw.get("background_pattern") or ("paper",)),
        topics=topics,
    )
    for role in palette.background_pattern:
        if role not in {"paper", "accent", "second", "ink"}:
            raise InvariantViolation(f"Style pack '{pack_id}' has an unknown background role: {role}")
    type_raw = raw.get("type") or {}
    pack_type = PackType(
        setup=_font(type_raw.get("setup") or {}, "Inter-Regular.ttf", 96, 64),
        hero=_font(type_raw.get("hero") or {}, "PlayfairDisplay-Bold.ttf", 250, 140),
        text_top=int(type_raw.get("text_top", 230)),
        text_bottom=int(type_raw.get("text_bottom", 640)),
        side_margin=int(type_raw.get("side_margin", 72)),
        max_setup_words_per_line=int(type_raw.get("max_setup_words_per_line", 4)),
    )
    chrome_raw = raw.get("chrome") or {}
    progress = chrome_raw.get("progress") or {}
    chrome = PackChrome(
        header=str(chrome_raw.get("header") or ""),
        counter=bool(chrome_raw.get("counter", True)),
        font=_font(chrome_raw, "Inter-Medium.ttf", 34, 24) if chrome_raw else None,
        header_y=int(chrome_raw.get("header_y", 118)),
        progress_kind=str(progress.get("kind") or "none"),
        progress_count=int(progress.get("count", 36)),
        progress_y=int(progress.get("y", 160)),
        progress_size=int(progress.get("size", 26)),
    )
    timing_raw = raw.get("timing") or {}
    timing = PackTiming(
        bpm_fallback=float(timing_raw.get("bpm_fallback", 120)),
        target_sec=float(timing_raw.get("target_sec", 30)),
        min_beats_per_scene=int(timing_raw.get("min_beats_per_scene", 4)),
        max_beats_per_scene=int(timing_raw.get("max_beats_per_scene", 6)),
        tail_sec=float(timing_raw.get("tail_sec", 1.0)),
        min_scenes=int((timing_raw.get("scenes") or {}).get("min", 8)),
        max_scenes=int((timing_raw.get("scenes") or {}).get("max", 12)),
    )
    if timing.min_beats_per_scene > timing.max_beats_per_scene:
        raise InvariantViolation(f"Style pack '{pack_id}' has min beats above max beats")
    images_raw = raw.get("images") or {}
    images = PackImages(
        prompt=str(images_raw.get("prompt") or "{subject}"),
        aspect_ratio=str(images_raw.get("aspect_ratio") or "1:1"),
        treatment=str(images_raw.get("treatment") or "none"),
        cost_usd=float(images_raw.get("cost_usd", 0.01)),
        model=str(images_raw.get("model") or "meta/muse-image-2.0/text-to-image"),
        resolution=str(images_raw.get("resolution") or "1k"),
        style_reference=str((images_raw.get("style_reference") or {}).get("file") or ""),
        style_crop=tuple(float(v) for v in (images_raw.get("style_reference") or {}).get("crop") or (0, 0, 1, 1)),
        style_model=str((images_raw.get("style_reference") or {}).get("model") or "meta/muse-image-2.0/edit"),
        review_min_score=float((images_raw.get("review") or {}).get("min_score", 0.7)),
        max_remakes=int((images_raw.get("review") or {}).get("max_remakes", 1)),
    )
    sfx_raw = raw.get("sfx") or {}
    sfx = PackSfx(
        hero_pop=str(sfx_raw.get("hero_pop") or ""),
        land=str(sfx_raw.get("land") or ""),
        cut=str(sfx_raw.get("cut") or ""),
        volume=float(sfx_raw.get("volume", 0.4)),
    )
    from faceless_pipeline.stylepacks.recipes import RECIPES

    recipes = tuple(str(item) for item in raw.get("recipes") or ())
    unknown = [item for item in recipes if item not in RECIPES]
    if unknown or not recipes:
        raise InvariantViolation(f"Style pack '{pack_id}' lists unknown or no recipes: {unknown}")
    music_raw = raw.get("music") or {}
    frame = raw.get("frame") or {}
    return StylePack(
        pack_id=pack_id,
        display_name=str(raw.get("display_name") or pack_id),
        root=folder,
        fps=int(frame.get("fps", 30)),
        palette=palette,
        type=pack_type,
        chrome=chrome,
        timing=timing,
        images=images,
        sfx=sfx,
        recipes=recipes,
        recipe_hints={str(k): str(v) for k, v in (raw.get("recipe_hints") or {}).items()},
        narration=bool(raw.get("narration", False)),
        grain=float((raw.get("texture") or {}).get("grain", 0.0)),
        music_index=base / str(music_raw.get("library") or f"library/music/packs/{pack_id}/index.json"),
        script_rules=str(raw.get("script_rules") or ""),
        references=tuple(folder / str(item) for item in raw.get("references") or ()),
        vision_min_style=float((raw.get("vision") or {}).get("min_style", 0.0)),
        fonts_dir=base / str(raw.get("fonts_dir") or "assets/fonts"),
    )


def _font(raw: dict, file: str, size: int, min_size: int) -> FontSpec:
    return FontSpec(
        file=str(raw.get("file") or file),
        size=int(raw.get("size", size)),
        min_size=int(raw.get("min_size", min_size)),
        variation=str(raw.get("variation") or ""),
        line_gap=float(raw.get("line_gap", 1.12)),
    )
