# Current Score Understanding

Status: current orientation for musical extraction, passages, practice units
and reference score reviews.

This document is the map to use when deciding which repository paths represent
the current score-understanding work and which paths are older demo or
learning-support history.

## Current Focus

The active semantic layer lives in:

```text
src/gradus/score_understanding/
```

The central builder is `build_semantic_bundle()`, which produces a
`SemanticBundle` containing score events, derived tokens, gestures, musical
objects (with unique `occurrence_id`), object components, musical passages,
and practice units. Fresh analysis constructs no `PracticeChunk`s.

In current Gradus vocabulary, "semantic layer" means this
MusicalObject/MusicalPassage/PracticeUnit pipeline. It semantically reads the
score and produces `MusicalObject` occurrence intermediates plus
`MusicalPassage` (broad coherent groupings) and `PracticeUnit` (small
repeatable selections) outputs. `PracticeChunk` is retired; see historical
note below and `archive/legacy_runtime/practice_chunks.py` historical source.

The bundle exposes `musical_passages` and `practice_units` as native outputs
built directly from events and object occurrences (occurrence-aware, span-based,
evidence-linked). See `src/gradus/score_understanding/practice_units.py`; review artifacts
now display passages/units directly, with `chunks.json` retained for historical
migration.

The current conceptual model is documented in:

```text
docs/analysis/practice_chunks.md
```

That model is:

```text
ScoreEvent (continuous onset/end, event_id, slur/phrase numbers preserved)
  -> DerivedToken / Gesture (evidence-linked)
  -> MusicalObject (occurrence_id + catalog category + category: part/component/texture/rhythmic_trait/expressive,
                   constituent_event_ids + context_event_ids separated, boundary_reason, separation_ambiguity,
                   related_occurrence_ids for textures)
  -> ObjectComponent (parent_occurrence_id)
  -> streams (hand, staff, voice) identified before role assignment

The same events and findings support:
  MusicalPassage (broad grouping, occurrence-aware, primary/context events, prefers constituent)
  PracticeUnit (repeatable selection; overlap and bridging allowed; retains size-policy, not musical boundary)
```

Evidence references resolve (event/token/gesture/occurrence ids); `constituent_event_ids` prints melodic sequences (`C4 → D4 → E♭4`, simultaneous `[C4+G4]`) preserving spelling/octave/repeated attacks/tie-collapsed identity, never pooled texture evidence; spans are continuous-time Fractions; barlines never constrain recognition; marking spans retain pairing numbers and continuation; every inferred boundary exposes `boundary_reason`; ambiguity is explicit; deprecated physical claims (`thumb_under`, `finger_substitution`) are suppressed; caveats and heuristic claims are preserved, not converted to score facts.

Fingering-aware import, learner annotations, candidate analysis, and
fingering-informed practice subdivisions are proposed future work, not current
runtime behavior. The separate
[implementation plan](fingering_support_implementation_plan.md) keeps the larger
score-derived object intact and proposes overlapping, learner-specific
PracticeUnits around meaningful fingered transitions. It does not reinstate
deprecated physical claims as score facts.

The current goal is not the old hotspot catalog demo. The goal is to create
musically coherent, evidence-backed `MusicalPassage` and `PracticeUnit`
outputs that a pianist could notice, isolate, subdivide, inspect, and
eventually practice.

## Current Clair De Lune Artifacts

The current Clair de Lune review artifacts are:

```text
artifacts/score_understanding/reviews/clair_de_lune_15_16/
artifacts/score_understanding/reviews/clair_de_lune_21_22/
artifacts/score_understanding/reviews/clair_de_lune_25_26/
artifacts/score_understanding/reviews/clair_de_lune_27_28/
artifacts/score_understanding/reviews/clair_de_lune_31_32/
artifacts/score_understanding/reviews/clair_de_lune_58_62/
```

Regeneration manifest and default span list (now six spans, including 21–22):

```text
scripts/clair_de_lune_review_manifest.json  # 15-16, 21-22, 25-26, 27-28, 31-32, 58-62
scripts/review_score_understanding.py  (CLAIR_DE_LUNE_REVIEW_SPANS)  # same six
experiments/score_understanding/review.py  # renders corrected parts overview at top of review.md
```

Regenerate all six via:

```bash
PYTHONPATH=./src python scripts/review_score_understanding.py --all-clair
# or via manifest:
PYTHONPATH=./src python scripts/review_score_understanding.py --manifest scripts/clair_de_lune_review_manifest.json
```

Review `review.md` top now shows distinct parts with `m./beat` start→end (actual vs clipped distinguished), melodic note names (`C4 → D4 → E♭4` with simultaneous `[C4+G4]` including octave partners `[F5+F6]`), a short role line (`Role: upper RH line; consistent octave doubling`), linked embedded inner voices beneath their main (`↳ Embedded inner voice …` with its own notes/location), chord arrivals beneath related parts, separate texture/expressive sections, and brief unresolved ambiguity notes. The assessed main melody is presented first regardless of raw attack count or catalog confidence. No pianist-approved interpretations are claimed beyond the supplied mm.15–16 relationship (upper RH + lower octave = primary, intervening `Bb` = inner). Regenerated via `streams.py` and `musical_objects.py` (no median-per-hand reduction, no fixed windows/caps, slur numbers preserved, stream-relevant rests/span boundaries, physical claims suppressed, `constituent_event_ids`/`boundary_reason`/`separation_ambiguity`/`related_occurrence_ids` explicit). Do not hardcode Clair de Lune, measure numbers, or `Bb` rules; treat reports as inspection evidence awaiting pianist review.

The corrected scalar/interval-character path now retains simultaneous voice occurrences, splits before recognition at relevant rests, uses full constituent durations, and exposes register-ranked alternatives with unresolved roles. Paired written marking spans preserve interior tie endpoints; unmatched or ambiguous markings appear in bundle diagnostics. Slurs covering fewer than four candidate onsets remain articulation evidence. This policy does not establish pianist-approved phrases or infer voice-leading through crossings. Component anatomy uses constituent notes rather than pooled context.

**Current policy revision (2026-10-29):** see [musical-part detection policy](semantic_detection_policy.md)
for scoped line tokens, cross-voice continuity candidates, neutral mixed contours,
marked-group parents, canonical chord arrivals and conservative pedal claims.
The following prior description remains background; the policy page defines its
current extensions and limitations. Fresh extraction retains historical catalog
read compatibility while adding the neutral `melodic_line` category.

**Main-melody prior (2026-10):** a strong heuristic prior for the upper RH line, combined octave doubling, and explicit inner-voice linking (see `docs/architecture.md` for full specification).

- **Track a line:** upper RH line is identified via notated `(hand, staff, voice)` continuity and `ordered_events_for_stream`/`split_candidate`, not per-onset maxima; isolated high ornaments (`≥7` above neighbors while second rank stays `≤2` from neighbors, or grace) are excluded with `isolated_high_ornament_excluded` uncertainty; hand/register are priors, not guarantees.
- **Role separate from shape:** `melodic_role` (`main_melody` vs `embedded_inner_voice`), `role_reasons`, and `role_explanation` are added to `payload` (smallest coherent extension); generic candidate extraction stays available, not every RH stream is promoted.
- **Combine octave doubling:** consistent `12`-semitone partners with parallel motion across successive attacks are emitted as one `octave_doubled_melody` part containing only upper+lower partners in onset order; intervening chord tones (e.g., `Bb` in 15–16) never become constituents; tightening also applies to the generic octave detector (mixed case now excludes inner tones). Incomplete doubling retains the upper line and exposes `doubling_segments` without inventing partners; arbitrary lower octave pairs beneath an unrelated upper line are ignored.
- **Link embedded voices:** a register-contained line between the octaves (or below the upper line) with `≥3` onsets of continuity is preserved as an independently addressable part (`repeated_note_melody` or `stepwise_melody`) with `melodic_role=embedded_inner_voice` and bidirectional `related_occurrence_ids` to its main; overlapping membership is permitted, register alone is insufficient.
- **Resolve competing representations:** the prior is `detection_heuristic=upper_RH_line_prior` with `0.70–0.82` confidence (penalized for ambiguity/ornament); legacy scalar/stepwise/octave findings remain as descriptive alternatives but are deduplicated and not presented as multiple independent main melodies, and cannot reintroduce pooled chord tones into the main's membership.
- **Preserved fixes:** distinct simultaneous voices, exact constituent/context separation, full durations, stream-relevant rests, marking-span provenance, tie identity, and unresolved-mapping diagnostics remain.

**Verification:** `tests/unit/test_main_melody_prior.py` (9 tests) covers moving octave+inner (exact membership, explicit relationship, primary ranking), lower-octave-beneath-unrelated-upper, isolated ornament, two simultaneous voices, incomplete doubling, LH-only (no fabricated RH), rests/ties/phrase-slur/exact durations/serialization round-trip, review ordering, and `ScoreIR`+`build_semantic_bundle` integration. Existing `test_corrected_parts.py` (23) and `test_octave_multi_voice.py` (6) still pass; full `tests/unit` (366 tests) passes.

**Remaining ambiguity for 15–16 vs 21–22:**

- **mm.15–16:** the prior correctly produces the pianist-provided relationship (upper `F6`/`Eb6`/`Db6`/`C6` plus lower `F5`/`Eb5`/`Db5`/`C5` as one octave-doubled primary, intervening `Bb5` repeated as linked embedded inner voice). Uncertainty remains due to `right_hand_multiple_notated_voices_overlapping` (three RH voices share staff 1) and the prior's heuristic nature; the final `Bb5→Gb5` at `141/2` shows the inner `Bb` becoming the upper line's top while `Gb` becomes the inner (mixed inner pitch set `11×Bb +1×Gb`), not a pure repeated pitch — the review therefore shows the inner as `Bb5 → … → Gb5` with `voice_separation_uncertain` caveat rather than claiming a single repeated pitch.
- **mm.21–22 (comparison, no reference interpretation invented):** the prior also selects an upper RH octave-doubled line (`Gb4+Gb5` etc. with inner `Eb5`/`F5` between), but the excerpt contains two overlapping octave-doubled segments (`21` and `22`) that the prior splits into two mains (`21–22` and `22–23`); the span `21–22` therefore headlines two mains plus their linked inners, and the generic lower-voice candidates remain as alternatives. No pianist-approved claim is made for `21–22`; the overview is presented as heuristic evidence with the same `voice_separation_uncertain` caveat.

Each review directory contains:

- `review.md`: readable summary of the passages/units (and legacy chunks for
  migration) found in the selected span;
- `chunks.json`: serialized payloads (`musical_passages`, `practice_units`,
  plus legacy `practice_chunks` for historical migration);
- `index.html`: visual review page; and
- `snippets/`: rendered MusicXML and PNG snippets for individual passages/units.

These are the best files to inspect when asking, "What did the current
passage/unit pipeline find in Clair de Lune?"

Related semantic inspection reports live in:

```text
artifacts/score_understanding/semantic_breakdown/clair_de_lune_current/
```

Those reports describe local semantic/instruction-unit evidence for the same
manual Clair de Lune spans. They are useful, but they are not the same artifact
type as the practice-chunk review.

## Code Paths To Read

- `src/gradus/score_understanding/__init__.py`: bundle entry point (no
  legacy chunk builder).
- `src/gradus/score_understanding/models.py`: `MusicalObject`
  (occurrence_id), `MusicalPassage`, `PracticeUnit`, `SemanticBundle`, plus
  retained `PracticeChunk` for migration.
- `src/gradus/score_understanding/musical_objects.py`: musical structure
  detectors (now occurrence-aware).
- `src/gradus/score_understanding/object_components.py`: internal
  component traits (occurrence-linked).
- `src/gradus/score_understanding/practice_units.py`: native passage
  grouping and heuristic practice-unit windows (occurrence-aware, chord-together,
  rest-sensitive, cross-barline).
- `archive/legacy_runtime/practice_chunks.py`: retired legacy
  builder (migration stub only).
- `src/gradus/score_understanding/notation_markings.py`: notation marking
  extraction used as passage/unit evidence.
- `src/gradus/score_understanding/local_inspection.py`: local semantic
  inspection and Markdown rendering (now passage/unit aware).
- `scripts/review_score_understanding.py` (thin entry point) and
  `experiments/score_understanding/review.py`: generate the visual
  passage/unit review artifacts (legacy chunks retained for migration).
- `scripts/generate_semantic_breakdown_reports.py`: generates the local
  semantic breakdown reports.

## Older Or Historical Paths

The demo workspace under:

```text
archive/learning_support/david_demo/
```

is a historical catalog demo lane. It presents difficulty graphs, candidate
hotspots, and old demo manifests. It is useful for provenance and presentation
history, but it is not the current practice-chunk evidence path.

The broader `archive/learning_support/` area contains retired earlier work:
learner context, interaction harnesses, passage-practice contracts, and
handoffs. Treat those as archival material only. Do not use
`learning_support/passage_practice` semantic contracts or work packages to
interpret current PracticeChunk behavior unless a task explicitly asks for
historical comparison.

The retired passage-practice document:

```text
archive/learning_support/passage_practice/docs/practice_chunk_objects.md
```

describes an older learner-facing chunk-object orientation from the
learning-support side. It is not authoritative for the current runtime. The
implemented semantic layer, current Clair de Lune artifacts, and visual QA live
in `./`.

## Common Confusion To Avoid

Do not use `archive/learning_support/david_demo/artifacts/debussy_clair_de_lune/`
to evaluate the current semantic-layer or PracticeChunk work. That directory
belongs to the older hotspot demo.

For current Clair de Lune chunk results, start with:

```text
artifacts/score_understanding/reviews/clair_de_lune_27_28/review.md  # LH phrase grouping two ascending runs (mm.27-28)
artifacts/score_understanding/reviews/clair_de_lune_25_26/review.md
artifacts/score_understanding/reviews/clair_de_lune_15_16/review.md
artifacts/score_understanding/reviews/clair_de_lune_31_32/review.md
artifacts/score_understanding/reviews/clair_de_lune_58_62/review.md
```

All five are driven by `clair_de_lune_review_manifest.json` / `CLAIR_DE_LUNE_REVIEW_SPANS` so the Markdown and HTML agree on featured vs background.

For current Clair de Lune semantic inspection, start with:

```text
artifacts/score_understanding/semantic_breakdown/clair_de_lune_current/
```

## Cleanup Candidates

- Decide whether `practice_chunk_review` or `semantic_breakdown` is the primary
  source of truth for future UI review.
- ~~Reduce fallback noise in narrow selected spans when whole-piece hand-stream or
  passage chunks dilute the review.~~ Done: `review.md` now mirrors HTML featured/background filtering (see `review_score_understanding.py:_select_high_signal_chunks`).
- Normalize trait vocabulary before UI use, such as singular/plural duplicate
  traits.
- Keep historical demo renames and documentation cleanup in a separate commit
  from practice-chunk behavior changes.


### Source-backed parents and audit closure (2026-11-03)

`src/gradus/score_understanding/source_groups.py` adds source-marked/slur and
complete-beam parent passages and practice selections, preserving full span
provenance across clipped windows. Local MusicalObject occurrences remain exact
children. Review hierarchy and source-beam repetition are described in
[presentation groups](presentation_groups.md); concrete fixes/statuses are in
[audit resolution](audit_resolution_2026-11-03.md). Current review evidence is
`artifacts/runs/audit_fixes_2026-11-03/`.
