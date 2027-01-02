# Style packs

A style pack is one look for the shared motion-graphics engine
(`src/faceless_pipeline/stylepacks/`). The engine does the work every look
needs: it cuts every scene on the music's beat, lays out the headline, plays a
scene animation ("recipe") under it, draws the header and progress bar, checks
the layout, and renders the video. The pack decides what it looks like.

A style in `configs/styles.yaml` uses a pack with `style_pack: <pack_id>`.

## What a pack folder holds

```
style_packs/<pack_id>/
  pack.yaml      palette, fonts, timing, header, recipes, image prompt, sound, script rules
  GUIDE.md       the look in plain words, for people and for review
  reference/     frames of the target look; the vision check scores against them
  fonts/         optional fonts only this pack uses (else assets/fonts/)
library/music/packs/<pack_id>/
  index.json     tracks with BPM, downbeat, hits and final hit, measured from the file
  tracks/        the audio files
```

## Adding a new look

1. Copy `how_its_made/` to a new folder and change `id`.
2. Change the palette, fonts, header and `background_pattern`.
3. Pick the recipes that fit. If none do, add one class to
   `src/faceless_pipeline/stylepacks/recipes.py`; every pack can then use it.
4. Write the image prompt and the script rules for the new look.
5. Add at least one music track: measure it with
   `python scripts/check_music_track.py path/to/track.mp3 --expect-bpm 120`
   and write its times into the pack's music `index.json`.
6. Drop 3 to 5 reference frames into `reference/` and list them in `pack.yaml`.
7. Point a style at the pack with `style_pack:`, and add tests.

## Recipes available today

`hero_drop`, `hand_reveal`, `accent_disc`, `tick_ring`, `tile_grid`,
`rain_pile`, `count_up`, `day_row`, `stamp`, `layers`. The hints in each
pack's `recipe_hints` tell the script writer when to use which.

## Checks the engine runs before the full render

- A settled still per scene: text inside the platform safe area, text clear of
  the picture, text contrast at least 3:1. Failing scenes are shrunk and checked
  again, up to three times.
- Three mid-motion frames per scene: moving art may cover at most 22% of the
  headline box. The quality stage blocks the upload when it does.
- The quality stage scores each still against the pack's reference frames with
  the vision model (`vision.min_style`).

Stills, a contact sheet and `pack_report.json` land in the run's
`production/ffmpeg_work/`.

## Cutouts

Stills are generated with the Higgsfield API (the pack's `images.model`,
Muse Image 2.0 by default, $0.01 each; key setup is in docs/secrets.md) on a
chroma-green background and keyed out, then the
pack's photo treatment runs (for `how_its_made`, black and white with only the
accent color kept). If the optional `rembg` package is installed it is used
for stills without a green background; otherwise a border flood fill is used.
Each cutout is stored next to its clip in the b-roll library, so later videos
reuse it.
