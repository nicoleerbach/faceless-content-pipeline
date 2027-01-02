# Faceless content pipeline

Fully automated, config-driven pipeline for faceless short-form video:
research, script, assets, edit, publish, and log. YouTube Shorts is the first
live target. TikTok is specified so it can be added with config and a publisher
adapter, not a rewrite.

This repository is the Python implementation of that pipeline. Switching niche,
style, voice, cost mode, or platform is a config change.

## Problem

Faceless channels stall when every video needs a person to pick a topic, write
a script, hunt B-roll, edit captions, and upload. One-off scripts also rot:
the next niche or platform usually means copy-paste. This project treats those
jobs as staged modules with a shared contract, so the same codebase can run
daily without a human approval step.


> **Generated media stays private.** This repo is public as a portfolio; music, reference frames, generated stills and clips, and renders never get committed or uploaded as public artifacts. See [docs/private-media.md](docs/private-media.md).

## Architecture

```mermaid
flowchart TD
  Trigger[CLI or daily GitHub Action] --> Research[1. Topic discovery]
  Research --> Script[2. Scripting]
  Script --> Assets[3. Asset sourcing]
  Assets --> Edit[4. Video production]
  Edit --> Publish[5. Publishing]
  Publish --> Log[6. Performance analytics]
  Library[(B-roll library)] --> Assets
  Assets --> Library
  Specs[(Platform specs)] --> Script
  Specs --> Assets
  Specs --> Edit
  Specs --> Publish
  Handoff[(runs/run_id/handoff.json)] --- Research
  Handoff --- Script
  Handoff --- Assets
  Handoff --- Edit
  Handoff --- Publish
  Handoff --- Log
```

Each stage:

1. Reads `handoff.json` plus only the configs it needs
2. Writes heavy artifacts under `runs/<run_id>/`
3. Updates the handoff with paths and metadata

See [docs/architecture.md](docs/architecture.md) for bounded contexts, the
context map, and layering. Forged Story's look is the `how_its_made` style pack; how packs work and how
to add a new look is in [style_packs/README.md](style_packs/README.md).

## Design decisions

**Handoff isolation.** Stages do not share an in-memory blob of research notes,
scripts, and file contents. The handoff stays lean so a stage can be rerun
without replaying the whole conversation of the pipeline.

**Config-driven reuse.** Niches, styles, voices, platform accounts, and
platform rules live in YAML. Domain code stays generic.

**Library-first cost control.** Asset sourcing searches reusable B-roll before
calling stock or AI generators. New clips are tagged and ingested after the
run.

**Free defaults, paid adapters optional.** Voice defaults to edge-tts. Stock
defaults to Pexels/Pixabay when free keys exist, then procedural clips.
ElevenLabs and Higgsfield are optional adapters selected in config.

**Domain-driven layout.** Research, scripting, assets, production, publishing,
and analytics are separate contexts. Domain models stay free of HTTP, ffmpeg,
and filesystem details.

**Quality gates before posting.** Research records sources. Scripts must cite
those sources. Novelty, visual variety, AI disclosure, and cadence checks can
block publishing. Review mode is off by default; turn it on with
`--review-mode` to hold a finished video instead of uploading it.

**Conservative cadence.** The default cap is 2 Shorts per day. The daily
workflow produces 1 unless you raise `--count`.

## Repository layout

```
configs/                 niches, styles, voices, platforms, platform specs
prompts/                 versioned research and script templates
src/faceless_pipeline/   DDD packages and adapters
assets/fonts/            OFL Inter, Great Vibes, and Playfair Display
library/broll/           reusable clips + index
runs/                    per-run handoff and artifacts
docs/                    architecture, style guide, platform specs, secrets, data model
pipeline.py              CLI entrypoint
```

## Setup

Python 3.11+ and ffmpeg are required.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

Copy `.env.example` to `.env` only when you are ready to go live. Dry-run does
not need it.

## Run

Dry-run, no API keys, sample vertical video:

```bash
python pipeline.py --niche curious_facts --platforms youtube_shorts --count 1 --dry-run
python pipeline.py --niche everyday_engineering --platforms youtube_shorts --count 1 --dry-run
python pipeline.py --channel forged_story --topic baseball --dry-run
python pipeline.py --niche object_origins --topic baseball --platforms youtube_shorts --count 1 --dry-run
```

The CLI also accepts:

```bash
python pipeline.py --niche personal_finance --platforms youtube_shorts --count 2 --style clean_modern --voice narrator_calm --cost-mode library_first
```

Useful flags:

- `--resume <run_id>` continue a partial run
- `--force` rerun every stage
- `--live` require LLM and YouTube secrets
- `--review-mode` hold the video for approval instead of posting
- `--voice narrator_premium` select the optional ElevenLabs voice
- `--topic baseball` lock the Forged Story run to the queued baseball reference

Without `--live`, missing LLM or YouTube secrets keep the run in dry-run.
Voice still uses free edge-tts unless you force `FACELESS_TTS=mock`.

## Tests

```bash
pytest
```

The dry-run test renders a 1080x1920 MP4 with burned captions.

## How to add a niche

1. Add an entry to `configs/niches.yaml` with keywords, seed topics, forbidden
   topics, default style, default voice, and default platforms.
2. Reuse an existing style and voice, or add new ones in `styles.yaml` /
   `voices.yaml`.
3. Run `python pipeline.py --niche <new_niche> --dry-run`.

No stage code should change.

## How to add a platform

1. Add rules to `configs/platforms_specs.yaml` (length, aspect, caption limits,
   monetization notes, posting windows).
2. Regenerate the human-readable copy:

   ```bash
   python -m faceless_pipeline.tools.render_platform_docs
   ```

3. Add an account block to `configs/platforms.yaml`. Reference secrets by
   environment variable name only.
4. If the platform is new to publishing, implement `ChannelPublisher` and
   register it in `infrastructure/composition.py`.
5. Pass the platform key on the CLI.

TikTok already has spec and account entries. Live TikTok upload is still a
publisher adapter away.

## Secrets

See [docs/secrets.md](docs/secrets.md) and [docs/adding-a-channel.md](docs/adding-a-channel.md).

Live YouTube posting needs:

- `LLM_API_KEY` (and optionally `LLM_BASE_URL`, `LLM_MODEL`), with `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` as backups when an account runs out of credit (see `docs/secrets.md`)
- `YOUTUBE_CLIENT_ID`
- `YOUTUBE_CLIENT_SECRET`
- `YOUTUBE_REFRESH_TOKEN`

Optional:

- `PEXELS_API_KEY`, `PIXABAY_API_KEY` for free stock
- `ELEVENLABS_API_KEY` only for an ElevenLabs voice
- `HIGGSFIELD_KEY_ID` and `HIGGSFIELD_KEY_SECRET` for style pack stills (Forged Story), about $0.01 each
- `XAI_API_KEY` for primary Grok Imagine cinematic visuals and dramatic xAI TTS
- `HIGGSFIELD_API_KEY` only if `higgsfield_upgrade` is enabled on the cinematic style
- `YOUTUBE_API_KEY` for richer research

Default cinematic spend is capped at $1.50 per video. A live Forged Story Short
is roughly $0.80-$1.20 for Grok Imagine lite 720p shots, plus under a cent for
xAI TTS.

Default TTS does not need a key.

## Daily automation

`.github/workflows/daily-pipeline.yml` runs once a day. It restores the B-roll
library and run history from the Actions cache and executes the pipeline.
It does not upload rendered media, scripts, or run folders by default.
Optional `upload_summaries` publishes only a status and cost JSON. Until live
secrets exist, the workflow stays in dry-run. The workflow stays disabled
until the first live baseball video is approved.

## Roadmap

- Durable library storage in S3 or R2 instead of Actions cache
- TikTok Content Posting API adapter
- Per-platform asset packs when Shorts and TikTok lengths diverge
- Stronger research sources (Trends, Creative Center) behind the same ports
- Performance ingest so ranking can prefer topics that held retention
- MoviePy assembler as a second `VideoAssembler` adapter
- Piper/Kokoro model cache in CI for fully offline voice
