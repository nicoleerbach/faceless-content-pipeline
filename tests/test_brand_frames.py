from pathlib import Path

from PIL import Image

from faceless_pipeline.infrastructure.motion_graphics import paint_context_plate, paint_hero_cutout
from faceless_pipeline.shared_kernel.media import FrameSize
from faceless_pipeline.shared_kernel.palette import PaletteLock, lock_palette


def test_palette_locks_baseball_stitch_red():
    locked = lock_palette(
        topic_title="How a baseball is made",
        keywords=["baseball", "yarn"],
        black="#0B0B0B",
        white="#F7F4EC",
        default_accent="#C8102E",
        accents={"baseball": "#C8102E", "pencil": "#D97706"},
    )
    assert locked.accent == "#C8102E"
    assert locked.accent_name == "baseball"
    assert locked.as_dict()["black"] == "#0B0B0B"


def test_hero_and_context_plates(tmp_path: Path):
    frame = FrameSize(1080, 1920)
    palette = PaletteLock("#0B0B0B", "#F7F4EC", "#C8102E", "baseball")
    hero = tmp_path / "hero.png"
    context = tmp_path / "context.png"
    paint_hero_cutout(hero, "baseball", palette)
    paint_context_plate(context, "yarn winding etching", frame)
    hero_image = Image.open(hero)
    context_image = Image.open(context)
    assert hero_image.mode == "RGBA"
    assert hero_image.getpixel((10, 10))[3] == 0
    assert context_image.size == (1080, 1920)
