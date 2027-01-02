# Adding a channel

A channel is a config entry. Adding one should not require a pipeline code change.

## 1. Add the channel

Edit `configs/channels.yaml` and add a block:

```yaml
  my_channel:
    enabled: true
    display_name: My Channel
    handle: "@MyChannel"
    niche: curious_facts
    platforms: [youtube_shorts]
    style: auto
    style_variation: false
    allowed_styles: []
    voice: narrator_calm
    cost_mode: library_first
    cost_cap_usd: 0.50
    count: 1
    cadence:
      max_per_day: 1
    source:
      strategy: topic_research
    branding:
      channel_name: My Channel
      channel_handle: "@MyChannel"
    secrets:
      prefix: YOUTUBE_MY_CHANNEL
      fallback_unprefixed: false
```

`niche` and `voice` must already exist. `style` is either a style id from `configs/styles.yaml` or `auto`.

A locked style id keeps every video on that look. `auto` picks the style whose tags best fit the niche, then records that choice in `runs/style_locks.json` so later videos stay on the same look.

To allow a different style on each video, set `style_variation: true` and list `allowed_styles`. Each video stays inside that list.

Adding a style means adding a complete package to `configs/styles.yaml` plus any font or music assets. No pipeline code change is required. An unknown style id fails when configs load.

## 2. Choose a source strategy

Set `source.strategy` to one of:

| Strategy | Use when | Extra config |
|---|---|---|
| `reference_story` | A transcript or beat outline drives the script | `reference_dir` |
| `topic_research` | Seed topics, Reddit, and YouTube search | none |
| `document_folder` | Local `.md` or `.txt` notes | `path` |
| `rss` | An RSS feed | `url`, optional `fixture` for dry-run |
| `web` | A web page | `url`, optional `fixture` for dry-run |
| `api` | A JSON topic API | `url`, optional `fixture` for dry-run |

Swapping strategy is only this config field.

A `url` must be a plain public address. New runs are refused if it has a port, a
query, a fragment or a path that could hide a credential. See "Saved plans" in
[architecture.md](architecture.md) for the exact rule and its exceptions.

## 3. Add secrets

Store these GitHub Actions secrets, using the channel prefix:

- `YOUTUBE_MY_CHANNEL_CLIENT_ID`
- `YOUTUBE_MY_CHANNEL_CLIENT_SECRET`
- `YOUTUBE_MY_CHANNEL_REFRESH_TOKEN`

Forged Story still accepts the older unprefixed `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, and `YOUTUBE_REFRESH_TOKEN` when the prefixed secrets are absent.

Add the three prefixed names to the `env` block in `.github/workflows/daily-pipeline.yml` so Actions can read them. That workflow list is the only Actions wiring. Application code stays unchanged.

## 4. Run it

```bash
python pipeline.py --channel my_channel --dry-run
```

The daily workflow lists enabled channels and runs each one in its own matrix job. `fail-fast` is off, so one channel failing does not stop the others. The example channel `curious_desk` is present and disabled.

The workflow does not upload videos, scripts, or run folders. To publish a public summary, dispatch it with `upload_summaries` enabled. That upload contains status and cost only.
