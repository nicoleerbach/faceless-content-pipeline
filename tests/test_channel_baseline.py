"""C0 characterization: what the two configured channels load as today.

These pin behavior that later build chunks must preserve or change on purpose.
"""

import pytest
import yaml
from pydantic import ValidationError

from faceless_pipeline.channels.domain.model import ChannelSecrets, ChannelSource
from faceless_pipeline.config.loader import ConfigError, load_catalog
from faceless_pipeline.infrastructure.composition import build_services
from faceless_pipeline.infrastructure.youtube import DryRunPublisher
from faceless_pipeline.interfaces import cli
from faceless_pipeline.orchestration.handoff import HandoffDocument
from faceless_pipeline.orchestration.orchestrator import PipelineOrchestrator
from faceless_pipeline.shared_kernel.errors import InvariantViolation


def test_forged_story_channel_is_preserved(repo_root):
    channel = load_catalog(repo_root).channel("forged_story")
    assert channel.enabled is True
    assert channel.niche_id == "object_origins"
    assert channel.source == ChannelSource(
        strategy="reference_story", reference_dir="references/object_origins"
    )
    assert channel.platforms == ("youtube_shorts",)
    assert channel.cost_cap_usd == 1.50
    assert channel.require_approval is True
    assert (channel.style, channel.voice, channel.cost_mode) == ("forged_story", "narrator_dramatic", "quality")
    assert (channel.count, channel.max_per_day) == (1, 2)
    assert (channel.display_name, channel.handle) == ("Forged Story", "@ForgedStory")
    assert channel.secrets == ChannelSecrets(prefix="YOUTUBE_FORGED_STORY", fallback_unprefixed=True)


def test_curious_desk_channel_stays_disabled(repo_root):
    catalog = load_catalog(repo_root)
    channel = catalog.channel("curious_desk")
    assert channel.enabled is False
    assert channel.niche_id == "curious_facts"
    assert channel.source == ChannelSource(strategy="topic_research")
    assert channel.platforms == ("youtube_shorts",)
    assert channel.cost_cap_usd == 0.50
    assert channel.require_approval is True
    assert (channel.style, channel.voice, channel.cost_mode) == ("auto", "narrator_calm", "library_first")
    assert (channel.count, channel.max_per_day) == (1, 1)
    # No fallback: this channel must never publish with another channel's credentials.
    assert channel.secrets == ChannelSecrets(prefix="YOUTUBE_CURIOUS_DESK", fallback_unprefixed=False)
    assert [item.channel_id for item in catalog.enabled_channels()] == ["forged_story"]


def test_enabled_flag_only_filters_listing_not_lookup(repo_root):
    # Current behavior: a disabled channel is still selected by niche or by name.
    catalog = load_catalog(repo_root)
    assert catalog.channel_for_niche("object_origins").channel_id == "forged_story"
    assert catalog.channel_for_niche("curious_facts").channel_id == "curious_desk"


@pytest.mark.parametrize(
    ("channel_id", "niche_id", "cap"),
    [("forged_story", "object_origins", 1.50), ("curious_desk", "curious_facts", 0.50)],
)
def test_channel_cap_reaches_the_spending_budget(workspace, channel_id, niche_id, cap):
    services = build_services(workspace, dry_run=True, niche_id=niche_id, channel_id=channel_id)
    assert services.cost_budget.cap_usd == cap
    assert services.cost_budget.can_spend(cap) is True
    assert services.cost_budget.can_spend(cap + 0.01) is False


@pytest.mark.parametrize(
    ("change", "error", "message"),
    [
        ({"niche": "missing"}, ConfigError, "unknown niche 'missing'"),
        ({"style": "missing"}, ConfigError, "unknown style 'missing'"),
        ({"voice": "missing"}, ConfigError, "unknown voice 'missing'"),
        ({"platforms": ["missing"]}, ConfigError, "unknown platform 'missing'"),
        ({"style_variation": True}, ConfigError, "without allowed_styles"),
        ({"platforms": []}, InvariantViolation, "at least one platform"),
        ({"source": {"strategy": "missing"}}, ValidationError, "source.strategy"),
        ({"cost_cap_usd": -1}, ValidationError, "cost_cap_usd"),
        ({"count": 0}, ValidationError, "count"),
    ],
)
def test_invalid_channel_config_fails_at_load(workspace, change, error, message):
    path = workspace / "configs" / "channels.yaml"
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    payload["channels"]["forged_story"].update(change)
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(error, match=message):
        load_catalog(workspace)


def test_missing_channels_file_and_unknown_channel_fail(workspace):
    with pytest.raises(ConfigError, match="Unknown channel 'missing'. Known: curious_desk, forged_story"):
        load_catalog(workspace).channel("missing")
    (workspace / "configs" / "channels.yaml").unlink()
    with pytest.raises(ConfigError, match="Missing config file"):
        load_catalog(workspace)


def test_approval_forces_private_uploads_even_when_platform_is_public(workspace):
    services = build_services(workspace, dry_run=True, niche_id="object_origins", channel_id="forged_story")
    services.catalog.platform_accounts["youtube_shorts"].privacy = "public"
    handoff = HandoffDocument(
        run_id="run-1",
        niche="object_origins",
        platforms=["youtube_shorts"],
        style="forged_story",
        voice="narrator_dramatic",
        cost_mode="quality",
        dry_run=False,
        channel="forged_story",
    )
    account = PipelineOrchestrator(services, workspace)._accounts_for(handoff)["youtube_shorts"]
    assert account.privacy == "private"
    assert (account.channel_name, account.channel_handle) == ("Forged Story", "@ForgedStory")


def test_dry_run_never_wires_a_live_publisher(workspace, monkeypatch):
    _set_fake_live_secrets(monkeypatch)
    services = build_services(workspace, dry_run=True, niche_id="object_origins", channel_id="forged_story")
    assert all(isinstance(item, DryRunPublisher) for item in services.distribute.publishers.values())


@pytest.mark.parametrize(
    ("secrets", "flags", "dry_run"),
    [
        (False, [], True),
        (False, ["--dry-run"], True),
        (True, ["--dry-run"], True),
        (True, ["--live", "--dry-run"], True),
        # Current behavior: having secrets is enough to go live without --live.
        (True, [], False),
    ],
)
def test_cli_chooses_dry_run(workspace, monkeypatch, secrets, flags, dry_run):
    if secrets:
        _set_fake_live_secrets(monkeypatch)
    seen = _stop_at_build_services(monkeypatch)
    with pytest.raises(_Stop):
        cli.main(["--channel", "forged_story", "--root", str(workspace), *flags])
    assert seen == {"dry_run": dry_run, "niche_id": "object_origins", "channel_id": "forged_story"}


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "Pass --channel or --niche."),
        (["--channel", "forged_story", "--niche", "curious_facts"], "Channel niche does not match"),
        (["--channel", "forged_story", "--live"], "Live mode requires"),
    ],
)
def test_cli_rejects_bad_requests_before_building_services(workspace, monkeypatch, capsys, args, message):
    seen = _stop_at_build_services(monkeypatch)
    assert cli.main([*args, "--root", str(workspace)]) == 2
    assert message in capsys.readouterr().err
    assert seen == {}


class _Stop(Exception):
    pass


def _stop_at_build_services(monkeypatch) -> dict:
    seen: dict = {}

    def capture(root, **kwargs):
        seen.update(kwargs)
        raise _Stop

    monkeypatch.setattr(cli, "build_services", capture)
    return seen


def _set_fake_live_secrets(monkeypatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "fake")
    for suffix in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"):
        monkeypatch.setenv(f"YOUTUBE_FORGED_STORY_{suffix}", "fake")
