# Semantic review synthesis: musical parts versus detector matches

Date: 2026-10-29. Status: code-grounded design assessment, not an implementation
instruction. The [observation log](semantic_review_observations.md) preserves the
user's original interpretations and qualifications.

Implementation follow-up: the [detection policy](semantic_detection_policy.md)
documents the 2026-10-29 fixes, conservative boundaries and new evaluation cases.
The findings below describe the reviewed pre-change behavior; they are retained
as rationale rather than a claim that those same mechanisms remain unchanged.

## Conclusion

The dominant problem is not a shortage of object names. Several detectors promote
local pattern matches into musical parts independently, using different reductions
of the same score. Those matches are then collected with mostly exact-duplicate
removal. This permits fragmented parts, contradictory line interpretations and
musical-function labels supported only by weak local statistics. Many `_make_object` callers also let constituent membership default to supporting evidence: valid evidence of a local pattern is not automatically a complete musical part.

Three concerns should be distinguished:

1. **Representation/organization:** identity of a continuing part, descriptors of
   its content, its musical role, and relationships to other parts are not
   consistently separated in detection and presentation.
2. **Detection policy:** register rank, notated voice, median pitch, fixed interval
   runs and grouping marks are applied inconsistently as evidence of membership.
3. **Calibration/labeling:** some rules make stronger claims than their evidence,
   or force a label even when their own calculated character is mixed.

These are recurring design weaknesses exposed by these examples. Their prevalence
across other pieces is unmeasured. MusicXML encoding variation is an important
stress case; these examples do not justify piece-specific exceptions.

## Evidence and limits of the investigation

Inspected the saved two-measure extraction bundles used in the reviewed reports,
the source MusicXML through normalized written records, and current detector code.
Did not rerun or change semantic detection. Current code mechanisms agree with the
saved payloads inspected, but working-tree code and saved artifacts are not an
immutable release snapshot. This assessment is not a corpus evaluation.

The source/export timing and voice validation added earlier checks preservation
of the **selected** notes. It cannot establish that the detector selected a
musically complete part. Detection evaluation needs a separate contract.

## Findings by observation

### OBS-01: m.36 shared bass note — candidate boundary before exclusivity

The reviewed sequence is `mo:sequence:left:75721/480:0081`. It copies membership
from `tok126:pattern_repetition`, whose matched interval window starts at quarter
offset 1/4 in m.36. Two opening Db3 events, `n929` (written voice 5) and `n947`
(voice 6), are at offset 0 and are both outside that token. They are a plausible
match for the user's shared-note observation; the user has not confirmed their
identities. The sequence later includes notes from both voices at offset 3/2.

Code: `derived_tokens._pattern_tokens` reduces each hand/onset to a median pitch,
finds short repeated interval n-grams, and takes all event IDs at their onsets.
`musical_objects._detect_sequence` promotes the token directly to a sequence.
One branch treats repeated interval patterns as sufficient without independently
verifying transposition between occurrences.

**Assessment:** confirmed local-window promotion; likely membership/boundary
problem, not evidence of a universal rule that a note cannot belong to two parts.
Do not fix it by adding every preceding note to every sequence. Decide whether
the match is a cell inside a larger continuing part, and identify the parent.

### OBS-02: chord landing versus leap to chord — one arrival, approach evidence

`_detect_leap_to_chord_and_landing` can emit both categories from a bass-to-chord
gesture. Later branches independently build arrivals and approach transitions.
Some include explicit departure/destination IDs; gesture branches may omit them.
Local deduplication attempts to reconcile exact destination IDs or identical
spans, preferentially keeping the leap. This is not a consistent arrival model.

**Assessment:** overlapping concepts and inconsistent representation, not simply
a leap-size threshold problem. Prefer one chord-arrival identity, with supported
departure context and approach descriptors. Unknown departure and small approach
must remain possible. Decide explicitly whether departure is constituent music,
context, or an edge to another object. Preserve destination spelling/identity and
movement uncertainty rather than reducing an entire chord transition to a single
asserted physical jump. Existing transition payloads already provide a starting
point; another object category is unnecessary.

### OBS-03: mm.19–20 octave doubling plus inner notes — rank is not continuity

`streams.build_streams` initially partitions by hand/staff/written voice.
`melodic_candidates` follows each descending pitch rank. It preserves octave pairs
together only when **every** onset in the stream is a pure octave grouping.
Adding inner notes disables that special case; lower ranks can then switch
between an octave partner and an inner tone as chord cardinality changes.

The saved generic RH intervallic candidate contains Gb4–Eb5–C5–Gb5–Gb4. Its
role is unresolved. Separately, `_detect_main_melody_prior` identifies octave-
doubled melody in the same window. Both survive the aggregate builder.

**Assessment:** confirmed structural weakness in candidate continuity and
reconciliation. The system did find the doubled melody; it also surfaced a
spurious/competing line. A stable part should be tracked using multiple cues,
with doubling represented relative to that part, instead of requiring constant
rank or assigning musical identity directly from an XML voice number.

### OBS-04 and OBS-06: mm.63–64 melody with RH harmony — role and character

There are two distinct problems.

**Character labeling is explicitly forced.** In `_detect_main_melody_prior`,
stepwise means at least 70% of adjacent intervals are at most two semitones;
intervallic means at most 30%. Everything between is nevertheless assigned
`stepwise_melody`, with payload shape `mixed_stepwise_intervallic`.
The two reviewed main-melody segments have intervals [2, 7, -5] and [2, 5, -3]:
only one of three intervals meets its stepwise test in each. Thus the displayed
stepwise label is not supported even by the detector's own categorical policy.
Repeated pitches also count toward its small-interval ratio, a potential further
bias that requires contrasting examples rather than a new guessed threshold.

**Generic candidates and principal-role findings coexist without a common
decision.** A RH intervallic candidate follows written voice 2 across Ab3–Db4–
Bb4–Gb4. The upper prior finds the principal line in voice 1 for these segments.
The inspected intervallic candidate shares **no constituent event IDs** with
either principal-line segment; it overlaps in time. Preserve this correction to
the user's initial impression of shared notes. Not all overlap is duplication.

The prior already stores `melodic_role=main_melody`; generic candidates store
`role=unresolved`. Their object IDs still both say “melody,” and aggregation does
not apply a shared principal-role selection across detector families. The prior
competes among its own candidates only, using register and onset-count criteria.
Written-voice partitions and candidate minimum lengths can also interrupt parts
when the encoding changes; the exact extent of the user's perceived line across
voice-label changes remains to be annotated.

**Assessment:** confirmed label-policy error plus broader role/continuity and
presentation weaknesses. Prefer a neutral melodic-part/line identity, a separate
principal-role inference, and interval-character descriptors. A mixed or uncertain
descriptor must not be forced to stepwise. Keep alternate candidates inspectable;
do not present each as an equally established principal melody. A single main
melody is a useful defeasible prior for the intended reviews, not a universal cap.

For melody with harmonization in one hand, existing texture/relationship concepts
(`melody_with_accompaniment`, `single_hand_multi_voice_texture`, doubling and
inner-part links) should be investigated first. Some current relation detectors
favor both-hand evidence, while single-hand texture detection favors separated
pitch bands and rhythmic independence. Neither guarantees a melody-with-chordal-
support relation. That is a relationship-evidence gap, not proof that a new flat
“melody over chords” object is needed. Consider a subtype only if explicit part
relations cannot express a useful distinction after the parts are identified.

### OBS-05: pedal point — a weak proxy is being given a functional label

`_detect_stride_pedal_tremolo` calls `_rep_sequence`, which uses one median pitch
per hand/onset but retains **all** notes at that onset as evidence/membership.
Three repeats of that median, plus two different representative pitches in the
other hand, can produce `pedal_point_accompaniment`. The changing-other-hand
check is over the available window, not restricted to the proposed pedal span.
It does not establish changing harmony during that span, duration/salience of a
pedal, or independence from chordal voicing. Its membership can include chord
notes other than the pitch named as the pedal.

The mm.63–64 RH result names Db4 as the pedal pitch while including eight events
from several chords. This is stronger evidence of a proxy/meaning mismatch than
of a slightly too-low repetition threshold.

**Assessment:** inadequate functional evidence and membership definition, with
calibration secondary. Keep common-tone/repetition observations as descriptors
until a distinct accompaniment role is supported. The user's preference for a
long, salient bass pedal is a relevance prior to evaluate, not a reason to hard-
code every pedal into bass clef or left hand. Since this feature is low priority,
reducing its claim strength is preferable to expanding an elaborate new detector
before part continuity is reliable.

### OBS-07: mm.57–58 accompaniment under marks — interval match is not the phrase

`gestures._arpeggio_gestures` accepts only consecutive 3- or 4-semitone intervals,
requiring three such intervals. A second or another interval ends the match.
`_detect_broken_arpeggiated` emits both arpeggiated and broken-chord objects from
that same evidence. It receives no marking spans. A separate fallback accepts
3–7-semitone runs, but produces broken-chord matches rather than restoring the
whole marked accompaniment.

Source inspection identifies actual **MusicXML slurs**, not separate phrase
elements, for these LH groups:

- m.57: `n1507`–`n1512`, Ab3–Bb3–Db4–F4–Ab4–Bb4. The arpeggio object keeps
  Bb3–Db4–F4–Ab4, losing the two boundary seconds.
- m.58: `n1529`–`n1534`, F3–Ab3–Bb3–Db4–F4–Ab4. The arpeggio object keeps
  Bb3–Db4–F4–Ab4, losing the opening F3–Ab3 before the second.

The marking machinery exists. `marking_spans` preserves endpoint identities and
scopes them by written staff/voice. `streams.split_candidate` uses relevant spans
to cut some melodic candidates, while `musical_subdivision` uses markings in
subdivision. This does not constrain arpeggio membership or construct a phrase-
level parent for its local cell.

**Assessment:** confirmed narrow interval policy plus a hierarchy/coverage gap.
A local arpeggiated cell may be a valid child, but should not silently stand for
the whole marked accompaniment. Use scoped grouping evidence to establish a
larger part/parent and explain excluded notes. Do not indiscriminately merge every
voice sounding beneath the arc, or interpret every articulation slur as a phrase.
Window clipping and cross-voice endpoint uncertainty must remain explicit.

## The coherent model to aim for

The repository already has constituents/context, components, role payloads,
relationships, MusicalPassages and PracticeUnits. This suggests consolidating
their meaning before introducing another parallel object system.

| Question | Appropriate representation |
| --- | --- |
| What continuing music is this? | A part/line with exact, possibly shared event membership and continuity evidence |
| What local shape does it have? | Descriptors and local subparts: interval character, arpeggiation, doubling, repeated tones |
| What role does it play here? | Principal melody, inner line, support, or unresolved role, with reasons and alternatives |
| How does it interact with other music? | Explicit doubling, harmonization, accompaniment and arrival/approach relations |
| What larger group contains it? | Scoped phrase/passage grouping, preserving subparts and overlap |

This is a conceptual separation, not a demand for five new classes or a new
global graph framework. Musical role can change while part identity continues;
shape can vary inside one part. Alternatives, compatible layers and duplicate
claims require different treatment. A phrase can contain several parts, and a
note can support more than one part where the evidence warrants it.

## Priority and evidence needed before architectural commitment

1. Retain these reviewed snippets as a small annotated evaluation set. Confirm
   the m.36 missing-note IDs; annotate expected principal/inner/doubled parts,
   shared notes, marked-group coverage and accepted local subparts. Do not treat
   every other sounding note as a missing constituent.
2. In one small experiment, test continuity and grouping before object labels:
   hold the music constant while changing XML voice assignments or inserting
   inner chord tones. Desired inferred part membership should remain stable when
   the musical interpretation remains the same; source notation must stay exact.
3. Separate main-role inference and shape labeling, and compare candidates across
   detector families. Preserve uncertainty/counterpoint, rather than adding more
   suppression windows or capping all melodies at one.
4. Normalize arrival/approach semantics and make pedal claims conservative. These
   are targeted policy changes, grounded in the broader part model.
5. Test false merges as seriously as fragmentation: counterpoint, repeated common
   chord tones, short articulation slurs, phrase-spanning multiple parts, changing
   harmony, and legitimate concurrent melodies. Compare windowed and larger-
   context results before deciding whether extra context is necessary.

Measure completeness **and contamination** of part membership, stability across
equivalent encodings, principal-role conflicts, duplicate conceptual claims and
unexplained holes inside scoped groups. Rendering preservation remains its own
gate. Add a new object type only when a musically distinct, useful concept remains
unexpressed after these relationships and policies are made consistent.

## Focused code map

- `src/gradus/score_understanding/derived_tokens.py`: `_melodic_intervals`,
  `_pattern_tokens`; lossy per-hand median representations.
- `src/gradus/score_understanding/gestures.py`: `_arpeggio_gestures`.
- `src/gradus/score_understanding/streams.py`: `build_streams`,
  `melodic_candidates`, `split_candidate`.
- `src/gradus/score_understanding/musical_objects.py`:
  `_detect_broken_arpeggiated`, `_detect_sequence`,
  `_detect_leap_to_chord_and_landing`, `_detect_stride_pedal_tremolo`,
  `_detect_main_melody_prior`, `_detect_single_hand_multi_voice`,
  `build_musical_objects` (aggregation, exact deduplication, texture links).
- `src/gradus/score_understanding/marking_spans.py`, `musical_subdivision.py`:
  existing scoped marking and subdivision behavior.
- `src/gradus/score_understanding/models.py`: existing categories, membership,
  relationship references, passages and units.
- `experiments/score_understanding/review.py`: presentation of candidate objects
  versus relationships; ensure role uncertainty survives the user-facing labels.
