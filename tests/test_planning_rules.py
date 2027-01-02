"""C1 domain rules, exercised without config files or adapters."""

from dataclasses import FrozenInstanceError

import pytest

from faceless_pipeline.planning.domain.model import (
    ContentSettings,
    Limits,
    PlanRejected,
    Profanity,
)
from faceless_pipeline.planning.domain.services import (
    intersect_cost,
    intersect_length,
    layer_settings,
    resolve_target_length,
)


def test_later_layers_win_and_unset_values_fall_through():
    merged = layer_settings(
        ContentSettings(style="base", language="en", profanity=Profanity.NONE),
        ContentSettings(style="profile", target_length_sec=90),
        ContentSettings(language="es"),
    )
    assert merged == ContentSettings(
        style="profile", language="es", profanity=Profanity.NONE, target_length_sec=90
    )


def test_limits_keep_the_strictest_of_every_rule_in_any_order():
    limits = [
        Limits("platform", min_length_sec=15, max_length_sec=180),
        Limits("channel", min_length_sec=61, max_cost_usd=2.0),
        Limits("profile", min_length_sec=30, max_length_sec=120, max_cost_usd=5.0),
    ]
    for ordering in (limits, limits[::-1]):
        allowed = intersect_length("tiktok", ordering)
        assert (allowed.min_sec, allowed.max_sec) == (61, 120)
        assert intersect_cost(ordering) == 2.0


def test_length_limits_may_touch_but_not_cross():
    floor = Limits("channel 'a'", min_length_sec=61)
    touching = intersect_length("tiktok", [floor, Limits("platform 'tiktok'", max_length_sec=61)])
    assert (touching.min_sec, touching.max_sec) == (61, 61)
    with pytest.raises(PlanRejected) as error:
        intersect_length("tiktok", [floor, Limits("platform 'tiktok'", max_length_sec=60.99)])
    for part in ("tiktok", "channel 'a'", "61", "platform 'tiktok'", "60.99"):
        assert part in str(error.value)


@pytest.mark.parametrize(("target", "accepted"), [(60.99, False), (61, True), (180, True), (180.01, False)])
def test_requested_length_must_sit_inside_the_limits(target, accepted):
    allowed = intersect_length("tiktok", [Limits("all", min_length_sec=61, max_length_sec=180)])
    if accepted:
        assert resolve_target_length("tiktok", requested=target, preferred=34, allowed=allowed) == target
    else:
        with pytest.raises(PlanRejected, match="tiktok"):
            resolve_target_length("tiktok", requested=target, preferred=34, allowed=allowed)


@pytest.mark.parametrize(("preferred", "expected"), [(34, 61), (90, 90), (200, 180)])
def test_platform_preference_is_a_hint_that_bends_to_the_limits(preferred, expected):
    allowed = intersect_length("tiktok", [Limits("all", min_length_sec=61, max_length_sec=180)])
    assert resolve_target_length("tiktok", requested=None, preferred=preferred, allowed=allowed) == expected


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf")])
def test_lengths_and_targets_must_be_positive_finite_numbers(value):
    with pytest.raises(PlanRejected):
        Limits("x", min_length_sec=value)
    with pytest.raises(PlanRejected):
        Limits("x", max_length_sec=value)
    with pytest.raises(PlanRejected):
        ContentSettings(target_length_sec=value)
    with pytest.raises(PlanRejected):
        ContentSettings(target_cost_usd=value)


def test_a_zero_cost_cap_is_legal_but_a_negative_or_nan_one_is_not():
    assert intersect_cost([Limits("x", max_cost_usd=0)]) == 0
    for value in (-0.01, float("nan"), float("inf")):
        with pytest.raises(PlanRejected):
            Limits("x", max_cost_usd=value)


def test_a_plan_needs_a_length_range_and_a_cost_cap():
    with pytest.raises(PlanRejected, match="length"):
        intersect_length("tiktok", [Limits("channel", min_length_sec=61)])
    with pytest.raises(PlanRejected, match="cost"):
        intersect_cost([Limits("channel", min_length_sec=61)])


def test_limits_are_immutable():
    with pytest.raises(FrozenInstanceError):
        Limits("channel", min_length_sec=61).min_length_sec = 30
