# Style library

> The Forged Story channel now renders through the `how_its_made` style pack
> (`style_packs/how_its_made/`, see `style_packs/README.md`). The motion-graphics
> rules below describe the earlier renderer, which styles without a `style_pack`
> still use.

Styles are named packages in `configs/styles.yaml`. A channel picks one style id, or `auto`. The Forged Story look is the `forged_story` package. `cinematic_story` remains an alias for that package.

Each package carries palette rules, fonts, layout library, motion and cut pacing, caption treatment, SFX and music, and visual generation prompts. Adding a style is config plus assets only.

Public channel for this package: **Forged Story** (`@ForgedStory`).

This guide describes the `forged_story` motion-graphics package. Fonts live in `assets/fonts/`.

The look is a locked three-color motion-graphics system: flat fields, huge
type, grayscale context, and one glossy hero object.

## Palette

Exactly three colors per video:

| Role | Default | Use |
|---|---|---|
| Black | `#0B0B0B` | Flat field, type on light fields |
| White | `#F7F4EC` | Flat field, type on dark fields |
| Accent | chosen per object | Hero color, impact word, circle, counter |

The accent is locked after research and stored on `handoff.json` so script,
assets, and edit all use the same color. Backgrounds are flat solid fills
only. Hard cuts alternate accent, black, and white.

Curated accents:

| Object | Accent |
|---|---|
| baseball | `#C8102E` stitch red |
| apple | `#C41E3A` cardinal |
| pencil | `#D97706` cedar |
| guitar string | `#C4A35A` brass |
| soda can | `#1D4E89` enamel blue |
| default | `#C8102E` |

## Selective color and mixed media

- Context imagery (historical photos, botanical or engineering etchings,
  factory and material pictures) is grayscale.
- Only the hero object and accent graphics carry color.
- The hero is a glossy object render, cut out and layered over a flat field
  or a grayscale etching.
- Live runs generate the hero with Grok Imagine on a solid background, then
  cut it out. Dry-run draws a procedural glossy stand-in.

## Layout library

The layout list lives on the style package. No two consecutive beats share a layout. The `forged_story` planner picks from:

- `hero_circle`: hero object centered on a circle
- `drop_through`: object dropping through the frame with motion blur
- `closeup`: extreme close-up crop of the object
- `grid`: array of the object
- `exploded`: parts or materials separated
- `counter`: giant number that ticks up
- `split`: before/after split screen
- `context_hero`: grayscale context with the hero overlay
- `text_card`: text-only accent card

## Motion

- Hard cuts every 1 to 2 seconds
- A new element pops in every 0.5 to 1 second
- Objects move on one axis: drop, rise, or slide, with motion blur
- Pop-ins are instant. No fades. No camera moves, push-ins, grain, vignette,
  or particle overlays

## Typography

Type is a visual element, not a subtitle bar. It sits top or center and is
huge.

| Role | Family | File |
|---|---|---|
| Setup words | Inter ExtraBold | `Inter-ExtraBold.ttf` |
| Impact word | Great Vibes | `GreatVibes-Regular.ttf` |

- Headline type fills roughly 30 to 50 percent of the frame height
- Setup lines hold 1 to 3 words, with tight leading
- The script impact word is larger still and may overlap the object
- One impact word per line, usually in the accent color
- Dual-font contrast: heavy sans for setup, elegant script for the hit

Safe area for Shorts UI: keep type below 180 px from the top. The impact word
may sit over the object. Keep essential type above the bottom 420 px chrome
when the layout allows.

## Sound

Royalty-free procedural whoosh, thud, and click effects sync to drops, cuts,
and pop-ins. They sit under the voice and the music bed. The library is
configurable in `library/sfx/index.json`.

## Scene plan

Each beat records:

- background color (`accent`, `black`, or `white`)
- hero object
- grayscale context image prompt
- layout from the library above
- graphic element (`none`, `circle`, `grid`, `counter`)
- text chunks with the impact word marked
- motion verb (`drop`, `rise`, `slide`, `pop`)
