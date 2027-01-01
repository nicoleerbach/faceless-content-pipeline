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

Private files are restored into the ignored `private/` folder and the pack
folders before a run. How they get there is set up separately; see the open
issue on private storage.

## Adding a new private file

Put it in private storage, then add its metadata (for a track: `bpm`,
`downbeat_sec`, `end_hit_sec`, `hits_sec`, `duration_sec`) to the committed
index. Check `git status` shows no media before you push.
