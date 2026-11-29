# Fingering-aware score support: implementation plan

**Status:** proposed future implementation lane; not part of the current demo
acceptance gate. Implement one phase at a time after the demo priorities or
when this lane is explicitly selected.

**Related:** [assistant implementation status](../assistant_implementation_status.md),
[current score understanding](current_practice_chunking.md),
[MusicalObject notation](object_notation.md),
[repository ownership](../repository_structure.md).

## Goal

Let a learner inspect, enter, and revise their own piano fingering for a
selected score section. Preserve existing score-printed fingerings, use explicit
finger and hand assignments for transparent analysis, and let those findings
suggest smaller practice selections inside a larger musical object. Explore AI
fingering suggestions only after this evidence path works and can be evaluated.

The feature is optional. A learner who never enters fingering must retain the
current analysis and practice flow.

## Core distinctions

| Record | What it means | Source of truth |
| --- | --- | --- |
| Printed fingering | A marking found in the source MusicXML/MXL | Source note and source document revision |
| Learner fingering | The learner's chosen finger and hand for a note | Learner-owned annotation bound to piece and score revision |
| Suggested fingering | A proposal from a model or other recommendation method | Proposal with provenance; never silently treated as accepted |
| Fingering observation | A measurable pattern in an explicit assignment, such as a finger transition | Derived, revision-bound analysis with exact note evidence |
| Crossing/relocation candidate | An interpretation supported by score and fingering patterns | Heuristic result with reason, confidence, and caveat |
| Practice subdivision | A selectable note set inside a larger musical object | PracticeUnit selection linked to its source occurrence and transition evidence |
| Learner report | What the learner says feels weak, awkward, or difficult | Optional self-report, separate from score measurements |

Do not merge these sources into one fingering field or turn a candidate into a
fact about physical motion. In particular, finger numbers alone do not identify
left versus right hand.

## Product flow

1. The learner selects a section and chooses **Enter fingering**.
2. A popup shows the whole selected score section. One notehead is highlighted;
   the rest of its chord/onset remains visible for context.
3. The learner enters finger 1–5. Gradus places the number above or below that
   note and advances to the next unassigned note. The learner can go back, skip,
   undo, select a note directly, or finish with notes unassigned.
4. Chord tones are assigned individually in a stable order, initially low to
   high within each hand/onset. The popup keeps the full chord visible and
   indicates which tone is active. A later shortcut may accept a sequence of
   digits for a chord, but the note-by-note path remains available.
5. Hand assignment is shown separately and can be changed per note. A staff-
   based right/left guess may prefill it, but cross-staff redistribution must be
   editable.
6. The learner saves. Fingering-aware analysis then displays movement and
   crossing candidates and can offer suggested subsections within relevant
   musical objects.
7. Any automatic fingering suggestion appears as an editable proposal. The
   learner can accept, revise, or dismiss it; unaccepted suggestions do not
   affect learner analysis or saved fingering.

### Input modes

- **Direct entry:** number-row/numpad 1–5 plus visible buttons. This is the
  required first mode and should work without special hardware.
- **Mapped controller entry:** optionally map five keyboard/controller inputs
  to finger numbers. Provide visible mapping and calibration. Standard MIDI
  piano note messages carry note number and velocity, not finger identity;
  playing the score note on a normal MIDI keyboard cannot by itself tell Gradus
  which finger played it. Do not advertise that as automatic finger detection.

## Data and analysis boundaries

### Source fingering import

- Parse MusicXML `<notations><technical><fingering>` on each written note,
  including multiple markings, `alternate`, and `substitution` metadata.
- Preserve the original text and relevant notation attributes. Do not assume
  every value is a standard 1–5 piano finger; keep unusual values and emit a
  diagnostic instead of discarding them.
- Attach imported markings to `WrittenNoteIR.note_id` / original note identity.
  Do not flatten a tied chain into one assignment: a later written note may
  carry a substitution.
- Preserve all source fingering marks even when they are not printed in the
  rendered score. Keep imported data separate from learner edits.
- Verify `.mxl` uses the same parsed XML pathway and provenance as `.musicxml`.

### Learner annotation contract

Use a structured learner annotation store rather than packing note edits into
free-text learner memory or mutating the source `ScoreIR`. At minimum, each
assignment or proposal must resolve to:

- piece identity and exact `score_revision`;
- source note ID and current semantic event ID when available;
- hand (`left`, `right`, or unresolved) and finger number (`1`–`5` for a
  confirmed piano assignment);
- origin (`source`, `learner`, or `model`), state (e.g. proposed/accepted), and
  creation/update provenance;
- optional alternate/substitution relation and user-visible note.

The store must allow more than one proposed or alternate assignment per note,
while exposing one active learner choice at a time. Writes are learner-scoped,
revision-bound, reversible, and deletable. If a score changes, report the
annotation as stale and require explicit remapping or re-entry; never silently
attach it to a different note because measure labels happen to match.

Imported fingering belongs to score normalization. Learner edits and model
proposals belong in separate annotation/proposal records. A derived notation
preview may combine these layers for display, but must not overwrite the source
MusicXML/MXL file.

### Hand ownership

The current parser assigns staff 1 to right hand and staff 2 to left hand. Keep
that as a low-friction default only. The fingering editor must allow note-level
hand correction, since staff does not reliably encode the performing hand in
cross-staff or redistributed passages. Analysis that depends on a hand label
must expose whether it came from a learner, source convention, or staff-based
default. Abstain from hand-specific conclusions when ownership is unresolved.

### Deterministic analysis outputs

Start with event-level measurements, then create separately named
interpretations. Each output keeps exact ordered note/event IDs, score revision,
fingering annotation revision, hand-assignment provenance, reason, and
uncertainty.

Candidate measurements:

- per-hand pitch interval and finger-number transition between successive
  attacks;
- inter-onset time, note duration/overlap, and repeated-finger use;
- large pitch relocation relative to available time, paired with the chosen
  finger transition;
- finger use counts and rapid/repeated use in context (melodic note, chord tone,
  held note, repeated note, detected musical-object role);
- chord pitch span and assigned hand/finger distribution;
- consistency or change in fingering across repeated/similar passages;
- explicit substitutions and alternate assignments on tied/sustained notes.

Candidate interpretations:

- **Thumb-pass candidate:** a same-hand pitch/finger sequence is consistent
  with a thumb passing under/over other fingers, interpreted with hand,
  direction, timing, phrase, and adjacent notes. A finger change alone is not
  sufficient.
- **Hand-register crossover candidate:** explicitly assigned hand streams
  cross or overlap in register during temporally overlapping notes. Report the
  register/time evidence; do not claim a physical trajectory from pitch order
  alone.
- **Reposition candidate:** a large same-hand pitch move occurs in a short
  interval, with the chosen fingers indicating a likely new position. This is
  a score/fingering pattern, not measured hand travel.
- **Finger-demand summary:** describe concentration of fast or repeated work on
  particular fingers (including 4 and 5) without claiming anatomical weakness.
  A learner statement such as “my fourth finger feels weak here” remains a
  separate self-report that may contextualize the observation.

Do not create a global fingering difficulty score in the first implementation.
Do not infer personal hand size, actual comfort, biomechanics, or performance
quality from score and fingering alone.

## Fingering-informed practice subdivisions

Keep the parent `MusicalObject` as the musical identity (for example, the whole
arpeggio run). Fingering can propose boundaries inside it at meaningful
transitions, such as a large same-hand relocation, thumb-pass candidate,
hand-register crossover, or a clear change in fingering position/pattern.
Ordinary finger changes are not boundaries by themselves.

Represent a transition as an **anchor** between exact note events, with
transition type, evidence, confidence, hand and annotation provenance. Derive
one or more selectable `PracticeUnit`s from each accepted anchor and link them
to the parent `source_occurrence_id`. Preserve the larger MusicalObject and
existing units; fingering must not rewrite the score-derived semantic bundle.

Subunits should overlap around the transition. Include enough lead-in to prepare
the move and enough continuation to practise its landing. A boundary placed
exactly between two notes may remove the movement being practised. Multiple
nearby anchors should be grouped with a documented maximum span/count so the
passage does not fragment endlessly. The learner can select, merge, split, or
adjust proposed units. Manual boundaries remain distinguishable from
detector-suggested boundaries.

In the GUI, display the parent object and its proposed subdivisions together.
Selecting a subunit highlights its exact notes in the full excerpt, displays
why the boundary was proposed, and passes the selected notes plus parent object
and fingering evidence to exercise generation and the teacher. Keep object
identity, practice selection, and learner annotation as separate layers.

## Phased implementation plan

Each phase is a separate agent task. Before starting a phase, inspect the
current working tree and relevant code; preserve unrelated edits. Do not commit
unless requested. Update this plan and `assistant_implementation_status.md`
with actual work and verification. Do not implement future phases opportunistically.

### Phase F0 — Contract and fixture design

**Scope:** settle the structured record shape and create synthetic score cases;
no GUI or recommendation work.

1. Inspect `WrittenNoteIR`, tie collapse, `ScoreEvent.source_note_ids`, score
   revision hashing, `LearnerStore`, notation rendering, and current
   `PracticeUnit` construction.
2. Write a concise contract for source marks vs learner assignments vs model
   proposals, including hand provenance, stale-score behavior, alternatives,
   and tied-note substitutions.
3. Add small self-authored fixtures covering: a simple scale with printed
   fingerings, a fingering substitution on a tie, a simultaneous chord with
   individual note fingerings, cross-staff notes, an alternate fingering, and
   malformed/unusual finger text.
4. Record expected note IDs, finger marks, and hand ambiguity for each fixture.

**Acceptance:** the contract states what is fact, default, proposal, and
interpretation; fixtures are synthetic and provenance-safe; no restricted
scores are added.

**F0 status (2026-11-22): complete.** Contract: `docs/analysis/fingering_contract.md`.
Fixtures: `tests/fixtures/fingering_{simple_scale,tie_substitution,chord_individual,cross_staff,alternate,malformed}.{musicxml,mxl}`.
Verification: `tests/unit/test_fingering_fixtures.py` (5 passed) plus `git diff --check`.
F0 does not parse fingering, add learner storage, analysis, popup, or
recommendations; those remain F1-F7.

### Phase F1 — MusicXML/MXL source fingering preservation

**Scope:** normalization and round-trip/serialization compatibility only.

1. Add a typed, serializable note-level source fingering representation to
   `WrittenNoteIR`; preserve multiple marks and relevant attributes.
2. Parse markings from namespaced or unnamespaced MusicXML. Keep text values
   verbatim; issue diagnostics for values that cannot be interpreted as piano
   fingers without dropping them.
3. Preserve written-note identity across tie collapse and map marks to semantic
   events through source note IDs. Do not claim a tie-chain has one finger.
4. Confirm revision hashing changes when source fingering changes, or document
   and test a separate notation revision if the current hash intentionally omits
   it.
5. Round-trip new fields through every relevant serialization path with old
   payloads still readable.

**Acceptance:** `.musicxml` and `.mxl` synthetic fixtures produce identical
fingering facts; multiple/alternate/substitution marks survive; tied notes
retain per-written-note marks; malformed values create diagnostics; existing
scores without fingerings are unchanged.

**F1 status (2026-11-22): complete.** Added `SourceFingeringIR` and
`WrittenNoteIR.source_fingerings`; parser handles namespaced/unnamespaced
MusicXML, preserves verbatim text, diagnostics for uninterpretable values;
revision hash changes with fingering; tie identity preserved via
`source_note_ids`. Verification: `tests/unit/test_fingering_source_import.py`
(8 passed) and `tests/unit/test_fingering_fixtures.py` (5 passed).

### Phase F2 — Learner annotation persistence and service boundary

**Scope:** structured edit records and API; no score popup yet.

1. Add a separate revision-bound fingering annotation store following existing
   learner-store ownership and permission conventions. Do not put assignments
   in generic free-text `LearnerStore` records.
2. Implement list, create/update, delete, accept-proposal, and undo/revert
   operations, validated against current piece revision and source note IDs.
3. Preserve multiple alternates/proposals while defining one active learner
   assignment per note/hand context.
4. Return stale-revision and unknown-note errors explicitly; do not silently
   remap by printed measure number or pitch alone.
5. Keep hand origin/provenance and learner identity on every record.

**Acceptance:** persistence tests cover isolation between learners, note-level
identity, edits/deletion/undo, idempotent saves, alternatives, stale revisions,
and no cross-revision leakage. Source score and `SemanticBundle` remain
unchanged after edits.

**F2 status (2026-11-22): complete.** Added `FingeringStore` (alias
`FingeringAnnotationStore`) in `src/gradus/learner_context/fingering_store.py`
with SQLite persistence, validation, idempotency, soft delete, history-based
undo, accept-proposal, stale/unknown-note errors, and hand provenance. Tests:
`tests/unit/test_fingering_annotations.py` (13 passed).

### Phase F3 — Enter-fingering popup

**Scope:** optional manual entry on the selected dashboard excerpt.

1. Add **Enter fingering** to the selected-section GUI. Open a modal/popup with
   the complete excerpt and current note active.
2. Provide direct 1–5 keyboard and visible-button input; implement Back, Skip,
   Undo, click-to-select-note, Save/Finish, and clear progress state.
3. Keep simultaneous chord tones visible, highlight one active notehead, and
   advance chord tones in the documented stable order.
4. Display entered numbers above/below the appropriate notehead. Preserve
   imported marks and clearly distinguish imported, learner-entered, and
   proposed numbers.
5. Show a correctable hand label per note; staff-based defaults must be
   identifiable as defaults.
6. Add mapped five-key/controller input only if it can be implemented without
   confusing standard MIDI pitch entry with finger identity. It is optional to
   F3 and cannot block direct entry.
7. Save and reload edits against the piece/score revision; let the learner
   remove their own annotations.

**Acceptance:** keyboard-only entry works with no special hardware; notes,
chords, skipped notes, correction, save/reopen, stale score state, and source vs
learner visual distinction are covered by UI/service tests. Add a focused manual
browser checklist if browser E2E is unavailable.

**F3 status (2026-11-22): service layer complete.** Added
`src/gradus/fingering/entry.py` with `FingeringEntrySession`,
`build_fingering_slots`, chord ordering, keyboard/digit entry, back/skip/select/
undo/clear/finish, save/reload, and stale-revision handling. Manual browser
checklist: `docs/analysis/fingering_f3_browser_checklist.md`. Tests:
`tests/unit/test_fingering_entry.py` (10 passed). Full modal rendering in the
dashboard remains a follow-up if browser E2E is added.

### Phase F4 — Deterministic fingering-aware descriptors and candidates

**Scope:** reusable analysis in `src/gradus/`; no recommendations or composite
difficulty score.

1. Build hand-specific streams only from resolved hand assignments. Preserve
   uncertainty and avoid silently treating staff defaults as learner-confirmed.
2. Emit named transition records with exact source events, pitch interval,
   finger change, timing/overlap, and annotation revision.
3. Add the descriptors and candidates specified above: finger transitions,
   repeated-finger patterns, relocation candidates, thumb-pass candidates,
   hand-register crossover candidates, chord fingering summaries, finger-use
   summaries, repeated-passage comparison, and substitutions.
4. Every candidate must include a human-readable reason and caveat. Keep
   measured intervals separate from the candidate interpretation.
5. Add analysis views/API output without modifying existing difficulty traces
   or score-only MusicalObjects. Make empty, partial, unresolved-hand, and
   missing-fingering states explicit.

**Acceptance:** synthetic unit tests exercise each rule and counterexample;
no fingering yields the existing output; unresolved hands suppress hand-specific
claims; the same annotations and score revision produce deterministic outputs;
all claims resolve to source note/event IDs.

**F4 status (2026-11-22): complete.** Added `src/gradus/fingering/analysis.py`
with `analyze_fingering`, transitions, candidates (relocation, thumb-pass,
hand-register crossover), chord summaries, finger-use summaries, repeated-finger
patterns, substitutions, and explicit states. Tests:
`tests/unit/test_fingering_analysis.py` (12 passed).

### Phase F5 — Fingering-informed practice subdivisions

**Scope:** derive optional PracticeUnits inside existing objects.

1. Detect transition anchors from F4 evidence and bind each to its parent
   `MusicalObject.occurrence_id`.
2. Generate subunits with explicit primary/context event IDs, boundary reason,
   confidence, and fingering provenance. Use overlap around the transition for
   approach and landing context.
3. Add bounded grouping rules for nearby anchors. State max count/span and
   retain separate anchors so grouping is reversible and inspectable.
4. Do not make a strict partition and do not split on every digit change.
   Preserve parent object and existing score-derived units.
5. Make proposed subunits user-adjustable: accept, dismiss, merge, split, and
   adjust endpoints within the selected parent material. Record manual changes
   separately from detector output.

**Acceptance:** an arpeggio test case yields the expected parent and meaningful
subunits around reposition/crossing candidates; neighboring subunits overlap
where needed; dense anchors do not fragment without limit; each subunit
highlights the exact notes and links to its parent; manual edits survive reload.

**F5 status (2026-11-22): service hardening complete; acceptance partial.**
`src/gradus/fingering/subdivisions.py` now groups anchors using event proximity
and a maximum group size, bounds generated practice membership to the chosen
parent's constituent events, and validates manual event IDs/order/parent scope.
Focused regression tests cover these cases. Manual state still has no persistence
or reload path; accept/dismiss/merge/split lifecycle and rendered highlighting
remain unimplemented, so the full F5 acceptance gate is open.

### Phase F6 — Practice/teacher integration and evaluation

**Scope:** use accepted user-specific evidence in explanations and practice
proposals.

1. Pass only selected subunit evidence and accepted learner assignments into
   the practice/teacher context; do not pass dismissed model proposals as facts.
2. Let exercise generation target the transition (preparation, crossing or
   relocation, landing, then source run) while retaining score evidence.
3. Keep teacher language conditional: explain what the chosen fingering does
   on the page and ask the learner whether it feels useful; do not claim to
   observe physical execution.
4. Evaluate on synthetic cases first, then a small consented pianist/teacher
   review with more than one acceptable fingering where possible. Track
   boundary usefulness, false crossing flags, correction effort, and whether
   learners understand the proposed subdivisions.

**Acceptance:** assistant output identifies whether a fact came from the score,
learner, or detector; selected subunit and source events remain synchronized;
user feedback can reject or revise the segmentation; evaluation notes limits
and disagreement instead of forcing one “correct” fingering.

**F6 status (2026-11-22): service hardening complete; acceptance partial.**
`src/gradus/fingering/integration.py` filters assignments to accepted/current
revision and links exercise steps to event IDs. The context drops raw detector
candidates. This is a safer service boundary, but UI feedback/revision and the
synthetic plus consented human evaluation remain open.

### Phase F7 — Optional fingering recommendation research

**Scope:** separate experiment after F1–F6; never block manual entry or analysis.

1. Compare a transparent rule-based baseline with suitable sequential or
   structured prediction methods using a properly licensed, provenance-tracked
   dataset.
2. Evaluate against multiple expert annotations where available. Do not score
   only exact digit agreement when different choices are acceptable.
3. Separate recommendation likelihood from ergonomic claims. Personalization
   must be optional, inspectable, and based only on learner data they allow.
4. Show suggestions as proposals with confidence/reason and accept/edit/dismiss
   controls. Measure correction rate, teacher/pianist acceptability, and
   downstream practice usefulness before broadening the feature.

**Acceptance:** a recommendation can never silently overwrite learner input;
the user can compare alternatives; the feature can be disabled; evaluation
includes disagreement and abstention behavior. No fine-tuning or use of
restricted learner data without a separate authorization and data plan.

**F7 status (2026-11-22): baseline scaffolding only; research acceptance open.**
`src/gradus/fingering/recommendations.py` emits disabled-by-flag proposal
records and scopes protection against existing assignments to user/piece/revision
(legacy incomplete records are conservatively treated as matching). Comparison
reports exact overlap and abstentions, but does not establish recommendation
quality, multiple acceptable answers, or user-facing accept/edit/dismiss. Dataset
and evaluation gates remain open; full model training remains unauthorized.

## Verification expectations

For each phase, use focused pytest paths added by that phase, plus relevant
normalization, serialization, score-understanding, and GUI tests. Run
`git diff --check`. Do not run the full corpus or change snapshot expectations
without explaining why. Keep synthetic fixtures under `tests/fixtures/`; keep
manual render/review output under `artifacts/`. At completion, report exact
commands/results, known limitations, and the next unblocked phase.

## Agent handoff prompt

> Implement only Phase F[n] from
> `docs/analysis/fingering_support_implementation_plan.md`. First inspect the
> current working tree and the phase's listed modules; preserve all unrelated
> edits. Follow the phase's scope and acceptance gate exactly. Keep source
> fingering, learner assignments, model proposals, derived observations, and
> learner reports separate. Preserve note/event identity, exact timing,
> revision binding, hand provenance, uncertainty, and existing Gradus
> architecture. Add the focused tests and docs required by that phase. Do not
> implement later phases, change unrelated behavior, alter expected outputs to
> hide failures, or commit. At the end, report changed files, exact verification
> commands/results, limitations, and the next unblocked phase.
