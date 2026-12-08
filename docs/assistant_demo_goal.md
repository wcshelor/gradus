# Current demo goal: a score-centered piano practice workspace

**Target:** a polished, score-first Clair de lune demo that can grow into an
integrated AI piano teacher. The score is the main surface; the difficulty graph
supports navigation and explanation without leading the experience.

**Implementation status (2026-12-01):** the piece list, immediate PDF opening,
background analysis progress, deterministic MXL/MusicXML PDF rendering,
page-aware measure hit targets, and a first horizontal focused-view prototype
are implemented. The focused view has contiguous range controls, boundary
arrows, a flagged-passage cue, and close-to-origin scroll restoration. It still
needs live browser review on the boundary and demo cases listed in
`assistant_dashboard_implementation_plan.md` before the visual flow is marked
verified. Beads `gradus-ad2.5`–`ad2.8` track that review and polish.
See the [implementation status](assistant_implementation_status.md) and
[dashboard implementation plan](assistant_dashboard_implementation_plan.md).

## Main demo flow

1. **Choose a piece.** Open to a list of pieces. Selecting one immediately
   opens its readable, scrollable vector score pages and starts or resumes
   analysis in the background. The matching PDF remains available from the
   score toolbar.
2. **Follow analysis.** A compact corner overlay shows the real percentage and
   current stage. The score remains usable while analysis runs. Measure
   interaction activates in place when analysis and matching geometry are
   ready.
3. **Select a measure.** Each measure is a vertical target spanning both hands.
   Hover gives subtle feedback. Flagged difficult passages get a restrained
   cue, while every measure remains selectable. Selection resolves through
   canonical measure identity, including repeated printed labels and
   system/page placements.
4. **Enter focused practice.** The measure click transitions from the PDF into
   a page-independent horizontal passage view. One measure is
   selected initially; plus controls expand the selection by contiguous
   neighbors. Arrows shift the whole range without changing its size and are
   disabled at the piece ends. The selected range stays prominent while nearby
   measures recede. The X returns to the prior PDF location.
5. **Inspect and practise.** The focused view will host a breakdown of the
   selected passage and, later, the Walkthrough Workshop. Its intended role is
   to let a learner choose musical layers and practise them in context.
6. **Ask the teacher.** The contextual chat should remain available from the
   score and practice views, following the active piece, passage, selected
   objects, and current exercise.

The focused view is page-independent: the zoom-like transition is a visual
bridge from the PDF into a long horizontal practice space, rather than a literal
magnification constrained by PDF page boundaries. The current prototype uses
the cached vector engraving to show the selected measures and dimmed neighbors;
its edge controls expand contiguously, while arrows shift the complete range
without changing its length. X or Escape returns to the saved score scroll
position. Learner annotations are not yet stored by this view, though source
markings remain present because it reuses the same engraved page SVGs.

## Scope boundaries

- The graph remains important, but the graph button's placement and measure
  hover preview are later polish. The current score toolbar still exposes the
  graph view.
- The full Walkthrough Workshop, layer-selection progression, and fingering
  entry or recommendations are future work. Preserve existing source and
  learner annotations when returning to the score; do not infer fingerings
  from score notation.
- The first polished walkthrough should use flagged difficult passages in
  Clair de lune, especially the reviewed cases in mm. 11–12 and 27–28. The demo
  does not need every object family or the complete pedagogy flow finished.

The teacher should help the user become their own coach: offer concrete things
to listen for, ask what they noticed, and suggest a next step. For example, it
can ask whether the chord arrived together, whether the melody remained audible
over the accompaniment, or whether a phrase stayed connected. Unless Gradus
has a separate performance-listening capability, it must not claim to have heard
or judged the user's playing; those observations are learner reports.

## Shared analysis, distinct evidence

The score's numeric difficulty profile and its MusicalObjects should be
available through one revision-bound analysis session, but remain separate
analysis outputs:

- **Difficulty traces** show score-derived signals over time and the features
  contributing to each graph dimension.
- **MusicalObjects** identify meaningful musical units and retain their exact
  note membership, timing, staff/hand evidence, phrase or beaming context, and
  uncertainty.
- **Evidence links** connect an object to a graph window and feature when the
  evidence supports that relationship. Distinguish direct feature support,
  temporal overlap, broader phrase context, and no clear link. Co-occurrence
  alone is not proof that an object causes difficulty.
- **Learner reports** record what the user finds difficult or hears in their
  playing. They must remain distinct from score measurements and detector
  interpretations.

The existing six-line graph is a relative score-demand presentation built from
normalized features and design weights; it is not a calibrated grade or a
diagnosis of the learner. The LLM explains the evidence it receives, chooses
among supported practice strategies, and requests validated exercise
transformations. It does not calculate graph values or invent score evidence.

## Demonstration passages

Use the current Clair de lune review cases to make the demo specific:

- **Measures 11–12:** successive left-hand leaps and chord landings, including
  landings on two-note chords. Demonstrate separate landing practice followed by
  gradually combining the sequence.
- **Measures 27–28:** three accompaniment arpeggio objects. Each beamed group
  should remain a single coherent object across the staff split, informed by
  both beaming and phrase markings. Highlight the accompaniment objects rather
  than unrelated right-hand notes. Render their isolated practice notation in
  bass clef for the left hand.

These are focused demonstration cases, not a requirement that every object
family or measure in the whole piece be finished before the meeting.

## Current implementation checklist

- [x] Piece list is the first screen; selecting a piece opens its PDF and starts
      or attaches to analysis in the background.
- [x] MXL/MusicXML renders to a deterministic PDF with revision-bound measure
      geometry.
- [x] Corner progress uses real analysis status and does not block PDF reading.
- [x] After analysis, measure targets span both staves, stay aligned to PDF page
      geometry, and use subtle hover and flagged-passage cues.
- [x] Clicking a measure transitions into the continuous horizontal practice
      view with quieter neighboring measures and a close-to-origin action.
- [x] Contiguous range expansion, fixed-size range navigation, and disabled
      arrows at the piece boundaries work in that view.
- [x] Close restores the same score position and preserves source score
      notation.
- [ ] The difficult-passage walkthrough is verified end to end on the current
      Clair de lune score.

## GUI and analysis boundary

The score GUI owns presentation state: the focused range, carousel framing,
transition, hover/focus feedback, and the score viewport's return position. It
consumes the revision-bound `gradus.measure_geometry.v1` page placements and
the existing analysis readiness/progress events. Canonical passage selection
and musical-object/difficulty payloads remain server responsibilities; the GUI
does not calculate difficulty, infer object identity, or infer fingerings. The
range view currently shows engraved score crops and a flagged-passage cue. The
color-coded object breakdown, lesson progression, contextual chat placement,
and learner annotation persistence remain separate follow-up work.

The broader product checklist remains: color-coded selectable musical objects,
object-conditioned practice progression, rendered exercises, contextual teacher
chat, useful self-listening prompts, and clear separation between score facts,
detector interpretations, suggestions, and learner reports.

## Implementation direction

The score-first flow and its acceptance gates are tracked under Beads epic
`gradus-ad2`. The current sequence is PDF/geometry → immediate score opening
and progress → measure targets → horizontal practice transition → contiguous
range controls and score restoration → difficult-passage walkthrough. After
that visual flow is reliable, continue the broader graph/object/practice/chat
integration described above. Keep unsupported or unverified capabilities
visible as such.

The concrete, ordered agent work is tracked in the
[dashboard implementation plan](assistant_dashboard_implementation_plan.md).

The repository has the assistant service/UI, score-object analysis, difficulty
graph/report code, and early practice/notation components. See
[assistant implementation status](assistant_implementation_status.md) for what
is currently verified and [the architecture plan](assistant_architecture_plan.md)
for the system boundaries.
