"""Settles and saves the plan of a new run, and reopens it when the run resumes."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from faceless_pipeline.config.loader import ConfigCatalog
from faceless_pipeline.config.schemas import PlatformAccountConfig
from faceless_pipeline.infrastructure.cinematic_visuals import higgsfield_address
from faceless_pipeline.infrastructure.plan_settings import snapshot_plan
from faceless_pipeline.infrastructure.plan_store import JsonPlanStore
from faceless_pipeline.infrastructure.planning_catalog import ConfigPlanningCatalog
from faceless_pipeline.infrastructure.provider_choices import (
    address_digest,
    choose_providers,
    file_digest,
    piper_model,
    require_available,
)
from faceless_pipeline.infrastructure.run_settings import RunSettings, settings_from_config, settings_from_plan
from faceless_pipeline.infrastructure.style_locks import JsonStyleLockStore
from faceless_pipeline.planning.application.resolve_plan import ResolveContentPlan
from faceless_pipeline.planning.application.revalidate_plan import RevalidatePlan
from faceless_pipeline.planning.domain.model import ContentSettings, CurrentRules, PlanRejected
from faceless_pipeline.planning.domain.resolved import ExecutionChoices, PlanReference, ResolvedPlan
from faceless_pipeline.shared_kernel.errors import ResumeRefused


class RunPlanner:
    def __init__(
        self,
        catalog: ConfigCatalog,
        style_locks: JsonStyleLockStore,
        *,
        llm_model: str | None = None,
        higgsfield_model: str | None = None,
        llm_address: str | None = None,
    ) -> None:
        self.catalog = catalog
        self.style_locks = style_locks
        self.llm_model = llm_model
        self.higgsfield_model = higgsfield_model
        self.llm_address_sha256 = address_digest(llm_address) if llm_address else None

    def _choices(self, catalog: ConfigCatalog, niche_id: str) -> ConfigPlanningCatalog:
        return ConfigPlanningCatalog(catalog, self.style_locks, niche_id=niche_id)

    def create(
        self,
        run_dir: Path,
        *,
        run_id: str,
        channel_id: str,
        niche_id: str,
        platforms: list[str],
        dry_run: bool,
        hold_for_review: bool,
        video_index: int = 1,
        topic: str = "",
        style: str | None = None,
        voice: str | None = None,
        cost_mode: str | None = None,
        length_sec: float | None = None,
    ) -> tuple[ResolvedPlan, PlanReference]:
        """Omitted choices come from the channel. A refused plan leaves nothing on disk.

        Without a channel only a dry run can be planned, because nothing else would say
        which account may be used, who approves and how often it may post.
        """
        if not channel_id and not dry_run:
            raise PlanRejected(
                f"Niche '{niche_id}' has no channel, so a live run has no account, approval or daily limit. "
                "Add a channel, or use --dry-run"
            )
        content = ResolveContentPlan(self._choices(self.catalog, niche_id)).execute(
            channel_id=channel_id,
            destinations=tuple(platforms),
            video_index=video_index,
            requested=ContentSettings(
                style=style or None,
                voice=voice or None,
                # A dry run may be shorter. Below the floor the plan is a preview, see ResolvedPlan.is_preview.
                target_length_sec=None if dry_run else length_sec,
            ),
            cost_mode=cost_mode or None,
        )
        if content.niche_id != niche_id:
            raise PlanRejected(f"Channel '{channel_id}' makes '{content.niche_id}' videos, not '{niche_id}'")
        dry_run_length = None
        if dry_run:
            dry_run_length = self.dry_run_length(content.style) if length_sec is None else float(length_sec)
        providers, speech = choose_providers(self.catalog, content, dry_run=dry_run)
        plan = snapshot_plan(
            self.catalog,
            content,
            providers=providers,
            speech=speech,
            run_id=run_id,
            execution=ExecutionChoices(
                dry_run=dry_run,
                hold_for_review=hold_for_review,
                video_index=video_index,
                topic=topic,
                dry_run_length_sec=dry_run_length,
                llm_model=self.llm_model,
                higgsfield_model=self.higgsfield_model,
                llm_address_sha256=self.llm_address_sha256,
                higgsfield_address_sha256=None if dry_run else address_digest(higgsfield_address()),
            ),
        )
        return plan, JsonPlanStore(run_dir).save(plan)

    def settings_for(self, plan: ResolvedPlan) -> RunSettings:
        """Settings of a plan as saved, without asking whether today's rules are stricter."""
        content = plan.content
        rules = CurrentRules(
            max_cost_usd=content.max_cost_usd,
            require_approval=content.require_approval,
            min_length_sec={item.platform_id: item.length.min_sec for item in content.destinations},
        )
        return settings_from_plan(self.catalog, plan, rules)

    def reopen(
        self,
        run_dir: Path,
        *,
        path: str,
        sha256: str,
        recorded: Mapping[str, Any],
        revalidate: bool,
        assets_ahead: bool,
    ) -> RunSettings:
        """The saved settings of a run whose handoff agrees with its plan.

        Choices that cannot be restored from the plan, such as a service address, must still be the same.
        """
        plan = JsonPlanStore(run_dir).load(PlanReference(path=path, sha256=sha256))
        content, execution = plan.content, plan.execution
        first = content.destinations[0]
        planned = {
            "run_id": plan.run_id,
            "channel": content.channel_id,
            "niche": content.niche_id,
            "platforms": [item.platform_id for item in content.destinations],
            "style": content.style,
            "voice": first.voice,
            "cost_mode": content.cost_mode,
            "dry_run": execution.dry_run,
            "target_length_sec": execution.dry_run_length_sec or first.target_length_sec,
            "count_index": execution.video_index,
            "topic": execution.topic,
        }
        different = sorted(name for name, value in planned.items() if recorded[name] != value)
        # A later hold for review is stricter and allowed. Losing one is not.
        if execution.hold_for_review and not recorded["review_mode"]:
            different.append("review_mode")
        if different:
            raise ResumeRefused(f"The handoff no longer matches its saved plan: {', '.join(different)}")
        if not revalidate:
            return self.settings_for(plan)
        if (execution.llm_model is None) != (self.llm_model is None):
            raise ResumeRefused("The run was planned with a different choice of live or mock language model")
        if execution.llm_address_sha256 != self.llm_address_sha256:
            raise ResumeRefused("The language model address is not the one this run was planned with")
        settings = settings_from_plan(self.catalog, plan, self._rules(self.catalog, plan))
        if recorded["status"] == "created" and settings.planned:
            require_available(settings.planned.harvesters)
        if assets_ahead:
            self.require_providers(settings)
        return settings

    def require_providers(self, settings: RunSettings) -> dict[str, Path]:
        """Refuses when a planned voice or visual provider is gone or different.

        Returns the local voice model of each destination that has one.
        """
        steps = [step for item in settings.voices.values() for step in item.speech]
        require_available([*settings.visuals, *(step.provider for step in steps)])
        execution = settings.plan.execution if settings.plan else None
        if (
            execution
            and "higgsfield" in settings.visuals
            and execution.higgsfield_address_sha256 != address_digest(higgsfield_address())
        ):
            raise ResumeRefused("The Higgsfield address is not the one this run was planned with")
        models: dict[str, Path] = {}
        for platform, item in settings.voices.items():
            for step in item.speech:
                if step.provider != "piper":
                    continue
                model = piper_model(item.voice, self.catalog.root)
                if model is None or file_digest(model) != step.model_sha256:
                    raise ResumeRefused("The local voice model is missing or is not the one this run was planned with")
                models[platform] = model
        return models

    def _rules(self, catalog: ConfigCatalog, plan: ResolvedPlan) -> CurrentRules:
        return RevalidatePlan(self._choices(catalog, plan.content.niche_id)).execute(
            plan.content, video_index=plan.execution.video_index
        )

    def rules_now(
        self, catalog: ConfigCatalog, settings: RunSettings, recorded: Mapping[str, Any]
    ) -> CurrentRules:
        """The mandatory rules of freshly read config, never looser than those the run already has."""
        if settings.plan:
            rules = self._rules(catalog, settings.plan)
        else:
            rules = self._config_settings(catalog, recorded)
        return CurrentRules(
            max_cost_usd=min(settings.max_cost_usd, rules.max_cost_usd),
            require_approval=settings.require_approval or rules.require_approval,
            min_length_sec={
                name: max(floor, rules.min_length_sec.get(name, floor))
                for name, floor in settings.min_length_sec.items()
            },
        )

    def accounts_now(
        self, catalog: ConfigCatalog, settings: RunSettings, recorded: Mapping[str, Any]
    ) -> dict[str, PlatformAccountConfig]:
        """The accounts of freshly read config, as a run resumed now would use them."""
        if settings.plan:
            return settings_from_plan(catalog, settings.plan, self._rules(catalog, settings.plan)).accounts
        return self._config_settings(catalog, recorded).accounts

    def unplanned(self, run_dir: Path, recorded: Mapping[str, Any]) -> RunSettings:
        """Current config, for a run without a plan."""
        if any((run_dir / "plans").glob("*.json")):
            raise ResumeRefused("The run has a saved plan that its handoff does not name")
        return self._config_settings(self.catalog, recorded)

    @staticmethod
    def _config_settings(catalog: ConfigCatalog, recorded: Mapping[str, Any]) -> RunSettings:
        return settings_from_config(
            catalog,
            niche_id=recorded["niche"],
            channel_id=recorded["channel"],
            style_id=recorded["style"],
            voice_id=recorded["voice"],
            cost_mode=recorded["cost_mode"],
            dry_run=recorded["dry_run"],
            target_length_sec=recorded["target_length_sec"],
        )

    def dry_run_length(self, style_id: str) -> float:
        return float(
            self.catalog.style(style_id).dry_run_length_sec or self.catalog.pipeline.runtime.dry_run_length_sec
        )
