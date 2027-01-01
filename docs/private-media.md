# Private media

This repo is public on purpose: it shows the pipeline's code and design. What
the pipeline makes or learns from is not public. That means:

- music tracks, sound beds and voice files
- frames, clips or screenshots from reference videos
- generated stills, cutouts and video clips (including the b-roll library)
- rendered videos, thumbnails, contact sheets and review packets

## The rule

1. Never commit those files. `.gitignore` blocks common audio, video and image
   types, `private/`, pack music tracks and pack reference folders.
2. Commit only what describes them: an index with a track's tempo and hit
   times, a README that says which frames a pack compares against, prompts and
   code. No file names or links that point at private copies.
3. Don't upload them as GitHub Actions artifacts either. Artifacts on a public
   repo can be downloaded by any signed-in GitHub user. The review packet is
   encrypted with `age` before upload, which is the pattern to follow.
4. Code must run without the private files: a missing pack track falls back to
   the stand-in groove, missing reference frames skip the style match check,
   and tests skip what needs them.

Fonts under `assets/fonts/` are open-licensed (OFL) and are fine to commit.

## Where private files live

A private Cloudflare R2 bucket. `configs/private_media.yaml` maps each ignored
folder in the checkout to a folder in the bucket:

| In the checkout | In the bucket | Before a run | After a run |
| --- | --- | --- | --- |
| `library/music/packs/` | `music/packs/` | restored | |
| `style_packs/how_its_made/reference/` | `style_packs/how_its_made/reference/` | restored | |
| `library/broll/` (clips, cutouts, index) | `broll/` | restored | saved |
| `runs/` (videos, stills, reports) | `runs/` | | saved |

`scripts/private_media.py pull` and `push` do this in the daily workflow.
Until R2 is set up (issue #32), the b-roll library also stays in the GitHub
Actions cache. A public repo's cache can be read by pull request workflows, so
once R2 works, drop `library/broll` from the cache step.

All storage code is in `src/faceless_pipeline/infrastructure/private_media.py`.
To move to another store, copy the bucket's files over and change `backend`
in the config (a `local` folder backend exists for local runs and tests; a new
backend is one class with `pull`, `push` and `check`).

Without the R2 secrets, pull and push are skipped and runs use stand-ins.
Setup steps are in docs/secrets.md. The "Private media check" workflow proves
the key works.

## Adding a new private file

Put it in private storage, then add its metadata (for a track: `bpm`,
`downbeat_sec`, `end_hit_sec`, `hits_sec`, `duration_sec`) to the committed
index. Check `git status` shows no media before you push.
