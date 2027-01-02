"""C1: one content plan from YAML config, resolved offline and before any provider."""

import ast
import dataclasses

import pytest
import yaml
from pydantic import ValidationError

from faceless_pipeline.config.loader import ConfigError, load_catalog
from faceless_pipeline.infrastructure.composition import build_services
from faceless_pipeline.infrastructure.planning_catalog import ConfigPlanningCatalog
from faceless_pipeline.infrastructure.style_locks import JsonStyleLockStore
from faceless_pipeline.planning.application.resolve_plan import ResolveContentPlan
from faceless_pipeline.planning.domain.model import ContentSettings, PlanRejected, ProfileRef
from faceless_pipeline.shared_kernel.errors import InvariantViolation

BOTH = ("youtube_shorts", "tiktok")
STORIES = "fixture_stories"


@pytest.fixture
def stories(workspace, repo_root):
    overlay = yaml.safe_load(
        (repo_root / "tests/fixtures/animated_storytelling/overlay.yaml").read_text(encoding="utf-8")
    )
    for name, change in overlay.items():
        edit(workspace, name, change)
    return workspace


def edit(workspace, name, change):
    path = workspace / "configs" / f"{name}.yaml"
    current = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    path.write_text(yaml.safe_dump(merge(current, change)), encoding="utf-8")


def merge(base, change):
    if not (isinstance(base, dict) and isinstance(change, dict)):
        return change
    return {**base, **{key: merge(base.get(key), value) for key, value in change.items()}}


def edit_channel(workspace, **change):
    edit(workspace, "channels", {"channels": {STORIES: change}})


def edit_content(workspace, **change):
    edit_channel(workspace, content=change)


def edit_profile(workspace, **change):
    edit(workspace, "content_profiles", {"profiles": {"animated_storytelling": {2: change}}})


def edit_platform_profile(workspace, **change):
    edit(workspace, "platform_profiles", {"profiles": {"tiktok_long": {1: change}}})


def without_tiktok_override(workspace):
    blank = dict.fromkeys(("language", "voice", "profanity", "target_length_sec"))
    edit_content(workspace, platform_overrides={"tiktok": blank})


def plan(workspace, channel_id=STORIES, destinations=BOTH, **kwargs):
    catalog = ConfigPlanningCatalog(load_catalog(workspace))
    return ResolveContentPlan(catalog).execute(channel_id=channel_id, destinations=destinations, **kwargs)


# Legacy config


@pytest.mark.parametrize("channel_id", ["forged_story", "curious_desk"])
def test_legacy_channels_plan_exactly_what_a_live_run_uses_today(workspace, channel_id):
    catalog = load_catalog(workspace)
    channel = catalog.channel(channel_id)
    services = build_services(workspace, dry_run=True, niche_id=channel.niche_id, channel_id=channel_id)
    resolved = plan(workspace, channel_id, ("youtube_shorts",))

    assert not (workspace / "configs" / "content_profiles.yaml").exists()
    assert not (workspace / "configs" / "platform_profiles.yaml").exists()
    assert resolved.profiles == ()
    assert [item.platform_profile for item in resolved.destinations] == [None]
    assert (resolved.channel_id, resolved.niche_id) == (channel_id, channel.niche_id)
    assert resolved.source.strategy == channel.source.strategy
    assert resolved.source.reference_dir == channel.source.reference_dir
    assert resolved.cost_mode == channel.cost_mode
    assert resolved.max_cost_usd == services.cost_budget.cap_usd
    assert resolved.target_cost_usd is None
    assert resolved.require_approval is True
    assert resolved.style == {"forged_story": "forged_story", "curious_desk": "clean_modern"}[channel_id]
    (shorts,) = resolved.destinations
    assert (shorts.voice, shorts.language, shorts.profanity) == (channel.voice, "en", "none")
    assert (shorts.length.min_sec, shorts.target_length_sec, shorts.length.max_sec) == (15, 45, 60)


def test_auto_style_honors_an_existing_lock_without_writing_one(workspace):
    path = workspace / "runs" / "style_locks.json"
    catalog = ConfigPlanningCatalog(load_catalog(workspace), JsonStyleLockStore(path))
    planner = ResolveContentPlan(catalog)
    assert planner.execute(channel_id="curious_desk", destinations=("youtube_shorts",)).style == "clean_modern"
    assert not path.exists()
    JsonStyleLockStore(path).lock("curious_desk", "high_energy")
    assert planner.execute(channel_id="curious_desk", destinations=("youtube_shorts",)).style == "high_energy"


def test_style_variation_follows_the_video_index(workspace):
    change = {"style_variation": True, "allowed_styles": ["cinematic_story", "clean_modern"]}
    edit(workspace, "channels", {"channels": {"forged_story": change}})
    styles = [plan(workspace, "forged_story", ("youtube_shorts",), video_index=i).style for i in (1, 2, 3)]
    assert styles == ["forged_story", "clean_modern", "forged_story"]


# Animated storytelling fixture


def test_one_plan_serves_two_destinations_from_a_shared_source(stories):
    resolved = plan(stories)
    assert resolved.source.strategy == "document_folder"
    assert resolved.source.path == "references/fixture_stories"
    assert resolved.profiles == (ProfileRef("animated_storytelling", 2),)
    assert resolved.style == "dark_cinematic"
    assert (resolved.target_cost_usd, resolved.max_cost_usd) == (1.80, 2.00)
    shorts, tiktok = resolved.destinations
    assert (shorts.platform_id, shorts.language, shorts.voice, shorts.profanity, shorts.target_length_sec) == (
        "youtube_shorts", "en-US", "narrator_calm", "mild", 90,
    )  # fmt: skip
    assert (tiktok.platform_id, tiktok.language, tiktok.voice, tiktok.profanity, tiktok.target_length_sec) == (
        "tiktok", "es-US", "fixture_narrator_es", "strong", 80,
    )  # fmt: skip
    assert {item.length.min_sec for item in resolved.destinations} == {61}
    # Per-destination choices must not leak onto the shared part of the plan.
    shared = {field.name for field in dataclasses.fields(resolved)}
    assert shared.isdisjoint({"language", "voice", "profanity", "target_length_sec"})


def test_each_setting_comes_from_the_most_specific_layer(stories):
    default, profile, channel, platform = "en", "en-US", "en-GB", "en-AU"
    edit_content(stories, platform_overrides={"tiktok": {"language": None, "voice": None}})

    def languages():
        return [item.language for item in plan(stories).destinations]

    edit_profile(stories, settings={"language": None})
    assert languages() == [default, default]
    edit_profile(stories, settings={"language": profile})
    assert languages() == [profile, profile]
    edit_content(stories, language=channel)
    assert languages() == [channel, channel]
    edit_content(stories, platform_overrides={"tiktok": {"language": platform}})
    assert languages() == [channel, platform]


def test_a_channel_style_beats_the_profile_style(stories):
    edit_channel(stories, style="clean_modern")
    edit(stories, "styles", {"styles": {"clean_modern": {"cost_cap_usd": 2.5}}})
    assert plan(stories).style == "clean_modern"


def test_later_profiles_win_over_earlier_ones(stories):
    edit(
        stories,
        "content_profiles",
        {"profiles": {"longer": {1: {"settings": {"target_length_sec": 120}, "limits": {"max_cost_usd": 1.9}}}}},
    )
    both = [{"id": "animated_storytelling", "version": 2}, {"id": "longer", "version": 1}]
    edit_content(stories, profiles=both)
    resolved = plan(stories)
    assert resolved.destinations[0].target_length_sec == 120
    assert resolved.max_cost_usd == 1.9
    edit_content(stories, profiles=both[::-1])
    resolved = plan(stories)
    assert resolved.destinations[0].target_length_sec == 90
    assert resolved.max_cost_usd == 1.9


def test_profile_versions_are_pinned(stories):
    edit_content(stories, profiles=[{"id": "animated_storytelling", "version": 1}])
    first = plan(stories)
    assert first.profiles == (ProfileRef("animated_storytelling", 1),)
    assert first.destinations[0].target_length_sec == 75


def test_destinations_resolve_independently_and_in_requested_order(stories):
    forward, backward = plan(stories), plan(stories, destinations=BOTH[::-1])
    assert backward.destinations == forward.destinations[::-1]
    only = plan(stories, destinations=("tiktok",))
    assert only.destinations == forward.destinations[1:]
    assert dataclasses.replace(only, destinations=forward.destinations) == forward


def test_channel_floor_cannot_be_lowered(stories):
    edit_profile(stories, limits={"min_length_sec": 30})
    assert {item.length.min_sec for item in plan(stories).destinations} == {61}
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan(stories).destinations[0].length.min_sec = 30
    edit_content(stories, platform_overrides={"tiktok": {"target_length_sec": 60.99}})
    with pytest.raises(PlanRejected, match="tiktok.*60.99"):
        plan(stories)
    edit_content(stories, platform_overrides={"tiktok": {"target_length_sec": 61}})
    assert plan(stories).destinations[1].target_length_sec == 61
    edit_content(stories, platform_overrides={"tiktok": {"min_length_sec": 30}})
    with pytest.raises(ValidationError, match="min_length_sec"):
        plan(stories)


def test_a_floor_raises_the_platform_default_length(stories):
    edit_profile(stories, settings={"target_length_sec": None})
    assert plan(stories).destinations[0].target_length_sec == 61


# Platform profiles


def test_platform_profile_versions_are_pinned_per_destination(stories):
    without_tiktok_override(stories)
    shorts, tiktok = plan(stories).destinations
    assert shorts.platform_profile is None
    assert tiktok.platform_profile == ProfileRef("tiktok_long", 1)
    assert (tiktok.target_length_sec, tiktok.length.max_sec) == (70, 180)

    requested = {"youtube_shorts": ProfileRef("shorts_long", 1), "tiktok": ProfileRef("tiktok_long", 2)}
    shorts, tiktok = plan(stories, platform_profiles=requested).destinations
    assert (shorts.platform_profile, shorts.target_length_sec) == (ProfileRef("shorts_long", 1), 100)
    assert (tiktok.platform_profile, tiktok.target_length_sec) == (ProfileRef("tiktok_long", 2), 75)
    assert (shorts.length.max_sec, tiktok.length.max_sec) == (180, 120)


def test_destinations_without_a_requested_platform_profile_keep_the_channel_default(stories):
    resolved = plan(stories, platform_profiles={"youtube_shorts": ProfileRef("shorts_long", 1)})
    assert [item.platform_profile for item in resolved.destinations] == [
        ProfileRef("shorts_long", 1),
        ProfileRef("tiktok_long", 1),
    ]


def test_creative_and_platform_profiles_are_selected_independently(stories):
    without_tiktok_override(stories)
    base = plan(stories)
    other_platform = plan(stories, platform_profiles={"tiktok": ProfileRef("tiktok_long", 2)})
    assert dataclasses.replace(other_platform, destinations=base.destinations) == base
    assert other_platform.destinations[0] == base.destinations[0]
    assert other_platform.destinations[1] != base.destinations[1]

    other_creative = plan(stories, creative_profiles=(ProfileRef("animated_storytelling", 1),))
    assert other_creative.profiles == (ProfileRef("animated_storytelling", 1),)
    assert [item.platform_profile for item in other_creative.destinations] == [
        item.platform_profile for item in base.destinations
    ]
    assert other_creative.destinations[0].target_length_sec == 75
    assert other_creative.destinations[1].target_length_sec == 70


def test_platform_profile_sits_between_creative_profile_and_channel(stories):
    without_tiktok_override(stories)

    def profanity():
        return [item.profanity for item in plan(stories).destinations]

    edit_profile(stories, settings={"profanity": "strong"})
    edit_platform_profile(stories, settings={"profanity": None})
    assert profanity() == ["strong", "strong"]
    edit_platform_profile(stories, settings={"profanity": "mild"})
    assert profanity() == ["strong", "mild"]
    edit_content(stories, profanity="none")
    assert profanity() == ["none", "none"]
    edit_content(stories, platform_overrides={"tiktok": {"profanity": "strong"}})
    assert profanity() == ["none", "strong"]


@pytest.mark.parametrize("selected_by", ["request", "channel"])
@pytest.mark.parametrize(
    ("profile_id", "version", "error", "message"),
    [
        ("missing", 1, ConfigError, "Unknown platform profile 'missing' version 1. Known: shorts_long@1, tik"),
        ("tiktok_long", 3, ConfigError, "Unknown platform profile 'tiktok_long' version 3"),
        ("animated_storytelling", 2, ConfigError, "Unknown platform profile 'animated_storytelling' version 2"),
        ("shorts_long", 1, PlanRejected, "'shorts_long' version 1 is for 'youtube_shorts', not 'tiktok'"),
    ],
)
def test_unknown_and_wrong_platform_profiles_are_rejected(stories, selected_by, profile_id, version, error, message):
    requested = None
    if selected_by == "request":
        requested = {"tiktok": ProfileRef(profile_id, version)}
    else:
        edit_content(stories, platform_profiles={"tiktok": {"id": profile_id, "version": version}})
    with pytest.raises(error, match=message):
        plan(stories, platform_profiles=requested)


def test_a_platform_profile_for_an_unrequested_destination_is_rejected(stories):
    with pytest.raises(PlanRejected, match="not requested: tiktok"):
        plan(
            stories,
            destinations=("youtube_shorts",),
            platform_profiles={"tiktok": ProfileRef("tiktok_long", 1)},
        )


@pytest.mark.parametrize(
    ("limits", "channel", "message"),
    [
        ({"min_length_sec": 60.99}, {}, "tiktok_long.*60.99s.*channel 'fixture_stories'.*61s"),
        ({"min_length_sec": 9}, {"min_length_sec": None}, "tiktok_long.*9s.*platform 'tiktok'.*10s"),
        ({"max_length_sec": 181}, {}, "tiktok_long.*181s.*platform 'tiktok'.*180s"),
        ({"max_length_sec": 151}, {"max_length_sec": 150}, "tiktok_long.*151s.*channel 'fixture_stories'.*150s"),
    ],
    ids=["channel-floor", "platform-floor", "platform-ceiling", "channel-ceiling"],
)
def test_a_platform_profile_cannot_weaken_platform_or_channel_limits(stories, limits, channel, message):
    edit_content(stories, **channel)
    edit_platform_profile(stories, limits=limits)
    with pytest.raises(PlanRejected, match=message):
        plan(stories)


def test_a_platform_profile_may_repeat_or_tighten_limits(stories):
    edit_platform_profile(stories, limits={"min_length_sec": 61, "max_length_sec": 180})
    length = plan(stories).destinations[1].length
    assert (length.min_sec, length.max_sec) == (61, 180)
    edit_platform_profile(stories, limits={"min_length_sec": 65, "max_length_sec": 120})
    shorts, tiktok = plan(stories).destinations
    assert (tiktok.length.min_sec, tiktok.length.max_sec) == (65, 120)
    assert (shorts.length.min_sec, shorts.length.max_sec) == (61, 180)


def test_creative_and_platform_profile_limits_can_conflict(stories):
    edit_profile(stories, limits={"min_length_sec": 85})
    edit_platform_profile(stories, limits={"max_length_sec": 84})
    with pytest.raises(PlanRejected, match="tiktok.*'animated_storytelling'.*85s.*'tiktok_long'.*84s"):
        plan(stories)


def test_a_platform_profile_target_below_the_channel_floor_is_rejected(stories):
    without_tiktok_override(stories)
    edit_platform_profile(stories, settings={"target_length_sec": 60.99})
    with pytest.raises(PlanRejected, match="tiktok.*60.99"):
        plan(stories)


@pytest.mark.parametrize("change", [{"style": "clean_modern"}, {"voice": "narrator_calm"}, {"target_cost_usd": 1.0}])
def test_a_platform_profile_cannot_make_creative_cost_or_voice_choices(stories, change):
    edit_platform_profile(stories, settings=change)
    with pytest.raises(PlanRejected, match=f"Platform profile 'tiktok_long' cannot set {next(iter(change))}"):
        plan(stories)


@pytest.mark.parametrize(
    "change", [{"limits": {"max_cost_usd": 9}}, {"limits": {"min_lenght_sec": 61}}, {"platform": None}]
)
def test_malformed_platform_profiles_fail_when_planning_loads(stories, change):
    edit_platform_profile(stories, **change)
    with pytest.raises(ValidationError):
        plan(stories)


def test_a_channel_platform_profile_for_a_platform_it_lacks_fails_at_load(stories):
    edit_content(stories, platform_profiles={"instagram": {"id": "tiktok_long", "version": 1}})
    with pytest.raises(InvariantViolation, match="instagram"):
        load_catalog(stories)


# Requested creative profiles


def test_requested_creative_profiles_replace_the_channel_selection(stories):
    resolved = plan(stories, creative_profiles=(ProfileRef("animated_storytelling", 1),))
    assert resolved.profiles == (ProfileRef("animated_storytelling", 1),)
    assert (resolved.destinations[0].target_length_sec, resolved.target_cost_usd) == (75, None)
    assert plan(stories, creative_profiles=None) == plan(stories)
    none = plan(stories, creative_profiles=())
    assert (none.profiles, none.style) == ((), "clean_modern")


def test_a_requested_creative_profile_cannot_bypass_channel_rules(stories):
    edit_channel(stories, style="dark_cinematic")
    edit_content(stories, profanity="none")
    loose = {
        "settings": {"style": "clean_modern", "profanity": "strong"},
        "limits": {"min_length_sec": 5, "max_length_sec": 999, "max_cost_usd": 99},
    }
    edit(stories, "content_profiles", {"profiles": {"loose": {1: loose}}})
    resolved = plan(stories, creative_profiles=(ProfileRef("loose", 1),))
    shorts = resolved.destinations[0]
    assert (resolved.style, shorts.profanity, resolved.max_cost_usd) == ("dark_cinematic", "none", 2.00)
    assert (shorts.length.min_sec, shorts.length.max_sec) == (61, 180)
    assert resolved.require_approval is True

    for setting, message in (({"target_length_sec": 60.99}, "60.99"), ({"target_cost_usd": 2.01}, r"\$2.01.*\$2.00")):
        edit(stories, "content_profiles", {"profiles": {"loose": {2: {"settings": setting}}}})
        with pytest.raises(PlanRejected, match=message):
            plan(stories, creative_profiles=(ProfileRef("loose", 2),))
        edit(stories, "content_profiles", {"profiles": {"loose": {2: None}}})


def test_requested_creative_profiles_are_checked_like_channel_ones(stories):
    with pytest.raises(ConfigError, match="Unknown profile 'tiktok_long' version 1"):
        plan(stories, creative_profiles=(ProfileRef("tiktok_long", 1),))
    with pytest.raises(PlanRejected, match="animated_storytelling.*more than once"):
        plan(stories, creative_profiles=[ProfileRef("animated_storytelling", item) for item in (1, 2)])


def test_a_plan_keeps_its_choices_when_the_request_is_changed_afterwards(stories):
    creative = [ProfileRef("animated_storytelling", 2)]
    platform = {"tiktok": ProfileRef("tiktok_long", 2)}
    resolved = plan(stories, destinations=list(BOTH), creative_profiles=creative, platform_profiles=platform)
    before = hash(resolved)  # Hashing fails if any part of the plan is a list or dict.
    creative.clear()
    platform.clear()
    assert resolved.profiles == (ProfileRef("animated_storytelling", 2),)
    assert resolved.destinations[1].platform_profile == ProfileRef("tiktok_long", 2)
    assert hash(resolved) == before


# Rejections


@pytest.mark.parametrize(
    ("profiles", "message"),
    [
        ([{"id": "missing", "version": 1}], "Unknown profile 'missing' version 1. Known: animated_storytelling@1"),
        ([{"id": "animated_storytelling", "version": 3}], "Unknown profile 'animated_storytelling' version 3"),
    ],
)
def test_unknown_profiles_are_rejected(stories, profiles, message):
    edit_content(stories, profiles=profiles)
    with pytest.raises(ConfigError, match=message):
        plan(stories)


def test_a_missing_profile_file_means_no_profiles_exist(stories):
    (stories / "configs" / "content_profiles.yaml").unlink()
    with pytest.raises(ConfigError, match="Unknown profile 'animated_storytelling' version 2. Known: none"):
        plan(stories)


def test_two_versions_of_one_profile_are_rejected(stories):
    edit_content(stories, profiles=[{"id": "animated_storytelling", "version": item} for item in (1, 2)])
    with pytest.raises(PlanRejected, match="animated_storytelling.*more than once"):
        plan(stories)


def test_checked_in_platform_limits_cannot_hold_the_61_second_floor(stories, repo_root):
    # Real finding: configs/platforms_specs.yaml stops at 60s for both platforms.
    real = (repo_root / "configs" / "platforms_specs.yaml").read_text(encoding="utf-8")
    (stories / "configs" / "platforms_specs.yaml").write_text(real, encoding="utf-8")
    with pytest.raises(PlanRejected, match="youtube_shorts.*at least 61s.*at most 60s"):
        plan(stories)


def test_one_impossible_destination_rejects_the_whole_plan(stories):
    edit(stories, "platforms_specs", {"platforms": {"tiktok": {"max_length_sec": 60}}})
    with pytest.raises(PlanRejected, match="tiktok"):
        plan(stories)
    assert len(plan(stories, destinations=("youtube_shorts",)).destinations) == 1


@pytest.mark.parametrize(
    "lower_cap",
    [
        lambda root: edit_channel(root, cost_cap_usd=1.79),
        lambda root: edit_profile(root, limits={"max_cost_usd": 1.79}),
        lambda root: edit(root, "styles", {"styles": {"dark_cinematic": {"cost_cap_usd": 1.79}}}),
        lambda root: edit(root, "pipeline", {"providers": {"visuals": {"max_usd_per_video": 1.79}}}),
    ],
    ids=["channel", "profile", "style", "pipeline"],
)
def test_every_cost_cap_is_enforced_against_the_target(stories, lower_cap):
    lower_cap(stories)
    with pytest.raises(PlanRejected, match=r"\$1.80.*\$1.79"):
        plan(stories)


def test_target_cost_may_equal_the_cap(stories):
    edit_channel(stories, cost_cap_usd=1.80)
    assert plan(stories).max_cost_usd == 1.80


@pytest.mark.parametrize("change", [{"style": "clean_modern"}, {"target_cost_usd": 1.0}])
def test_shared_choices_cannot_be_overridden_per_platform(stories, change):
    edit_content(stories, platform_overrides={"tiktok": change})
    with pytest.raises(PlanRejected, match=f"tiktok.*{next(iter(change))}"):
        plan(stories)


def test_a_profile_cannot_name_a_voice_the_channel_would_ignore(stories):
    edit_profile(stories, settings={"voice": "narrator_dramatic"})
    with pytest.raises(PlanRejected, match="animated_storytelling.*voice"):
        plan(stories)


def test_voice_must_speak_the_destination_language(stories):
    edit_content(stories, platform_overrides={"tiktok": {"voice": "narrator_calm"}})
    with pytest.raises(PlanRejected, match="tiktok.*narrator_calm.*es-US"):
        plan(stories)


@pytest.mark.parametrize(
    ("destinations", "message"),
    [
        ((), "at least one destination"),
        (("tiktok", "tiktok"), "more than once"),
        (("youtube_shorts", "missing"), "missing"),
    ],
)
def test_bad_destination_requests_are_rejected(stories, destinations, message):
    with pytest.raises(PlanRejected, match=message):
        plan(stories, destinations=destinations)


def test_a_destination_the_channel_does_not_own_is_rejected(workspace):
    with pytest.raises(PlanRejected, match="forged_story.*tiktok"):
        plan(workspace, "forged_story", ("tiktok",))


def test_overrides_for_a_platform_the_channel_lacks_fail_at_load(stories):
    edit_channel(stories, platforms=["youtube_shorts"])
    with pytest.raises(InvariantViolation, match="tiktok"):
        load_catalog(stories)


@pytest.mark.parametrize(
    "change",
    [
        {"min_lenght_sec": 61},
        {"min_length_sec": 0},
        {"min_length_sec": float("nan")},
        {"language": "english please"},
        {"profanity": "extreme"},
        {"profiles": [{"id": "animated_storytelling"}]},
        {"profiles": [{"id": "animated_storytelling", "version": 0}]},
        {"platform_profiles": {"tiktok": {"version": None}}},
        {"platform_profiles": {"tiktok": {"id": "tiktok_long", "version": "latest"}}},
    ],
)
def test_malformed_content_blocks_fail_at_load(stories, change):
    edit_content(stories, **change)
    with pytest.raises(ValidationError, match=next(iter(change))):
        load_catalog(stories)


def test_unknown_names_keep_the_existing_config_errors(stories):
    with pytest.raises(ConfigError, match="Unknown channel 'missing'"):
        plan(stories, "missing")
    edit_profile(stories, settings={"style": "missing"})
    with pytest.raises(ConfigError, match="Unknown style 'missing'"):
        plan(stories)
    edit_profile(stories, settings={"style": "dark_cinematic"})
    edit_content(stories, platform_overrides={"tiktok": {"voice": "missing"}})
    with pytest.raises(ConfigError, match="Unknown voice 'missing'"):
        plan(stories)


# Boundaries


def test_plans_carry_no_credential_names(stories):
    assert "YOUTUBE_FIXTURE" not in repr(plan(stories))


@pytest.mark.parametrize("name", ["content_profiles", "platform_profiles"])
def test_a_broken_profile_file_cannot_affect_current_runs(workspace, name):
    (workspace / "configs" / f"{name}.yaml").write_text("profiles: [broken]", encoding="utf-8")
    assert build_services(workspace, dry_run=True, niche_id="object_origins", channel_id="forged_story")


def imports_of(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


def test_planning_depends_only_on_itself_and_the_shared_kernel(repo_root):
    allowed = ("faceless_pipeline.planning", "faceless_pipeline.shared_kernel")
    paths = list((repo_root / "src/faceless_pipeline/planning").rglob("*.py"))
    assert len(paths) >= 4
    for path in paths:
        for name in imports_of(path):
            assert not name.startswith("faceless_pipeline") or name.startswith(allowed), f"{path} imports {name}"


def test_planning_adapter_reaches_no_provider(repo_root):
    path = repo_root / "src/faceless_pipeline/infrastructure/planning_catalog.py"
    used = {name for name in imports_of(path) if name.startswith("faceless_pipeline.infrastructure")}
    assert used == {"faceless_pipeline.infrastructure.style_locks"}


def test_runs_reach_planning_only_through_composition(repo_root):
    source = repo_root / "src/faceless_pipeline"
    for path in [*(source / "orchestration").glob("*.py"), *(source / "interfaces").glob("*.py")]:
        assert not [name for name in imports_of(path) if "plan" in name.rpartition(".")[2] or "planning" in name], path


def test_a_run_request_comes_last_but_cannot_pass_a_limit(stories):
    edit(stories, "styles", {"styles": {"clean_modern": {"cost_cap_usd": 2.50}}})
    requested = ContentSettings(style="clean_modern", voice="narrator_dramatic", target_length_sec=100)
    resolved = plan(stories, destinations=("youtube_shorts",), requested=requested, cost_mode="balanced")
    (shorts,) = resolved.destinations
    assert (resolved.style, resolved.cost_mode) == ("clean_modern", "balanced")
    assert (shorts.voice, shorts.target_length_sec) == ("narrator_dramatic", 100)
    with pytest.raises(PlanRejected, match="outside the allowed"):
        plan(stories, requested=ContentSettings(target_length_sec=60.99))
    with pytest.raises(PlanRejected, match="does not match its language"):
        plan(stories, requested=ContentSettings(voice="narrator_calm"))
    with pytest.raises(PlanRejected, match="A run request cannot set profanity"):
        plan(stories, requested=ContentSettings(profanity="strong"))


def test_planning_code_names_no_channel_or_profile(stories, repo_root):
    source = repo_root / "src/faceless_pipeline"
    text = "".join(path.read_text(encoding="utf-8") for path in (source / "planning").rglob("*.py"))
    text += (source / "infrastructure/planning_catalog.py").read_text(encoding="utf-8")
    for name in (*load_catalog(stories).channels, "animated_storytelling", "tiktok", "youtube", "shorts_long"):
        assert name not in text
