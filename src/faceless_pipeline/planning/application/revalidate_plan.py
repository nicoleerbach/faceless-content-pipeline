from __future__ import annotations

from faceless_pipeline.planning.domain.model import ContentPlan, CurrentRules, Limits
from faceless_pipeline.planning.domain.ports import PlanningCatalog
from faceless_pipeline.planning.domain.services import (
    intersect_cost,
    intersect_length,
    require_destinations,
    resolve_target_length,
)


class RevalidatePlan:
    """Use case: hold a saved plan to the mandatory rules in force now.

    Creative choices stay as saved. Limits only ever narrow, so a rule loosened
    since then does not loosen the plan. A target that no longer fits is refused.
    """

    def __init__(self, catalog: PlanningCatalog) -> None:
        self.catalog = catalog

    def execute(self, plan: ContentPlan, *, video_index: int = 1) -> CurrentRules:
        channel = self.catalog.channel(plan.channel_id, video_index=video_index)
        require_destinations(channel, tuple(item.platform_id for item in plan.destinations))
        limits = (*channel.limits, self.catalog.style(plan.style).limits)
        floors = {}
        for item in plan.destinations:
            saved = Limits("the saved plan", min_length_sec=item.length.min_sec, max_length_sec=item.length.max_sec)
            allowed = intersect_length(
                item.platform_id, (*limits, self.catalog.destination(item.platform_id).limits, saved)
            )
            resolve_target_length(
                item.platform_id,
                requested=item.target_length_sec,
                preferred=item.target_length_sec,
                allowed=allowed,
            )
            floors[item.platform_id] = allowed.min_sec
        return CurrentRules(
            max_cost_usd=intersect_cost((*limits, Limits("the saved plan", max_cost_usd=plan.max_cost_usd))),
            require_approval=plan.require_approval or channel.require_approval,
            min_length_sec=floors,
        )
