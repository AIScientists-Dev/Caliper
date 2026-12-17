# Caliper design system

One system for the console (`caliper/console/static/`), the landing page (`docs/index.html`)
and the figures in `docs/img/`. Anchored on Linear's restraint (dense, precise, few colours)
and Stripe's marketing pacing (one idea per band, big quiet headlines), without borrowing
either brand's look.

## Voice

Plain and measured. Say what the tool does and what it costs. Every number on a public page
comes from the repo (a benchmark table, a test, the code's own constants). No "#1", no
invented users, no superlatives. Scientific, not hype: show the error rate next to the
promise.

## Colour

| Token | Light | Use |
|---|---|---|
| `--bg` | `#ece9e0` | Page ground (warm cream). Never pure white. |
| `--raise` | `#f4f2ec` | The one raised surface on a screen (a figure, a code block). |
| `--ink` | `#1c1a15` | Text, primary buttons, the "always comes to you" band. Never pure black. |
| `--ink-2` | `#47433a` | Body text under headlines. |
| `--muted` | `#6a6558` | Labels, captions, secondary lines. |
| `--rule` | `#d5d0c3` | Hairlines between bands and columns. |
| `--accent` | `#2f8f57` | The one accent: L4, the dial, the jobs that come to you. Nothing else is green. |
| `--accent-wash` | `#dbe7dc` | Rare: a selected stop. |

On the dark band, text is `--bg` and the label is `#8fd8ab`. Grey text is never put on the
green or on the dark band.

## Type

- IBM Plex Sans (variable, bundled) for headlines and body. Headlines 600, tight tracking
  (-0.03em at display size, -0.02em at section size). Body 17px / 1.6.
- IBM Plex Mono (400, 600, bundled) for level codes (L0 to L5), uppercase labels
  (letter-spacing 0.08em to 0.12em), commands and numbers in tables.
- Fallbacks: Helvetica Neue / system sans, SF Mono / Menlo.
- Scale: 56 / 40 / 28 / 20 / 17 / 15 / 12.

## Space and layout

- 8px base: 4, 8, 12, 16, 24, 32, 48, 64, 96.
- Content width 1080px, 28px side padding (20px under 600px). Left and right edges equal.
- One idea per band. Bands separated by a single hairline, not by boxes.
- Flat, never nested: at most one bordered or raised block per band, no card inside a card.

## Components

- Primary button: ink background, cream text, 8px radius. Secondary: 1px `#c3bdae` border.
- Level strip: six equal columns, a hairline between them, the level code in mono, the name
  in sans, then "agent alone" bar and "comes to you" line. L4 is the only green column; L5 is
  hatched and greyed as "not offered". The dial range L2 to L4 is a green bracket above.
- First screen answers four questions before anything else: what it is (headline and lead,
  which says "not an agent"), works with (a plain row of agent names, planned ones muted),
  and a four-column row "What it is / What it is not / For you if / What it needs", each
  column under a 2px ink rule. The levels strip comes after the 60-second start band.
- "Always comes to you" band: ink background spanning the full width, under every level.
- Tables: mono uppercase header row, hairline rows, no zebra, no vertical rules.

## Motion

150 to 250ms, `ease-out`. Only state changes (the dial, hover on links and buttons). No
bounce, no scroll-jacking, no looping decoration. Respect `prefers-reduced-motion`.

## Figures

Hand-written SVG in `docs/img/`, rendered to PNG with `rsvg-convert -w 2400`. Fonts named
with fallbacks, because GitHub shows SVG as an image without web fonts. Look at the PNG after
every change. No image-generation models.
