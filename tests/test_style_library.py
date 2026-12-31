from dataclasses import replace

import pytest
import yaml

from faceless_pipeline.config.loader import ConfigError, load_catalog
from faceless_pipeline.config.style_picker import best_fit_style, choose_style
from faceless_pipeline.infrastructure.style_locks import JsonStyleLockStore


def test_unknown_style_fails_clearly(repo_root):
    catalog = load_catalog(repo_root)
    with pytest.raises(ConfigError, match="Unknown style 'neon_noir'"):
        catalog.style("neon_noir")


def test_auto_style_locks_to_best_niche_fit(repo_root, tmp_path):
    catalog = load_catalog(repo_root)
    niche = catalog.niche("object_origins")
    channel = catalog.channel("curious_desk")
    chosen = choose_style(
        channel=channel,
        niche=niche,
        styles=catalog.styles,
    )
    assert chosen == "forged_story"
    store = JsonStyleLockStore(tmp_path / "style_locks.json")
    store.lock("curious_desk", chosen)
    again = choose_style(
        channel=channel,
        niche=catalog.niche("curious_facts"),
        styles=catalog.styles,
        locked_style=store.get("curious_desk"),
    )
    assert again == "forged_story"


def test_style_variation_rotates_allowed_styles(repo_root):
    catalog = load_catalog(repo_root)
    channel = catalog.channel("forged_story")
    varied = replace(
        channel,
        style_variation=True,
        allowed_styles=("forged_story", "clean_modern"),
    )
    first = choose_style(channel=varied, niche=catalog.niche("object_origins"), styles=catalog.styles, video_index=1)
    second = choose_style(channel=varied, niche=catalog.niche("object_origins"), styles=catalog.styles, video_index=2)
    assert first == "forged_story"
    assert second == "clean_modern"


def test_best_fit_prefers_tagged_style(repo_root):
    catalog = load_catalog(repo_root)
    assert best_fit_style(catalog.niche("everyday_engineering"), catalog.styles) == "labeled_diagram"
    assert best_fit_style(catalog.niche("object_origins"), catalog.styles) == "forged_story"


def test_channel_with_unknown_style_fails_on_load(repo_root, tmp_path):
    work = tmp_path / "workspace"
    for name in ("configs",):
        source = repo_root / name
        target = work / name
        target.mkdir(parents=True)
        for path in source.glob("*.yaml"):
            target.joinpath(path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    channels = yaml.safe_load((work / "configs" / "channels.yaml").read_text(encoding="utf-8"))
    channels["channels"]["forged_story"]["style"] = "neon_noir"
    (work / "configs" / "channels.yaml").write_text(yaml.safe_dump(channels), encoding="utf-8")
    with pytest.raises(ConfigError, match="unknown style 'neon_noir'"):
        load_catalog(work)
