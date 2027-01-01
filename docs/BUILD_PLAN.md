# Reusable video pipeline · local build ledger

**Status — C0 independently verified; local checkpoint in progress.** C1 not started. See C0 evidence and the checkpoint log. Target nicoleerbach/faceless-content-pipeline in Cursor with Claude Code. This file records design decisions and remaining work. Check off a row only after recording evidence below.

## Working agreement

Read this file, local instructions, docs/architecture.md, git status and the latest checkpoint before every chunk and after compaction. Check actual diffs and test results against the ledger. Preserve local edits. Work from main in a separate worktree and branch, leaving PR #31 and its checkout untouched. At planning time #31 was open at cd8d1e45. Recheck it before integrating overlapping code. Keep this ledger in docs/ on the build branch.

Start one unchecked chunk at a time. Split further if needed. Report the goal, check on long-running work roughly every minute, inspect the diff and tests, then report what passed, what failed and what comes next. Update the ledger before moving on or pausing. Use local checkpoints per passing chunk. Continue automatically when unblocked. Never mark a skipped check as passed. Keep external writes, paid generation, scheduling and public uploads off during development. Use fixtures and fake clocks.

## Now · prove the shared design offline

- [x] **C0 · Protect existing behavior.** Record branch, baseline SHA, Python 3.11+ environment, FFmpeg availability and repository instructions. Inspect CI and pyproject.toml. Run baseline pytest and ruff, capture existing failures. Characterize current channel loading, dry runs and resume with fixtures. Preserve forged_story (object_origins, reference_story, YouTube Shorts, $1.50 cap, approval enabled) and disabled curious_desk. Inspect CLI help before running commands.
- [ ] **C1 · Resolve one content plan.** Write tests first. Content Planning takes channel, requested destinations and reusable profile versions. Resolve defaults, selected profiles, channel settings and allowed platform overrides. Intersect mandatory constraints. Reject unknown profiles and conflicting duration or budget rules before provider calls. Test legacy config plus an animated_storytelling fixture for two destinations, different language settings, a shared source and immutable 61-second channel floor. Keep production behavior unchanged here.
- [ ] **C2 · Persist and consume plans.** Store a versioned credential-free plan artifact with references from handoff.json. Prove a resumed run retains its choices after YAML changes, legacy handoffs work and new runs see changes. Verify a plan from a different working directory. Give stages typed inputs. Share compatible outputs across destinations and regenerate only dependent artifacts when audio or timing changes.

## Next · implement and verify each path independently

- [ ] **C3 · Research backlog.** Independent discovery and production schedules. Support manual candidates and priority, deduplication, ranking, diversity, eligibility, expiry and atomic reservation. Try bounded replenishment on empty backlog then record a skipped run. Test concurrency, lease recovery and repeat submissions. Both channels automatically select eligible items. Support manual and threshold policies separately.
- [ ] **C4 · Reddit discovery.** Start with post and comment fixtures, configurable communities and searches. Normalize source IDs, provenance, permitted uses and privacy status. Block uncleared direct adaptations. Test deleted items, duplicates, missing rights and rate limits. Verify permitted commercial API access and retention before live integration. Preserve existing manufacturing discovery.
- [ ] **C5 · Scripting and voice.** Use the channel brief below. Quality checks each editorial criterion before paid visuals. Rewrite weak sections with bounded retries. Record measured voice timing and purposeful pauses. Reject padding. Test a weak hook, a lost punchline and a story too short for the channel.
- [ ] **C6 · Storyboard and cost controls.** Plan timed shots from narration. Resolve external character references, validate keyframes, continuity and budget before animation. Test missing references, per-shot retries, prior spend and concurrent cost reservations. Keep provider pricing in adapters. Track target versus separately configured hard limits per episode and month. Stop for review if unaffordable. No silent quality downgrade.
- [ ] **C7 · Produce an offline episode.** Use fixture clips and mocked Higgsfield responses, then real local assembly. Test subtitle safe zones, event timing, audio mix and measured final duration per variant. Verify 60.99 seconds fails and 61 passes. Check motion, identity and sound-off comprehension separately. Mocks cannot certify creative quality.
- [ ] **C8 · Recovery and release gates.** Require evidence for all expected shots and destinations. Missing or stale evidence blocks release. Retry only affected work, invalidate downstream checks and retain costs. Exhaustion parks the run with artifacts, failure reasons and retry history. Demonstrate another story proceeds and the parked run resumes without duplicate spending.
- [ ] **C9 · Distribution.** Separate production and publication queues. Use independent US account schedules, time zones, frequency, metadata, profanity, disclosures, eligibility and receipts. Test one platform failing while the other succeeds, idempotent retries and no public side effects. Support manual export when compliant automated publishing is unavailable.
- [ ] **C10 · Analytics and acceptance.** Record platform, episode, profile versions, perspective, category, retention, completion, shares, follows, qualified views, earnings and direct spend including failed attempts. Count shared cost once. Distinguish unavailable revenue from zero. Dry-run both channels, retry and resume, run the full suite and lint, inspect generated media and document onboarding a third channel.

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
