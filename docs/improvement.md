# Continuous improvement

Each published or dry-run video stores a variant record of the levers used: topic, hook type and first line, length, style, cut pace, type size, palette, voice, music, posting time, title pattern, and eval score.

When a later video changes one or two levers versus the previous variant, the pipeline logs an experiment and a hypothesis. More than two changed levers are trimmed to the first two so the effect can still be attributed.

Post-publish review compares each experiment with the channel's rolling baseline, not just the previous video. A result inside the noise band is marked `noise`. Fewer scored videos than the configured minimum stays `inconclusive` with low confidence.

The learnings log records what helped or hurt, the evidence, and the confidence. The next experiment comes from that log.

Guardrails live in `configs/improvement.yaml`. A proposal inside those ranges can be written to `applied.json`. A style change, voice change, niche shift, or cadence change is written to `recommendation.json` and is not applied.

```bash
python pipeline.py --evaluate-published
python pipeline.py --improvement-report
```

The weekly report is `runs/improvement/<channel>/weekly.md`. It summarizes the performance trend, experiments, verdicts, and the next proposed experiment. Records stay per channel and do not store scripts, media, or tokens.

Variant, experiment, and learning records are also copied into `runs/warehouse/`, keyed by platform, channel id, and video id. See [data-model.md](data-model.md).
