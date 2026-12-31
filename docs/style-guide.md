# Forged Story style guide

Public channel: **Forged Story** (`@ForgedStory`).

This guide is the source of truth for the `cinematic_story` motion-graphics
template. Config lives in `configs/styles.yaml`. Fonts live in `assets/fonts/`.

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

## Graphics

- Solid accent circle behind a portrait or hero object
- Grids or arrays of the object for "many" or "everyone"
- Big number counters that tick up (years, counts, temperatures)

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
| Setup words | Inter | `Inter-SemiBold.ttf` |
| Impact word | Great Vibes | `GreatVibes-Regular.ttf` |

- Phrases are chunked and staggered to narration word timings
- One impact word per line, usually in the accent color
- Dual-font contrast: clean sans for setup, elegant script for the hit

Safe area for Shorts UI: keep the type block below 180 px from the top and
above 420 px from the bottom when the object occupies the lower half. Centered
type cards may sit in the middle of a flat field.

## Sound

Royalty-free procedural whoosh, thud, and click effects sync to drops, cuts,
and pop-ins. They sit under the voice and the music bed. The library is
configurable in `library/sfx/index.json`.

## Scene plan

Each beat records:

- background color (`accent`, `black`, or `white`)
- hero object
- grayscale context image prompt
- graphic element (`none`, `circle`, `grid`, `counter`)
- text chunks with the impact word marked
- motion verb (`drop`, `rise`, `slide`, `pop`)
