# Reusable video pipeline · local build ledger

**Status — C0–C2 committed through 7ae7e48. Phase 1.1 is in progress. C3 not started.** See the latest C2.3 checkpoint and tracked open items.

## Working agreement

Read this file, local instructions, docs/architecture.md, git status and the latest checkpoint before every chunk and after compaction. Check actual diffs and test results against the ledger. Preserve local edits. Work from main in a separate worktree and branch, leaving PR #31 and its checkout untouched. At planning time #31 was open at cd8d1e45. Recheck it before integrating overlapping code. Keep this ledger in docs/ on the build branch.

Start one unchecked chunk at a time. Split further if needed. Report the goal, check on long-running work roughly every minute, inspect the diff and tests, then report what passed, what failed and what comes next. Update the ledger before moving on or pausing. Use local checkpoints per passing chunk. Continue automatically when unblocked. Never mark a skipped check as passed. Keep external writes, paid generation, scheduling and public uploads off during development. Use fixtures and fake clocks.

## Now · prove the shared design offline

- [x] **C0 · Protect existing behavior.** Record branch, baseline SHA, Python 3.11+ environment, FFmpeg availability and repository instructions. Inspect CI and pyproject.toml. Run baseline pytest and ruff, capture existing failures. Characterize current channel loading, dry runs and resume with fixtures. Preserve forged_story (object_origins, reference_story, YouTube Shorts, $1.50 cap, approval enabled) and disabled curious_desk. Inspect CLI help before running commands.
- [x] **C1 · Resolve one content plan.** Write tests first. Content Planning takes channel, requested destinations and reusable profile versions. Resolve defaults, selected profiles, channel settings and allowed platform overrides. Intersect mandatory constraints. Reject unknown profiles and conflicting duration or budget rules before provider calls. Test legacy config plus an animated_storytelling fixture for two destinations, different language settings, a shared source and immutable 61-second channel floor. Keep production behavior unchanged here.
- [x] **C2 · Persist and consume plans.** Store a versioned credential-free plan artifact with references from handoff.json. Prove a resumed run retains its choices after YAML changes, legacy handoffs work and new runs see changes. Verify a plan from a different working directory. Give stages typed inputs. Share compatible outputs across destinations and regenerate only dependent artifacts when audio or timing changes. Also covers open items T1, T2 and T3.
  - C2a · Saved plan contract: artifact, store, validation and optional handoff reference. Done.
  - C2b1 · Strict source URLs. New runs save a resolved plan before their first handoff. Done.
  - C2b2 · Resume and stages execute from the saved plan, with typed inputs. Done.
  - C2b3 · Safety review fixes: pinned providers, rules checked before each external action, bounded voices, previews, niche plans. Done.
  - C2c1 · Each destination's script is written to its own planned length. Done.
  - C2c2 · Voiceover, captions and asset pack per destination, shared only when their inputs match, and the checks that read them. Done.
  - C2c3 · Every cut checked against its own platform rules and script, and a retry that remakes only what failed. Done.
  - C2c4 · Publishing decided per destination: own evidence, eligibility, upload and receipt. Done.
  - C2 final · Dry runs built from offline adapters only, strict legacy resume, and no credentials in saved files, logs or errors. Done.

## Next · implement and verify each path independently

- [ ] **C3 · Research backlog.** Independent discovery and production schedules. Support manual candidates and priority, deduplication, ranking, diversity, eligibility, expiry and atomic reservation. Try bounded replenishment on empty backlog then record a skipped run. Test concurrency, lease recovery and repeat submissions. Both channels automatically select eligible items. Support manual and threshold policies separately.
- [ ] **C4 · Reddit discovery.** Start with post and comment fixtures, configurable communities and searches. Normalize source IDs, provenance, permitted uses and privacy status. Block uncleared direct adaptations. Test deleted items, duplicates, missing rights and rate limits. Verify permitted commercial API access and retention before live integration. Preserve existing manufacturing discovery.
- [ ] **C5 · Scripting and voice.** Use the channel brief below. Quality checks each editorial criterion before paid visuals. Rewrite weak sections with bounded retries. Record measured voice timing and purposeful pauses. Reject padding. Test a weak hook, a lost punchline and a story too short for the channel.
- [ ] **C6 · Storyboard and cost controls.** Plan timed shots from narration. Resolve external character references, validate keyframes, continuity and budget before animation. Test missing references, per-shot retries, prior spend and concurrent cost reservations. Keep provider pricing in adapters. Track target versus separately configured hard limits per episode and month. Stop for review if unaffordable. No silent quality downgrade. Also covers open item T1.
- [ ] **C7 · Produce an offline episode.** Use fixture clips and mocked Higgsfield responses, then real local assembly. Test subtitle safe zones, event timing, audio mix and measured final duration per variant. Verify 60.99 seconds fails and 61 passes. Check motion, identity and sound-off comprehension separately. Mocks cannot certify creative quality.
- [ ] **C8 · Recovery and release gates.** Require evidence for all expected shots and destinations. Missing or stale evidence blocks release. Retry only affected work, invalidate downstream checks and retain costs. Exhaustion parks the run with artifacts, failure reasons and retry history. Demonstrate another story proceeds and the parked run resumes without duplicate spending. Open item T4 must be closed before release.
- [ ] **C9 · Distribution.** Separate production and publication queues. Use independent US account schedules, time zones, frequency, metadata, profanity, disclosures, eligibility and receipts. Test one platform failing while the other succeeds, idempotent retries and no public side effects. Also covers open item T3. Support manual export when compliant automated publishing is unavailable.
- [ ] **C10 · Analytics and acceptance.** Record platform, episode, profile versions, perspective, category, retention, completion, shares, follows, qualified views, earnings and direct spend including failed attempts. Count shared cost once. Distinguish unavailable revenue from zero. Dry-run both channels, retry and resume, run the full suite and lint, inspect generated media and document onboarding a third channel.

## Tracked open items

Known, still unfixed and kept visible. Gap numbers refer to the C0 evidence. Close an item only with test evidence, changing its pinned test on purpose.

| Item | What is wrong | Chunk | Pinned by |
|---|---|---|---|
| T1 · Resume spend | Fixed in C2b2 for visuals. Paid voices are budgeted since C2b3. Still open for C6: language model and vision costs are not | C6 | test_resume_keeps_prior_spend_and_the_stricter_cap |
| T2 · Provider selection on resume | Closed. Fixed in C2b2, both cases are refused (gaps 5 and 6) | C2 | test_a_dry_run_cannot_resume_live, test_a_run_cannot_resume_under_another_channel |
| T3 · Cadence on resume | Fixed for resume in C2b2 and before each external action in C2b3 (gap 3). Publication schedules, `--approve` and simultaneous runs remain | C9 | test_resume_obeys_the_daily_cadence_limit |
| T4 · 5.80s trailing silence | Mock-voice dry run fails the 5.0s silence limit. Needs a decision, see C0 | Before release (C8 gate) | test_dry_run_produces_vertical_video, left failing |
| T5 · Ruff import order | Closed: Ruff 0.17.8 reports no violations after the extractions | Verified in C2.5 | ruff check src tests |

Gaps 1 and 2 stay with C8. Gaps 7 and 8 were not fixed in C2 and are now in the C2 backlog, see Final C2 evidence.

## Domain boundaries

Keep the existing modular monolith. Channels owns identity and profile selections. Content Planning resolves compatibility. Research owns selection and reservations. Scripting owns narrative. Assets owns references, voice and generated media. Production owns the timeline and cut. Quality and Evaluation own checks and scoring. Publishing owns scheduling and receipts. Analytics owns performance and cost reporting. Orchestration coordinates stages, retries and handoffs. Domain rules stay out of adapters and YAML. Use ports, composition.py wiring and versioned artifact contracts translated by receiving contexts. Add import-boundary tests. No channel-name conditionals in orchestration.

## Animated storytelling acceptance brief

- Reddit stories about everyday awkwardness, dating, friends, work, family or nights out. Favor relatable low-stakes drama, exclude tragedy and cruelty. Preserve strong material where authorized. Adapt weak sections as needed. Require a hook, relatability and dry observational comedy separately.
- Second person, one narrator performing all dialogue. Natural profanity where appropriate, configurable per destination and mirrored in subtitles. Every finished version must last at least 61 seconds. Aim around 90 seconds. No agreed upper limit beyond destination constraints.
- One original recurring protagonist defined outside the pipeline. Style guide points to approved assets. Maintain supporting cast and location continuity within each episode. Visual acting only, no lip sync. Prefer fully animated Higgsfield shots. Use original performance and staging.
- Traditional embedded subtitles covering all dialogue and essential sound cues. Keep punchline timing intact on mute. Only action-linked effects such as a text notification. No music or ambient filler.
- Target under $2 per finished episode. Feasibility unproven. At $0.04 per generated second, 61 seconds alone costs $2.44. Requote before a paid pilot. Measure actual usable footage, retries and total spend before revisiting budget or hybrid animation.

## Shared publication policy and deferred work

US TikTok and YouTube Shorts are launch targets. Separate official technical rules, monetization program criteria, and optional editorial experiments for every channel. Record official source, date verified and applicable account type. Enforce the strictest applicable minimum. Treat 61 seconds as an internal TikTok rewards margin. Verify current program criteria. Three daily posts and unrestricted profanity are hypotheses with no guaranteed distribution or earnings. Check originality, advertiser suitability, account access and AI disclosures. Keep existing live approval settings until explicitly activated.

- [ ] Before live publishing, evaluate approved scheduling integrations for account eligibility, consent, API automation, disclosure support, cost, receipts and analytics. TikTok restricts internal-only Direct Post utilities. Scheduling offers no protection against penalties. See https://developers.tiktok.com/doc/content-sharing-guidelines/ and https://support.google.com/youtube/answer/72851 .
- [ ] Validate real provider credentials, rights, platform policies, model quality, spending ceilings and account readiness before live rollout. Do not enable live channels during dry runs.
- [ ] Later evaluate Facebook Reels if monetization access and economics warrant it. Instagram out of launch scope.
- [ ] Later test first versus second person on comparable episodes using retention, completion, shares and follows by platform. Keep other variables stable.
- [ ] Defer recurring supporting cast, reusable locations, additional discovery providers and hybrid animation pending pilot evidence.

## Checkpoint log

Append after each chunk and before any interruption. Keep the latest entry sufficient for a fresh session.

| Chunk | Branch and SHA | Changed paths | Commands and results | Risks or decisions | Exact next action |
|---|---|---|---|---|---|
| Planning | Cloud read-only review | Local build pending | No tests run | PR #31 separate | C0 inspect local checkout |
| C0 | feature/reusable-content-pipeline at ce3882ed0451fbbeddba5fedba8c72afc903cfdb (same as origin/main), uncommitted | tests/conftest.py, tests/test_channel_baseline.py, tests/test_run_baseline.py, docs/BUILD_PLAN.md. No src/ or configs/ changes | Before: 85 passed, 1 failed. After: 131 passed, same 1 failed (46 new tests pass). Ruff: same single I001. Details below | One pre-existing failure left red. Eight resume gaps recorded below. PR #31 state not rechecked (no network) | Commit this verified C0 checkpoint, then start C1 by writing its tests first |
| C1 | feature/reusable-content-pipeline, based on 0e21a77 | Planning domain, config adapter and schemas, architecture, fixtures and tests | Independent serial network-denied suite: 228 passed, same 1 failed. Ruff: same 1 I001 | T1–T5 remain open; no production execution wiring | Stop after C1; review architecture before C2 |
| C1 refinement | feature/reusable-content-pipeline at 0e21a77, uncommitted | planning/ (model, ports, services, resolve_plan), infrastructure/planning_catalog.py, config/loader.py, config/schemas.py, channels/domain/model.py, tests/test_content_planning.py, the animated_storytelling fixture, docs/architecture.md, this file. No configs/, orchestration/ or interfaces/ changes | Before: 194 passed, 1 failed. After: 228 passed, same 1 failed (34 new tests pass). Ruff: same single I001. Details below | Three decisions for the reviewer below. Still not wired into runs | Independently review and commit C1. Do not start C2 before that |
| C2a | feature/reusable-content-pipeline, based on e09e21e, uncommitted | planning/domain (resolved, safety, ports), infrastructure/plan_settings.py, infrastructure/plan_store.py, orchestration/handoff.py (optional reference only), tests/test_plan_store.py, tests/fixtures/resolved_plan_v1.json, docs/architecture.md, this file. No configs/, composition, orchestrator or CLI changes | Before: 228 passed, 1 failed. After: 374 passed, same 1 failed (146 new tests pass). Ruff: same single I001. Details below | Five decisions for the reviewer below. No run saves or reads a plan yet. T1 to T5 stay open | Independently review C2a, then commit it. Only after that start C2b by writing its tests first |
| C2b1 | feature/reusable-content-pipeline, based on e09e21e, uncommitted on top of C2a | planning (safety, services, resolve_plan), infrastructure (run_planner new, plan_store, composition, cinematic_visuals), orchestration (orchestrator, handoff comment), channels/domain/model.py docstring, tests/test_run_plans.py new, tests/test_plan_store.py, tests/test_content_planning.py, docs/architecture.md, docs/adding-a-channel.md, this file. No configs/ or CLI changes | Before: same 1 failed (374 passed per C2a). After: 444 passed, same 1 failed. Ruff: same single I001. Details below | Six decisions for the reviewer below. Plans are written, not read back. T1 to T5 stay open | Independently review C2a and C2b1, then commit. Only after that start C2b2 by writing its tests first |
| C2b2 | feature/reusable-content-pipeline, based on e09e21e, uncommitted on top of C2b1 | New: planning/application/revalidate_plan.py, infrastructure (operation_journal, run_settings, run_lock), tests/test_run_resume.py, tests/test_operation_journal.py. Changed: orchestrator, composition, run_planner, cinematic_visuals, tts, youtube, archive, eval_judge, source_assets, planning model, services and resolve_plan, shared errors, three test files, docs/architecture.md, this file. No configs/ or CLI changes | Before: same 1 failed. After: 535 passed, same 1 failed. Ruff: same single I001. Details below | Seven decisions for the reviewer below. T4 and T5 stay open | Independently review C2a, C2b1 and C2b2, then commit. Only after that start C2c |
| C2b3 | feature/reusable-content-pipeline, based on e09e21e, uncommitted on top of C2b2 | New: infrastructure/provider_choices.py, tests/test_run_safety.py, tests/fixtures/resolved_plan_v1_1.json. Changed: orchestrator, handoff, cli output, composition, run_planner, run_settings, plan_settings, plan_store, planning_catalog, tts, cinematic_visuals, operation_journal, llm, vision, eval_judge, planning/domain/resolved.py, quality model, shared errors, five test files, README.md, docs/architecture.md, this file. No configs/ changes | Before: same 1 failed. After: 568 passed, same 1 failed. Ruff: same single I001. Details below | Six decisions for the reviewer below. T4 and T5 stay open | Independently review C2a to C2b3, then commit. Only after that start C2c |
| C2c1 | feature/reusable-content-pipeline, based on e09e21e, uncommitted on top of C2b3 | New: tests/test_destination_scripts.py. Changed: infrastructure (run_settings, run_planner), orchestration/orchestrator.py, scripting/application/write_scripts.py, tests/test_research_script.py, docs/architecture.md, this file. No configs/ or CLI changes | Before: same 1 failed (568 passed per C2b3). After: 576 passed, same 1 failed. Ruff: same single I001. Details below | Two decisions for the reviewer below. A second destination's cut does not follow its own script yet. T4 and T5 stay open | Independently review C2a to C2c1, then commit. Only after that start the rest of C2c |
| C2c2 | feature/reusable-content-pipeline, based on e09e21e, uncommitted on top of C2c1 | New: assets/application/sharing.py, tests/test_destination_assets.py. Changed: assets/application/source_assets.py, infrastructure (composition, run_settings, run_planner), orchestration (handoff, orchestrator), tests/test_run_resume.py (one renamed setting), docs/architecture.md, this file. No configs/, CLI or publisher changes | Before: same 1 failed (576 passed per C2c1). After: 596 passed, same 1 failed. Ruff: same single I001. Details below | Four decisions for the reviewer below. T4 and T5 stay open | Independently review C2a to C2c2, then commit. Only after that start C3 |
| C2c3 | feature/reusable-content-pipeline, based on e09e21e, uncommitted on top of C2c2 | New: tests/test_destination_checks.py. Changed: orchestration (orchestrator, handoff), docs/architecture.md, this file. No configs/, CLI or publisher changes | Before: same 1 failed (596 passed per C2c2). After: 617 passed, same 1 failed. Ruff: same single I001. Details below | Three decisions for the reviewer below. One deliberate breakage has no test. T4 and T5 stay open | Independently review C2a to C2c3, then review publishing per destination. Do not start C3 |
| C2c4 and C2 final | feature/reusable-content-pipeline, based on e09e21e, uncommitted on top of C2c3 | New: infrastructure/upload_once.py, shared_kernel (safe_errors, credentials), tests (test_destination_publishing, test_dry_run_is_local, test_safe_errors). Changed: publishing (acl, distribute, model), youtube, operation_journal, composition, provider_choices, run_settings, run_planner, plan_store, tts, source_assets, log_redaction, vision, eval_judge, orchestrator, handoff, retry, shared errors, planning/domain/safety.py, cli.py, pipeline.py, pyproject.toml entry point, existing tests, this file. No configs/ changes | C1: 228 passed, 1 failed. Final C2: 791 passed, same 1 failed, 4 warnings, 320.30s. Ruff: same single I001. Details below | Limits and backlog below. T1 (model costs), T3 (schedules, approval), T4 and T5 stay open | Commit the C2 diff when the user asks. C3 starts only after that |

## C0 evidence · 2027-01-01

**Environment.** Python 3.12.11 (project needs 3.11+, CI uses 3.12), ffmpeg 9.0, ffprobe 4.4-tessus, age 1.4.0, ruff 0.17.8, pytest 8.4.2. Toolchain is a temporary venv at /private/tmp/claude-501/s/313436540144/scratchpad, which a reboot can clear. Rebuild with requirements-dev.txt plus ffmpeg and age.

**Repository instructions.** No CLAUDE.md, AGENTS.md or Cursor rules in this worktree. docs/architecture.md and this file govern. CI (.github/workflows/tests.yml) runs pytest with coverage and does not run ruff. There is no local `main` branch, so compare with origin/main.

**Commands.** From the worktree root, with `$S` as the toolchain path, `$S/bin` on PATH and `PYTHONDONTWRITEBYTECODE=1`. Network denied with `sandbox-exec -p '(version 1)(allow default)(deny network*)'` (a socket probe confirmed the denial).

| Check | Command | Result |
|---|---|---|
| Baseline suite | `$S/venv/bin/python -m pytest -p no:cacheprovider` | 85 passed, 1 failed, 52.47s |
| Baseline lint | `$S/venv/bin/python -m ruff check --no-cache src tests` | 1 error, I001 in orchestration/orchestrator.py |
| New tests | `pytest tests/test_channel_baseline.py tests/test_run_baseline.py` | 46 passed, 19.49s |
| Full render test | `pytest tests/test_cinematic_dry_run.py` | 1 passed, 64.11s |
| All other existing tests | `pytest` with `--ignore` for the three files above | 84 passed, 1 failed, 14.21s |
| Lint after | same ruff command | same 1 error. tests/ alone is clean |
| CLI | `pipeline.py --help`, `pipeline.py --list-channels` | help matches docs, lists only forged_story |
| Real CLI dry run | `FACELESS_TTS=mock pipeline.py --root <copy> --channel forged_story --dry-run` | exit 0, held_for_review, 59.8s video, $0.00 of $1.50 spent, no upload |
| Real CLI resume | same plus `--resume <run id>` | exit 0. 102 of 103 run files byte-identical, analytics/run.json rewritten, history rows duplicated |
| Mutation check | five deliberate breakages in scratch copies: cap, approval, disabled flag, --dry-run, resume dispatch | every one caught by the new tests |

The three after-groups ran in parallel and together cover all 132 tests. They were not also run as one serial command.

**Pre-existing failure, unchanged.** tests/test_pipeline_dry_run.py::test_dry_run_produces_vertical_video. With edge_tts blocked and no piper model, the mock voice lasts 9.2s. The assembler pads the cut to the 15s YouTube Shorts minimum, leaving 5.80s of trailing silence against the 5.0s limit in configs/evaluation.yaml. So any curious_desk dry run using the mock voice fails, whatever the cause. Fixing it changes production behavior or the fixture, so it needs a decision.

**What the new tests cover.** Every loaded setting of both channels, invalid config failures, cap reaching the budget, private uploads under approval, dry run never wiring a live publisher, CLI dry-run selection, resume from each status, persisted choices after YAML edits, force, and failure recording. Research, scripting, publishing and logging run for real. Asset sourcing, rendering, quality and evaluation use small stand-ins in these tests.

**Gaps found, pinned as test_gap_* and not fixed.** Change these tests on purpose in the chunk named.

1. Resuming a failed run does nothing. Only --force moves it, which redoes paid work (C8).
2. Resuming a held run appends duplicate history, script archive and clip usage rows, which skews novelty and reuse checks (C8).
3. A run blocked by the daily cadence limit passes it on resume, because the check only runs at creation (C9, or sooner).
4. Resume starts the budget at $0 spent and reads the current cap, so total spend across resumes can exceed the cap (C2 and C6).
5. Resuming a dry run with live services enables paid visual providers although the handoff still says dry_run. Publishing stays dry (C2).
6. Resuming under another channel uses that channel's budget. Publisher credentials are wired the same way, seen in code but not tested (C2).
7. An unknown resume id silently starts a new run under that id (C2).
8. --resume is ignored when --count is above 1 (C2).

**Other risks.** A channel with LLM and YouTube secrets present goes live without --live, so always pass --dry-run during development. `enabled: false` only filters --list-channels and the daily workflow: naming curious_desk, or its niche, still runs it. The forged_story dry run is 59.8s, which is fine for Shorts but below the 61-second floor planned for the new channel. The local branch claude/forged-story-visual-review (823a450) changes orchestrator.py, composition.py and config/schemas.py, which C1 and C2 may also touch. Whether it is the current PR #31 head is unverified: cd8d1e45 is not in the local object store.

**Decisions needed before or during C1.** Whether to fix the silence failure as its own change, and whether gaps 3 to 5 should be fixed before their chunks because they affect live spending or posting limits.

**Independent supervisor verification.** Serial network-denied pytest: 131 passed, 1 failed in 61.74s; same test and 5.80s silence failure as the 85/1 baseline. Ruff src/tests: same one I001 in orchestrator.py. No production or config changes. The local commit containing this entry is the C0 checkpoint. Next: C1 only.

## C1 evidence · 2027-01-01

**Environment.** Same toolchain and network denial as C0. A socket probe again confirmed the denial.

| Check | Result |
|---|---|
| Baseline before edits, full suite, serial, network denied | 131 passed, 1 failed, 60.21s |
| Red: the two new test files before any source existed | 2 collection errors, ModuleNotFoundError for faceless_pipeline.planning and infrastructure.planning_catalog |
| Green: new test files plus test_domain_isolation.py | 64 passed, 3.04s (63 new) |
| Mutation check in a scratch copy | 18 deliberate breakages, all caught. They cover floor, ceiling, every cost cap, layer order, allowlists, language match, duplicates, style lock and unknown keys |
| Full suite after, serial, network denied | 194 passed, 1 failed, 63.36s. The failure is test_dry_run_produces_vertical_video, as in C0 |
| Ruff src and tests | same one I001 in orchestrator.py |

The red step shows only missing modules. The mutation check is the evidence that individual assertions can fail.

**What exists now.** ResolveContentPlan in planning/application takes a channel id and requested destinations. Profile versions come from the channel's own selection. One port, PlanningCatalog, has one adapter over the existing config catalog. Planning imports only itself and the shared kernel. Tests enforce that, and that composition, orchestration and the CLI do not import it.

**Decisions.**

- Settings layer: defaults, profiles in listed order, channel, platform override. Limits from every origin always apply, strictest wins. An override may set voice, language, profanity and target length only.
- An explicit target outside the limits is rejected, never clamped. A platform's preferred length is a hint and bends to the limits.
- Cost is per episode, not per destination. An optional target cost above the strictest cap is rejected.
- Profile versions are pinned whole numbers with no "latest". Two versions of one profile are rejected.
- A profile may not set a voice, because every channel names its own and the value would be ignored. A profile style applies only when the channel style is auto.
- A voice must speak its destination's language, compared on the primary tag, so es matches es-US.
- "Language settings" was read as both spoken language and profanity. The fixture varies both.
- The new channel `content` block and the profile file refuse unknown keys, so a misspelled floor fails at load. Existing channel keys stay as lenient as before.
- Narrative perspective, subtitles and account schedules are left to the chunks that use them.

**Risks and findings.**

1. configs/platforms_specs.yaml stops at 60s for both platforms, so a 61-second floor is correctly rejected with the checked-in specs. The fixture uses 180s as a test value, not a verified platform rule. Raising the real limits changes live assembly and evaluation, and needs verified official sources.
2. The pipeline cap is $1.50 and a style that names no cap defaults to $1.50. A target near $2 needs the channel, style and pipeline caps raised together.
3. Live runs ignore the `content` block. Do not add it to a real channel before C2, because its floor would not be enforced.
4. Planning does not check whether a channel, platform account or publisher is enabled. TikTok still has only a dry-run publisher.
5. The silence failure and all eight C0 gaps remain as recorded.

**Questions for C2.**

- Planning rejects destinations the channel does not list, but the CLI accepts any known platform through --platforms today. Choose which rule wins.
- CLI overrides for style, voice, cost mode and length have no place in a plan request yet, and neither do the shorter dry-run lengths.
- Planning reads style locks but never writes one. C2 must keep the existing lock write.
- Today one target length, taken from the first platform, serves every destination. Plans settle it per destination, so a multi-platform run would change.
- Source URLs are copied into the plan. Check them for embedded credentials before persisting.

## C1 refinement evidence · 2027-01-01

Where this section and the C1 evidence differ, this one is current.

**Why.** C1 had versioned creative profiles and raw per-platform overrides, but no reusable platform profiles, and a request could not name a profile version.

**Commands.** Same toolchain, run from the worktree root under `sandbox-exec -p '(version 1)(allow default)(deny network*)'`. A socket probe confirmed the denial.

| Check | Result |
|---|---|
| Baseline before edits, full suite, serial | 194 passed, 1 failed, 63.82s |
| Red: tests/test_content_planning.py before any source change | 60 failed, 20 passed. Most failures are the strict schema refusing the new fixture key, so the mutation check is the evidence for single assertions |
| Full suite after, as three parallel parts covering all 229 tests | 228 passed, 1 failed, 49s. Parts: test_cinematic_dry_run.py 1 passed. test_run_baseline.py and test_channel_baseline.py 46 passed. Everything else 181 passed, 1 failed |
| The one failure | test_dry_run_produces_vertical_video, longest silence 5.80s, as in C0 |
| Mutation check in scratch copies | 24 deliberate breakages, all caught. An unmodified control copy passed |
| Ruff src and tests | same one I001 in orchestrator.py |

**What was added.**

- An optional configs/platform_profiles.yaml, separate from content_profiles.yaml. Each version names its one platform. Nothing was added to the real configs/.
- A channel picks a default platform profile per platform in `content.platform_profiles`.
- ResolveContentPlan accepts `creative_profiles` and `platform_profiles` (keyed by destination). Omitted ones use the channel defaults. An empty creative list means none.
- Each destination in the plan records its exact platform profile version, or None. The plan copies request collections, so later changes to them cannot reach it.
- Rejected: unknown ids or versions, a profile for another platform, a platform profile for a destination not requested, a platform profile that sets style, voice or cost, and a length limit looser than the platform's or the channel's.

**Decisions for the reviewer.**

1. Order is defaults, creative profiles, platform profile, channel, channel's platform override. A channel's explicit setting therefore beats a platform profile, following the C1 row above.
2. A platform profile with a looser limit than the platform or channel is rejected, even though intersection alone would keep the plan safe. So a 30s-floor profile cannot be used by a 61s-floor channel. Creative profiles keep the C1 behavior: a looser limit has no effect.
3. Requested creative profiles replace the channel's whole list, including limits those profiles carried. A rule the channel must always enforce belongs in the channel's own settings, which no request can bypass.

**Open.** All C1 risks and C2 questions above still stand, including the 60s platform limits that reject a 61s floor. C2 must also decide how a run names requested profiles.

**Independent supervisor verification of final C1.** Serial network-denied pytest: 228 passed, 1 failed in 70.81s (same 5.80s silence failure as C0). Ruff src/tests: same pre-existing I001 in orchestrator.py. Reviewed immutable plan, precedence, per-destination platform profiles, mandatory constraint intersection, and unchanged live orchestration. The local commit containing this entry is the C1 checkpoint. Stop here; C2 is not started.

## C2a evidence · 2027-01-01

**Environment.** Same toolchain and network denial as C0. A socket probe confirmed the denial.

| Check | Result |
|---|---|
| Baseline before edits, full suite, serial | 228 passed, 1 failed, 68.86s |
| Red: tests/test_plan_store.py before any source existed | Collection error, the new modules were missing. The mutation check is the evidence for single assertions |
| Full suite after, as three parallel parts | 373 passed, 1 failed, 50s. Parts: test_cinematic_dry_run.py 1 passed. test_run_baseline.py and test_channel_baseline.py 46 passed. Everything else 326 passed, 1 failed |
| New test file, rerun after one test was added and two were tightened | 146 passed. No source changed after the full suite, so the total is 374 passed, 1 failed |
| The one failure | test_dry_run_produces_vertical_video, longest silence 5.80s, as in C0 |
| Mutation check in scratch copies | 40 deliberate breakages. 38 caught at first, all 40 after the test changes above. An unmodified control copy passed |
| Ruff src and tests | same one I001 in orchestrator.py |

**What exists now.** See "Saved plans" in docs/architecture.md. snapshot_plan copies settings from config, JsonPlanStore saves and loads, PlanSettings returns typed settings. PlanStore is the port. HandoffDocument has an optional `plan` with a path and a digest, and its schema_version is still 1.0.

**Decisions for the reviewer.**

1. Left out of the plan, so current config applies on resume: cadence, retries, quality thresholds, evaluation rubrics, the account enabled switch and credentials. They are safety rules or operations, not creative choices.
2. Loading is exact. One new field in a copied config type makes older plans unreadable until a new schema version handles them. This is strict, but never guesses. The v1 sample file fails first as a warning.
3. Every destination's account gets the channel's name and handle, and private privacy under approval. That matches YouTube today. TikTok uses its own account entry today, which has no name.
4. A plan that requires approval cannot be saved with review turned off. Today calling run(review_mode=False) in code can do that. The CLI cannot.
5. Every dry run must record its shortened length. It is kept apart from the destination's target, because 8 seconds would break a 61-second floor.

**Limits.**

- Credentials are recognized by URL user info, parameter names, long hex values and known token formats. A secret inside a URL's path, or under a harmless parameter name, is not recognized.
- The digest is not a signature. Someone who can rewrite both the plan and the handoff can replace a plan.
- Reference stories, fonts, music and sound effects are still read from their files. So are environment choices such as FACELESS_TTS, PIPER_MODEL and the service addresses.
- Only the plan reference is portable. Other handoff paths still include the root folder, so a moved run cannot resume yet.
- A checkout from before C2a would drop the plan entry if it rewrote a newer handoff.
- The copied niche keeps its own defaults, such as style and voice. Where they differ, the content part of the plan wins.

**Exact next action.** Independently review this uncommitted diff and commit it. Then C2b, tests first: save the plan before the first handoff write, resume from it, refuse a resume whose channel or dry-run setting differs, take the budget cap from it, keep legacy handoffs on the current path, and remove test_planning_is_not_wired_into_runs_yet on purpose. Settle the C1 questions on CLI platforms, CLI overrides and the style lock there. Do not start C3.

## C2b1 evidence · 2027-01-01

Where this section and the C2a evidence differ, this one is current.

**Environment.** Same toolchain and network denial as C0. A socket probe confirmed the denial. No live calls.

| Check | Result |
|---|---|
| Baseline before edits, full suite, serial | Only the known failure, 77s. The pass count was not captured, C2a recorded 374. Ruff: one I001 |
| Red: URL tests before the source change | 37 failed: every new refusal case. All allowed forms already passed |
| Red: tests/test_run_plans.py before the wiring | 22 failed of 22 |
| Full suite after, as four parallel parts | 443 passed, 1 failed. Parts: test_cinematic_dry_run.py 1 passed. test_run_baseline.py and test_channel_baseline.py 46 passed. test_plan_store.py, test_run_plans.py and test_content_planning.py 295 passed. Everything else 101 passed, 1 failed |
| The one failure | test_dry_run_produces_vertical_video, longest silence 5.80s, as in C0 |
| Mutation check in scratch copies | 34 deliberate breakages, 33 caught. The survivor was hidden by an earlier check in the store, so one direct test was added. Two unmodified control runs passed |
| Final rerun after that test and the comment and docs edits | Full suite in the same four parts: 444 passed (1, 46, 296, 101), same 1 failed, slowest part 51s |
| Real CLI dry run and resume on a disposable copy, network denied | Both exit 0, held_for_review. One plan file, byte-identical after resume |
| Ruff src and tests | same one I001 in orchestrator.py |

**What exists now.**

- Source URLs: see the `url` rule in docs/architecture.md. This closes the C2a limit on secrets in a path or under a harmless parameter name, within the limits below. Accepted URLs are stored unchanged and refusals never repeat them. All checked-in niche URLs pass.
- New runs: RunPlanner resolves and saves the plan, then the first handoff is written from it with its path and digest. Model names are recorded for live runs, keys and service addresses are not.
- Existing runs: resume does not touch the planner. A legacy handoff resumes as before and gains no plan. A run with a plan keeps the same file.
- test_planning_is_not_wired_into_runs_yet was replaced on purpose. Orchestration and the CLI may still not import planning directly.

**Decisions for the reviewer.**

1. The plan's rules now apply to new channel runs, so some requests that used to run are refused: a platform the channel does not list (`--channel forged_story --platforms tiktok`, also through the daily workflow's platforms input), a live `--target-length` outside the limits, a channel paired with another niche, and run(review_mode=False) where approval is required.
2. A niche without a channel (such as everyday_engineering, used in the README) runs as before, with no plan and a logged warning. A plan needs a channel for its budget and approval rule. Choose whether such runs get a plan or are retired.
3. In a dry run, `--target-length` is only the shortened length. It is not checked against the limits.
4. `--force` counts as a new run: it plans again from current config and keeps the earlier plan file.
5. Any query outside the YouTube forms is refused, including ordinary ones such as `?page=2`, and so is every fragment. One C2a test URL moved from accepted to refused for this reason.
6. The path check reads words, so it also refuses some harmless addresses, such as long unbroken or non-Latin names. Refusal stops the run before it starts.

**Limits.**

- A secret that reads like ordinary words, such as `/feed/letmein`, still passes. Only the `url` fields get the strict check. Other text, such as prompts and the topic, gets the C2a credential check.
- The plan is a record, not yet a control. Stages use current config for budget, prompts, voice and style details. T1 to T3 are unchanged.
- With several destinations the plan holds one voice and length each, but stages use the first destination's for all. Do not add a `content` block to a live channel before C2 is complete.
- A crash between the two writes leaves a plan file with no handoff. Nothing reads it.
- An auto style is still locked before planning, so a refused first run can leave the style lock behind, though no run folder.

**Exact next action.** Independently review the uncommitted C2a and C2b1 diff and commit it. Then C2b2, tests first: load the plan on resume, refuse a resume whose channel or dry-run setting differs, take the budget cap and typed stage settings from the plan, and keep legacy handoffs on the current path. C2c follows with platform variants. Do not start C3.

## C2b2 evidence · 2027-01-01

Where this section and earlier evidence differ, this one is current.

**Environment.** Same toolchain and network denial as C0. A socket probe confirmed the denial. No live calls, uploads, commits or pushes.

| Check | Result |
|---|---|
| Baseline, full suite, on a scratch copy of the starting state | Only the known failure. The pass count was not captured, C2b1 recorded 444 |
| Red | Journal tests: collection error, the module was missing. Resume: the four pinned tests for T1 to T3 failed once the behavior changed. test_run_resume.py was written after the source, so the mutation check is its evidence |
| Full suite after, as four parallel parts | 535 passed, same 1 failed (test_dry_run_produces_vertical_video, 5.80s silence, as in C0) |
| Mutation check in scratch copies | 34 deliberate breakages, 31 caught at first. Two tests and one assertion were added for the other three, and all three are now caught. An unmodified control passed |
| Real CLI dry run, then resume, on a disposable copy | Both exit 0, held_for_review, plan file unchanged. Resuming it as curious_desk was refused |
| Ruff src and tests | same one I001 in orchestrator.py |

**What exists now.** See "Resuming a run" and "Paid requests and uploads" in docs/architecture.md. The pinned tests for gaps 3 to 6 were changed on purpose and renamed.

**The 61-second floor.** It is enforced for any channel or profile that declares it: when planning, when resuming, in the quality report and again before publishing. In a live run a 60.99s cut fails and 61.00s passes. Platform limits are untouched, so with the checked-in 60s limits such a channel is refused, not stretched. No checked-in channel declares the floor.

**Decisions for the reviewer.**

1. The floor belongs to channels that declare it. Applying 61s to every channel would refuse all forged_story and curious_desk runs while the platform limit is 60s.
2. An unclear paid outcome now stops new runs too. Before, a timeout moved on to the next paid provider and the first charge was never counted.
3. `--force` is refused after an upload or with an unclear operation. It also reuses identical paid results and keeps earlier spending.
4. Runs without a plan get the same mode, channel, cadence, spending and upload checks. Everything else about them still follows current config.
5. A run that has spent more than a lowered cap is refused while visuals are still to be made. After that it may finish, without buying more.
6. Each video in a batch now has its own budget. Before, a batch shared one.
7. A live cut below its platform's minimum length (15s on Shorts) is now refused as well.

**Limits.**

- Settling an unclear operation means editing operations.jsonl by hand. C8 should give it a command.
- A failed run still does nothing on resume (gap 1, C8). Resuming a held run still duplicates history rows.
- The floor is checked on the finished cut, after visuals are paid for. Checking the voice length first belongs to C5 and C6.
- Language model and vision calls may repeat after a crash. Their cost, and that of paid voices, is outside the budget.
- Service addresses and FACELESS_TTS still come from the environment, so the same model name at another address is not noticed.
- A style removed from config blocks resume, because its current cost cap cannot be read.
- A legacy live run that crashed during a paid request left no record, so that request cannot be detected.
- The daily limit is checked when a run starts or resumes, not again just before the upload.
- The run lock uses flock, so it needs macOS or Linux and one machine.

**Exact next action.** Independently review the uncommitted C2a, C2b1 and C2b2 diff and commit it. Then C2c, tests first: platform variants with their own voice and length, shared outputs, and regeneration of only what depends on changed audio or timing. Do not start C3.

## C2b3 evidence · 2027-01-01

Where this section and earlier evidence differ, this one is current.

**Environment.** Same toolchain and network denial as C0. No paid calls, uploads, commits or pushes. One web search looked up the xAI voice price.

| Check | Result |
|---|---|
| Baseline on a scratch copy of the starting state | only the known failure |
| Full suite after, as five parallel parts | 568 passed, same 1 failed (test_dry_run_produces_vertical_video, 5.80s silence, as in C0) |
| Red | Not recorded. The new tests were written after the source, so the mutation check is their evidence |
| Mutation check in scratch copies | 21 deliberate breakages, all caught. An unmodified control passed |
| Ruff src and tests | same one I001 in orchestrator.py |

**What was fixed.**

| Gap | Now | Tests |
|---|---|---|
| FACELESS_TTS, keys and addresses could change a resumed run | The plan fixes voice, visual and research providers in order. Later keys and overrides are ignored. A missing key, other address or other local voice model is refused | test_run_safety.py, "Pinned providers" |
| Limits were checked only at start and resume | Config is read again and the daily limit, cap, approval, destination and minimum length are checked just before each paid request and upload | "Rules checked again", test_rules_are_checked_after_signing_in_and_before_the_file_is_sent |
| Paid voices counted as $0 | xAI counts at $0.03 per 1,000 bytes, twice the listed $15 per million characters. ElevenLabs is refused live | "Paid voices", test_voices.py |
| A short dry run skipped the 61s minimum | It is marked as a preview in the plan, handoff, report and output. Other dry runs are measured | "The declared minimum" |
| A niche without a channel had no plan | Dry runs save a private, held plan. Live runs are refused | test_run_plans.py, last three tests |

**Decisions for the reviewer.**

1. A stop by these rules pauses the run and keeps its status. A failure would strand it, because failed runs do not resume (gap 1).
2. C2b2 decision 5 changed: a live run over a lowered cap now stops before its next language model request or upload too, although the upload itself is free. Raising the cap lets it continue.
3. Dry runs never use a paid voice. Before, a forged_story dry run with an xAI key paid for one.
4. The plan format is now 1.1. Plans saved as 1.0 are refused. None were found in this worktree's runs folder.
5. A preview still ends as held_for_review, with the preview flag set. The flag covers platform minimums too, so a default curious_desk dry run is a preview.
6. The planned order still ends in the free voice, then the mock tone, also in live runs. This is unchanged behavior. Removing the tone from live runs deserves a decision before release.

**Limits.**

- `--approve` makes a video public without checking the daily limit, and held uploads do not count toward it. Both checked-in channels require approval, so the limit does not yet restrain what they make public (C9).
- Two runs that upload at the same moment can both pass the daily limit, because a slot is counted after the upload, not reserved (C9).
- Language model and vision requests are checked against the limits, but their own cost is still not counted (C6).
- The voice bound depends on a price that xAI may change. The constant in tts.py needs a review when it does. The price came from search results quoting docs.x.ai, not from an invoice.
- A paid visual is checked once, before its first request. Grok sends a second request within the same counted amount.
- Within the planned order, an outage still moves on to the next provider, so a resumed run can sound different if the first voice is down.
- Free stock searches can return other clips on another day.
- Runs without a plan choose providers from the environment each time they resume.
- A planned local voice still needs the `piper` program, whose version is not fixed.
- The C2b2 limits on settling operations, failed runs, styles removed from config, legacy crashes, checking length after paid visuals, and the run lock still stand.

**Exact next action.** Independently review the uncommitted C2a to C2b3 diff and commit it. Then C2c, tests first, as described in C2b2. Do not start C3.

## C2c1 evidence · 2027-01-01

Where this section and earlier evidence differ, this one is current.

**Environment.** Same toolchain and network denial as C0, denial confirmed by a socket probe. No paid calls, uploads, commits or pushes.

| Check | Result |
|---|---|
| Baseline, full suite, on a scratch copy of the starting state | Only the known failure. The pass count was not captured, C2b3 recorded 568 |
| Red | Four of the eight new tests failed: the second destination was given the first one's length. The other four describe behavior to keep and already passed |
| Full suite after, serial, on a scratch copy | 576 passed, same 1 failed in 96.73s (test_dry_run_produces_vertical_video, 5.80s silence, as in C0) |
| Mutation check in scratch copies | 5 deliberate breakages, all caught. An unmodified control passed |
| Ruff src and tests | same one I001 in orchestrator.py |

**What changed.** `RunSettings.script_length_sec` holds one length per destination, taken from the saved plan. The script stage reads it instead of the single length in the handoff. The plan and handoff formats are unchanged.

**What the tests show.** They start at `cli.main` with the two-destination fixture channel, run research and scripting for real and stop before assets. Live mode is simulated: the secrets check is replaced, no credentials exist, and the mock language model writes.

| Case | youtube_shorts | tiktok |
|---|---|---|
| Plan: voice and length | narrator_calm, 90s | fixture_narrator_es, 80s |
| Script request: length and target words | 90s, 225 words | 80s, 200 words |
| Resume after config changed to 100s and 110s | 90s | 80s |
| `--force` after the same change | 100s | 110s |
| `--target-length 70` | 70s | 70s |
| Dry run with `--target-length 65` | 65s | 65s |
| Run without a plan that recorded 70s | 70s | 70s |
| Run without a plan or length, platforms preferring 45s and 35s | 45s | 35s |

Both scripts share one topic. Listing tiktok first does not swap the lengths.

**Decisions for the reviewer.**

1. A dry run keeps one length for every destination, because its plan records one on purpose. To see different lengths in a dry run, the plan format would have to change.
2. `voice` and `target_length_sec` in the handoff still hold the first destination's values. Resume checks them against the plan and the asset stage still uses them.

**Limits.**

- Both voices are saved in the plan, but only the first is used. The voiceover, captions and visuals come from the first destination's script, so the tiktok cut would speak the 90s script while its own 80s script supplies only title and description text. Nothing stops a live run from doing this. Do not add a `content` block to a live channel before C2 is complete.
- The quality, reference and evaluation checks read only the first destination's script.
- The length sets the requested word count. Only the maximum number of words is enforced, and the mock writer ignores the length, so these tests prove the request and not the spoken duration. Measured timing belongs to C5.
- The planned language and profanity are not passed to the script writer. The fixture's es-US destination would get a script in the prompt's language. This gap is older than C2c1 and belongs to C5.
- All limits listed under C2b3 still stand.

**Exact next action.** Independently review the uncommitted C2a to C2c1 diff and commit it. Then the next part of C2c, tests first: a voiceover and captions per destination from its own script and voice, and the checks that read them. Do not start C3.

## C2c2 evidence · 2027-01-01

Where this section and earlier evidence differ, this one is current.

**Environment.** Same toolchain and network denial as C0. No paid calls, uploads, commits or pushes.

| Check | Result |
|---|---|
| Baseline, full suite, on a scratch copy of the starting state | Only the known failure |
| Red | All 19 test cases written by then failed on the starting state, some only because the new handoff fields were missing. Two of them (free voice, reference check) had faulty setups and were corrected later, so their mutations are their evidence. test_a_changed_shot_keeps_the_recording_that_was_bought came later still and was not run there |
| Full suite after, in four parallel parts on a scratch copy | 596 passed, same 1 failed (test_dry_run_produces_vertical_video, 5.80s silence, as in C0). The one new test corrected after that run passed in a rerun of its file |
| Mutation check in scratch copies | 17 deliberate breakages, all caught. One survived at first (ignoring changed shots) and now has a test |
| Ruff src and tests | same one I001 in orchestrator.py |

**What changed.** The asset stage makes a pack per destination. `RunSettings.voices` replaces the single voice and voice route. `AssetHandoff.packs`, `ProductionCutHandoff.pack_sha256` and `EvaluationHandoff.reports` and `failed` are new and optional, so older handoffs load. The plan format is unchanged. Sharing rules are in docs/architecture.md, Asset packs.

**What the tests show.** They start at `cli.main` with the two-destination fixture channel. Live runs use fixture keys, a fake HTTP layer and a raised cap, so the real xAI voice and Higgsfield adapters, journal and budget take part. Rendering is real only in the dry run.

| Case | Voices bought | Videos bought |
|---|---|---|
| Different script, voice and length | 2 | 6 (three of 3s, three of 2s, following each voice) |
| Same script, voice and length | 1 | 3, one shared pack |
| Same script and voice, other length | 1, replayed | 3, replayed |
| Same script and voice, other frame size | 1, copied | 3, replayed |
| Same voice and length, one different line | 2 | 3, same clips |
| Killed in the second destination, then resumed | 0 more | 0 more, first pack untouched |
| One line and one shot of the second script changed | 1 more | 1 more, first pack untouched |
| A voiceover file damaged | 0 more | 0 more, restored |
| Second destination's voice request times out | stops | resume is refused until settled |
| Older handoff with one pack | 0 more | 0 more, both cuts use it |

**Decisions for the reviewer.**

1. The reference, quality and evaluation checks now cover every distinct pack. Without this, a second destination's own voice and script would reach publishing unchecked. One failing destination stops the whole run. Separating them belongs to C9.
2. A run without a plan that resumes before its assets also gets a pack per destination, all in its one recorded voice.
3. `--force` keeps a pack whose inputs and files are unchanged. It used to make free assets again.
4. The publish stage has one change: the spending in its job summary comes from the latest pack. What is posted, and how, is unchanged.

**Limits.**

- Two destinations with different scripts cost about twice as much under the same cap. When the cap is reached, visuals fall to the next planned provider, so later destinations are the first to get free visuals. C6 covers this.
- Each distinct pack also needs its own vision and judge requests in a live run. Their cost is still not counted (C6).
- A live language model writes each script separately, so two destinations rarely share a whole pack.
- After a failed evaluation, a shot that has not changed can come back from the library, as before.
- Only the first destination's script is remembered for the novelty check of later runs, as before.
- A run folder that was moved makes its packs again, because they hold absolute paths. Paid results are replayed.
- The xAI voice is always asked for English, so it does not suit the es-US destination. The language is also not passed to the script writer (C5).
- All limits listed under C2b3 and the C2c1 limits on length and language still stand.

**Exact next action.** Independently review the uncommitted C2a to C2c2 diff and commit it. Then decide whether C2 is complete. Do not start C3 before that.

## C2c3 evidence · 2027-01-01

Where this section and earlier evidence differ, this one is current.

**Environment.** Same toolchain and network denial as C0. The denial was not probed again. No paid calls, uploads, commits or pushes.

| Check | Result |
|---|---|
| Baseline | The full suite was not run again on the starting state. C2c2 recorded 596 passed, 1 failed |
| Red, on a scratch copy of the starting state | 14 of the first 16 new test cases failed. The other two describe older handoffs and already passed. Five cases came later and were not run there |
| Full suite after, serial, on a scratch copy | 617 passed, same 1 failed (test_dry_run_produces_vertical_video, 5.80s silence, as in C0). 21 cases are new. The tested source and test files match the tree |
| Mutation check in a scratch copy, new test file only | 19 deliberate breakages, 18 caught, 1 survived (see Limits). An unmodified control passed |
| Ruff src and tests | same one I001 in orchestrator.py |

**What changed.** The quality and evaluation checks run for every destination's cut. They used to run once per asset pack, so a second cut from a shared pack was never looked at: on the starting state, one rendered in the wrong frame size did not stop the run. New optional handoff fields are `quality.failed`, `evaluation.retry_stages` and `evaluation.evidence`, and the quality report has a `destinations` section. The plan format is unchanged. The rules are in docs/architecture.md, Checks and retry per destination.

**What the tests show.** They start at `cli.main` with the two-destination fixture channel. The real-cut cases render and measure video in a dry run. The retry cases use fixture keys, fake HTTP, a fake renderer and injected evaluation results.

| Case | Result |
|---|---|
| One shared pack, different platform rules | Two cuts, each checked with its own rules and script, two reports |
| Only the second cut has the wrong frame size, once | Only it is rendered again. Scripts, pack and first cut keep their bytes and times |
| The second cut stays wrong | The run fails and names tiktok. The first destination's report still passes |
| Only the second cut fails quality | The run fails without a retry. The report passes the first and fails the second |
| Either destination of a shared pack fails at script, assets or production | Only its output is made again, from that stage on. The other keeps its script, pack and clips |
| First fails at production, second at script | Only the second gets a new script and voice |
| Killed during a retry, then resumed | The retry continues with the same destination. If it fails again the run fails, which used to go unreported |
| Rubric changed before that resume | The passed destination is evaluated again too |
| Older handoff with one pack | Each cut is checked with its own platform rules and the first script, which it speaks |
| Older handoff, first destination retried | The second keeps the old pack, unless the script it speaks is rewritten |

**Decisions for the reviewer.**

1. An unchanged cut keeps its passed evaluation and its vision reviews, so a retry neither pays for them again nor fails on a different answer. The other quality checks are free and always run again.
2. Results are separate per destination, but one failure still stops the whole run and nothing is published. Publishing was left alone on purpose.
3. A failed quality check still ends the run without a retry, as before. Only a failed evaluation is retried, once. C8 covers more.

**Limits.**

- The user requires independent evaluation, eligibility and receipts per destination. Evaluation is done. Nothing uses the separate results to decide eligibility yet, and receipts are unchanged. The AI disclosure flag passed to publishing is still one for the whole run.
- The surviving breakage: no test fails when the clips of an older pack lose their protection against being replaced by a new clip of the same name during a retry. The protection is in `_kept_packs`.
- Destinations that share a pack now each need their own vision and judge requests in a live run. That cost is still not counted (C6).
- On an older handoff, the second destination's own script, which supplies its title and description, is not checked, as before.
- After a failed evaluation, a shot that has not changed still comes back from the library. A retry for visuals may therefore show the same clips with a new voice recording.
- All limits listed under C2b3, C2c1 and C2c2 still stand, except that checks no longer run once per pack.

**Exact next action.** Independently review the uncommitted C2a to C2c3 diff. Then review publishing with the user: eligibility and a receipt per destination. Do not start C3 before C2 is closed.

## Final C2 evidence · 2027-01-01

Covers C2c4 and the final isolation, legacy resume and secret checks. Where this section and earlier evidence differ, this one is current.

**Environment.** Same toolchain and network denial as C0. No paid calls, uploads, commits or pushes.

| Check | C1 at e09e21e | Final C2 |
|---|---|---|
| Full suite, network denied, independent run | 228 passed, 1 failed | 791 passed, 1 failed, 4 pytest warnings, 320.30s |
| The one failure | test_dry_run_produces_vertical_video, 5.80s silence | the same test and cause (T4) |
| Ruff src and tests | one I001 in orchestrator.py | the same one (T5) |
| Isolation and redaction tests, independent run | not present | 63 passed |
| Architecture boundary, test_runs_reach_planning_only_through_composition | passed | passed, test unchanged |

Not done: a mutation check of C2c4 and the final fixes, as the earlier parts had. The research, bearer-token and handoff-field gaps below were seen failing a test before they were fixed. No failing run was recorded for the other final fixes.

**C2c3 and C2c4 in short.**

- C2c3: every destination's cut is checked with its own platform rules and script. A retry remakes only what failed. See C2c3 evidence.
- C2c4: each destination is published on its own evidence. A pass is bound to the platform, account, cut, metadata, rules and report, so it cannot authorize another destination or a changed cut. Decisions are saved in publishing/eligibility.json and receipts in publishing/receipts.json, both after each destination.
- One destination's failure no longer stops the others. The run then pauses as incomplete, keeps finished receipts and does not send those again on resume. The AI disclosure flag is per destination.
- Every adapter sends through `upload_once`, which allows one upload per destination and run. TikTok still has no live adapter. Its tests use a fake publisher.

**Final safety fixes.**

| Area | Now | Tests |
|---|---|---|
| Dry-run isolation | `build_services` gives a dry run only the mock voice, local visuals, mock language model and vision, no harvesters and dry-run publishers. A wrong plan, key or fallback has no network adapter to reach | test_dry_run_is_local.py: with and without keys, poisoned adapters, zero outbound connections |
| Resumed dry runs | Plans that name network providers or research run locally, also when keys were added or are missing. Runs without a plan do too | same file |
| Legacy resume | Refused when dry_run, review_mode, status, target length or another required setting is missing, when a mode is not a plain true or false, when the handoff is unreadable or gone from its folder, or when a live run without a plan names no channel | test_run_resume.py, "Runs from before plans" |
| Choosing live | `--resume` with live keys present needs `--live` or `--dry-run`. Keys alone never choose live for a resume. This applies to runs with a plan too | test_keys_alone_never_choose_live_for_a_resume |
| Plans and handoffs | Every field and field name is refused if it holds a credential value from the environment, a known key format or an address with a credential. The refusal names the field, not the value. Before, a key in `--topic` was saved | test_safe_errors.py, "no plan field" and "no handoff field" tests |
| Errors in files | Foreign errors keep only their type and HTTP status. Our own are scrubbed: secrets hidden, addresses cut to the host | test_safe_errors.py |
| Logs | The same scrubbing, without tracebacks. httpx used to log full request addresses | test_a_log_record_keeps_neither_addresses_nor_a_traceback |
| Command errors | The entry points call `command()`, which prints one safe line with the place in our code, and no traceback or chained error | test_a_real_process_shows_and_saves_no_secret_when_a_provider_refuses runs the real entry point |
| Reports | Judge rationale and vision detail are scrubbed | test_answers_that_go_into_reports_are_scrubbed |

**Behavior changes to know.** Foreign errors no longer show a traceback, so debugging starts from the printed file and line. An unreadable or malformed handoff raises `ResumeRefused`, not a pydantic error. Three cases in test_plan_store.py were changed for that on purpose. Installed copies need a reinstall to get the new `faceless-pipeline` entry point.

**Limits.**

- Environment credentials are recognized by variable names containing KEY, TOKEN, SECRET, PASSWORD or CLIENT_ID, and only from 8 characters. An unknown opaque secret outside an address is not recognized.
- Research briefs, scripts and asset packs are not checked for credentials. Only plans, handoffs, saved errors, receipts, logs and the two report texts above are.
- Calling `cli.main` from Python still raises the original error. Only the command boundary hides it.
- Accepted limits of the earlier C2 parts still stand where not named as fixed here. Nothing in C2 was tested against a real provider.

**Backlog, found or left open and not fixed in C2.**

| Item | Where it belongs |
|---|---|
| `--evaluate-published` ignores `--dry-run` and reads YouTube analytics when keys are present | C10 |
| An unknown resume id without a run folder starts a new run (gap 7). `--resume` is ignored when `--count` is above 1 (gap 8) | C8 |
| A new run with live keys present goes live without `--live` | Before release |
| Language model and vision costs are not counted (T1) | C6 |
| Plan language and profanity do not reach the script writer | C5 |
| `--approve` skips the daily limit, and two runs can pass it at the same moment (T3) | C9 |
| No live TikTok adapter | C9 |
| 5.80s silence (T4) and import order (T5) | Before release, housekeeping |

**Exact next action.** Commit the C2 diff when the user asks. Do not start C3 before that.

## Phase 1.1 · Architecture enforcement and extraction

Independent review of PR #36 prompted this phase. C3 remains deferred. Work in
the isolated feature worktree only; do not push, merge, publish or call paid
providers. Complete and locally commit one verified checkpoint at a time.

- [x] **C2.1 · Architecture enforcement.** Resolve absolute and relative imports
  statically. Enforce domain independence from application and outer layers,
  prevent cross-context domain dependencies except documented existing edges,
  protect the shared kernel, and prevent new application-to-adapter edges.
  Document exact existing exceptions. No arbitrary file-size rules.
- [x] **C2.2 · Quality and Evaluation extraction.** Move per-destination
  assessment and evaluation execution to their owning applications; compose
  adapters at the root. Preserve policies, evidence, retries and results.
- [x] **C2.3 · Publishing eligibility extraction.** Move eligibility and evidence
  validation into Publishing, separate pure decisions from coordination, use
  ports for config and artifacts, and preserve revalidation, approval,
  journaling and replay protection. Revalidate unbound legacy evidence.
- [x] **C2.4 · Destination independence.** Test first, then distinguish shared
  production failures from destination-specific failures. Preserve successful
  results and receipts, bind evidence to its destination, and resume partial
  runs safely. Update whole-run failure tests and architecture documentation.
- [x] **C2.5 · Verification.** Run the full network-denied suite, Ruff and
  architecture checks. Compare against 791 passing, one known silence failure
  and one known Ruff issue. Verify legacy compatibility, offline dry runs and
  no new credential persistence. Document revised context boundaries.

**Deferred findings.** C5: destination-specific profanity and language. C6:
LLM and vision cost accounting. C7: measured minimum and maximum duration
validation, platform duration configuration migration and measured media checks. C8: failed-run recovery. C9: concurrent cadence and approval enforcement.
C10: per-platform analytics and review artifacts. Before release: remaining
secret-handling limitations, T4 silence and T5 Ruff import order. Existing
findings and constraints remain recorded above.

## C2.1 checkpoint · 2027-01-01

**Verified scope.** Added static import-boundary checks and documented the three
existing exceptions in `docs/architecture.md`. No production code changed.
The checkpoint commit contains this ledger entry; C2.2 and C3 have not begun.

| Check | Result |
|---|---|
| Architecture and content planning, Python 3.13, socket access denied | 84 passed |
| Deliberate violations in disposable source copy | 6 caught; clean control passed |
| Ruff on new test | Passed |
| Ruff 0.12.5, full src and tests, same-version comparison with C2 HEAD | 106 before, 106 after, 0 new or removed (104 F811, 1 I001, 1 UP038) |

The earlier C2 environment recorded one I001. This installed Ruff also reports
104 fixture-name F811 diagnostics and one UP038 on the unchanged baseline.
Do not treat the full lint run as clean. C2.5 must compare using the same tool
version and report any changes. The full test suite was not run for C2.1.

**Exceptions.** Research imports Quality's SourceCitation, Evaluation imports
Quality's ReferenceFidelityPolicy, and Analytics imports the orchestration
HandoffDocument. Exact edges are pinned; new cross-context domain and outer-layer
application imports fail. No size limits or production behavior changes.

**Next action.** Stop for checkpoint review. C2.2 is the next extraction only
after approval. Re-read this ledger and the architecture documentation on resume.

## C2.2 checkpoint · 2027-01-01

**Scope.** Extracted Quality's per-destination script/visual assessment,
reference check and report assembly; Evaluation now owns cut execution and
media evidence reading. Composition chooses the frame, media and judge
adapters. Orchestration retains handoff translation, evidence binding,
cached-review selection, stage progression and selective retry coordination.
No publication code changed. C2.3 and C3 have not started.

**Ownership.** Reference fidelity remains a Quality policy. Evaluation calls
it through an Evaluation-owned port wired at composition, removing the
Evaluation-to-Quality domain import and its exception. The Research citation
and Analytics handoff exceptions remain unchanged; no new exceptions.

**Size.** `orchestrator.py`: 1,645 → 1,437 lines (−208). This is a count, not an
architectural size constraint.

| Verification | Result |
|---|---|
| Final relevant offline regression selection, Python 3.12, OS network denied | 170 passed, 3 existing pytest warnings, 206.61s |
| Architecture checks | Passed in the final selection; one resolved exception removed |
| Additional content-planning and reference regression selection | 103 passed before final report extraction |
| Direct comparison with C2.1 implementation, synthetic offline fixtures | 24 Quality assessments, 12 Quality reports, 12 Evaluation script decisions matched |
| Ruff 0.17.8, full src/tests vs C2.1 | 1 existing I001 → 0; no new diagnostics |

The original test shell lacked FFmpeg on PATH; the final run used the existing
C2 toolchain and OS-level network denial. No live provider, upload or paid
operation was used. An offline composition also refuses to construct a live
judge if given a contradictory caller flag. Full-suite verification remains
C2.5; live-provider behavior was not exercised.

**Next action.** Stop for C2.2 review. C2.3 is the next checkpoint only after
approval. Re-read this ledger and the architecture guide on resume.

## C2.3 checkpoint · 2027-01-01

**Scope.** Publishing owns eligibility, current-rule validation, evidence
binding, privacy ordering and the upload-target/dry-run guard. The application
coordinates artifact and fresh-config reads through ports; composition wires
the local filesystem and planner/config adapters. Orchestration translates
handoffs to narrow requests, applies refreshed minimums and coordinates
execution. The journal, upload-once and receipt recovery paths are unchanged.
C2.4 destination-failure isolation and C3 have not started.

**Intentional behavior change.** C2.2 could accept a single-destination legacy
pass without evidence or account/report bindings. Such a pass now blocks the
upload and marks the run for fresh quality/evaluation checks on resume.
Multi-destination legacy reports cannot authorize a destination either.
A confirmed journaled upload is still recovered without sending it again.

**Size.** `orchestrator.py`: 1,437 → 1,414 lines (−23). Eligibility, evidence
and current-rule decisions moved to Publishing; the remaining mapping is
handoff coordination.

| Verification | Result |
|---|---|
| Relevant resume, redaction, offline, architecture and destination regressions, pinned Python 3.12 / OS network denied | 187 passed, 3 existing pytest warnings |
| Final resume/redaction/offline selection | 154 passed |
| Final upload guard, safety, architecture and legacy regression selection | 63 passed |
| Publishing matrix, fake publishers and direct C2.2 decision comparison | 80 passed; 330 decisions identical, 3 intentional legacy refusals |
| Genuine pre-plan serialized handoffs with new fields absent | 2 passed, single and multiple destinations; rechecked before upload |
| Ruff 0.17.8, full src/tests vs C2.2 | 0 before, 0 after |

The characterization doubles now write valid per-destination evidence;
separate tests remove the newer fields entirely to exercise the actual old
schema. Changed artifacts, stale approval/privacy/account rules, missing
evidence, dry runs and completed uploads are covered. No live provider,
publishing, paid calls, push or merge occurred. Full-suite verification remains
C2.5.

**Next action.** Stop for C2.3 review. C2.4 requires separate approval and
acceptance criteria; do not start it here.


## C2.4 checkpoint · 2027-01-01

**Scope.** Added failing acceptance tests before changing behavior. Quality and
Evaluation outcomes now advance independently; Publishing still decides from
the destination's own bound evidence and current rules. A shared missing
artifact blocks every destination that needs it. A failed reference check
does not generate that destination's downstream assets. The orchestrator
coordinates retries, preserves completed destinations and records
`partially_complete` or `destinations_blocked` when work remains.

**Intentional changes.** A destination-specific quality, evaluation or upload
failure no longer prevents another eligible destination from proceeding.
Retry allowance is per destination across resumes; disabled retries do not
block peers. Confirmed uploads, evidence and journaled spend survive
interruption or loss of a historical local copy. Missing current artifacts
remain fail-closed. Legacy unbound evidence still requires fresh validation.
Single-destination gate failures retain their previous behavior.

**Verification.** Offline acceptance covers success, independent quality,
evaluation and upload failures, shared missing/invalidated artifacts,
three destinations and reversed order, interruption, partial resume, retry
exhaustion, legacy evidence, and missing historical copies. Provider and
publisher doubles use the real journal; network access was denied by the OS.
The 343-test relevant offline regression selection passed (4 existing pytest
warnings). The reference-gate missing-script guard was added after that run
started; its targeted selection passed 9 tests. All 27 final C2.4 acceptance
and architecture tests passed on the final code. Ruff 0.17.8 passed across
src/tests (0 before, 0 after). The full repository suite remains C2.5.

**Next action.** Stop for C2.4 review. C2.5 full verification is not started.


## C2.5 checkpoint · 2027-01-01

**Verification only.** No production code, tests, configuration, or assertions
changed. C3 has not started. The full serial suite ran under macOS
`sandbox-exec` with network denied, using the pinned Python 3.12 toolchain.
Fake providers exercise the operation journal; no paid generation or live
publishing occurred.

| Check | Result |
|---|---|
| Full offline pytest | 837 passed, 1 failed, 4 warnings, no skips; 380.75s |
| Versus C2 | 791 passed → 837 (+46); same one failure and same warning count |
| Known T4 failure | `test_pipeline_dry_run.py::test_dry_run_produces_vertical_video`; measured 5.80s trailing silence exceeds 5.0s. Independent FFmpeg detection: 5.799885s from 9.200115s to 15s |
| Warnings | Four existing pytest warnings about empty regex matches in destination asset/check tests; no new warning category observed |
| Ruff 0.17.8, src and tests | 0 violations; C2 recorded 1 I001. T5 closed for this toolchain |
| Architecture | 3 boundary tests passed; additional domain/planning selection 199 passed |

**End-to-end evidence.** The real offline FFmpeg Forged Story run produced a
59.8s 1080×1920 H.264/AAC file, passed quality/evaluation and was held for
review. Its contact sheet was visually inspected: it contains placeholder
baseball graphics, not finished realistic footage. Audio inspection found
−12.4 dB mean and −1.2 dB peak. The animated-storytelling fixture rendered
two real 1080×1920 H.264/AAC cuts from a shared pack and passed its checks;
both were 20s preview outputs, not 61s release candidates. Its contact
sheet showed simple fixture colors and captions, not production art.

The suite also exercises distinct destination scripts/voices, reversed order,
three-destination failures, interruption, retry exhaustion, legacy unbound
handoffs, secret redaction, preserved spend and confirmed upload receipts.
These safety and provider scenarios use mocks/fake HTTP or publishers; they
do not certify live providers, real narration quality, public publishing or
creative quality. Dry-run tests assert zero outbound requests, including with
credentials present and on resume; the OS also denied network access throughout.

**Architecture.** See `docs/architecture.md` for the two pinned exceptions,
remaining orchestration decisions, concrete adapters outside composition,
cross-context policy imports and future simplification opportunities. Corrected
stale claims about live plans and whole-run failure behavior. Static import
checks do not establish complete runtime isolation.

**Outstanding / deferred.** T4 remains a release blocker; no assertion was
weakened. C5: destination language/profanity and script behavior. C6: LLM/vision
cost accounting and reservations. C7: measured minimum AND maximum duration
validation and platform configuration migration (checked-in 60s maximum vs
61s storytelling floor; fixture raises maxima to 180s only in tests). C8:
failed-run recovery and release evidence. C9: concurrent cadence/approval
enforcement and live destination adapters; C10: per-platform analytics and
review artifacts. Remaining secret-handling limitations and unclear-operation
manual settlement remain documented above.

**History.** Phase 1.1 starts at `7ae7e48`: C2.1 `067e912`, C2.2 `44a89e9`,
C2.3 `ef85863`, C2.4 `f9ffc42`; this documentation commit closes C2.5.
Stop here. C3 has not started. No push, merge, live publication or paid calls.

**Phase 1.1 diff vs 7ae7e48.** 33 files, +2,820/−560. Production: 22 files, +1,514/−522; tests: 9 files, +953/−27; documentation: 2 files, +353/−11. Orchestrator: 1,645 → 1,612 lines.
