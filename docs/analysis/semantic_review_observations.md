# Semantic extraction: listening and score-review observations

Started: 2026-10-29. Status: ongoing review; first synthesis and a policy revision
are available. Original observations remain review evidence.

The [first code-grounded synthesis](semantic_review_synthesis.md) is now available
(2026-10-29). Original observations below remain unchanged as review evidence;
continue recording new examples rather than treating the synthesis as settled.

The subsequent [implemented detection policy](semantic_detection_policy.md)
records changes and limitations. Review fresh outputs before accepting an
observation as resolved; the user's original interpretations are preserved below.

## Fix status — 2026-11-03

The current implementation and regression evidence are described in
[audit resolution](audit_resolution_2026-11-03.md). This table supersedes historical
“not implemented” statements in the original notes below. **Fixed** means the
identified mechanism is implemented and checked, not that every musical inference
has been accepted by human review.

| Observation | Status | Resolution/evidence |
| --- | --- | --- |
| OBS-01 | Fixed for identified m.36 case | n929/n947 shared Db3; full beam parent and actual shared-head SVG regression. Original unnamed occurrence remains unverified. |
| OBS-02 | Fixed | One canonical arrival; approach retained as context. |
| OBS-03 | Fixed | Octave partners survive changing inner-note rank; competing candidates retained explicitly. |
| OBS-04 | Fixed | Principal line and explicit same-hand harmonization relation. |
| OBS-05 | Fixed | Incidental common tones rejected; unverified pedal function presented as neutral sustained-tone evidence. |
| OBS-06 | Fixed | Shape and role separated; mixed contours no longer forced to stepwise. |
| OBS-07 | Fixed | Full marked/beam parents retain boundary notes, with narrower local cells underneath. |
| OBS-08 | Fixed | Repeated unisons/octaves excluded from repeated-chord claims; ordinary dyads retained. |
| OBS-09 | Fixed for exact correspondence | Cross-hand copies with exact onset/duration/contour correspondence retained separately. |
| OBS-10 | Fixed | Immediate same-chord rearticulation no longer creates an arrival. |
| OBS-11 | Fixed | Source-backed figures and bounded series, including mm.37–38; largest parents first, visible children. |
| OBS-12 | Fixed | Independent inherited-clef checks, change-position mutations and real double-treble SVG test. |
| OBS-13 | Fixed | All three hidden upper quarter-note occurrences in m.37 now have visible heads/stems in engraving. |
| OBS-14 | Fixed | Explicit red shared/proxy noteheads; actual SVG checks and missing-head failure. |
| OBS-15 | Fixed as a heuristic role | Bassline role uses relative concurrent material and durational support, independently of shape/hand. |
| OBS-16 | Fixed | Sustained upper notes retain exact evidence without an unsupported pedal-accompaniment label. |
| OBS-17 | Fixed | m.47 full beamed parent includes hidden opening n1263; local arpeggio child remains exact. |
| OBS-18 | Fixed | Full written marking context supplies clipped parent identity, local membership and practice selections. |

Fresh review entry point: `artifacts/runs/audit_fixes_2026-11-03/`.

## Purpose and review agreement

Capture the user's thoughts across examples before deciding what to change.
Preserve the distinction between observations, suggested explanations, possible
design directions and unresolved questions. Look for general gaps in the musical
representation and detection philosophy, rather than accumulating isolated patches.
These notes are research/review evidence, not accepted implementation requirements.

Append new observations with stable IDs and score locations. Preserve corrections
and uncertainty rather than silently replacing earlier interpretations. At the
end of the review, synthesize recurring patterns, counterexamples and competing
explanations into a design brief; do not convert each entry into a detector rule.
Do not modify detectors merely because an observation has been recorded.

## Current review format — 2026-10-29

Continue this audit with full source measures and object constituents highlighted
in red. Current report links and superseded report roots are maintained in
[object notation](object_notation.md#current-review-entry-points-and-retired-reports).
The current review is `audit_fixes_2026-11-03/reviews/`, superseding the earlier
grouped, random and targeted-fix runs as review entry points. Older paths below identify original evidence, not the
current presentation. Preserve them and existing observations. Record the exact
report path with new observations; distinguish rendering changes from detector
changes and review findings from possible explanations.

## Review evidence

Piece: Debussy, *Clair de lune*.
Source: `data/scores/reference/debussy_clair-de-lune.musicxml`.
Reviewed reports: `artifacts/runs/random_analysis_review_2026-10-27/`;
original saved extraction:
`artifacts/runs/object_notation_validation/2026-10-25T22-20-33-674202+00-00/bundles/`.
The extraction uses independent two-measure windows. Subsequent rendering fixes
preserved the saved detection results. Distinguish detection findings below from
the timing/voice preservation bugs already found in the notation exporter.

## Observations, preserving the user's interpretation

### OBS-01 — m.36: a note shared by the bass-clef voices was omitted

User observation: an isolated detected object left out a note present in both the
upper and lower voices of the bass clef. The note's pitch, onset and source IDs
have not yet been identified in this log.

Question to retain: does membership incorrectly force a shared note into only one
musical part, or is this a different selection/separation failure? Do not assume
the cause, or infer how many written note events represent the shared note.

### OBS-02 — mm.19–20: chord landing and leap to chord feel like one object

User observation: reporting `chord_landing` and `leap_to_chord` as different
objects feels unnatural when they describe the same arrival.

Suggested direction: a chord-landing object could describe the departure it was
approached from as an attribute/relation, including leap character where supported.
Not every chord landing follows a large leap; a leap must not become a requirement
for recognizing a landing. No final decision has been made about whether departure
notes belong to the object itself, its context, or a separate transition relation.

Focused code inspection confirmed that one bass-to-chord gesture can currently
emit both categories. Some branches already carry departure/destination IDs and
movement descriptors, but this does not establish that all reported pairs are
duplicates. Review musical identity and boundaries before choosing deduplication.

### OBS-03 — mm.19–20: octave-doubled melody with an embedded inner line

User observation: an intervallic-melody result seems confused by a right-hand
octave-doubled melody with an inner voice. Here the inner line is not a separate
MusicXML voice, although similar following measures encode it as a separate voice.

Inspection of the saved bundle supports a specific failure mechanism: a
register-ranked candidate alternates between lower octave tones and inner tones
as chord sizes change. The same bundle also contains octave-doubled melody
objects. This is evidence of incompatible candidate interpretations coexisting,
not evidence that the whole system failed to find the doubled melody.

Question: how should a perceived line remain continuous when MusicXML voice
labels and its rank among simultaneous notes change? Rank and written voice
identity should be evidence, not sufficient definitions of a musical line.

### OBS-04 — mm.63–64: melody over harmonization within the right hand

User observation: lower right-hand voices and the melody appear mixed together.
The perceived melody consists of the top notes, encoded as a separate MusicXML
voice on some beats but not others. The listener still hears it as a distinct line.
The passage is melody with harmonization entirely in the right hand.

Suggested direction: represent the combined musical situation, possibly as a
special object or kind of chord passage that carries a melody over chords in one
hand. This is a candidate representation, not a decision to add another category.
Keep open whether the relationship between identified parts is sufficient.

### OBS-05 — mm.63–64: pedal-point accompaniment appears overcalled

User observation: a detected pedal point seems to arise mainly because a note is
shared between chords. A common chord tone does not, on its own, establish the
musically distinct accompaniment the user expects from this label.

Preference expressed: pedal-point detection is relatively low priority unless
the pedal is long, distinct and in the bass clef. The user explicitly remains
uncertain about hard-coding these conditions. Treat them as examples of salience
and musical function to investigate, not mandatory duration/register/staff rules.

### OBS-06 — mm.63–64: melodic character and competing melody claims

Initial user observation: something is called stepwise melody despite sounding
clearly intervallic.

Clarification during the same review: this object does isolate the actual melody.
However, the system also emits an overlapping intervallic-melody object that uses
some of the same notes. Thus melody separation partly succeeded; the remaining
issues include character labeling and competing/overlapping interpretations.
Do not replace this clarification with the blanket claim that melody was missed.

Suggested distinction: “the melody” as a principal musical role, versus a
“melodic line” as a sequence that need not carry that role. Terminology is open.
The user expects one principal melody in most intended cases while acknowledging
that simultaneous melodies can occur. Do not impose a universal one-melody cap
or prohibit meaningful overlapping parts. No code inspection of mm.63–64 has yet
established the precise source of these competing detections.

### OBS-07 — mm.57–58: accompaniment membership and phrase-level cohesion

User observation: the detected arpeggiated accompaniment leaves a few notes out
of the line. The phrase marking should provide stronger evidence for keeping
the musical group together. The omitted notes and exact marking endpoints have
not yet been identified by source event IDs in this log; the cause is unverified.

Proposed general principle from the user: objects under a phrase marking should
rarely be broken apart. The marked notes should usually belong to the same
musical object **in some way**. A phrase mark is strong evidence of musical
grouping, rather than merely decoration or a place to split candidate streams.
This is a strong preference with exceptions, not a universal merge rule.

Important qualification: dividing an object into subparts can legitimately divide
the marked phrase. Preserve a higher-level relationship or parent grouping rather
than requiring every child to cover the entire phrase. The user has not specified
that all marked notes must share one flat object category or musical role.

Open interpretation questions: which part/line does the marking govern when
voices overlap, and what is its relationship to notes on another staff? Distinguish
the user's phrase interpretation from the MusicXML encoding: verify whether the
relevant span is encoded as a phrase mark, a slur, or another marking before
proposing implementation. Do not generalize this observation into treating every
short articulation slur as a complete musical phrase. No detector changes yet.

### OBS-08 — mm.19–20: repeated octaves are not a repeated chord pattern

Follow-up review of the context-rendered report, 2026-10-29: repetition of a
single pitch class in octaves (described by the user as G) does not warrant
“Repeated chord pattern.” The screenshot identifies
`mo:repeated_chord_accompaniment:right:327/4:0115`.

Confirmed code-level permissiveness: `_detect_repeated_chord_accompaniment` in
`src/gradus/score_understanding/musical_objects.py` accepts simultaneous groups
with at least two notes and groups recurring exact pitch sets. It does not
require distinct pitch classes, so an octave pair qualifies. Distinguish
repeated attacks, octave doubling and chordal repetition before assigning the
pattern label. This observation does not establish a universal minimum of three
notes for chords; non-octave dyads need separate consideration.

### OBS-09 — mm.19–20: the melody is tripled across both hands

User observation: the melody labeled octave-doubled also appears in the left
hand, making three simultaneous melodic copies. Recognition should account for
the complete doubling relationship across hands, while preserving each copy's
written events and register.

Confirmed limitation: the principal-melody detector searches each selected
onset's stream context for one partner exactly twelve semitones below the top.
That representation cannot describe an additional copy in another hand. The
specific left-hand event correspondence still needs an event-level audit.
Do not equate every shared pitch class across hands with melodic doubling:
require sustained correspondence of rhythm and contour, with explicit handling
of timing differences and partial participation. This extends OBS-03 beyond
within-hand voice interpretation to cross-hand musical identity.

### OBS-10 — mm.19–20: chord rearticulation is being called a landing

User observation: some “Chord landing” detections are repetitions of the chord.
A repeated attack alone should not establish a new arrival.

Confirmed code-level permissiveness: `_detect_leap_to_chord_and_landing` creates
an arrival from each qualifying destination group. It finds a preceding group
and measures register movement, but has no repeated-pitch-set exclusion for
non-octave destinations. Its small-movement suppression applies only to octave
destinations. Exact offending source-event pairs remain to be audited.

The general distinction is transition versus rearticulation, rather than merely
leap versus no leap. An arrival can occur without a large leap (OBS-02), but
needs positive contextual evidence beyond simultaneity. Returning to the same
chord after intervening material may still be an arrival; do not globally
suppress every recurring harmony. No detector changes made for OBS-08–10.

### OBS-11 — mm.37–38: present recurring short figures as a series

User observation (2026-10-30): three short, approximately one-beat arpeggiated
figures should be presented together as a “series of <object-name>.” Repeated
instances of the same object within a short span are a useful grouping candidate.
The user explicitly wants the underlying musical objects retained separately and
asks that risks of generalizing this policy be considered before implementation.

Reviewed report:
`artifacts/runs/random_context_review_2026-10-30/reviews/window_018_m37-38/review.md`.
The exact three occurrence IDs are not yet identified. Do not equate repeated
appearances of the same occurrence in different passage sections with distinct
figures: this report repeats some occurrence IDs across sections.

Candidate direction: a reversible presentation group referencing distinct child
occurrences, with a combined context preview and expandable individual details.
Group membership should consider a continuing part, temporal/rhythmic proximity,
compatible figure character and intervening material, not merely equal labels.
Different pitches need not prevent a series; adjacency need not establish one.
Preserve overlaps, exceptions and exact child membership. A presentation series
does not by itself assert a phrase, one musical function or identical figures.

Risks to evaluate: grouping separate simultaneous voices; chain-merging an entire
piece via successive short gaps; hiding meaningful interruptions or local errors;
combining alternative/duplicate detector claims; and artificial series boundaries
at independent analysis-window cuts. Prefer a single presentation grouping layer
initially; do not recursively manufacture “series of series.” No grouping code
changed in response to this observation.

### OBS-12 — source clefs must survive score-context rendering

User requirement (2026-10-30): excerpts must use the source score's actual clefs
for each staff, including treble clef on both staves. Do not substitute bass clef
because the staff is lower or the inferred hand is left. No exact offending
preview or source location has yet been identified by the user.

Focused inspection: `src/gradus/output/context_notation.py` copies attributes
inside displayed measures and inserts preceding inherited state. Its gate checks
original measure bodies but removes the inserted inherited-attributes block
before comparing. Thus corruption of inherited clefs is not independently checked
by that comparison. Existing context tests check an inherited lower-staff clef
line, but do not establish treble-on-both-staves fidelity or rejection of a wrong
inherited clef.

Needed verification: independently derive effective source clefs per staff at the
cut and at each in-excerpt change; compare sign, line and octave displacement,
staff mapping and exact change position. Add double-treble and mid-measure-change
fixtures; deliberately mutate/delete an inherited clef and require failure.
Keep serialized MusicXML checks distinct from SVG/visual engraving checks: correct
XML alone does not prove the renderer displayed the clef correctly. Preserve
unusual/source-declared clefs rather than guessing from hand or register.

### OBS-13 — m.37: shared RH pitches lose their upper-voice quarter-note reading

User observation (2026-10-30), attached screenshot at “En animant”: on beats
1, 2 and 3, the notes described as C, Eb and Gb each belong to an upper voice
as quarter notes while also occurring in a lower voice as dotted eighth notes.
The upper-voice notation appears missing. Preserve both simultaneous written
occurrences and their different durations; shared pitch/onset is not identity.

Reviewed report context:
`artifacts/runs/random_context_review_2026-10-30/reviews/window_018_m37-38/review.md`.
Exact screenshot occurrence/asset is not identified yet. User-provided attachment:
`codex-clipboard-a043384e-4839-4369-8e54-1962a037dcfd.png`.

Confirmed source/bundle evidence: m.37 contains separate voice-1 quarter notes
and voice-2 dotted eighths at measure-relative quarter offsets 0, 3/2 and 3
(the three compound beats in 9/8). Source/bundle pairs are:

- `n950` (`e1:n950`, voice 1, duration 1) and `n956` (`e2:n956`, voice 2, duration 3/4).
- `n952` (`e12:n952`, voice 1, duration 1) and `n960` (`e13:n960`, voice 2, duration 3/4).
- `n954` (`e23:n954`, voice 1, duration 1) and `n964` (`e24:n964`, voice 2, duration 3/4).

All six events survive in the saved bundle. This does not yet establish whether
the offending object excludes upper-voice constituents, or whether an excerpt or
engraver hides their distinct stems/durations. Do not diagnose event loss in
normalization from this screenshot alone. The source spells the three pitches
C#6, E6 and G#6; retain the user's C/Eb/Gb identification separately until the
screenshot's effective clef/key and displayed spelling are checked (OBS-12).

Required regression case: same pitch/onset in two voices, quarter versus dotted
eighth, with independent following rhythms. Check both source identities, exact
voice/duration preservation and visible readability of both voice rhythms in SVG.
A passing MusicXML membership/timing audit alone cannot prove visible completeness.

## Emerging hypotheses — provisional, not a final synthesis

1. **Written voices and perceived musical parts are different layers.** OBS-03
   and OBS-04 suggest musical identity should survive changes in voice labels,
   chord density and rank. OBS-01 may concern shared participation, but its cause
   is not yet established. Preserve source notation independently of inference.
2. **Candidate patterns are being surfaced as musical roles too readily.**
   OBS-03 and OBS-06 suggest the system needs a way to compare or reconcile
   competing line candidates, with uncertainty, before presenting several as
   melodies. Keep alternatives available as evidence without asserting all of
   them as independent parts. Counterpoint is an essential counterexample.
3. **A flat list may mix objects, attributes and relationships.** OBS-02 raises
   arrival versus approach; OBS-04 raises melody versus its harmonization;
   OBS-06 raises principal role versus interval character. Adding more labels
   could repeat the same problem unless their relationships become explicit.
4. **Local repeated features may be mistaken for salient musical functions.**
   OBS-05 suggests common-tone evidence needs duration, continuity and contextual
   distinctness before it warrants a pedal-point role. OBS-06 may reflect a
   related gap between interval statistics and perceived melodic character.
5. **Grouping evidence may need to constrain membership, not only boundaries.**
   OBS-07 suggests a phrase-level grouping should help prevent unexplained gaps
   in a detected line. A hierarchy could preserve this cohesion while permitting
   different internal patterns and subparts. Combined with OBS-03/04, this raises
   whether local pattern detectors are fragmenting an ongoing part when its
   surface changes. The marking's scope and exceptions still need examples.

## Questions for the eventual synthesis

- What establishes continuity of a perceived part when notation changes? When
  should shared events support more than one part rather than force exclusivity?
- What separates a candidate line, a principal melodic role, doubling,
  harmonization and a texture relationship? Can existing representations express
  these distinctions before adding object categories?
- When are overlaps compatible musical layers, alternatives, or duplicates?
  What evidence could select a principal melody without suppressing counterpoint?
- Which properties describe one object, and which belong to a relation between
  objects? What do departure and arrival mean for exact constituent membership?
- What constitutes musical salience, and how much context is necessary? Could
  independent window boundaries contribute to these failures?
- How should phrase/grouping marks support membership completeness and continuity,
  while retaining subparts, overlapping voices and uncertainty about mark scope?
  When does a gap inside a marked group require an explanation, and when is it
  evidence that the group contains multiple parts rather than one flat object?
- Which contrasting examples would falsify a proposed general rule: polyphonic
  melodies, moving inner parts, octave doubling, common-tone chord sequences,
  and sustained or reiterated pedals in different registers?

Continue gathering examples before resolving these questions or writing an
implementation plan.

## Implementation follow-up — 2026-10-30

OBS-08 and OBS-10 now have targeted pitch-class/rearticulation corrections.
OBS-09 has conservative complete cross-hand octave-copy correspondence, with
separate copy membership. See the [policy details](semantic_detection_policy.md#audit-fixes--2026-10-30).
These are implemented mechanisms awaiting human review, not declarations that
all original observations are resolved. OBS-01 remains open. Object overflow and
larger musical grouping remain a separate design concern; this revision does not
introduce groups of arrivals or suppress legitimate local objects to reduce counts.

## Presentation and clef follow-up — 2026-10-30

OBS-11 now has a conservative, reversible series presentation layer with exact
child references and union previews; see [policy and limitations](presentation_groups.md).
The mm.37–38 example remains unconfirmed as three distinct stored figures: repeated
passage references must not be counted as distinct occurrences. No detector has
been changed to manufacture this grouping. The overview removes repeat display.
OBS-12 now has independent inherited-clef mutation checks, in-measure position
checks and a real-renderer double-treble test. This addresses a confirmed validation
gap; it does not establish which preview caused the user's original observation.
OBS-13 remains open for identification of the exact offending object/SVG.

### OBS-18 — marked-span parents and clipped review windows (initially deferred)

User review of mm.3–4: long phrase-like arcs should supply at least one level of
musical/practice grouping, above smaller figures. Inspection found a source slur
from m.2 beat 2 to m.4 beat 2; its starting event is outside the independent mm.3–4
window, leaving its endpoint mapping unresolved. Current markings chiefly support
candidate/subdivision boundaries and narrowly scoped arpeggiated parents; the
presentation-series layer does not consult markings. General marked-span parents
and preservation of their identity across clipped review windows remain a design
candidate. The user explicitly deferred implementation to gather more examples.

## Additional mm.33–34 review — 2026-11-03

Report: `artifacts/runs/random_grouped_review_2026-11-03/reviews/window_016_m33-34/review.md`.
Screenshot: `codex-clipboard-e8f4239f-3375-4bed-a04c-3456097fcc94.png`.

### OBS-14 — shared noteheads must visibly show selected-object membership

User observation: a note belonging to the referenced object does not get a red
notehead when it simultaneously belongs to both written voices. The screenshot
shows red selected notation alongside black shared heads. This extends OBS-13's
visual voice-preservation concern. The exact SVG/occurrence mapping is not yet
confirmed. Checking XML note color alone cannot prove the shared glyph is red.

Desired visual contract: if an engraved shared head represents at least one
selected written occurrence, that visible head should show the selection. Preserve
each written occurrence's voice, duration, ID and membership independently; do not
silently add the unselected occurrence to the object's constituents just to color
a merged glyph. Regression checks need actual rendered head/glyph coverage,
including tied segments and different-duration unisons, not red stems alone.

### OBS-15 — low LH line suggests a bass role, not just interval character

User interpretation: the left-hand “Mixed melodic line” should be called a
bassline. The user is uncertain about making this a hard-coded register/hand rule.
There are two LH mixed-line occurrences; the exact one intended is unconfirmed.

Focused bundle inspection:
- `mo:melodic_line:left:69121/480:0045`: Eb2, D4, Eb4, Ab3, written voice 6,
  sources n874, n895, n896, n897; interval path +23, +1, -7 semitones.
- `mo:melodic_line:left:69841/480:0043`: Gb4, F4, D4, Eb4, written voice 5,
  sources n870–n873.

The first starts in the bass but is not uniformly low: the 23-semitone jump may
raise a part-continuity question before applying a bassline label. Candidate
approach: infer bass role separately from mixed/stepwise/intervallic shape, using
register relative to concurrent parts, continuity and harmonic/rhythmic function.
Left hand or low absolute pitch alone is not sufficient. No relabeling performed.

### OBS-16 — sustained upper melody may be overclaimed as pedal accompaniment

User questions multiple high-RH pedal-point labels and associates pedal points
primarily with long bass notes. This revisits OBS-05 on fresh corrected extraction.

Two distinct stored occurrences are confirmed:
- `mo:pedal_point_accompaniment:right:69121/480:0051`: Gb5, voice 1,
  e1:n847, written segments n847/n848, duration 9/4 quarter units.
- `mo:pedal_point_accompaniment:right:71281/480:0052`: Bb5, voice 1,
  e28:n875, duration 3 quarter units.

Both contain one sustained logical event, not repeated attacks. The detector's
stable-stream duration and concurrent pitch-set-variation checks qualify them;
these checks do not establish that changing pitches constitute changing harmony,
or that the held note plays an accompaniment rather than principal-melody role.
Separate occurrences from repeated appearances under passage headings.

Upper/inverted pedals are musically possible, so a bass-only rule would discard
valid cases. The stronger question is harmonic function and claim strength:
preserve sustained-tone evidence without automatically asserting pedal-point
accompaniment. Harmonic context and melodic-role review remain needed here.
Reference: https://musictheory.pugetsound.edu/mt21c/PedalPoint.html

These observations are review evidence and candidate directions; no runtime
changes were made in response to this feedback.

### OBS-17 — m.47: hidden shared onset survives import but misses the arpeggio figure

User observation (2026-11-03): the long RH E5 also has a simultaneous sixteenth
occurrence belonging to the following beamed figure. Investigate why the figure
fails to recognize that participation. Screenshot:
`codex-clipboard-9a9e1d94-2b9d-4933-aab9-23a0c1b849d0.png`.
Report: `artifacts/runs/random_grouped_review_2026-11-03/reviews/window_023_m47-48/review.md`.

Confirmed for the first m.47 RH figure (source spells Eb5):
- Upper voice 1: n1260 / e1:n1260, dotted half, duration 3 quarter units.
- Lower voice 2: n1263 / e2:n1263, simultaneous sixteenth, duration 1/4,
  explicitly `print-object="no"` in the source, beginning both sixteenth beams.
- Both survive separately in the normalized/saved events. The lower occurrence
  also appears in several texture relationships, so it is not globally missing.
- The lower voice next drops an octave to Eb4, n1264 / e5:n1264. The derived
  melodic interval correctly records -12 semitones in written voice 2.
- The displayed marked arpeggiated parent
  `mo:arpeggiated_accompaniment:right:99481/480:0138` contains only n1264–n1268.
  Its source slur begins on n1264, one sixteenth after the hidden onset.
  Thus its slur-based scope cannot by itself recover n1263; the octave departure
  also falls outside the local thirds-based arpeggio cell.

Separate two mechanisms: constituent coverage of the larger beamed/rhythmic
figure versus visualization of a selected hidden occurrence at a visible shared
head. `print-object="no"` is source engraving information, not proof that a note
is musically absent or should be removed from pattern detection. Beam membership,
stream rhythm and supported parent/subpart relations are relevant grouping
candidates; no automatic neighboring-note inclusion or global unhiding policy is
accepted. Keep upper/lower event identity and durations separate.

Regression should check that a beam-begin hidden unison plus octave departure can
belong to a larger figure even when the local arpeggio/slur begins later, and that
selection of the hidden member can be communicated without changing source
musical identity. This is an investigated membership gap, not just the red-head
rendering issue in OBS-14. No runtime changes made during this review.


## Additional mm.5–6 review — 2026-11-05

### OBS-19 — phrase opening note excluded from the selected group

User observation: the first note of the phrase is excluded in the displayed
example. In the screenshot, the opening RH beamed note at m.5 remains black
while the following notes are red. The user expects that opening note to belong
to the phrase/group being reviewed.

Report: `artifacts/runs/random_grouped_review_2026-11-05/reviews/window_002_m5-6/review.md`.
Screenshot: `codex-clipboard-b5b77617-dc80-4d7f-9e37-33cdd387a79b.png`.
The report's leading source-marked slur group is `source:482141c1b29f7dba`,
with preview `notation/object_45f4d56a8ba6be84.svg`; it lists the clipped source
span as n54 → n73 but its displayed selection starts at m.5, beat 1 1/3.
This is a candidate match to the screenshot, not a confirmed asset identification.

Track as an opening-note coverage issue. Investigate whether the first note is
absent from selected membership or present but not visibly highlighted, and
check source-marking endpoint mapping before assigning a cause. A source slur's
scope alone does not establish the full perceived phrase. Do not automatically
include neighboring notes without supporting evidence. Related to OBS-07,
OBS-14 and OBS-18; the cause in this example remains unconfirmed.
No runtime changes made in response to this observation.


### OBS-20 — slow neighbor motion overclaimed as a trill-like ornament

User observation (2026-11-05): the m.5 example does not sound/feel like a trill
because it is not fast enough. The user also questions the usefulness of an
object category called “trill-like figure,” or the combined
“Turn/mordent/trill-like figure” label. Speed should be considered before
asserting a trill interpretation. This is a review concern and candidate
criterion, not an accepted numeric threshold or a decision to remove the category.

Report: `artifacts/runs/random_grouped_review_2026-11-05/reviews/window_002_m5-6/review.md`,
Component 3; occurrence `mo:turn_mordent_trill_like_figure:right:37/2:0042`,
m.5 beat 1 1/3 → beat 2 1/3, confidence 0.52.
Preview: `notation/object_488df130ce956388.svg`.
Screenshot: `codex-clipboard-642f7b7a-b5cb-4576-a88b-35f16d2e0edf.png`.
The report explicitly lists `no_explicit_ornament_marking` and
`heuristic_neighbor_motion_only`; those caveats do not make the displayed
ornament label musically convincing to the user.

Candidate direction: distinguish observable neighbor/alternating pitch motion
from its interpretation as an ornament. Evaluate actual onset rate using tempo
where supported, rhythmic density relative to the surrounding line, and explicit
ornament notation before claiming a trill. Keep trill, turn and mordent semantics
distinct rather than assuming a single speed rule validates the combined label.
When tempo or other evidence is insufficient, preserve the motion evidence and
uncertainty without overclaiming the ornament role. Whether this should be an
independent object, an attribute of a melodic line, or a more neutral figure
label remains open. Contrast this slow example with rapid alternation and
explicitly notated ornaments before choosing a policy.
No detector or label changes made in response to this observation.


### OBS-21 — mm.19–28: a transition hotspot and nonlocal repeated chords

User observation (2026-11-27): mm. 19–24 build in a crescendo, with long
left-hand bass entries under an octave-doubled melody and inner voices;
mm. 25–26 are high delicate rolled chords at the peak and through the
diminuendo; m. 27 begins a new arpeggiated texture. The graph's mm. 26–27
highlight straddles these different tasks, so it should not be the first
isolated practice excerpt. The user also hears no meaningful recurring-chord
practice object in the snippet despite repeated-chord bubbles being offered.

Fresh source: `data/scores/reference/debussy_clair-de-lune.musicxml` through
`build_score_ir`, `build_semantic_bundle`, and the current dashboard/analysis
view and idea selector. Adjacent two-measure graph composite values are
0.286 (mm. 25–26), 0.426 (mm. 26–27) and 0.382 (mm. 27–28). The central
window combines m. 26 chord span/register and diminuendo evidence with m. 27
short-note and coordination signals; it ranks second among five graph peaks.
This explains the selection algorithm, not a pianist-approved boundary.

The four `repeated_chord_accompaniment` occurrences overlapping the mm. 26–27
analysis view have zero constituent events in that selection. One spans
attacks in mm. 1, 9, 35, 36, 56 and 59. The detector groups matching pitch
sets at distant locations without enforcing local recurrence or a repeated
rhythmic profile; the view uses broad span overlap; and the practice-idea
selector ignores the recorded `accompaniment_role_unresolved` caveat. The
bubble UI removes that caveat in its friendly label. The full chain creates
an apparently local “Repeating chord pattern” without local evidence. The
underlying four occurrences should not be interpreted as findings for
mm. 19–28. See `docs/assistant_demo_passage_discussion.md` for the local
object-family counts and teaching context.

Candidate general policy: distinguish a high-scoring graph window from a
section-aware practice entry point, and require selected constituent events
and bounded recurrence before promoting a repeated-chord candidate. Preserve
full event identities and unresolved-role diagnostics. The minimum local span,
rhythmic equivalence rule, and whether a resolved repetition is a top-level
Practice Object remain open decisions. No detector or UI change was made
for this observation.
