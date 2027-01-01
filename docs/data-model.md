# Data model

This is the stored contract for a later dashboard. The dashboard is not built yet. The pipeline already writes the records a dashboard would read.

The drill-down is:

1. Portfolio
2. Platform
3. Channel
4. Video
5. That video's eval scores, experiments, learnings, costs, and analytics over time

## Keys

Every warehouse record is keyed by three fields:

| Field | Meaning | Example |
|---|---|---|
| `platform` | Platform id from config | `youtube_shorts` |
| `channel_id` | Channel id from `configs/channels.yaml` | `forged_story` |
| `video_id` | Platform video id when one exists, otherwise the run id | `dry-youtube_shorts` |

Platform is a dimension on the record. Warehouse file names stay platform-neutral, so adding TikTok or Instagram later does not require a new file layout.

`schema_version` is `1.0.0`. A reader should reject a record whose version it does not understand.

## Files

The warehouse lives under `runs/warehouse/`:

| File | Role |
|---|---|
| `schema.json` | Version, key names, and record types |
| `records.jsonl` | Append-only facts, one JSON object per line |
| `index.json` | Materialized drill-down tree rebuilt after each write |

Operational files such as `runs/<run_id>/evaluation/report.json` and `runs/improvement/<channel_id>/variants.jsonl` still exist for the pipeline. The warehouse is the dashboard-facing copy. It does not store scripts, media bytes, or tokens.

## Record envelope

```json
{
  "schema_version": "1.0.0",
  "record_type": "eval",
  "platform": "youtube_shorts",
  "channel_id": "forged_story",
  "video_id": "abc123",
  "run_id": "object_origins-...",
  "recorded_at": "2026-12-31T05:38:00+00:00",
  "payload": {}
}
```

`record_type` is one of `variant`, `eval`, `analytics_snapshot`, `experiment`, `learning`, or `cost`.

## Payloads

### variant

Levers used for that video: topic, hook type and first line, length, style, cut pace, type size, palette, voice, music, posting time, title pattern, thumbnail pattern, eval score, and the lever map.

### eval

Pre-publish result: style, passed flag, retry stage, judge rationale, mean score, and each check (`name`, `passed`, `score`, `detail`, `stage`).

### analytics_snapshot

One analytics read for one window, such as `48h` or `7d`. Fields: window, status, detail, views, average view duration, average view percentage, swipe-away rate, likes, subscribers gained, and the pre-publish score. Later reads append another snapshot so the dashboard can plot the same video over time.

### experiment

`experiment_id`, changed levers, hypothesis, baseline lever values, and variant lever values.

### learning

`experiment_id`, lever, verdict, evidence, confidence, and sample size.

### cost

`spent_usd`, `cap_usd`, and provider entries (`provider`, `amount_usd`, `detail`).

## Index shape

`index.json` is the tree a dashboard can open directly:

```text
portfolio
  platforms
    <platform>
      channels
        <channel_id>
          videos
            <video_id>
              variant
              eval
              analytics_snapshots[]
              experiments[]
              learnings[]
              cost
```

Each video node repeats `platform`, `channel_id`, `video_id`, and `run_id` so a detail page does not need to walk back up the tree.

## How records are written

- A finished run appends variant, eval, cost, and experiment records for each platform cut.
- `python pipeline.py --evaluate-published` appends analytics snapshots.
- The improvement review appends learnings.

A later platform adapter writes the same envelope with its own `platform` value. No warehouse path changes.
