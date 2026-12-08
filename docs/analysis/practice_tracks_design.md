# Practice tracks: design

**Status:** design proposal; no routes, persistence schema, or recommendation
model are implemented here. The score-centered demo remains the near-term
product focus.

**Related:** [repository architecture](architecture.md),
[fingering support plan](fingering_support_implementation_plan.md),
[fingering contract](fingering_contract.md),
[assistant implementation status](../assistant_implementation_status.md).

## Domain boundary

Practice tracks consume score-understanding results. They do not detect or
rewrite musical objects, and they do not calculate difficulty. Keep three
things distinct:

1. **Detection:** occurrences of `MusicalObject`, passages, and `PracticeUnit`
   selections with exact source evidence.
2. **Pattern-family relations:** optional links saying two occurrences may be
   related across a piece or across pieces. A relation is evidence-bearing and
   uncertain; it does not merge occurrence identity.
3. **Practice tracks:** learner-owned ordered or branching activities that
   reference exact occurrences/selections and optional pattern relations.

A step carries immutable references to the score revision, source occurrence,
selected event IDs, and any supporting transition anchors. Ordering, repetition,
timing, feedback, and learner overrides are track state. Track edits never
mutate `MusicalObject`, `PracticeUnit`, or `ScoreIR`. If the score revision
changes, affected steps become stale and require explicit remapping.

## Existing implementation inventory

Service-level code exists for F0–F7, with uneven end-to-end coverage:

| Phase | Existing coverage | Remaining product gap |
| --- | --- | --- |
| F0 | Contract and synthetic fixture cases | No runtime behavior in the phase itself |
| F1 | Printed MusicXML/MXL fingering preserved on written notes | Broader source/rendering review |
| F2 | Revision-bound learner annotation store; update, accept, undo, delete | Durable lifecycle and UI integration need review |
| F3 | Keyboard entry session and stable chord slots | Popup browser checklist not fully validated |
| F4 | Deterministic descriptors and cautious candidates | No validated physical-motion interpretation |
| F5 | Transition anchors and parent-bounded subdivisions | Persistence, lifecycle controls, and rendered highlighting are open |
| F6 | Accepted-assignment filtering and event-linked exercise steps | UI feedback and evaluation are open |
| F7 | Proposal baseline and comparison scaffolding | Not a validated recommender; no training approval or evaluation set |

Relevant modules include `gradus.fingering.entry`, `analysis`, `subdivisions`,
`integration`, and `recommendations`, plus learner-context fingering stores.
Their existence does not establish an end-to-end practice-track UI. Keep
fingering entry and the full Workshop deferred until the score-centered
walkthrough is stable.

## Track and step contract

An initial track record should carry:

- `track_id`, learner owner, title, timestamps, and schema version;
- score identity and revision for each referenced step;
- stable `step_id`, step type, order/branch links, and exact
  `occurrence_id`/`PracticeUnit` reference;
- exact selected `event_ids`, plus transition anchor IDs when relevant;
- optional pattern-family relation IDs with confidence, evidence, and caveats;
- learner-configurable target, repetition, tempo, or revisit settings, marked
  as a practice plan rather than a score fact;
- completion and learner feedback records with timestamps and provenance.

Never store a detached measure range as the only identity for a step. Measure
labels may be duplicated or nonnumeric; use source event/occurrence identity
and retain labels for display. Empty, stale, or unresolved references must be
visible and must not silently broaden to a whole passage.

## Progression sketches

These are a small starting vocabulary, not a curriculum claim:

| Progression | Sequence | Useful control |
| --- | --- | --- |
| Focus then restore | Small exact selection → parent object → surrounding context | Learner chooses repetitions and when to widen |
| Separate then combine | One hand/voice or evidence-backed subunit → both hands/full object | Preserve the source object while steps reference narrower selections |
| Revisit | Current selection → short delayed revisit → later revisit | Learner sets revisit spacing; no automatic mastery claim |
| Branch on feedback | Repeat, simplify, widen, or finish based on learner response | Branch rules are explicit and editable |

Tracks may begin as a manually assembled sequence. Do not prescribe a single
"correct" order or infer that completion means mastery.

### Clair de lune m.27 example

Use the reviewed rising left-hand figure around m.27 as a parent object, with
m.28 recorded as a repeated instance rather than collapsed into the same
occurrence. A draft track could offer:

1. a short learner-chosen transition or fingering-informed subunit within the
   m.27 occurrence, if exact evidence supports it;
2. the complete m.27 occurrence;
3. comparison/repetition of the distinct m.28 occurrence;
4. both measures in context;
5. an optional revisit after another passage.

Without learner fingering, omit the transition subunit unless another existing
`PracticeUnit` supports it. A possible pattern-family relation between mm.27
and 28 is descriptive and keeps both occurrence IDs distinct.

## Optional fingering entry

Fingering is learner-owned optional input, independent from track creation. A
track remains useful with no fingering data. Offer **Enter fingering** when the
learner selects a note-level or transition-focused step, or explicitly
requests entry. Do not require fingering before creating a track.

The fast path follows the selected score: highlight one note, accept 1–5 from
the number row/numpad or visible controls, and advance; allow back, skip, undo,
direct note selection, and partial save. Keep chord and neighboring notes
visible. Show hand separately and allow correction per note, especially for
cross-staff passages. A staff-based hand value is a default with provenance,
not learner confirmation.

Printed marks, learner assignments, and model proposals stay separate. A model
proposal is explicitly proposed; accept/edit/dismiss actions are reversible.
It never changes a saved learner assignment silently. Subdivisions derived
from learner fingering reference the annotation revision and exact event IDs
and remain bounded by the parent's constituent events.

### Responsive interaction

- **Desktop:** score and step list side by side; keyboard entry while the active
  note remains visible.
- **Tablet:** score-first panel with a compact step drawer; number row or large
  touch controls; no hover requirement.
- **Phone:** active note/score crop with large finger buttons and clear
  previous/skip/undo controls; preserve chord context and allow score expansion.

All layouts show hand, active note, saved/unsaved state, and proposal state.
Keyboard shortcuts supplement touch-accessible controls.

## Proposed service and route contracts

Names below are proposals, not existing endpoints. Keep services usable without
HTTP and validate references against the selected score revision.

| Operation | Proposed route | Contract |
| --- | --- | --- |
| Create/list tracks | `GET/POST /api/practice-tracks` | Learner-scoped metadata; creation does not run detection |
| Read/update track | `GET/PATCH /api/practice-tracks/{track_id}` | Optimistic revision check; preserve stale-step state |
| Add/reorder/remove step | `POST .../{track_id}/steps`, `PATCH/DELETE .../{step_id}` | Exact occurrence/unit and event references; reject unknown or cross-revision IDs |
| Record feedback | `POST .../{step_id}/feedback` | Append learner response; never rewrite source analysis |
| List pattern relations | `GET /api/pattern-families?...` | Read-only candidate relations with evidence, confidence, caveats |
| Enter fingering | Existing F3 service surfaced from a selected step | Save learner annotation separately; track is not required |
| Preview subdivision | Existing F5 service adapted to a selected step | Event-bounded candidate plus parent and annotation provenance |

Use authenticated learner ownership at the application boundary, validate score
revision/event membership in the service, and return structured stale or
unresolved states instead of silently repairing references. Persistence choice,
route naming, conflict semantics, and migration policy need implementation
design before any endpoint is added.

## Open pedagogical and product decisions

- Should tracks be freely authored, generated from templates, or support both?
- Which progression types should ship first, and how much should learners
  configure?
- Should revisit timing be manual, suggested, or both? Do not label it spaced
  repetition without an explicit evaluated policy.
- What learner feedback is useful and lightweight, and what claims may be made
  from it?
- When should a pattern-family relation be shown, and what evidence is enough to
  invite comparison?
- Which F5/F6 lifecycle and score-display gaps must close before a track UI
  exposes fingering-informed subdivisions?
- What pianist/teacher evaluation would support a future proposal model? F7's
  cyclic baseline is not suitable as pedagogical advice.

## Suggested implementation order

1. Finalize track/step reference and stale-revision contracts without routes.
2. Build a service-level manually authored track using existing
   `PracticeUnit`/occurrence references.
3. Add persistence and lifecycle handling for steps and feedback.
4. Add a minimal desktop/tablet/phone track UI without fingering dependency.
5. Integrate F3 entry and F5 subdivisions as optional, explicitly sourced
   actions; validate the full lifecycle and cross-staff correction.
6. Evaluate template suggestions and any F7 proposals separately before
   surfacing them by default.
