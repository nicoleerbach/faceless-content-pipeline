"""Canonical publication evidence identities. Keep the existing on-disk digest format."""

import hashlib
import json
from typing import Any

from faceless_pipeline.publishing.domain.model import PublicationPlan


def fingerprint(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()


def rules_fingerprint(quality: dict, rubric: dict) -> str:
    return fingerprint([quality, rubric])


def publication_binding(plan: PublicationPlan, rules_sha256: str) -> dict[str, str]:
    return {**plan.identity(), "rules_sha256": rules_sha256}


def report_binding(binding: dict[str, str], report_sha256: str) -> dict[str, str]:
    return {**binding, "report_sha256": report_sha256}
