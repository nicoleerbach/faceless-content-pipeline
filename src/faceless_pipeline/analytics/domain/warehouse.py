from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

SCHEMA_VERSION = "1.0.0"
RECORD_TYPES = (
    "variant",
    "eval",
    "analytics_snapshot",
    "experiment",
    "learning",
    "cost",
)
FORBIDDEN_PAYLOAD_KEYS = frozenset(
    {
        "beats",
        "script_text",
        "script",
        "token",
        "refresh_token",
        "access_token",
        "client_secret",
        "media",
        "video_bytes",
    }
)


@dataclass(frozen=True, slots=True)
class VideoKey:
    """Stable dashboard key. Platform is a field, not part of a file name."""

    platform: str
    channel_id: str
    video_id: str

    def validate(self) -> None:
        missing = [
            name
            for name, value in (
                ("platform", self.platform),
                ("channel_id", self.channel_id),
                ("video_id", self.video_id),
            )
            if not str(value).strip()
        ]
        if missing:
            raise ValueError("Warehouse records need " + ", ".join(missing) + ".")
        for value in (self.platform, self.channel_id, self.video_id):
            if any(char in value for char in ("/", "\\", "\n")):
                raise ValueError("Warehouse keys cannot contain path separators.")

    def as_dict(self) -> dict:
        return {
            "platform": self.platform,
            "channel_id": self.channel_id,
            "video_id": self.video_id,
        }


@dataclass(frozen=True, slots=True)
class WarehouseRecord:
    record_type: str
    key: VideoKey
    run_id: str
    payload: dict
    recorded_at: str = ""
    schema_version: str = SCHEMA_VERSION

    def validate(self) -> None:
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"Unsupported warehouse schema {self.schema_version}.")
        if self.record_type not in RECORD_TYPES:
            raise ValueError(f"Unknown warehouse record type {self.record_type}.")
        self.key.validate()
        _reject_forbidden(self.payload)

    def as_dict(self) -> dict:
        self.validate()
        return {
            "schema_version": self.schema_version,
            "record_type": self.record_type,
            "platform": self.key.platform,
            "channel_id": self.key.channel_id,
            "video_id": self.key.video_id,
            "run_id": self.run_id,
            "recorded_at": self.recorded_at or datetime.now(UTC).isoformat(),
            "payload": self.payload,
        }


def schema_manifest() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "keys": ["platform", "channel_id", "video_id"],
        "record_types": list(RECORD_TYPES),
        "files": {
            "schema": "schema.json",
            "records": "records.jsonl",
            "index": "index.json",
        },
        "notes": "Platform is a dimension on every record. File names stay platform-neutral.",
    }


def make_record(
    *,
    record_type: str,
    platform: str,
    channel_id: str,
    video_id: str,
    run_id: str,
    payload: dict,
    recorded_at: str = "",
) -> WarehouseRecord:
    record = WarehouseRecord(
        record_type=record_type,
        key=VideoKey(platform=platform, channel_id=channel_id, video_id=video_id),
        run_id=run_id,
        payload=payload,
        recorded_at=recorded_at,
    )
    record.validate()
    return record


def project_index(records: list[dict]) -> dict:
    """Build the drill-down tree a future dashboard can read without scanning JSONL."""

    platforms: dict = {}
    for raw in records:
        platform = str(raw.get("platform") or "")
        channel_id = str(raw.get("channel_id") or "")
        video_id = str(raw.get("video_id") or "")
        if not platform or not channel_id or not video_id:
            continue
        video = (
            platforms.setdefault(platform, {"channels": {}})
            .setdefault("channels", {})
            .setdefault(channel_id, {"videos": {}})
            .setdefault("videos", {})
            .setdefault(
                video_id,
                {
                    "platform": platform,
                    "channel_id": channel_id,
                    "video_id": video_id,
                    "run_id": raw.get("run_id") or "",
                    "variant": None,
                    "eval": None,
                    "analytics_snapshots": [],
                    "experiments": [],
                    "learnings": [],
                    "cost": None,
                },
            )
        )
        if raw.get("run_id"):
            video["run_id"] = raw.get("run_id")
        record_type = raw.get("record_type")
        payload = dict(raw.get("payload") or {})
        stamped = {**payload, "recorded_at": raw.get("recorded_at"), "run_id": raw.get("run_id")}
        if record_type == "variant":
            video["variant"] = stamped
        elif record_type == "eval":
            video["eval"] = stamped
        elif record_type == "cost":
            video["cost"] = stamped
        elif record_type == "analytics_snapshot":
            _upsert(video["analytics_snapshots"], stamped, ("window", "recorded_at"))
        elif record_type == "experiment":
            _upsert(video["experiments"], stamped, ("experiment_id",))
        elif record_type == "learning":
            _upsert(video["learnings"], stamped, ("lever", "experiment_id"))
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": datetime.now(UTC).isoformat(),
        "portfolio": {"platforms": platforms},
    }


def _upsert(rows: list[dict], item: dict, keys: tuple[str, ...]) -> None:
    identity = tuple(item.get(key) for key in keys)
    for index, existing in enumerate(rows):
        if tuple(existing.get(key) for key in keys) == identity:
            rows[index] = item
            return
    rows.append(item)


def _reject_forbidden(value: object) -> None:
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in FORBIDDEN_PAYLOAD_KEYS:
                raise ValueError(f"Warehouse payload cannot store {key}.")
            _reject_forbidden(nested)
    elif isinstance(value, list):
        for item in value:
            _reject_forbidden(item)
