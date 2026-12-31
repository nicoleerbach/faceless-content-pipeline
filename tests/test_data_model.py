import json

from faceless_pipeline.analytics.application.project_warehouse import ProjectWarehouse
from faceless_pipeline.analytics.domain.warehouse import SCHEMA_VERSION, VideoKey, make_record, project_index
from faceless_pipeline.infrastructure.warehouse_store import JsonWarehouseStore


def test_record_requires_platform_channel_and_video():
    try:
        VideoKey(platform="youtube_shorts", channel_id="forged_story", video_id="").validate()
    except ValueError as exc:
        assert "video_id" in str(exc)
    else:
        raise AssertionError("empty video_id should fail")


def test_payload_rejects_scripts_and_tokens():
    try:
        make_record(
            record_type="variant",
            platform="youtube_shorts",
            channel_id="forged_story",
            video_id="abc",
            run_id="run-1",
            payload={"beats": ["secret script"]},
        )
    except ValueError as exc:
        assert "beats" in str(exc)
    else:
        raise AssertionError("script payload should fail")


def test_warehouse_index_drills_down_by_platform_channel_video(tmp_path):
    store = JsonWarehouseStore(tmp_path / "warehouse")
    warehouse = ProjectWarehouse(store)
    warehouse.record_run(
        platform="youtube_shorts",
        channel_id="forged_story",
        video_id="abc",
        run_id="run-1",
        variant={
            "topic": "How a baseball is made",
            "hook_type": "number",
            "hook_line": "Since 1872",
            "length_sec": 52,
            "style_id": "forged_story",
            "levers": {"hook_type": "number"},
        },
        evaluation={
            "style": "forged_story",
            "passed": True,
            "retry_stage": "",
            "judge_rationale": "clear",
            "checks": [
                {
                    "name": "loudness",
                    "passed": True,
                    "score": 0.9,
                    "detail": "ok",
                    "stage": "production",
                }
            ],
        },
        cost={"spent_usd": 0.0, "cap_usd": 1.5, "entries": []},
        experiment={
            "experiment_id": "forged_story-run-1",
            "changed_levers": ["hook_type"],
            "hypothesis": "A shorter hook should raise percentage viewed.",
            "baseline": {"hook_type": "statement"},
            "variant": {"hook_type": "number"},
        },
    )
    warehouse.record_snapshots(
        [
            {
                "platform": "tiktok",
                "channel_id": "forged_story",
                "video_id": "tt-1",
                "run_id": "run-2",
                "window": "48h",
                "status": "ok",
                "views": 12,
                "average_view_percentage": 61,
            }
        ]
    )
    warehouse.record_learnings(
        [
            {
                "platform": "youtube_shorts",
                "channel_id": "forged_story",
                "video_id": "abc",
                "run_id": "run-1",
                "experiment_id": "forged_story-run-1",
                "lever": "hook_type",
                "verdict": "inconclusive",
                "evidence": "Need more videos.",
                "confidence": "low",
                "sample_size": 1,
            }
        ]
    )

    schema = json.loads((tmp_path / "warehouse" / "schema.json").read_text(encoding="utf-8"))
    assert schema["schema_version"] == SCHEMA_VERSION
    assert schema["keys"] == ["platform", "channel_id", "video_id"]
    assert "youtube" not in (tmp_path / "warehouse" / "records.jsonl").name

    records = store.read_records()
    assert {row["record_type"] for row in records} >= {
        "variant",
        "eval",
        "cost",
        "experiment",
        "analytics_snapshot",
        "learning",
    }
    for row in records:
        assert row["schema_version"] == SCHEMA_VERSION
        assert row["platform"]
        assert row["channel_id"]
        assert row["video_id"]
        assert "beats" not in json.dumps(row)

    index = json.loads((tmp_path / "warehouse" / "index.json").read_text(encoding="utf-8"))
    video = index["portfolio"]["platforms"]["youtube_shorts"]["channels"]["forged_story"]["videos"]["abc"]
    assert video["variant"]["hook_type"] == "number"
    assert video["eval"]["passed"] is True
    assert video["cost"]["cap_usd"] == 1.5
    assert video["experiments"][0]["experiment_id"] == "forged_story-run-1"
    assert video["learnings"][0]["verdict"] == "inconclusive"
    tiktok = index["portfolio"]["platforms"]["tiktok"]["channels"]["forged_story"]["videos"]["tt-1"]
    assert tiktok["analytics_snapshots"][0]["window"] == "48h"
    assert tiktok["analytics_snapshots"][0]["views"] == 12


def test_later_snapshot_keeps_history():
    first = make_record(
        record_type="analytics_snapshot",
        platform="youtube_shorts",
        channel_id="forged_story",
        video_id="abc",
        run_id="run-1",
        payload={"window": "48h", "views": 10},
        recorded_at="2026-01-01T00:00:00+00:00",
    ).as_dict()
    second = make_record(
        record_type="analytics_snapshot",
        platform="youtube_shorts",
        channel_id="forged_story",
        video_id="abc",
        run_id="run-1",
        payload={"window": "7d", "views": 40},
        recorded_at="2026-01-07T00:00:00+00:00",
    ).as_dict()
    index = project_index([first, second])
    snapshots = index["portfolio"]["platforms"]["youtube_shorts"]["channels"]["forged_story"]["videos"]["abc"][
        "analytics_snapshots"
    ]
    assert [item["window"] for item in snapshots] == ["48h", "7d"]
