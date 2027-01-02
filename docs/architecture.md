# Architecture

This pipeline is a set of bounded contexts that collaborate through a lean
handoff document. Each context owns its language, domain model, and ports.
Infrastructure adapters sit outside the domain.

## Bounded contexts

| Context | Ubiquitous language | Aggregate | Responsibility |
|---|---|---|---|
| Channels | Channel, source strategy, secret prefix | `Channel` | Bind niche, source material, branding, cadence, and credentials |
| Content planning | Content plan, profile, limits, destination | `ContentPlan` | Settle and persist content choices before providers are called; used by new runs |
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

The handoff names artifacts in `runs/<run_id>/handoff.json`. Stages translate
artifacts at application boundaries where available. This is the intended
direction, not a fully enforced guarantee: remaining cross-context imports
and orchestration dependencies are listed in the C2.5 review below.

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
`configs/platform_profiles.yaml`. None of these exist in the checked-in config.
New runs plan from them and every stage follows the plan. Do not add them to a live
channel without reviewing the resulting plan and limits.
`tests/fixtures/animated_storytelling/overlay.yaml` shows the format.

### Saved plans

A `ResolvedPlan` is a content plan plus the settings its names stood for: the
style, niche, prompts, voices, platform specs, account presentation, cost policy
and the nonsecret choices the run was started with. Reading it needs no config.
`JsonPlanStore` saves it in the run folder as `plans/<sha256>.json`. The optional
`plan` entry in `handoff.json` holds only that path and digest. The path is
relative to the run folder, so it works from any directory.

A new run of a channel saves its plan first, then writes its first handoff from
that plan. A run that cannot be planned leaves no run folder. `RunPlanner`, wired
in `composition.py`, does this. Choices made for one run (style, voice, cost mode,
length) go into the plan last and still cannot pass a limit. `--force` plans the
run again and keeps the earlier file. A handoff without the entry is a run from
before plans were saved.

A niche that no channel serves can only be planned as a dry run. Its plan is
private, always held, and uses the style and pipeline cost caps. A live run is
refused, because nothing says which account, approval or daily limit applies.

The plan also fixes the providers, settled once in `provider_choices.py` from
config, the keys present and `FACELESS_TTS`: the voice order of each destination,
the visual order and the research sources. It holds names and digests only. A local
voice model is fixed by its content, a service address by its digest.

A dry run shorter than a destination's minimum length is a **preview**. The
handoff, quality report and command output say so. It can never be resumed live.
Use `--dry-run` with a target length at or above the minimum for a dry run that is
measured like a live one.

Stages read `RunSettings`, built from the plan. Destinations share one topic, and
each script is written to the target length of its own plan entry. A dry run has
one length for all of them. A run from before plans keeps the one length in its
handoff, or each platform's preferred length if it recorded none. Voiceover,
captions and visuals follow the same way, see Asset packs.

- A saved file is never rewritten. A changed plan becomes a second file.
- Loading checks the digest, the exact schema version, the run id, and that
  nothing would be dropped or converted. Anything else is rejected, not repaired.
- Saving and loading both reject credentials in URLs, recognizable tokens, and
  paths that are absolute or leave the repository. Errors name the field and
  never quote the value.
- A `url` field must be a recognizably public address: a public host without a
  port, no query or fragment, and a path of readable words and short numbers.
  The exceptions are whole YouTube forms (`PUBLIC_ID_URL` in `plan_store.py`).
  Anything else is refused, so a new public form is a deliberate addition there.
- The digest catches damage and stray edits. It is not a signature.
- Adding or removing a field in a copied config type (`StyleConfig`,
  `NicheConfig`, `VoiceConfig`, `PlatformSpec`) makes older plans unreadable
  until a new schema version handles them. `tests/fixtures/resolved_plan_v1_1.json`
  fails first. Do not regenerate it. Version 1.0 had no providers and is refused.

Credentials, the account `enabled` switch, cadence, retries, quality thresholds
and evaluation rubrics are left out on purpose and come from current config.
`PlanSettings` turns a loaded plan back into the config types stages use.

### Resuming a run

`--resume` continues a run with its saved settings, models, dry-run choice and
earlier spending. Other options on the command are ignored with a warning. A
refused resume leaves the handoff as it was. It is refused when:

- the channel, niche or dry-run choice differs, or another process has the run
- the plan is missing, damaged, or disagrees with the handoff
- today's rules no longer allow it: the channel dropped a destination, the target
  no longer fits the channel and platform limits, the cap is below what was
  already spent and visuals are still to be made, or the daily limit is reached
- a paid request or an upload has no recorded outcome
- a planned provider lost its key while the voice and visuals are still to be made,
  or the local voice model, language model address or Higgsfield address changed

`RevalidatePlan` applies the stricter of the saved and current limits, so a
loosened rule never loosens a saved run. Approval required today holds a run that
was started without it. A live cut shorter than its minimum length fails quality
and is never published. So does a dry run, unless it is a preview.

A run without a plan resumes from its handoff and current config as before, under
the same mode, channel, cadence, spending and upload checks.

### Rules checked before every external action

Config is read again just before each paid visual, paid voice, language model or
vision request, and just before the video file is sent. The run stops if the daily
limit is reached, spending plus this request passes the cap, the channel dropped
the destination, or the config cannot be read. An upload also needs current
approval and minimum length to hold. `RunPaused` keeps the run's status, so it can
be resumed once the rule allows it. Nothing is sent or journaled.

Free reads (stock video, edge-tts, Reddit, YouTube search) and sign-in checks are
not covered.

### Paid requests and uploads

`OperationJournal` writes a line to `operations.jsonl` in the run folder before a
paid visual, a paid voice or an upload is sent, and another with the outcome. It
holds digests, amounts and a kept copy of the result in `operations/`, never the
request text or an address.

- A completed operation is reused after a restart, not bought or uploaded again.
- A certain refusal costs nothing and the next provider is tried. A failed
  generation counts as spent.
- Anything unclear (a timeout, a server error, a lost download) stops the run. No
  other provider is tried, and both resume and `--force` are refused.

To settle an unclear operation, check the provider's own records, then append one
line with the `id` and `provider` of its `started` line:
`{"event": "failed", "id": "...", "provider": "...", "amount_usd": 0.0}`. Use the
real cost. For an upload, `failed` means the video is certainly not there. If it
is there, leave the run blocked.

Language model and vision calls are not journaled or budgeted. An xAI voice counts
at an upper bound, twice the listed price per byte sent. ElevenLabs is refused in
live runs, because its price depends on the account. Dry runs never use a paid
voice. A voice that does not fit the cap pauses the run and is not replaced.

### Asset packs

Each destination has an asset pack made from its own script, voice and length. The
first destination's is `assets/pack.json`, others are `assets/<platform>/pack.json`,
and `assets.packs` in the handoff names the one each destination uses. An older
handoff without `packs` has one pack, which every cut uses as before.

Destinations share only what has the same inputs (`assets/application/sharing.py`):

| Shared | When these are the same |
|---|---|
| Whole pack | spoken text, beats, voice, voice providers, length, frame, style, palette and reuse rules |
| Recording | spoken text, voice, voice providers and length |
| Clip made by this run | the whole visual need (words, prompt, duration) and the frame |
| Paid request | the exact request, replayed from the journal |

- A finished pack names its inputs and the digest of each of its files. A restart
  keeps a pack that still matches and remakes the others. `--force` does too.
- `assets/clips.json` records which shot each clip was made for, so the tag search of
  the library never hands a clip of this run to a different shot. Clips from earlier
  runs are found by tags as before.
- Identical paid requests are counted per destination. Two in one pack are bought
  twice, because that pack needs two clips. One in another pack is replayed.

### Checks and retry per destination

Every rendered cut is checked against its own platform rules and the script it speaks,
also when destinations share an asset pack. A destination-specific failure
blocks only that destination; shared failures block all affected destinations.

- `quality/report.json` has a `destinations` entry for each one, with its results and
  AI disclosure need. `quality.failed` in the handoff names those with a blocking failure.
- `evaluation.reports`, `failed` and `retry_stages` name each destination's own report,
  the failures, and the stage each failure goes back to.
- The one retry makes again only the failed destination's output, from that stage on. Scripts,
  packs and cuts of the others stay as they are. A destination that leaves a shared pack
  gets a new folder, `assets/<platform>/` or `assets/<platform>-retry/`.
- The retry is saved in the handoff before its first step, so an interrupted one resumes
  as a retry. If it fails again, that destination stays blocked. Other eligible
  destinations may complete; a single-destination gate still fails the run.
- A passed evaluation is kept while its `evidence` still matches: the cut, pack, script,
  platform rules and rubric. Vision reviews are kept the same way, without the rubric.
- An older handoff with one pack speaks the first destination's script on every platform,
  so each of its cuts is checked against that script and its own platform rules.

## Handoff isolation

`handoff.json` stores status, config choices, and artifact paths. It does not
store scripts, audio, or video bytes. That keeps stages restartable and avoids
passing a growing blob of context from one stage to the next.

A stage is idempotent when its outputs already exist and the handoff status
shows it completed. `--resume <run_id>` continues from the last completed
stage. `--force` requests a rerun, but journal and upload guards still apply and
matching saved assets may be reused.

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

## Architecture enforcement

`tests/test_architecture_boundaries.py` resolves absolute and relative imports
without importing application code. Domain modules may depend on their own
domain, the shared kernel and the Python standard library. The shared kernel
may depend only on itself and the standard library. Application modules must
not import infrastructure, interfaces, orchestration or tools. These are
static import checks, not a guarantee against dynamic imports or runtime
coupling. No file-size limit is imposed.

Two remaining pre-existing exceptions are pinned to exact source, target and symbol:

- Research domain `TopicCandidate` imports Quality's `SourceCitation`.
  This is an existing shared evidence shape, not permission for new coupling.
- Analytics application's `RecordRun` imports orchestration's
  `HandoffDocument`. This legacy handoff coupling remains for later review;
  translate it at a boundary when that work is explicitly scheduled.

Removing an edge requires removing its exception and updating this section.
Other existing application imports of configuration schemas and other
contexts' policies are not covered by the outer-layer rule; review them at
the owning-context extractions rather than treating them as clean boundaries.

### C2.2 · Quality and Evaluation ownership

Quality's `AssessReference` owns reference fidelity, which is used by script
creation, the early quality gate and finished-cut evaluation. Evaluation's
`ReferenceFidelity` port expresses the result it needs; composition supplies
Quality's policy. The old Evaluation-to-Quality domain import is removed, not
moved into the shared kernel. The remaining Research-to-Quality citation and
Analytics-to-orchestration handoff exceptions are unchanged.

`AssessDestination` owns script and visual quality checks and returns typed
gate results, disclosure need and reusable vision reviews. `write_quality_report`
aggregates destination results and writes the existing report contract. Frame sampling,
layout measurement, history and vision are supplied through ports. Evaluation's
`EvaluateDestination` reads media evidence through its media port and delegates
scoring and report writing to `EvaluateCut`. The composition root selects
FFmpeg and offline/live judges; an offline composition cannot construct a live
judge. Orchestration still translates handoffs, binds evidence, writes handoff
state, sequences retries and coordinates publication. C2.3 extracts publication decisions below.


### C2.3 · Publishing eligibility and evidence

Publishing's domain owns the pure eligibility, evidence-binding and privacy
rules. Its application reads artifacts and opens a fresh rules snapshot through
ports. The filesystem/config adapter re-reads current configuration and uses
the planner to resolve the stricter saved/current requirements. Composition
wires these adapters. The orchestrator translates only the needed handoff fields
into a destination-specific request and retains handoff state and retry
coordination; the domain never receives a handoff.

A quality pass must match the current cut, pack, script and platform spec.
Evaluation must additionally match the current rubric, destination, account,
metadata and report digest. A legacy single-destination report without those
bindings is no longer sufficient: the decision requests fresh checks before
any new upload. A confirmed journaled upload still follows the existing
receipt-recovery path without a second upload. Approval, privacy and account
checks are revalidated before external actions. Destination-failure isolation
and publication dispatch are unchanged in this checkpoint.


### C2.4 · Destination independence

Quality reports shared completion separately from each destination's result;
Evaluation runs only for destinations whose own quality evidence passed.
Publishing remains the sole owner of eligibility, including artifact, account,
report and current-rule binding. Aggregate failure never authorizes a
destination, and a pass for one destination cannot authorize another.

Orchestration coordinates independent retries and retains per-destination
retry state in the handoff. A confirmed upload is recovered from its journal
and receipt rather than repeated. Runs with remaining work record
`partially_complete` when at least one upload is confirmed, or
`destinations_blocked` when none is. Shared inputs must still be available
and valid for every destination that depends on them. Reporting may omit
a missing historical local copy; it does not substitute another destination's
evidence or authorize a new upload. Legacy unbound evidence remains
fail-closed. No platform-specific orchestration branches or new dependency
exceptions are introduced.


### C2.5 · Architecture review

The import tests enforce domain/shared-kernel independence and prohibit
application-to-outer-layer imports, with two exact existing exceptions:
Research's `SourceCitation` import from Quality, and Analytics'
`HandoffDocument` import from orchestration. They resolve static absolute and
relative imports, not dynamic runtime coupling. They do not forbid all
application-to-other-context policy imports. Research and Scripting still use
Quality's ports and policies directly; Scripting also uses Quality's reference
fidelity policy. Prefer context-owned contracts or explicit application ports
when these areas next change. Do not move policies into the shared kernel to
make the tests pass.

Orchestration still owns stage/retry progression, per-destination evidence
translation, minimum-length and cadence checks, budget revalidation and upload
accounting. Some are coordination, but duration, retry and cadence decisions
could be narrowed behind owning-context services. The orchestrator constructs
`JsonStyleLockStore`, `RunLock` and `JsonWarehouseStore` and calls filesystem
review-packet writers. The CLI also constructs the YouTube analytics reader and
warehouse store and resolves secrets outside the composition root. These are
remaining composition/adapter seams, not new exceptions to the application
boundary test. The orchestrator depends on concrete `PipelineServices` and
`RunSettings` types; its warehouse/report assembly is another simplification
candidate. Future work should introduce narrow ports only where useful and
preserve the modular monolith. No refactor was undertaken in C2.5.

The older context map is conceptual, not an exhaustive import graph. The
current code uses a saved plan for new runs, supports partial destination
completion, and revalidates bound publication evidence. The checked-in platform
maximum is 60 seconds. The animated-storytelling
fixture requires at least 61 and explicitly raises fixture maxima to 180;
that overlay is not a live platform migration. Do not silently relax either.
Duration migration and measured maximum validation remain deferred.
