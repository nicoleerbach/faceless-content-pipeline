"""Saves resolved plans as versioned JSON files inside their run folder.

Each file is named after the SHA-256 of its bytes and never rewritten. The digest
in the handoff detects accidental or partial edits. It is not a signature: someone
who can rewrite both files can replace the plan.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from faceless_pipeline.config.schemas import NicheConfig, PlatformSpec, StrictConfig, StyleConfig, VoiceConfig
from faceless_pipeline.infrastructure.plan_settings import AccountSettings
from faceless_pipeline.planning.domain.model import ContentPlan
from faceless_pipeline.planning.domain.resolved import (
    CostPolicy,
    DestinationSettings,
    ExecutionChoices,
    PlanArtifactRejected,
    PlanReference,
    PromptTexts,
    ProviderRoute,
    ResolvedPlan,
    Snapshot,
    SpeechStep,
)
from faceless_pipeline.planning.domain.safety import path_problem, url_problem
from faceless_pipeline.shared_kernel.credentials import credential_problem
from faceless_pipeline.shared_kernel.errors import DomainError
from faceless_pipeline.shared_kernel.safe_errors import holds_environment_secret, scrub_text

SCHEMA_VERSION = "1.1"
PATH_FIELDS = frozenset(
    {"path", "reference_dir", "fixture", "prompt", "fonts_dir", "library_index"}
    | {"setup_file", "impact_file", "piper_model"}
)
# Addresses whose opaque part is a public identifier. Only these may carry a query.
PUBLIC_ID_URL = re.compile(
    r"https://(www\.)?youtube\.com/"
    r"(watch\?v=[\w\-]{11}|(feeds/videos\.xml\?channel_id=|channel/)UC[\w\-]{22}|@[\w.\-]{3,30})",
    re.ASCII,
)


class _StoredDestination(StrictConfig):
    platform_id: str
    voice: VoiceConfig
    spec: PlatformSpec
    account: AccountSettings
    speech: tuple[SpeechStep, ...]


class _StoredPlan(StrictConfig):
    """The stored shape. A changed field here or in a copied config type needs a new version."""

    schema_version: Literal["1.1"]
    run_id: str
    content: ContentPlan
    execution: ExecutionChoices
    cost_policy: CostPolicy
    providers: ProviderRoute
    prompts: PromptTexts
    niche: NicheConfig
    style: StyleConfig
    destinations: list[_StoredDestination]


class JsonPlanStore:
    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir

    def save(self, plan: ResolvedPlan) -> PlanReference:
        data = _encode(_stored(plan))
        # Anything load would refuse must fail here, before it reaches the disk.
        if self._read(data) != plan:
            raise PlanArtifactRejected("The plan would change by being saved")
        reference = PlanReference.of_digest(hashlib.sha256(data).hexdigest())
        path = self._locate(reference)
        if path.exists():
            self.load(reference)
            return reference
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_atomically(path, data)
        return reference

    def load(self, reference: PlanReference) -> ResolvedPlan:
        try:
            data = self._locate(reference).read_bytes()
        except FileNotFoundError:
            raise PlanArtifactRejected("The saved plan is missing from its run folder") from None
        if hashlib.sha256(data).hexdigest() != reference.sha256:
            raise PlanArtifactRejected("The saved plan does not match its digest")
        return self._read(data)

    def _locate(self, reference: PlanReference) -> Path:
        path = self.run_dir / reference.path
        if not path.resolve().is_relative_to(self.run_dir.resolve()):
            raise PlanArtifactRejected("The saved plan is outside its run folder")
        return path

    def _read(self, data: bytes) -> ResolvedPlan:
        plan = _decode(data)
        if plan.run_id != self.run_dir.resolve().name:
            raise PlanArtifactRejected("The saved plan belongs to another run")
        return plan


def _stored(plan: ResolvedPlan) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": plan.run_id,
        "content": asdict(plan.content),
        "execution": asdict(plan.execution),
        "cost_policy": asdict(plan.cost_policy),
        "providers": asdict(plan.providers),
        "prompts": asdict(plan.prompts),
        "niche": plan.niche.values(),
        "style": plan.style.values(),
        "destinations": [
            {
                "platform_id": item.platform_id,
                "voice": item.voice.values(),
                "spec": item.spec.values(),
                "account": item.account.values(),
                "speech": [asdict(step) for step in item.speech],
            }
            for item in plan.destinations
        ],
    }


def _validated(payload: dict[str, Any]) -> _StoredPlan:
    try:
        return _StoredPlan.model_validate(payload)
    except ValidationError as exc:
        # Pydantic's own message quotes the input, which could hold a secret.
        problems = [f"{'.'.join(map(str, item['loc']))} ({item['type']})" for item in exc.errors()]
        raise PlanArtifactRejected(f"The plan is malformed: {'; '.join(problems)}") from None


def _encode(payload: dict[str, Any]) -> bytes:
    values = _validated(payload).model_dump(mode="json")
    try:
        return (json.dumps(values, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    except ValueError:
        raise PlanArtifactRejected("The plan holds a value that JSON cannot store") from None


def _decode(data: bytes) -> ResolvedPlan:
    try:
        payload = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        raise PlanArtifactRejected("The saved plan is not readable JSON") from None
    version = payload.get("schema_version") if isinstance(payload, dict) else None
    if version != SCHEMA_VERSION:
        raise PlanArtifactRejected(f"The saved plan has an unsupported version. Supported: {SCHEMA_VERSION}")
    # Unknown, missing, repeated or converted values all change the bytes.
    if _encode(payload) != data:
        raise PlanArtifactRejected("The saved plan holds something this version would drop or convert")
    _require_safe(payload)
    stored = _validated(payload)
    for item in stored.destinations:
        if stored.content.require_approval and item.account.privacy != "private":
            raise PlanArtifactRejected(f"'{item.platform_id}' needs private privacy until it is approved")
    try:
        return ResolvedPlan(
            run_id=stored.run_id,
            content=stored.content,
            execution=stored.execution,
            cost_policy=stored.cost_policy,
            providers=stored.providers,
            prompts=stored.prompts,
            niche=Snapshot.of(payload["niche"]),
            style=Snapshot.of(payload["style"]),
            destinations=tuple(
                DestinationSettings(
                    platform_id=item["platform_id"],
                    voice=Snapshot.of(item["voice"]),
                    spec=Snapshot.of(item["spec"]),
                    account=Snapshot.of(item["account"]),
                    speech=checked.speech,
                )
                for item, checked in zip(payload["destinations"], stored.destinations, strict=True)
            ),
        )
    except PlanArtifactRejected:
        raise
    except DomainError as exc:
        raise PlanArtifactRejected(str(exc)) from exc


def _require_safe(payload: dict[str, Any]) -> None:
    problems = []
    if any(holds_environment_secret(name) for name in _names(payload)):
        problems.append("a field name contains a credential of this environment")
    for where, name, text in _texts(payload):
        problem = credential_problem(text)
        if holds_environment_secret(text):
            problem = "contains a credential of this environment"
        if problem is None and name == "url":
            problem = url_problem(text, PUBLIC_ID_URL)
        if problem is None and name in PATH_FIELDS:
            problem = path_problem(text)
        if problem:
            problems.append(f"{where} {problem}")
    if problems:
        raise PlanArtifactRejected(scrub_text(f"The plan cannot be saved or used: {'; '.join(problems)}"))


def _texts(value: Any, where: str = "", name: str = "") -> Iterator[tuple[str, str, str]]:
    """Every string in the plan with its location and field name."""
    if isinstance(value, str):
        yield where, name, value
    elif isinstance(value, dict | list):
        for key, item in value.items() if isinstance(value, dict) else enumerate(value):
            yield from _texts(item, f"{where}.{key}".lstrip("."), str(key))


def _names(value: Any) -> Iterator[str]:
    """Every mapping key. They are reported without their text, unlike the locations of values."""
    if isinstance(value, dict):
        yield from value
    for item in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from _names(item)


def _write_atomically(path: Path, data: bytes) -> None:
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".plan-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
