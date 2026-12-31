from pathlib import Path

from faceless_pipeline.config.loader import load_catalog
from faceless_pipeline.infrastructure.channel_secrets import resolve_youtube_secrets
from faceless_pipeline.infrastructure.source_strategies import ConfiguredSourceStrategy
from faceless_pipeline.interfaces.cli import main


def test_channels_bind_niche_strategy_and_secrets(repo_root):
    catalog = load_catalog(repo_root)
    forged = catalog.channel("forged_story")
    desk = catalog.channel("curious_desk")
    assert forged.enabled is True
    assert forged.niche_id == "object_origins"
    assert forged.source.strategy == "reference_story"
    assert forged.secrets.prefix == "YOUTUBE_FORGED_STORY"
    assert forged.secrets.fallback_unprefixed is True
    assert forged.cost_cap_usd == 1.50
    assert desk.enabled is False
    assert desk.source.strategy == "topic_research"
    assert [channel.channel_id for channel in catalog.enabled_channels()] == ["forged_story"]


def test_forged_story_falls_back_to_unprefixed_youtube_secrets(monkeypatch):
    catalog_secrets = load_catalog(Path(__file__).resolve().parents[1]).channel("forged_story").secrets
    monkeypatch.delenv("YOUTUBE_FORGED_STORY_CLIENT_ID", raising=False)
    monkeypatch.delenv("YOUTUBE_FORGED_STORY_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("YOUTUBE_FORGED_STORY_REFRESH_TOKEN", raising=False)
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "id")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "token")
    resolved = resolve_youtube_secrets(catalog_secrets)
    assert resolved.client_id_env == "YOUTUBE_CLIENT_ID"
    assert resolved.present() is True


def test_prefixed_youtube_secrets_win(monkeypatch):
    secrets = load_catalog(Path(__file__).resolve().parents[1]).channel("forged_story").secrets
    monkeypatch.setenv("YOUTUBE_FORGED_STORY_CLIENT_ID", "prefixed-id")
    monkeypatch.setenv("YOUTUBE_FORGED_STORY_CLIENT_SECRET", "prefixed-secret")
    monkeypatch.setenv("YOUTUBE_FORGED_STORY_REFRESH_TOKEN", "prefixed-token")
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "id")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "token")
    resolved = resolve_youtube_secrets(secrets)
    assert resolved.refresh_token_env == "YOUTUBE_FORGED_STORY_REFRESH_TOKEN"


def test_document_folder_strategy_reads_local_notes(tmp_path):
    folder = tmp_path / "notes"
    folder.mkdir()
    (folder / "honey.md").write_text(
        "Honey keeps\nSealed honey resists microbes because of low moisture.\n",
        encoding="utf-8",
    )
    from faceless_pipeline.channels.domain.model import ChannelSource

    strategy = ConfiguredSourceStrategy(
        ChannelSource(strategy="document_folder", path="notes"),
        tmp_path,
    )
    topics = strategy.collect(niche_id="curious_facts", keywords=["honey"], dry_run=True)
    assert topics[0].title == "Honey keeps"
    assert topics[0].sources[0].url.startswith("file:")


def test_rss_strategy_reads_fixture(tmp_path):
    fixture = tmp_path / "feed.xml"
    fixture.write_text(
        """<?xml version="1.0"?>
        <rss><channel>
          <item>
            <title>Local honey note</title>
            <link>https://example.com/honey</link>
            <description>Sealed honey resists microbes.</description>
          </item>
        </channel></rss>
        """,
        encoding="utf-8",
    )
    from faceless_pipeline.channels.domain.model import ChannelSource

    strategy = ConfiguredSourceStrategy(
        ChannelSource(strategy="rss", url="https://example.com/feed.xml", fixture="feed.xml"),
        tmp_path,
    )
    topics = strategy.collect(niche_id="curious_facts", keywords=["honey"], dry_run=True)
    assert topics[0].title == "Local honey note"
    assert topics[0].sources[0].url == "https://example.com/honey"


def test_cli_lists_enabled_channels(repo_root, capsys):
    assert main(["--list-channels", "--root", str(repo_root)]) == 0
    output = capsys.readouterr().out
    assert "forged_story" in output
    assert "curious_desk" not in output
