
import numpy as np
import pytest
from PIL import Image

from faceless_pipeline.quality.domain.visual_gates import VisionReviewPolicy
from faceless_pipeline.shared_kernel.errors import InvariantViolation
from faceless_pipeline.stylepacks import load_style_pack
from faceless_pipeline.stylepacks.beat_grid import plan_beat_grid
from faceless_pipeline.stylepacks.imaging import grayscale_keep_accent, remove_background
from faceless_pipeline.stylepacks.model import parse_style_pack
from faceless_pipeline.stylepacks.music import estimate_bpm, load_tracks, placeholder_track
from faceless_pipeline.stylepacks.recipes import RECIPES, suggest_recipe
from faceless_pipeline.stylepacks.render import (
    MAX_HEADLINE_GAP,
    build_scenes,
    check_scene,
    contrast_ratio,
    headline_gap,
    render_pack_video,
)
from faceless_pipeline.stylepacks.typeset import split_hero


@pytest.fixture
def pack(repo_root):
    return load_style_pack("how_its_made", repo_root)


def test_how_its_made_pack_loads(pack):
    assert pack.narration is False
    assert pack.timing.target_sec == 30
    assert "accent_disc" in pack.recipes
    # Reference frames are private media: the pack names five, but a public checkout has none.
    assert len(pack.references) == 5
    assert all(path.parent.name == "reference" for path in pack.references)
    assert pack.font_path(pack.type.hero).exists()
    baseball = pack.palette.for_topic("How a baseball is made")
    assert baseball.accent == "#C8102E"
    assert "stitches" in baseball.accent_detail
    rules = pack.script_rules_block()
    assert "impact_word" in rules and "tick_ring" in rules


def test_pack_with_unknown_recipe_is_rejected(tmp_path):
    raw = {
        "id": "bad",
        "palette": {"paper": "#FFFFFF", "ink": "#000000", "accent": "#FF0000"},
        "recipes": ["spin_forever"],
    }
    with pytest.raises(InvariantViolation):
        parse_style_pack(raw, tmp_path, tmp_path)


def test_beat_grid_cuts_on_beats_and_ends_on_the_final_hit():
    grid = plan_beat_grid(
        [6, 5, 6, 5, 6, 4, 6, 2, 5, 4, 5, 9],
        bpm=120,
        downbeat_sec=0.05,
        end_hit_sec=44.05,
        track_end_sec=46.9,
        target_sec=30,
        min_beats=4,
        max_beats=6,
        tail_sec=1.2,
        hits_sec=(28.05, 32.05, 44.05),
        max_total_sec=60,
    )
    beat = 0.5
    for slot in grid.slots[:-1]:
        assert abs(slot.start / beat - round(slot.start / beat)) < 1e-6
        assert 4 <= slot.beats <= 6
    content_end = sum(slot.beats for slot in grid.slots) * beat
    assert abs(grid.music_start + content_end - 44.05) < 1e-6
    # Music starts on a bar line.
    assert abs(((grid.music_start - 0.05) / 2.0) - round((grid.music_start - 0.05) / 2.0)) < 1e-6
    # The cut after the breakdown lands on the re-entry hit.
    assert any(abs(grid.music_start + slot.start - 32.05) < 1e-6 for slot in grid.slots)
    assert grid.total_sec <= 46.9 - grid.music_start + 1e-6
    assert 29 <= grid.total_sec <= 33


def test_hero_word_is_found_inline():
    assert split_hero("Then it dries for 48 hours", "48") == (["Then", "it", "dries", "for"], "48", ["hours"])
    assert split_hero("Two leather figure eights.", "figure eights") == (["Two", "leather"], "figure eights", [])
    before, hero, after = split_hero("It starts as a pill", "")
    assert hero == "pill" and after == []


def test_green_screen_still_cuts_out_and_keeps_only_the_accent():
    image = Image.new("RGB", (200, 200), (0, 177, 64))
    for x in range(60, 140):
        for y in range(60, 140):
            image.putpixel((x, y), (200, 40, 40) if x < 80 else (120, 160, 200))
    cut = remove_background(image)
    assert cut.size[0] <= 90 and cut.size[1] <= 90  # the green is gone and the subject trimmed
    treated = np.asarray(grayscale_keep_accent(cut, "#C8102E"))
    red = treated[treated.shape[0] // 2, 8]
    blue = treated[treated.shape[0] // 2, treated.shape[1] - 10]
    assert red[0] > red[1] + 60  # the red stays red
    assert abs(int(blue[0]) - int(blue[2])) < 6  # the blue turns gray


def test_words_pick_a_fitting_recipe(pack):
    assert suggest_recipe("One ball takes a week", pack.recipes) == "day_row"
    assert suggest_recipe("Then it dries for 48 hours", pack.recipes) == "tick_ring"
    assert suggest_recipe("Two needles, by hand", pack.recipes) == "accent_disc"
    assert suggest_recipe("Up to 10,000 balls a day", pack.recipes) == "tile_grid"
    assert suggest_recipe("One ball takes a week", pack.recipes, previous="day_row") != "day_row"


def test_every_recipe_keeps_the_picture_clear_of_the_headline(pack, tmp_path):
    palette = pack.palette.for_topic("baseball")
    scenes = [
        {"text": "Then it dries for 48 hours", "impact_word": "48", "layout": name, "hero_object": "baseball"}
        for name in pack.recipes
    ]
    grid = plan_beat_grid(
        [5] * len(scenes),
        bpm=120,
        downbeat_sec=0,
        end_hit_sec=None,
        track_end_sec=None,
        target_sec=30,
        min_beats=4,
        max_beats=6,
        tail_sec=1.0,
    )
    states = build_scenes(
        pack=pack, scenes=scenes, palette=palette, grid=grid, width=1080, height=1920, work_dir=tmp_path
    )
    assert [state.recipe_name for state in states] == list(pack.recipes)
    for state in states:
        canvas = Image.new("RGBA", (1080, 1920), (241, 231, 214, 255))
        for t in (0.0, 0.2, state.duration * 0.5, state.duration - 0.01):
            RECIPES[state.recipe_name].draw(canvas, state.context, t)
        assert check_scene(state, 1080, 1920) == [], state.recipe_name


@pytest.mark.parametrize("topic", ["baseball", "pencil", "guitar", "soda", "apple", "something else"])
def test_text_colors_pass_contrast_on_every_background(pack, topic):
    # The hero word is drawn in the topic accent on paper, and in paper on the accent field,
    # so every topic accent has to clear the 3.0 gate both ways (the pencil orange once didn't).
    palette = pack.palette.for_topic(topic)
    rgb = lambda value: tuple(int(value.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))  # noqa: E731
    assert contrast_ratio(rgb(palette.ink), rgb(palette.paper)) > 7
    assert contrast_ratio(rgb(palette.paper), rgb(palette.accent)) > 3
    assert contrast_ratio(rgb(palette.paper), rgb(palette.second)) > 7
    assert contrast_ratio(rgb(palette.accent), rgb(palette.paper)) > 3


@pytest.mark.parametrize(
    ("hero", "value", "labels"),
    [
        ("week", None, ("M", "T", "W", "T", "F", "S", "S")),
        ("three", None, ("1", "2", "3")),
        ("3", 3, ("1", "2", "3")),
        ("seven", None, ("M", "T", "W", "T", "F", "S", "S")),
    ],
)
def test_day_row_shows_as_many_days_as_the_line_says(pack, tmp_path, hero, value, labels):
    palette = pack.palette.for_topic("pencil")
    text = f"The paste churns for {hero} days"
    scenes = [{"text": text, "impact_word": hero, "layout": "day_row", "counter_value": value}]
    grid = plan_beat_grid(
        [5],
        bpm=120,
        downbeat_sec=0,
        end_hit_sec=None,
        track_end_sec=None,
        target_sec=3,
        min_beats=4,
        max_beats=6,
        tail_sec=0.5,
    )
    (state,) = build_scenes(
        pack=pack, scenes=scenes, palette=palette, grid=grid, width=1080, height=1920, work_dir=tmp_path
    )
    recipe = RECIPES["day_row"]
    assert recipe._labels(state.context) == labels
    canvas = Image.new("RGBA", (1080, 1920), (241, 231, 214, 255))
    for t in (0.0, state.duration * 0.5, state.duration - 0.01):
        recipe.draw(canvas, state.context, t)
    assert check_scene(state, 1080, 1920) == []
    # The photo stands large above the circles, so no band of empty paper sits under the headline.
    assert headline_gap(state) <= MAX_HEADLINE_GAP


def test_placeholder_groove_sits_on_its_tempo(tmp_path):
    track = placeholder_track(tmp_path / "groove.wav", bpm=120, seconds=12)
    measured = estimate_bpm(track.path)
    assert abs(measured["bpm"] - 120) <= 1.0


def test_pack_music_track_is_on_tempo_when_present(pack):
    # Tracks are generated media, so they live in private storage, not in this public repo.
    tracks = load_tracks(pack.music_index)
    if not tracks:
        pytest.skip("pack music comes from private storage and is not in this checkout")
    assert [track.track_id for track in tracks] == ["documentary_groove_120_a"]
    track = tracks[0]
    assert track.end_hit_sec < track.duration_sec
    measured = estimate_bpm(track.path)
    assert abs(measured["bpm"] - track.bpm) <= 1.0


def test_short_pack_render_writes_video_stills_and_checks(pack, tmp_path):
    scenes = [
        {
            "text": "Same size. Same weight. Since 1872",
            "impact_word": "1872",
            "layout": "count_up",
            "hero_object": "baseball",
        },
        {
            "text": "Hundreds get a sticky latex bath",
            "impact_word": "sticky",
            "layout": "rain_pile",
            "hero_object": "baseball",
        },
        {"text": "One ball takes a week", "impact_word": "week", "layout": "day_row", "hero_object": "baseball"},
    ]
    grid = plan_beat_grid(
        [6, 6, 5],
        bpm=120,
        downbeat_sec=0,
        end_hit_sec=None,
        track_end_sec=None,
        target_sec=6,
        min_beats=4,
        max_beats=4,
        tail_sec=0.5,
    )
    result = render_pack_video(
        pack=pack,
        scenes=scenes,
        palette=pack.palette.for_topic("baseball"),
        grid=grid,
        width=1080,
        height=1920,
        destination=tmp_path / "pack.mp4",
        work_dir=tmp_path / "work",
        object_name="baseball",
    )
    assert result.video_path.exists()
    assert len(result.stills) == 3
    assert result.report["layout_ok"] and result.report["mid_motion_ok"]
    assert {"click", "thud"} <= {kind for _, kind in result.events}
    entry = result.manifest[0]
    assert entry["text_boxes"][0]["y0"] >= 190
    assert entry["subject_boxes"][0]["y0"] > entry["text_boxes"][0]["y1"]
    header = Image.open(result.stills[2]).convert("RGB").crop((70, 95, 500, 130))
    # The header stays readable on the green scene: light text on the dark field.
    assert np.asarray(header).max() > 200


def test_vision_policy_checks_style_match_only_when_asked():
    review = {"subject_score": 0.9, "text_score": 0.9, "overall_score": 0.9, "style_score": 0.3}
    assert VisionReviewPolicy().evaluate(reviews=[review], min_subject=0.7, min_text=0.7, min_overall=0.7).passed
    failed = VisionReviewPolicy().evaluate(
        reviews=[review], min_subject=0.7, min_text=0.7, min_overall=0.7, min_style=0.6
    )
    assert not failed.passed


def test_header_names_the_finished_object_even_when_a_beat_names_a_part(pack):
    from faceless_pipeline.infrastructure.pack_assembler import _object_name

    scenes = [
        {"text": "No lead, just graphite and clay", "hero_object": "graphite core"},
        {"text": "Eight grooves in each slat", "hero_object": "cedar slat", "visual_query": "a pencil slat"},
        {"text": "Four coats of paint", "hero_object": "pencil"},
    ]
    assert _object_name(scenes, pack) == "pencil"
    assert _object_name([{"text": "A kettle gets a spout", "hero_object": "kettle"}], pack) == "kettle"
    assert _object_name([], pack) == "object"


@pytest.mark.parametrize("layout", ["hero_drop", "hand_reveal", "count_up", "stamp", "accent_disc", "layers", "day_row"])
def test_the_picture_fills_the_space_under_the_headline(pack, tmp_path, layout):
    # A square stand-in photo, as the pack asks the generator for tall ones (issue #35).
    scenes = [{"text": "Each slat gets eight grooves", "impact_word": "eight", "layout": layout, "hero_object": "pencil"}]
    grid = plan_beat_grid(
        [5], bpm=120, downbeat_sec=0, end_hit_sec=None, track_end_sec=None, target_sec=3, min_beats=4, max_beats=6, tail_sec=0.5
    )
    (state,) = build_scenes(
        pack=pack, scenes=scenes, palette=pack.palette.for_topic("pencil"), grid=grid, width=1080, height=1920, work_dir=tmp_path
    )
    assert check_scene(state, 1080, 1920) == []
    assert headline_gap(state) <= MAX_HEADLINE_GAP
