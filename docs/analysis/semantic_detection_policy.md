# Musical-part detection policy

Implemented policy revision: 2026-10-29. These are deterministic heuristics, not
validated probabilities or guarantees of a listener's interpretation. The
[review synthesis](semantic_review_synthesis.md) records why these changes were
made; the [observations](semantic_review_observations.md) remain human evidence.

## Parts, local patterns and roles

`streams.py` and `semantic_policy.py` distinguish candidate membership, local
shape, musical role and grouping relationships. Score events and their written
voices are never rewritten to make an inferred line look continuous.

- Candidate intervals and repeated cells follow a scoped hand/staff/voice/lane,
  instead of a median pitch pooled across every voice in one hand. Scalar and
  arpeggio gesture runs must also be temporally contiguous within that lane.
- Upper octave partners stay paired when inner chord notes appear. Other lanes
  use nearest-pitch continuity, conservatively breaking a candidate at missing
  attacks or a change greater than seven semitones.
- The upper-right-hand principal-role prior can bridge written voice changes in
  a coherent upper envelope. Bridges require at least four attacks, adjacent
  pitch changes no greater than five semitones and gaps no longer than a quarter.
  Lower-only attacks beneath a sustaining upper event do not establish a bridge.
  These bounds are conservative policy choices to evaluate, not musical laws.
  Original written-stream alternatives remain available, and principal-role
  uncertainty remains explicit. This does not impose a global one-melody cap or
  establish principal-role inference for every left-hand melody.
- `melodic_line` is an additive neutral catalog ID. Mixed contours no longer have
  to be called `stepwise_melody`. Precise legacy shape IDs remain supported, and
  old payloads remain readable. Repeated pitches are distinguished from moving
  small intervals. Shape and role are separately recorded in the payload.
- Unresolved candidates are labeled melodic **lines**, not established melodies.
  Exact duplicate line detections contribute `supporting_detections` to an
  identified principal part. Partially overlapping alternatives remain inspectable
  with `alternative_to_occurrence_ids`; distinct simultaneous lines survive.

## Arrivals and approaches

Fresh extraction emits one `chord_landing` per destination event set. Its
constituents are destination notes; its context contains supported departure
notes. `payload.approach` records those IDs, a representative group-register
interval, continuity status and whether that supported interval qualifies as a
leap. Departure can be unknown, and an arrival need not involve a large leap.
Candidate departures use the latest attack within the two-quarter attack/release
window, including an attack that sustains across the destination. Voice continuity
still governs whether the register interval is classified as a leap.
Arrival bounds describe the destination; `approach_start_onset` preserves the
earlier contextual onset. Group-register intervals do not assert physical motion.
`leap_to_chord` stays in the catalog for historical payload compatibility, but
fresh extraction does not manufacture a second part for the approach.
For left-hand transitions, a `bass_to_chord` gesture can record the leap-to-chord
relationship separately from the destination object. It accepts two-note chord
shapes, attaches the leap to the nearest following chord within one quarter, and
does not skip over an intervening attack to pair with a later chord.

## Marked groups and subparts

Equivalent broken-chord/arpeggio evidence is one pattern candidate. A resolved
phrase/slur span can define one arpeggiated object when its written endpoints
align with a complete primary beam group. Beam boundaries segment the object,
including when the beam crosses staves. For cross-staff accompaniment figures,
every note in the complete beam group is a constituent, including notes whose
staff-based hand assignment changes across the staff boundary. Each event keeps
its staff-derived hand; the object is marked as spanning both hands when its
constituents include both assignments. Other voices outside that beam group
remain score context and are not highlighted as part of the object. The
resolved endpoints, both endpoint staffs/hands, beam source-note IDs and local
detector support remain provenance.
This avoids allowing a long right-hand phrase mark to absorb several separate
left-hand accompaniment figures.

The parent records the actual marking kind and coverage basis. Local arpeggio
cells substantially covered by a marked beam group are suppressed as duplicate
standalone detections, including split cells containing upper-staff continuation
notes. Other smaller cells retain their membership and link to the parent
through `grouping_parent_occurrence_ids` and `related_occurrence_ids`. Sequence
matches are labeled cells and require measured nonzero transposition; a repeated
stationary contour alone is not a sequence. A cell need not contain every note
of the ongoing part. Parent links are emitted only when there is supporting
grouping evidence.

This policy does not merge all notes sounding beneath an arc. Unresolved marking
endpoints or insufficient local arpeggio evidence prevent a group. Source markings
and scope uncertainty remain separate from inferred phrase interpretation.

## Harmonic support and pedal claims

Same-hand chordal support can be represented with the existing
`chordal_homophonic_texture` and `melody_embedded_in_chords` relationships, referencing
the principal part and exact support-note group. It is explicitly heuristic,
does not assert that chord shapes repeat, and is withheld when the proposed
support stream has independent offbeat attacks. A new flat “melody over chords”
part category is not introduced.

Pedal candidates need an independently stable written stream lasting at least two
quarter-note units, sustained or sufficiently reiterated, with at least 80% nominal
duration coverage and concurrent pitch-set variation at three or more onsets.
Other changing pitches in that same written stream make a common-tone claim too
ambiguous. Membership includes only the pedal notes; changing music is context.
Variation outside the candidate span cannot support the claim. No hard rule limits
pedals to bass clef, left hand or an absolute register. Conservative false negatives
are possible; this low-priority feature is not a full harmonic pedal analysis.

## Verification and review

`tests/unit/test_semantic_policy.py` checks equivalent voice encodings, octave
doubling with inner notes, mixed contours, counterpoint preservation, scoped marks,
incomplete groups, canonical arrivals, incidental common tones, upper-register
pedals, genuine transposition and fresh extraction of the reviewed source windows.
Historical payload and notation-preservation tests remain separate contracts.

Extraction evidence is preserved under
`artifacts/runs/semantic_policy_review_2026-10-29/`: Markdown, recomputed full
bundles, validated isolated notation and `comparison.json`. Earlier review runs
remain historical snapshots. New occurrence/token IDs may differ: do not attach
old components or passages to newly detected objects; recompute the whole bundle.

These changes address the confirmed mechanisms, not every possible object-
understanding error. In particular, the m.36 observation has not been confirmed
to specific source IDs by the user. The opening Db3 events appear in scoped
broken-chord evidence, while shorter transposed matches are explicitly cells;
the implementation does not fabricate a larger sequence to include them.

## Current review presentation

For ongoing human review use
`artifacts/runs/audit_fixes_2026-11-03/reviews/`,
which shows object notes in red inside full source measures. The policy-review
root above is retained as extraction evidence; its isolated previews are retired
as review entry points. See [current links and review rules](object_notation.md).

## Audit fixes — 2026-10-30

- OBS-08: repeated-chord evidence requires at least two distinct pitch classes.
  Repeated unisons/octaves are excluded; non-octave dyads and octave-doubled
  chords remain eligible. This does not establish an accompaniment role.
- OBS-10: a complete immediately preceding attack in the same hand/staff/voice,
  ending at the destination onset with the same absolute pitch set, is
  rearticulation and does not create a landing. Intervening attacks, rests and
  changed voicings are not suppressed by this rule. Broader positive evidence
  for arrival remains a future calibration question.
- OBS-09: moving principal segments with at least three attacks can record
  `cross_hand_doubling` copies at constant octave offsets. All attacks must match
  exact onset and duration within one written stream; ambiguous matches and extra
  offbeat attacks prevent the claim. Copy IDs remain context/evidence, separate
  from the principal constituents, and each correspondence is retained in the
  payload. The label becomes “Melody doubled across hands.” This conservative
  rule does not resolve partial, asynchronous or cross-voice copies.
- OBS-01 remains open: the exact user-identified missing note and occurrence in
  m.36 are still unconfirmed. No speculative membership expansion was made.

Regression coverage: `test_pattern_false_positives.py` and
`test_semantic_policy.py`, including preserved dyads, chord returns, unrelated
voices, exact copy identities, duration mismatch, missing/offbeat copies, source
immutability and payload round trips. The retained correspondence probe is
`artifacts/runs/semantic_fixes_2026-10-30/doubling_probe.json`.


## Audit closure — 2026-11-03

The [audit resolution](audit_resolution_2026-11-03.md) supersedes the earlier
pedal presentation policy: stable-tone heuristics emit `sustained_tone` attributes
with unresolved harmonic function, not automatic pedal accompaniment. Bass role
is independent of contour and uses relative concurrent register/duration evidence.
Source-marked and beamed parent passages/practice units now sit above local
pattern objects and preserve original span identity across clipped selections.
Fresh evidence: `artifacts/runs/audit_fixes_2026-11-03/`.
