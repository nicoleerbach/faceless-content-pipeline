# Architecture

This pipeline is a set of bounded contexts that collaborate through a lean
handoff document. Each context owns its language, domain model, and ports.
Infrastructure adapters sit outside the domain.

## Bounded contexts

| Context | Ubiquitous language | Aggregate | Responsibility |
|---|---|---|---|
| Channels | Channel, source strategy, secret prefix | `Channel` | Bind niche, source material, branding, cadence, and credentials |
| Content planning | Content plan, profile, limits, destination | `ContentPlan` | Settle every content choice for one episode before any provider is called. Not used by live runs yet |
| Topic discovery | Topic, hook, research brief | `ResearchBrief` | Harvest and rank topics for a niche |
| Scripting | Beat, word budget, platform script | `PlatformScript` | Write a platform-aware spoken script |
| Asset sourcing | Visual need, B-roll clip, asset pack | `BrollLibrary`, `AssetPack` | Voice, library-first visuals, captions, music |
| Video production | Timeline, shot, master cut | `MasterCut` | Assemble a 9:16 video with burned captions |
| Publishing | Publication plan, upload receipt | `PublicationPlan` | Post or dry-run a finished cut |
| Performance analytics | Run ledger, reuse counts, warehouse | `RunLedgerEntry` | Record what ran, and keep dashboard-ready facts keyed by platform, channel, and video |
| Quality and compliance | Source, claim, gate, novelty | `QualityReport` | Block publishing when a Short is unsourced, repetitive, or visually stale |
| Evaluation | Rubric, score, retry, published metrics | `EvaluationReport` | Score the finished cut before upload and compare later analytics |

A shared kernel holds identifiers (`RunId`, `NicheId`, `PlatformId`) and media
values (`Duration`, `FrameSize`). It stays small on purpose.

## Context map

```mermaid
flowchart LR
  Research[Topic discovery] -->|ResearchBrief path| Scripting[Scripting]
  Scripting -->|PlatformScript path| Assets[Asset sourcing]
  Assets -->|AssetPack path| Production[Video production]
  Production -->|MasterCut path| Publishing[Publishing]
  Production -->|MasterCut path| Quality[Quality gates]
  Quality -->|pass| Publishing
  Publishing -->|UploadReceipt path| Analytics[Performance analytics]
  Assets -->|ingest new clips| Library[(B-roll library)]
  Library -->|reuse search| Assets
  Specs[(platforms_specs.yaml)] --> Scripting
  Specs --> Assets
  Specs --> Production
  Specs --> Publishing
```

The handoff is the published language between contexts. Downstream stages do
not import another context's aggregate. They load the artifact named in
`runs/<run_id>/handoff.json` and translate it through an anti-corruption layer
(`application/acl.py` in each context).

## Layering

```
interfaces/          CLI
orchestration/       stage order, retries, handoff store
<context>/application  use cases
<context>/domain       entities, value objects, aggregates, ports, domain services
infrastructure/      YAML, ffmpeg, edge-tts, Pexels, YouTube, filesystem
config/              validated catalog of niches, styles, voices, platforms
```

Rules:

- Domain modules do not import infrastructure, HTTP clients, or YAML loaders.
- Application use cases depend on ports, not adapters.
- `infrastructure/composition.py` is the composition root that wires adapters.
- Config files are the reuse mechanism. A new niche or platform should not
  require a new pipeline.

## Content planning

`ResolveContentPlan` takes a channel and the requested destinations and returns
one immutable plan. The source, style, cost mode and cost figures are shared.
Voice, language, profanity and length are settled per destination.

Two kinds of reusable profile are selected independently. A creative profile
applies to the whole episode. A platform profile belongs to one platform, is
pinned per destination, and may set only language, profanity, target length and
length limits. Each is chosen by exact version. A request may name either kind;
whatever it leaves out falls back to the channel's selection.

Settings layer in this order, and the later one wins: defaults, creative
profiles as listed, platform profile, channel, the channel's platform override.
A platform override may set only voice, language, profanity and target length.

Limits never layer. Every length and cost limit from the platform, channel,
profiles, style and pipeline applies, so the strictest wins and nothing can
relax a channel floor. Rules that cannot all hold reject the plan. A platform
profile whose length limit is looser than its platform's or the channel's is
rejected outright, so leave out any limit it does not tighten.

A channel selects its profiles in an optional `content` block in
`configs/channels.yaml`. Creative profiles live in an optional
`configs/content_profiles.yaml`, platform profiles in an optional
`configs/platform_profiles.yaml`. None of these exist in the checked-in config,
and live runs do not use them until plans are wired in (build chunk C2).
`tests/fixtures/animated_storytelling/overlay.yaml` shows the format.

## Handoff isolation

`handoff.json` stores status, config choices, and artifact paths. It does not
store scripts, audio, or video bytes. That keeps stages restartable and avoids
passing a growing blob of context from one stage to the next.

A stage is idempotent when its outputs already exist and the handoff status
shows it completed. `--resume <run_id>` continues from the last completed
stage. `--force` reruns every stage.

## Cost control

Asset sourcing searches `library/broll/index.json` first. A clip is reused when
its tags overlap the visual need above the cost-mode threshold. Only misses go
down the generator chain:

1. library
2. Pexels / Pixabay when free API keys exist
3. Higgsfield only when the cost mode allows AI generation
4. procedural ffmpeg clips so a run can finish offline

New clips are tagged and ingested after the run, so later videos get cheaper.

## Provider defaults

| Port | Default adapter | Optional adapters |
|---|---|---|
| Topic evaluator / script composer | Mock in dry-run; OpenAI-compatible LLM when `LLM_API_KEY` exists | Any OpenAI-compatible base URL |
| Speech synthesizer | edge-tts | Piper (local), xAI TTS, ElevenLabs (paid), mock |
| Visual provider | Library, then Pexels/Pixabay, then procedural | Grok Imagine (cinematic default), Higgsfield upgrade, Ken Burns, cinematic placeholder |
| Video assembler | ffmpeg | A MoviePy adapter can implement the same `VideoAssembler` port |
| Channel publisher | Dry-run publisher | YouTube Data API |

### Why edge-tts is the default voice

edge-tts gives neural speech with no paid account and no model download, which
fits GitHub Actions. The tradeoff is that it depends on an unofficial Microsoft
endpoint and a network call. Piper is the offline alternative: more reliable
once the ONNX model is on disk, slightly less natural, and heavier to cache in
CI. ElevenLabs stays available for a paid voice by changing `provider` in
`voices.yaml`.

## Platform specs as a living document

`configs/platforms_specs.yaml` is the source of truth for length, aspect,
caption limits, monetization notes, and posting windows. Script, asset,
production, and publish stages load only the platforms they need.
`docs/platforms.md` is generated from that YAML.

TikTok is specified and can be selected in config. Publishing to TikTok still
needs a `ChannelPublisher` adapter; until then the dry-run publisher records a
skipped or dry-run receipt.

## Quality gates

YouTube's inauthentic-content rules treat mass-produced, repetitive AI videos as
a channel-level risk. Before publish, the quality context checks:

1. Research recorded sources. Explainer scripts cite those sources. Forged Story scripts follow a reference beat outline, keep that order, and stay original.
2. The topic and script are not too similar to past runs.
3. The same B-roll clip is not overused in this video or across recent videos, and footage matches each line.
4. Realistic AI visuals set the upload disclosure flag.
5. The run record stores the script, sources, and gate results.

Cadence defaults to at most 2 Shorts per day. Uploads default to private.
Forged Story keeps `require_approval` on, so a run uploads privately, writes a
review packet, and a video goes public only through the approve action.

## Cinematic story style

`cinematic_story` is the default style for the `object_origins` niche. The
public channel name is Forged Story (`@ForgedStory`). Research loads a
paraphrased reference beat outline from `references/object_origins/`. Scripting
retells those beats in order, condensed for a Short. A light gate checks order,
unsupported numbers or claims, and originality before render. Each beat carries a macro or slow-motion
manufacturing prompt under one art direction. Dry-run uses placeholder
cinematic stills with a slow push-in. `everyday_engineering` stays on the
labeled-diagram explainer path.
Live runs try the B-roll library, then Grok Imagine lite 720p image-to-video
and stills, then Ken Burns, and stop spending when the per-video cost cap of
$1.50 is reached. Higgsfield stays available as an optional upgrade when
`higgsfield_upgrade` is set on the cinematic style. Dramatic narration uses
xAI TTS when `XAI_API_KEY` is present, then falls back to free edge-tts.
