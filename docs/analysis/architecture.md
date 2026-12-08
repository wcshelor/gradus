# Difficulty analysis architecture

Runtime dependency direction:

    io → normalize/ScoreIR → features → difficulty_analysis → output/CLI
                         ↘ temporal regions and selection ↗
                         ↘ pedagogy/practice payload ↗

| Owner | Responsibility |
| --- | --- |
| io, normalize | Canonical raw MusicXML/MXL parsing and score facts |
| evidence (`gradus.evidence`) | Shared written↔logical index, selection modes, and interval helpers; depends only on `normalize` |
| features | Existing extractor modules and raw FeatureRecord values |
| features/registry.py | Reviewed overview factor metadata and selection |
| aggregation | Existing piece/measure raw summaries |
| temporal/windows.py | Sole implementation of measure and beat regions |
| temporal/selection.py | Non-mutating exact selection (default attack; active/carried opt-in) for analysis |
| temporal/transform.py | Sole normalization and smoothing config/value implementation |
| difficulty_analysis/dynamics | Promoted profile, peak, contribution and legacy consensus algorithms |
| difficulty_analysis/aspects.py | Primary `difficulty_aspects.v1` grouping over the canonical 9-aspect taxonomy |
| difficulty_analysis/front_graph_taxonomy.py | 6-dimension learner-facing graph presentation layer over score-derived feature traces |
| difficulty_analysis/sections.py | Consolidated candidate sections |
| difficulty_analysis/overview.py | Versioned public overview and hand views |
| difficulty_analysis/events | Post-processing difficulty-events subdivision (metric-driven first, selective note inspection second; does not change scores) |
| pedagogy | Gradus practice payloads: hotspots, cards, logs, drills, feedback, and recommendations over score-derived evidence |
| pipeline.py | Load once, extract once, apply requested profiles (opt-in `explain_events` enriches overview with events) |
| output | Serialization, readable reports and HTML timelines |
| experiments | Experiment configs, dataset loops, sweeps and comparisons |

Compatibility paths analysis/windows.py and harness difficulty_dynamics
core/models/exports delegate to these owners. They contain no duplicate
algorithms. The normal overview does not import any tests or harness modules.
Legacy comparison code remains in its existing location to preserve imports;
it is reached only through explicit legacy profiles and comparison workflows.

No code moves into research/shared. The 9-aspect difficulty taxonomy is the
canonical conceptual vocabulary for score-derived demand. `difficulty_aspects`
is the first default analysis profile and exposes all 9 buckets as descriptive
traces. `difficulty_overview` is deprecated/legacy: retained only for explicit compatibility, research, and reproducibility requests; normal analysis uses `difficulty_aspects` with its six-dimension front-facing graph taxonomy.
`front_graph_taxonomy` maps raw feature traces into the 6 learner-facing chart
dimensions used by the David demo (`finger_dexterity`,
`hand_movement_position`, `layers_coordination`, `rhythm_timing`,
`expression_sound_control`, `notation_reading`) while preserving 9-aspect
provenance for explanations and caveats. The Gradus practice payload should
consume the 9-aspect concepts for evidence/provenance and use learner-visible
graph vocabulary for compact charts or recommendations without claiming
validated learner outcomes.

Passage practice may later consume the public JSON or ScoreRegion contract, but
difficulty analysis does not depend on passage_practice.

Score understanding's local broken-chord detector requires four successive
single-note attacks in one candidate stream and an exact pitch-class collection
of at least three chord members forming a conventional triad or seventh chord.
The contour must sweep in one direction or return to an existing chord member.
An interval run alone, including successive thirds and fourths, is insufficient;
the old interval-only `heuristic_only_no_harmony` fallback is removed. The
object retains the constituent event IDs, timing, chord-tone hypothesis and
confidence for inspection. Pitch-class membership is a conservative local
hypothesis, not an inferred key, harmony function, fingering, or accompaniment
role. Distinguishing arpeggiated accompaniment from a generic broken-chord
figure remains a separate role-evidence decision.

## Recurring sonorities: evidence, not object identity

Recurrence is a relation between occurrences, not a kind of musical object.
`repeated_chord_accompaniment` is retained by the detector as internal evidence
only: it keeps exact source-event IDs, timing, confidence, the pitch set and the
`accompaniment_role_unresolved` caveat. The detector groups matching pitch sets
in one staff/voice across the whole score; it does not establish local
recurrence, a repeated rhythmic profile, or an accompaniment role. Objects
carrying an unresolved-role caveat are therefore excluded from learner-facing
practice ideas and bubbles by `practice_ideas._is_supported_idea`, and no
learner-facing "Repeating chord pattern" label is emitted.

A practice idea is named by its role or shape (for example "Arpeggiated
accompaniment"). Recurrence is appended only as a modifier — for example
`recurring ×3 (m. 27)` — when distinct instances with the same catalog id and
hand are present in the presented object set.

Distinct instances of one figure share a single idea and one color when the
detector supplies matching shape evidence (`interval_pattern`,
`pattern_descriptors` or `span`) with the same catalog id and hand. The idea
keeps each instance's exact occurrence ID, event IDs and measures in
`instances`, and unions event IDs for notation highlighting. Without shape
evidence, ideas still group only by exact event membership. A component such as
`wide_broken_chord` whose notes are a strict subset of a different part's notes
is dropped from the presentation so the part's role label remains the head noun.
Enabling a resolved
repeated-chord idea in future would require bounded local recurrence in one
stream, a genuinely repeated rhythmic profile, a resolved musical role, and at
least three chord members so that two-note dyads do not qualify. None of those
conditions is currently enabled.
