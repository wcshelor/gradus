---
taskbox_packet: 1
kind: task-bundle
packet_id: fbff1802-9bed-45d0-8c09-9456f8023876
created_at: 2026-11-24T14:50:51+01:00
---

# Gradus practice-object precision and note-level evidence

This packet records the agreed follow-up work from review of the live Practice
Object bubble view. It is intentionally limited to diagnosis-backed UI and
detector corrections; it does not change browser, launcher, or unrelated
analysis behavior.

The reviewed passage exposed four concrete problems. Hovering a bubble gives the
bubble a useful small lift, but the score overlay is a hand-wide rectangle around
the whole passage rather than evidence for the selected notes. The current live
bubble view ignores the idea's event IDs and assigns a generic 96%-wide region
to every right- or left-hand item, so it cannot show a small box around the
relevant noteheads. The notation is not yet recolored note-by-note; any new
hover effect must be based on real event-to-SVG geometry, with compact boxes as
the minimum behavior and a subtle coordinated note lift only if it can remain
stable.

The labels in the example also revealed over-broad pattern semantics. A
"Repeating chord pattern" was surfaced even though the system only establishes
that an identical pitch set appears at least twice somewhere in a stream; it
does not establish local recurrence, repeated rhythm, or accompaniment role.
The detector already calls that role unresolved, but the presentation layer
still promotes it. A supposed "Arpeggiated accompaniment" had no arpeggiated
accompaniment in the passage (and no corresponding purple notes): current code
turns every arpeggio gesture into both broken-chord and arpeggiated-accompaniment
objects. That gesture can itself be triggered merely by three consecutive
melodic thirds or fourths. Likewise, the right-hand material called a broken
chord is better understood as an intervallic melody unless there is evidence of
deliberate traversal of a stable harmony.

The correction policy is conservative: preserve source event identity, timing,
uncertainty, and evidence; do not infer fingerings or physical motion. The
detector layer remains independent of practice-advice generation. Existing
synthetic positive tests are not enough: the regression work must capture the
negative cases above, particularly non-local repeated chords and melodic thirds
or fourths that are not broken chords.

```taskbox-data
projects:
  - project_id: gradus
    tasks:
      - task_id: gradus-note-level-bubble-hover-evidence
        title: Highlight bubble evidence at note level
        status: ready
        outcome: >-
          Replace the live Practice Object view's generic hand-wide overlay with
          compact hover highlights derived from each bubble idea's actual event
          IDs and the rendered notation geometry. When a user hovers a bubble,
          only its relevant notes receive tight boxes; the existing small bubble
          lift remains. A subtle note lift may be added only if it is stable and
          does not move or obscure unrelated notation. This addresses the
          current behavior in which every live right- or left-hand bubble draws
          an approximately 96%-wide rectangle around the entire passage.
        acceptance_criteria:
          - Hovering a live bubble highlights only notation corresponding to its linked event IDs, not the full staff or full passage.
          - The implementation preserves a stable mapping from bubble idea event IDs to rendered notation elements and handles an empty or unavailable mapping without drawing a misleading broad region.
          - Clicking, multi-selection, connectors, and the reviewed hand-authored OK00181 mock continue to work.
          - Automated coverage verifies that regions are derived from event-level evidence rather than only the hand field.
          - Relevant UI behavior and any rendering limitations are documented in the existing assistant-demo documentation.
        depends_on: []
        likely_paths:
          - src/gradus/app/assistant_server.py
          - src/gradus/assistant/practice_ideas.py
          - docs/assistant_implementation_status.md
        decisions_needed: []

      - task_id: gradus-repeated-chord-meaning-and-gating
        title: Define and gate repeating chord patterns
        status: needs-user
        outcome: >-
          Replace the current learner-facing use of "Repeating chord pattern"
          with a semantically defensible policy. The immediate non-negotiable
          outcome is that a repeated chord whose role remains unresolved is not
          promoted as a Practice Object bubble. The detector may retain such
          occurrences as internal evidence. A future learner-facing repeated
          chord label must require local recurrence in one stream, a genuinely
          repeated rhythmic profile, and a resolved musical role rather than
          merely the same pitch set appearing twice at distant locations.
        acceptance_criteria:
          - An object carrying unresolved accompaniment role is excluded from learner-facing practice ideas and bubbles.
          - The resulting detector/presentation behavior preserves source-event evidence and makes its confidence and caveats available for debugging.
          - Tests distinguish a local repeated chordal pattern from identical chord sonorities occurring only at unrelated, distant score locations.
          - The chosen musical definition and display policy are documented before a learner-facing repeated-chord label is enabled.
        depends_on: []
        likely_paths:
          - src/gradus/score_understanding/musical_objects.py
          - src/gradus/assistant/practice_ideas.py
          - tests/unit/test_pattern_false_positives.py
          - tests/unit/test_practice_ideas.py
          - docs/analysis/architecture.md
        decisions_needed:
          - Decide whether a resolved repeating chord pattern should ever be a top-level learner-facing Practice Object, or remain supporting texture evidence only.
          - Decide the intended minimum local repetition span and the definition of rhythmic equivalence for this category.

      - task_id: gradus-broken-chord-versus-intervallic-melody
        title: Distinguish broken chords from intervallic melody
        status: ready
        outcome: >-
          Tighten broken-chord detection so that a right-hand melodic line made
          of thirds, fourths, or other skips remains an intervallic melody
          unless there is evidence that the notes deliberately traverse a
          stable local harmony. In particular, remove the current fallback in
          which any run of three intervals between three and seven semitones is
          emitted as broken-chord accompaniment despite its
          heuristic_only_no_harmony caveat. A valid broken-chord object must
          retain evidence of at least three distinct chord-member pitches and a
          coherent local harmonic/contour pattern.
        acceptance_criteria:
          - A melodic stream containing three consecutive thirds or fourths without stable chord-membership evidence is not emitted or surfaced as broken-chord accompaniment.
          - The same material can still be represented as intervallic melody when its melodic evidence supports that category.
          - A genuine local broken-chord figure with stable chord-member evidence remains detectable with exact constituent event IDs and timing.
          - Tests cover both the false-positive intervallic-melody case and a positive broken-chord case.
          - Any shared harmonic-evidence rule is documented without inferring unnotated fingering or physical motion.
        depends_on: []
        likely_paths:
          - src/gradus/score_understanding/gestures.py
          - src/gradus/score_understanding/musical_objects.py
          - src/gradus/score_understanding/semantic_policy.py
          - tests/unit/test_semantic_policy.py
          - tests/unit/test_pattern_false_positives.py
          - docs/analysis/architecture.md
        decisions_needed: []

      - task_id: gradus-arpeggiated-accompaniment-role-evidence
        title: Require accompaniment evidence for arpeggiation
        status: ready
        outcome: >-
          Separate genuinely arpeggiated accompaniment from generic broken
          chord material. Do not automatically duplicate every arpeggio gesture
          as both broken-chord accompaniment and arpeggiated accompaniment.
          Emit the latter only when a harmonically supported broken-chord figure
          also has an independent supporting role, such as against a simultaneous
          melody or sustained upper line. The reviewed passage's claimed
          "Arpeggiated accompaniment," which has no such material and no purple
          evidence notes, must no longer be produced.
        acceptance_criteria:
          - A generic arpeggio gesture does not automatically create both broken-chord and arpeggiated-accompaniment objects.
          - Arpeggiated accompaniment requires stable local chord-membership evidence plus independent melody/supporting-texture evidence.
          - A melody composed of thirds or fourths without an accompaniment role is not labeled arpeggiated accompaniment.
          - Positive and negative tests retain exact event membership, occurrence identity, confidence, and caveats.
          - The practice-idea selector surfaces the label only when the stricter evidence is satisfied.
        depends_on:
          - gradus-broken-chord-versus-intervallic-melody
        likely_paths:
          - src/gradus/score_understanding/gestures.py
          - src/gradus/score_understanding/musical_objects.py
          - src/gradus/assistant/practice_ideas.py
          - tests/unit/test_semantic_policy.py
          - tests/unit/test_practice_ideas.py
          - docs/analysis/architecture.md
        decisions_needed: []

      - task_id: gradus-practice-object-false-positive-regressions
        title: Add reviewed-passage regression coverage
        status: ready
        outcome: >-
          Turn this review into durable tests and diagnostic evidence. Build
          deterministic fixtures or event-level cases for: identical chord
          pitch sets at unrelated locations; a right-hand intervallic melody
          built from thirds/fourths that is not a broken chord; alleged
          arpeggiation with neither stable harmony nor accompaniment role; and
          a bubble whose event IDs must select only its own notation. The tests
          must protect the corrected behavior without requiring restricted
          source scores or relying on screenshot pixel positions.
        acceptance_criteria:
          - Regression tests fail under the previously observed broad-label behavior and pass under the intended behavior.
          - Tests verify both detector output and the learner-facing practice-idea/bubble gate where applicable.
          - At least one positive counterpart remains for each tightened detector so precision changes do not silently remove supported musical objects.
          - The relevant review evidence and test rationale are documented in existing project documentation.
          - The targeted test modules and the configured Gradus pytest check pass.
        depends_on:
          - gradus-note-level-bubble-hover-evidence
          - gradus-repeated-chord-meaning-and-gating
          - gradus-broken-chord-versus-intervallic-melody
          - gradus-arpeggiated-accompaniment-role-evidence
        likely_paths:
          - tests/unit/test_pattern_false_positives.py
          - tests/unit/test_practice_ideas.py
          - tests/unit/test_semantic_policy.py
          - tests/unit/test_assistant_final_correctness.py
          - docs/assistant_demo_passage_discussion.md
          - docs/assistant_implementation_status.md
        decisions_needed: []
```
