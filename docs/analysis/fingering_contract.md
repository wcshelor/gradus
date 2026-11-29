# Fingering support contract (Phase F0)

Status: Phase F0 contract. This document defines record shapes and fixture
expectations only. It does not change runtime behavior; source fingering
parsing, learner storage, analysis, and GUI work belong to later phases.

Related:
- [fingering_support_implementation_plan.md](fingering_support_implementation_plan.md)
- [current_practice_chunking.md](current_practice_chunking.md)

## Layer separation

| Layer | Owner | Mutates source score? | Notes |
| --- | --- | --- | --- |
| Printed fingering | Source MusicXML/MXL normalization | No | Fact from the score; attached to written notes. |
| Learner fingering | Learner annotation store | No | Learner-owned, revision-bound. |
| Model proposal | Proposal record | No | Never treated as accepted unless explicitly accepted. |
| Fingering observation | Derived analysis | No | Measurement plus separately named interpretation. |
| Practice subdivision | PracticeUnit selection | No | Linked to parent occurrence and transition evidence. |
| Learner report | Free-text learner memory | No | Subjective report, separate from measurements. |

Imported fingering belongs to score normalization. Learner edits and model
proposals belong in separate annotation/proposal records. A derived notation
preview may combine layers for display, but must not overwrite the source
MusicXML/MXL file. Free-text learner memory must not be used as the structured
fingering store.

## Source printed fingering record

Phase F1 will attach this to `WrittenNoteIR`. F0 defines the contract:

- `note_id`: source written-note identity. Required.
- `source_document_revision`: score revision containing the mark.
- `value_text`: verbatim MusicXML text. Required, never normalized away.
- `parsed_finger`: optional integer 1-5 when the text is a standard piano
  finger; `None` when not safely interpretable.
- `alternate`: boolean, default false.
- `substitution`: boolean, default false.
- `placement`: optional `above` or `below`.
- `print_style`: optional preserved print attributes (font, color, x/y).
- `diagnostic`: optional diagnostic code when `value_text` cannot be interpreted
  as a standard piano finger.

Rules:
- A written note may carry zero, one, or many marks.
- Multiple marks are distinct records; do not collapse them into one value.
- A tied chain is not one assignment. Each written note in the chain may carry
  its own marks, including a substitution on a later written note.
- `.musicxml` and `.mxl` must use the same parsed XML pathway and provenance.
- Malformed or unusual values are preserved and diagnosed, not discarded.

## Learner assignment record

- `assignment_id`
- `user_id`
- `piece_id`
- `score_revision`
- `source_note_id` (written note)
- `semantic_event_id` optional current semantic event ID
- `hand`: `left`, `right`, or `unresolved`
- `finger`: integer 1-5 for a confirmed piano assignment, or `None` when unresolved
- `hand_provenance`: `learner`, `source_convention`, `staff_default`, or `unresolved`
- `state`: `proposed`, `accepted`, `dismissed`, or `active`
- `origin`: `source`, `learner`, or `model`
- `alternates`: list of related assignment/proposal IDs
- `user_note`: optional free text
- `created_at`, `updated_at`, `created_by`
- `annotation_revision`

Rules:
- Writes are learner-scoped, revision-bound, reversible, and deletable.
- More than one proposed or alternate assignment may exist per note; exactly one
  active learner choice is exposed at a time.
- If `score_revision` differs from the current piece revision, the annotation is
  stale. Report it as stale and require explicit remapping or re-entry. Never
  silently attach it to a different note because measure labels or pitch match.
- Source `ScoreIR` and `SemanticBundle` remain unchanged by learner edits.

## Model proposal record

Same identity fields as a learner assignment, plus:
- `model_id` and `method`
- `confidence`
- `reason`
- `state` includes `proposed` and may become `accepted` only through an explicit
  learner action.

A proposal never silently affects learner analysis or saved fingering.

## Hand provenance

- `learner`: entered or corrected by the learner.
- `source_convention`: imported from source notation or a documented convention.
- `staff_default`: inferred from staff number (staff 1 -> right, staff 2 -> left).
- `unresolved`: no reliable hand label.

Staff-based assignment is a low-friction default only. Cross-staff or
redistributed passages may require note-level correction. Analysis that depends
on hand must expose which provenance it used and abstain from hand-specific
conclusions when ownership is unresolved.

## Alternate and substitution fingerings

- Alternate marks use `alternate=true`.
- Substitution marks use `substitution=true`.
- Multiple marks on one written note are separate records.
- A substitution on a tied note attaches to that written note, not to the whole
  tie chain.
- Alternate/substitution records remain alternatives; they are not flattened into
  one finger number.

## Tied notes

- `LogicalNoteIR.source_note_ids` preserves the ordered written-note chain.
- Source fingering marks stay on `WrittenNoteIR` identities.
- A later written note in a tie chain may carry a substitution or alternate mark.
- Fingering analysis must not claim a tie chain has one finger unless every
  written note in the chain agrees and that agreement is reported as evidence.

## Stale score revisions

- Every learner assignment and proposal is bound to `piece_id` and
  `score_revision`.
- A different score revision makes the record stale.
- Stale records are reported, not silently remapped by measure number or pitch.
- Recovery is explicit remapping or re-entry by the learner.

## Fact, default, proposal, interpretation

- Fact: printed fingering text and attributes from source MusicXML/MXL.
- Default: staff-based hand assignment.
- Proposal: model or heuristic fingering/hand suggestion awaiting acceptance.
- Interpretation: derived measurements and named candidates such as thumb-pass,
  hand-register crossover, or reposition candidates. These are not facts about
  physical motion and must carry reason, confidence, caveat, and exact note IDs.

## F0 synthetic fixtures

All fixtures are self-authored and contain no restricted scores. They live under
`tests/fixtures/` and have matching `.musicxml` and `.mxl` forms.

Expected identities and marks:

### `fingering_simple_scale`
- Written note IDs: `n1`, `n2`, `n3`, `n4`, `n5`
- Pitches: C4, D4, E4, F4, G4
- Printed fingers: n1=1, n2=2, n3=3, n4=4, n5=5
- Hand ambiguity: none beyond the staff-based default; all notes are on staff 1,
  so hand is right by default.

### `fingering_tie_substitution`
- Written note IDs: `n1`, `n2`
- Logical note: `n1` with `source_note_ids=("n1", "n2")`
- Printed fingers: n1=1; n2=2 with `substitution=yes`
- Hand ambiguity: staff-based default right hand; the substitution occurs on the
  second written note of the tied chain.

### `fingering_chord_individual`
- Written note IDs: `n1`, `n2`, `n3`
- Pitches: C4, E4, G4 simultaneous
- Printed fingers: n1=1, n2=3, n3=5
- Hand ambiguity: staff-based default right hand; chord tones are assigned
  individually rather than as one chord fingering.

### `fingering_cross_staff`
- Written note IDs: `n1`, `n2`, `n3`, `n4`
- Pitches: G5, E5 on staff 1; C3, G3 on staff 2
- Printed fingers: n1=1, n2=2, n3=5, n4=4
- Hand ambiguity: staff 2 notes default to left hand, but this fixture documents
  that staff alone may not identify the performing hand in redistributed or
  cross-staff passages. No learner correction is present.

### `fingering_alternate`
- Written note ID: `n1`
- Printed fingers: primary `3`; alternate `4` with `alternate=yes`
- Hand ambiguity: staff-based default right hand; the two marks are alternatives,
  not a single value.

### `fingering_malformed`
- Written note IDs: `n1`, `n2`, `n3`, `n4`
- Printed finger text: `x`, `T`, `1-2`, `0`
- Hand ambiguity: all notes are on staff 2, so the staff-based default is left
  hand; the unusual text requires diagnostics rather than silent normalization.
