# Current demo goal: an integrated AI piano teacher

**Target:** a coherent demo ready to show at the next Gradus project meeting.

**Status:** this is the current product goal, not a claim that the whole flow is
already implemented. The existing local assistant GUI is the starting shell;
the integrated graph-to-practice experience below is still the target.

## The experience

The user selects a piece and sees its difficulty graph. Clicking a graph moment
selects that passage and brings its sheet music into view, with the relevant
detected MusicalObjects highlighted by color. The user can select one or more
objects. Gradus generates a notated practice sequence for that selection, and
an always-available teacher panel can explain and guide the work.

The intended interaction is:

1. **Find a moment.** Show the piece-level difficulty graph. Clicking a peak or
   a point selects its exact score region and identifies which graph signals
   contributed there.
2. **See the music.** Show the selected passage below the graph. Color-code the
   detected objects relevant to that region, preserving their complete musical
   grouping even when they cross staves or barlines. Selecting an object makes
   it part of the practice selection; multiple objects can be selected.
3. **Practise the selection.** Generate an exercise set grounded in the chosen
   object or combination. For multiple objects, the default progression should
   work on each separately, combine related objects or transitions gradually,
   then return to the source passage. Each step should show rendered notation
   and explain what it targets.
4. **Talk with the teacher.** Keep a teacher panel visible beside the score and
   exercises on desktop, collapsible on narrow screens. It follows the selected
   section, selected objects, current exercise, and the user's stated goal or
   feedback without making the user repeat that context.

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

## Ready-to-show checklist

- [ ] The demo loads the piece, displays the difficulty graph, and lets the user
      select a graph moment.
- [ ] The selected region and its score notation stay synchronized; relevant
      MusicalObjects are color-coded and individually selectable.
- [ ] Selecting multiple objects creates a practice progression that addresses
      them separately and then combines them where their score relationship
      supports it.
- [ ] Each exercise is rendered as notation, linked to the selected source
      objects, and accompanied by a short explanation of its purpose.
- [ ] The teacher remains available during practice and responds using the
      current section, object selection, and exercise step as context.
- [ ] The teacher gives useful self-listening prompts and labels uncertainty;
      it does not claim to evaluate unheard performance.
- [ ] Computed score signals, detected objects, assistant suggestions, and
      learner self-reports are visibly distinguishable.
- [ ] The two demonstration passages above work reliably in the meeting flow.

## Implementation direction

1. Extend the shared analysis view so numeric traces/hotspots and semantic
   objects refer to the same score revision and exact score regions.
2. Add graph-to-score selection and object overlays to the current assistant UI.
3. Add multi-object selection and a structured practice-plan representation;
   render only validated, supported exercise transformations.
4. Make the teacher panel consume the current workspace state and guide
   reflection through the exercise sequence.
5. Polish and rehearse the two passage flows above; keep unsupported or
   unverified capabilities visible as such.

The concrete, ordered agent work is tracked in the
[dashboard implementation plan](assistant_dashboard_implementation_plan.md).

The current repository has the assistant service/UI baseline, score-object
analysis, difficulty graph/report code, and early practice/notation components.
The main integration work is connecting those capabilities into this single
interactive flow. See [assistant implementation status](assistant_implementation_status.md)
for the current component inventory and [the architecture plan](assistant_architecture_plan.md)
for the system boundaries.
