# Musical Passages and Practice Units


## Current terminology and runtime outputs

The semantic bundle now natively exposes `musical_passages` and `practice_units`
collections; `PracticeChunk` is retired. `MusicalObject` identifies a recognizable
musical structure occurrence (stable `object_id` catalog category plus unique
`occurrence_id`). `MusicalPassage` describes a broader coherent grouping of
actual musical material and object occurrences (primary/context events, occurrence
links). `PracticeUnit` is a small event selection for isolation, repetition, and
linking; it need not be a distinct musical structure or an exclusive child of
one object. Units may overlap, cross barlines, and bridge objects. They are
derived heuristic selections, not strict children in a single musical hierarchy.
No fingering or exact movement is inferred.

`build_semantic_bundle()` populates both collections directly through
`practice_units.build_practice_structure()` without invoking any legacy
`PracticeChunk` builder. The `PracticeChunk` runtime and builder are retired;
historical payloads with `practice_chunks` remain loadable via an isolated
migration boundary, but normal analysis never manufactures legacy chunks.

Size-window selections contain at most four onset groups by default (`max_onsets=4`,
configurable), retaining simultaneous notes together and overlapping by one onset
when subdivided. Explicit rests split sequences with hand/voice relevance;
barlines never split a selection. Bounded selections carry
`heuristic_practice_window`; these boundaries are explicitly heuristic, not
claimed as musical facts. Cross-object and cross-barline selections are
supported (bridging units with ≥2 `source_occurrence_ids`).

Both new types reference occurrence-aware evidence: `source_occurrence_ids`
(unique), `source_object_ids` (catalog), `primary/context_event_ids`,
continuous `start_onset`/`end_onset` spans, `confidence`, `caveats`, and
supporting token/gesture links. New payloads round-trip correctly without
legacy chunk IDs; historical payloads remain loadable at the migration
boundary.

## Native subdivision and review

Musical subdivision is provided by `musical_subdivision.py`, independently of
window sizing and the retired chunk builder. It retains contour-reset cells,
repeated interval patterns, phrase-mark boundaries, turns, and final landings.
Native practice units expose `kind` and `boundary_reason`; inferred subdivisions
carry `heuristic_musical_subdivision`. They can exceed `max_onsets`, which limits
only the separate experimental size-window policy. Both kinds of selection are
available; a size window does not replace musical analysis.

Hand-stream fallback retains short and unassigned streams. Explicit rests only
split selections in a participating hand/staff/voice. Unit occurrence references
require overlap with selected primary events; unrelated passage sources are not
inherited. The native review page selects passages and units directly, highlights
primary/context events, and links their notation snippets and occurrence evidence.

## Purpose

`MusicalPassage` and `PracticeUnit` are the native grouping models for score
understanding. They answer:

> “How would a pianist mentally divide this passage in order to understand and practice it?”

not merely:

> “Which special feature did we detect here?”

`MusicalPassage` groups broad coherent material (e.g., chordal texture,
layered texture, hand streams) referencing actual events and object
occurrences. `PracticeUnit` selects repeatable material (size windows use ≤4 onsets,
overlap 1, chord-together, rest-sensitive) that may bridge objects and
cross barlines. Every non-empty score yields at least one passage and at
least one unit (with caveats when heuristic). Detected structures
(octave doubling, leaps, rolled chords, dynamics, phrase marks, scalar runs)
contribute as source occurrences whose evidence and caveats are preserved,
not erased or converted to score facts.

*Historical note:* `PracticeChunk` was the earlier general hierarchical
grouping model with the same pianist-facing goal but mixing recognition,
component detection, broad grouping, selection, fallback, and presentation
concerns in a single builder. That builder is now retired; see
`archive/legacy_runtime/practice_chunks.py` stub and
`docs/current_practice_chunking.md` for provenance. The remaining
trait/child hierarchy sections below describe legacy machinery retained for
historical reference, not active runtime.

## Core Concepts

### ScoreEvent vs DetectedFeature/MusicalObject vs PracticeChunk vs PracticeTransform

- **ScoreEvent** — One normalized row per note/rest with provenance (pitch, onset/end, hand/staff, measure, dynamics hint, articulation). Ground truth for all higher layers. Never inferred.
- **DerivedToken / Gesture** — Low-level derived facts (e.g., `melodic_interval`, `chord_shape`, `leap`, `arpeggio`). Evidence providers.
- **MusicalObject** — Typed, catalog-level grouping of tokens/gestures into musically named objects (`ascending_scalar_run`, `octave_doubled_melody`, `single_hand_multi_voice_texture`, etc.). Conservative, catalog-constrained, difficulty-adjacent.
- **PracticeChunk** — The pianist-facing hierarchical unit. Musically coherent, overlap allowed, subdivisible, with traits and affordances. Built from *all* available evidence, not only salient difficulty objects. Always produced for a non-empty passage (with caveats when inferred).
- **PracticeTransform** (future / out-of-scope) — An operation applied to a chunk for practice (e.g., “block chords”, “hands separate”). Chunks declare *affordances*; transforms enact them.

```
ScoreEvent → DerivedToken/Gesture → MusicalObject → PracticeChunk → PracticeTransform
   ground        evidence           named object      pianist unit        operation
```

### Primary vs Context Evidence

- **primary_event_ids** — Notes that define the chunk’s musical identity. Highlighted strongly in review artifacts (blue).
- **context_event_ids** — Notes that belong to the same temporal window but are not the chunk’s focus (e.g., inner voices inside an octave-doubled melody, accompaniment around a melody). Shown softly (grey). Enables `ghost_accompaniment`, `layer_back`, `add_context` affordances.

A passage with overlapping hands or layered texture will produce overlapping chunks where the same events are primary in one chunk and context in another — this is intentional.

### Traits vs Subchunks

- **traits** — Flat, searchable tags describing the chunk (`scalar`, `ascending`, `rolled_chords`, `chord_sequence`, `decrescendo`, `octave_shift`, `mixed_with_inner_voices`). Traits drive affordance selection and UI filtering.
- **subchunks (child_chunk_ids)** — Structural decomposition. A parent chunk (e.g., `arpeggio_sweep`) declares children (`ascent`, `descent`, `turn`, `landing`) that partition its span. Children have `parent_chunk_id` pointing back and carry payload explaining boundary reasons (contour reset, leap drop, repeated interval pattern, phrase mark, etc.).

Traits describe *what* it is; subchunks describe *how* to split it for practice.

### Parent / Child Hierarchy

- Hierarchical grouping via `child_chunk_ids` / `parent_chunk_id`.
- Phrase parents group nearby same-hand chunks when gap ≤ 1.5 quarters and no rest separates them; span ≤ 8 quarters.
- Coordination parents group overlapping left/right chunks when an `onset_alignment` token exists.
- Arpeggio/scalar parents own contour-segment children.
- Overlap is allowed at every level (no single-winner constraint). A chord can be primary in a `chord_shape` chunk and context in an `octave_doubled_melody` chunk.

### Overlap Allowed

Chunks are not a segmentation. They are overlapping, selectable lenses over the same notes. Review artifacts allow click-to-highlight per chunk; the same event may be primary in one chunk and context or unhighlighted in another.

### Why Every Passage Should Produce at Least One Chunk

A selected passage is, by definition, musically interesting enough to inspect (flagged hotspot or user selection). Returning zero chunks signals missing general grouping machinery, not an uninteresting passage.

Fallback grouping uses general evidence that is always available:

- measure span
- hand / staff streams
- rhythmic continuity (onset density, duration pattern)
- repeated texture / pattern repetition tokens
- chordal continuity (`harmonic_simultaneity` / `chord_shape`)
- simultaneities / onset alignments
- phrase marks (slur / phrase)
- dynamics and hairpins
- arpeggiation / rolled-chord marks
- register / pitch-band gap

If no salient detector fires, a conservative fallback is emitted (`passage_chunk`, `chordal_texture_chunk`, `hand_stream_chunk`, `phrase_chunk`) with trait `fallback` / `inferred` and caveat `fallback_chunk`. Specific traits (`rolled_chords`, `decrescendo`) are added when evidence supports them; otherwise the label stays generic but musically coherent.

## How Notation Markings Contribute

Markings are treated as evidence that can attach to chunks as traits, boundary priors, context, practice affordances, and payload metadata — never as hard-coded detectors.

| Marking | Extraction | Chunk attachment |
|---|---|---|
| **Dynamics** (`p`, `pp`, `mp`, `mf`, `f`, `ff`) | `DirectionIR.kind == "dynamics"` parsed from `<dynamics>` | Payload `dynamics`, trait `has_dynamics`, affordance `shape_dynamics` when span shows shape |
| **Hairpins / crescendo / decrescendo spans** | `DirectionIR.kind == "wedge"` with `value` `crescendo`/`diminuendo`/`crescendo_stop`/`diminuendo_stop` → hairpin span token | Trait `crescendo` / `decrescendo` / `dynamic_shape`, payload `hairpin_span`, affordance `shape_dynamics` |
| **Octave shift** (`8va`, `8vb`, `15ma`) | `DirectionIR.kind == "octave_shift"` from `<octave-shift type="up|down" size="8">` | Trait `octave_shift`, payload `octave_shift`, caveat about sounding vs written pitch |
| **Phrase marks** (distinct from slurs/ties) | `<slur>` in `<notations>` distinguished where musicxml encodes type; treated as boundary prior for `phrase_chunk` | Boundary prior, payload `phrase_mark`, prefer `phrase_chunk` grouping |
| **Arpeggiation / rolled chord** | `<arpeggiate>` in `<notations>` on `WrittenNoteIR` | Trait `rolled_chord` / `rolled_chords`, affordance `block_then_roll` / `roll_evenly` |

If full MusicXML extraction is unavailable, the system documents the unsupported status rather than silently ignoring it. The normalization layer exposes a thin representation for markings already accessible from parsed data; full extraction is incremental.

### Guidance: Avoid Patchwork

> Use passage observations to improve general chunking machinery, not to add one-off fixes.

- Do not branch on measure numbers or piece titles.
- Do not add a detector that fires only on a single passage’s note pattern.
- Prefer generic boundary cues (contour reset, leap drop after ascent, repeated interval / pitch-class pattern, rhythmic grouping, register reset, phrase mark) that explain *why* a boundary was chosen via `payload`.
- Gate any new heuristic on evidence density, confidence, and caveats; label `fallback` / `inferred` when conservative.

## Examples

### Rolled chordal phrase with decrescendo (e.g., mm. 25–26)

- Evidence: repeated chordal simultaneities across onsets, `<arpeggiate>` marks if present, wedge `diminuendo` across the span.
- Chunk: `chordal_texture_chunk` / `phrase_chunk` covering mm. 25–26, `hand` maybe `both` if hands overlap.
- Traits: `rolled_chords`, `chord_sequence`, `hand_overlap` (if both-hand sonority), `decrescendo` / `dynamic_shape`.
- Subchunks: individual chord onsets (`chord_shape` / `landing` per onset) if useful.
- Affordances: `block_chords`, `roll_evenly`, `shape_dynamics`, `isolate_hands`, `add_context`.
- Payload notes `hairpin_span`, `chord_count`, `rolling` and caveats `inferred_roll_if_no_marking`.

### LH arpeggiating figure split into repeated ascending cells (e.g., mm. 27–28)

- Evidence: long LH run with contour ascent → large drop → ascent → drop (leap reset), repeated interval pattern (e.g., `7,5,4` or thirds stack), high onset density.
- Chunk: parent `arpeggio_sweep` / `run` covering whole figure.
- Subchunks: repeated `ascent` cells (3–4 notes each), `turn` at peak, `landing` on final chord, `reset` on downward leap.
- Traits on parent: `arpeggiated`, `repeated_cells`, `register_reset`.
- Payload per child: `segment_intervals`, `boundary_reason` (`contour_reset`, `leap_drop`, `repeated_pattern`, `phrase_mark`), `cell_index`.

### Octave-doubled melody inside chordal context

- Evidence: `octave_doubled_melody` object where outer octave spans 12 semitones but inner tones exist at same onsets.
- Chunk: `octave_doubled_melody` with `primary_event_ids` = outer octaves, `context_event_ids` = inner voices, trait `mixed_with_inner_voices`.
- Affordances: `skeletonize`, `ghost_accompaniment`, `layer_back`.

### Same-hand layered texture (sustained low + moving upper)

- Evidence: low pitch band sustained, upper band moving, gap ≥ 12 semitones.
- Chunk: `layered_texture` parent with two `layer` children (`low`, `high`).
- Traits: `layered`, `same_hand_multi_voice`; payload `pitch_band_gap_semitones`.

## Design Direction

- Keep chunk formation deterministic and evidence-driven.
- Preserve provenance: every chunk cites `source_object_ids` / `source_feature_refs` and `evidence_event_ids`.
- Be conservative and caveated when inferred: `caveats` like `fallback_chunk`, `inferred_roll_if_no_marking`, `no_explicit_marking`, `heuristic_only`.
- Prefer small, explicit experiments over fixing the thesis to one generation method or learner workflow.
- Document what remains unsupported (e.g., full MusicXML wedge span recovery across part breaks, distinct phrase vs slur encoding) with clear “no-data” messages in artifacts and code comments.

## References

- `src/gradus/score_understanding/models.py` — `PracticeChunk`, `CHUNK_KINDS`, `PRACTICE_AFFORDANCES`.
- `archive/legacy_runtime/practice_chunks.py` — builder with hierarchy and fallback layer.
- `src/gradus/score_understanding/notation_markings.py` — thin marking extraction → chunk evidence.
- `src/gradus/normalize/schema.py` — `ScoreIR`, `DirectionIR`, `WrittenNoteIR` extended for markings.
- `docs/local_passage_semantics.md` — upstream semantic layers feeding chunks.
- `scripts/review_score_understanding.py` — visual QA displaying traits, markings, hierarchy, primary/context, and notation snippets.
