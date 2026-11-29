# Practice Object bubbles — visual draft

A single-file, offline front-end concept for the clickable Practice Object bubbles
described in `docs/assistant_demo_practice_object_review.md`. It is a layout and
interaction mockup only: no score-analysis behavior is changed and the groupings
are **not** presented as automatically detected.

This sketch is also integrated into the main demo GUI: start the demo server and
use **Load reviewed example (OK00181)** in the Notation & Practice Objects
section. That path shows the same four bubbles around the same review image,
inside the existing graph / exercises / teacher page. For live passages the demo
shows smaller "idea-based" bubbles built from existing detections, clearly
labelled as display suggestions rather than owner-reviewed Practice Objects.

## Open it

Open `artifacts/practice_object_bubbles/index.html` in a browser. No build step,
server, or network access is needed. From the repo root on macOS:

```
open artifacts/practice_object_bubbles/index.html
```

All styling, the view model and the interactions are inline in the HTML. The only
external dependency is the score image, referenced by a relative path to an
existing review artifact:

```
../runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00181_i042-045.png
```

Keep that relative layout if you move or copy the prototype.

## Passage and grouping

Owner reading recorded in the review notes, Batch 2 — River Flows in You
(Yiruma), mm. 42–45, OK00181. The four top-level bubbles preserve that reading:

1. Complete bass line (left hand, continuous across the passage).
2. Right-hand melody in the first measure (E–F–G–E–D).
3. Middle section of sixteenth-note material.
4. Final measure.

Small focus spots (mm. 42–43 / mm. 44–45 inside the bass line; m. 43 / m. 44
inside the sixteenth-note section) are illustrative children of a parent bubble
and do not add to the top-level count.

## What is real evidence and what is mock data

- **Real / existing asset:** the engraved score image is the existing OK00181
  review rendering (Verovio engraving from the batch 2 review run). It is used
  as-is; no score was re-rendered or modified for this prototype.
- **Real / existing evidence:** the author's grouping itself, quoted from
  `docs/assistant_demo_practice_object_review.md`; measure numbers refer to that
  excerpt.
- **Mock data:** the four colored highlight boxes, their percent coordinates,
  the focus-spot subregions, the short explanations, bubble colors, connector
  anchors and the overlap note. These are hand-authored presentation data, not
  note-level selections. They do not carry source event/occurrence IDs and must
  not be read as detector output.
- The review note flags a non-GUI cropping/conversion pipeline for some review
  PNGs (specifically the Debussy excerpts). That caveat is not a finding about
  this OK00181 image, but the mockup still uses the image only as a visual
  backdrop — never to settle note-level boundaries.

## Interaction to review

- Click a bubble to select it; click again to deselect. Bubble borders, a
  numbered dot on the score, a colored region box and a connector line all use
  the same stable color.
- Select multiple bubbles to see the combined state in the "Selected focus"
  tray. Selecting the bass line together with the final measure also shows an
  explicit overlap note for m. 45.
- When a bubble with children is selected, its small focus spots become active
  chips; clicking one highlights a narrower dashed region on the score.
- "Clear selection" resets everything.

## Limitations

Approximate boxes can sit slightly off noteheads at different zoom levels; they
are deliberately regional rather than note-accurate. Connectors are hidden on
narrow layouts. There is no link to automatic grouping, no exercise generation,
no teacher panel and no fingering content.
