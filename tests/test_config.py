from faceless_pipeline.config.loader import ConfigError, load_catalog


def test_catalog_loads_example_niches_and_platform_specs(repo_root):
    catalog = load_catalog(repo_root)
    assert "curious_facts" in catalog.niches
    assert "personal_finance" in catalog.niches
    assert "everyday_engineering" in catalog.niches
    assert "animal_behavior" in catalog.niches
    assert "geography" in catalog.niches
    assert catalog.niche("everyday_engineering").default_style == "labeled_diagram"
    assert catalog.niche("object_origins").default_style == "forged_story"
    assert catalog.niche("object_origins").script.mode == "reference_story"
    assert catalog.channel("forged_story").niche_id == "object_origins"
    assert catalog.channel("curious_desk").enabled is False
    assert catalog.niche("object_origins").queued_topic == "baseball"
    assert catalog.niche("object_origins").display_name == "Forged Story"
    assert catalog.account("youtube_shorts").channel_name == "Forged Story"
    assert catalog.account("youtube_shorts").channel_handle == "@ForgedStory"
    assert "How It's Made" not in catalog.niche("object_origins").display_name
    assert catalog.style("forged_story").edit_template == "cinematic"
    assert catalog.style("cinematic_story").display_name == "Forged Story"
    assert catalog.style("forged_story").cost_cap_usd == 1.50
    assert catalog.style("forged_story").higgsfield_upgrade is False
    assert catalog.style("forged_story").visual_fallback_chain[1] == "pack_still"
    assert catalog.style("forged_story").style_pack == "how_its_made"
    assert catalog.style("forged_story").caption.font_name == "Inter"
    assert catalog.style("forged_story").accent_color == "#C8102E"
    assert catalog.style("forged_story").palette.accents["baseball"] == "#C8102E"
    assert catalog.style("forged_story").finishing.grain is False
    assert catalog.style("forged_story").pacing.ken_burns is False
    assert catalog.style("forged_story").layouts[0] == "hero_drop"
    assert catalog.style("forged_story").type.setup_file == "Inter-Regular.ttf"
    assert catalog.channel("forged_story").style == "forged_story"
    assert catalog.channel("curious_desk").style == "auto"
    assert (repo_root / "assets" / "fonts" / "GreatVibes-Regular.ttf").exists()
    assert (repo_root / "assets" / "fonts" / "Inter-Regular.ttf").exists()
    assert catalog.pipeline.providers.visuals.max_usd_per_video == 1.50
    assert catalog.voice("narrator_dramatic").provider == "xai_tts"
    assert catalog.pipeline.cadence.max_shorts_per_day == 2
    assert catalog.pipeline.runtime.review_mode is True
    assert catalog.account("youtube_shorts").privacy == "private"
    assert catalog.channel("forged_story").require_approval is True
    shorts = catalog.spec("youtube_shorts")
    tiktok = catalog.spec("tiktok")
    assert shorts.width == 1080
    assert shorts.height == 1920
    assert shorts.preferred_length_sec <= shorts.max_length_sec
    assert tiktok.status == "planned"
    assert catalog.account("youtube_shorts").secrets.refresh_token_env == "YOUTUBE_REFRESH_TOKEN"


def test_unknown_niche_raises(repo_root):
    catalog = load_catalog(repo_root)
    try:
        catalog.niche("does_not_exist")
    except ConfigError as exc:
        assert "Unknown niche" in str(exc)
    else:
        raise AssertionError("expected ConfigError")
