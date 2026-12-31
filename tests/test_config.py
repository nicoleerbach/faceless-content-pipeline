from faceless_pipeline.config.loader import ConfigError, load_catalog


def test_catalog_loads_example_niches_and_platform_specs(repo_root):
    catalog = load_catalog(repo_root)
    assert "curious_facts" in catalog.niches
    assert "personal_finance" in catalog.niches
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
