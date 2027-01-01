# Evaluation

Evaluation is its own bounded context. It scores a finished cut before publish, then later compares published results with those scores.

## Pre-publish gate

The gate runs after production and the existing quality checks, and before upload. A failing video does not upload.

| Area | What is checked | Pass rule |
|---|---|---|
| Technical | Length, 1080x1920, 9:16, LUFS, peak, silence, file size and codec | Inside `platforms_specs` and the rubric |
| Captions and type | Font size, safe zones, caption sync, hook within about 2 seconds | Rubric thresholds |
| Pacing and style | Scene count, no repeated consecutive layouts, palette lock | Style rubric |
| Script | Reference beat order, facts, originality | Reference fidelity gate |
| Judge | Hook strength, clarity, keep-watching | Score at least the rubric minimum |

Rubrics live in `configs/evaluation.yaml`. Channel and style blocks override the defaults.

If the gate fails, the pipeline retries the weakest stage once when spend is still under the cost cap. If the retry fails, the run stops. The report is `runs/<run_id>/evaluation/report.md`.

Dry-run uses a local judge. A live run uses the LLM judge, and sends sampled frames when a vision-capable model accepts images. If that call fails, the local judge is used.

## Post-publish eval

```bash
python pipeline.py --evaluate-published
```

This reads published video ids from run history and asks YouTube Analytics for views, average view duration, average view percentage, likes, and subscribers gained. Swipe-away rate is stored as unavailable when the API does not return it.

The current upload consent uses `youtube.upload`. `PRIVACY.md` also mentions `youtube.readonly`. Analytics needs `https://www.googleapis.com/auth/yt-analytics.readonly`. That is a new scope. If it is missing, the evaluator records `skipped_missing_scope` and does not fail the job.

Results are appended to `runs/evaluation/post_publish.jsonl`. A short feedback summary for research and scripting is written to `runs/evaluation/feedback.json`. Neither file stores scripts, media, or tokens.

The scheduled workflow is `.github/workflows/post-publish-eval.yml`. The daily production workflow stays disabled until the first live baseball video is approved.

After analytics, the improvement loop compares each video with the channel rolling baseline and writes `runs/improvement/<channel>/weekly.md`. See [improvement.md](improvement.md).

Dashboard-ready copies of eval scores and analytics snapshots are appended to `runs/warehouse/`. The schema is in [data-model.md](data-model.md).
