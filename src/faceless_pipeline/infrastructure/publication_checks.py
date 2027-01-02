from __future__ import annotations

import hashlib
import json
from pathlib import Path

from faceless_pipeline.config.loader import ConfigCatalog, load_catalog
from faceless_pipeline.evaluation.application.rubric import merge_rubric
from faceless_pipeline.infrastructure.run_planner import RunPlanner
from faceless_pipeline.infrastructure.run_settings import RunSettings
from faceless_pipeline.publishing.application.acl import plan_from_cut
from faceless_pipeline.publishing.application.binding import rules_fingerprint
from faceless_pipeline.publishing.application.eligibility import LiveRules, PublicationDraft


class LocalPublicationArtifacts:
    def read_json(self, path: Path) -> dict:
        return json.loads(path.read_text(encoding="utf-8"))

    def is_file(self, path: Path) -> bool:
        return path.is_file()

    def sha256(self, path: Path) -> str:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()


class ConfiguredPublicationRules:
    def __init__(self, root: Path, planner: RunPlanner, settings: RunSettings, recorded: dict) -> None:
        self.root, self.planner, self.settings, self.recorded = root, planner, settings, recorded

    def open(self) -> PublicationRulesSnapshot:
        return PublicationRulesSnapshot(load_catalog(self.root), self.planner, self.settings, self.recorded)


class PublicationRulesSnapshot:
    def __init__(self, catalog: ConfigCatalog, planner: RunPlanner, settings: RunSettings, recorded: dict) -> None:
        self.catalog, self.planner, self.settings, self.recorded = catalog, planner, settings, recorded

    def rubric(self) -> dict:
        config = self.catalog.evaluation
        return merge_rubric(
            config.get("defaults") or {},
            (config.get("channels") or {}).get(self.recorded["channel"]),
            (config.get("styles") or {}).get(self.recorded["style"]),
        )

    def rules_sha256(self) -> str:
        return rules_fingerprint(self.catalog.pipeline.quality.model_dump(mode="json"), self.rubric())

    def live_rules(self, draft: PublicationDraft) -> LiveRules:
        rules = self.planner.rules_now(self.catalog, self.settings, self.recorded)
        account = self.planner.accounts_now(self.catalog, self.settings, self.recorded)[draft.platform]
        channel_id = self.recorded["channel"]
        channel = self.catalog.channel(channel_id) if channel_id else None
        current = self.catalog.account(draft.platform)
        plan = plan_from_cut(
            platform_id=draft.platform,
            video_path=draft.video_path,
            script_payload=json.loads(draft.script_path.read_text(encoding="utf-8")),
            account=account,
            spec=draft.spec,
            dry_run=draft.dry_run,
            contains_synthetic_media=draft.synthetic,
            held_for_review=draft.held_for_review,
        )
        return LiveRules(
            require_approval=rules.require_approval,
            min_length_sec=dict(rules.min_length_sec),
            account_enabled=account.enabled,
            account_changed=(current.publisher, current.channel_label) != (account.publisher, account.channel_label),
            channel_handle=channel.handle if channel else "",
            current_plan=plan,
        )
