# Practice Object Review Notes

**Status:** evolving design evidence. These are pianist/owner interpretations
of selected score excerpts, not validated labels or accepted detector
requirements. Add future passage comments here and keep the original reading
separate from any software interpretation.

**Purpose:** compare the user's musical reading with current Gradus analysis,
identify repeated design principles, and turn those principles into questions
for the practice-object model and GUI. The five random excerpts and five
hotspot excerpts are linked from
[`artifacts/runs/practice_object_review_2026-11-22/index.md`](../artifacts/runs/practice_object_review_2026-11-22/index.md).
An additional seeded review of ten OKTAV piano arrangements (five difficult
hotspots and five random windows) is available at
[`artifacts/runs/oktav_practice_object_review_2026-11-22/index.md`](../artifacts/runs/oktav_practice_object_review_2026-11-22/index.md).

## Working terminology

- **MusicalObject** means a detected score occurrence or lower-level piece of
  evidence in the analysis. Keep its event identity, timing, source, and
  uncertainty.
- **Practice Object** means the user-facing, selectable unit of music that
  makes sense to work on. It may gather several MusicalObjects or notes into a
  coherent phrase, figure, voice, or coordinated texture. It may have
  selectable children or practice modes.
- **Practice Lab** means the user-controlled workspace for selecting a Practice
  Object, breaking it into useful pieces, choosing what to focus on, and
  generating practice material.

The Practice Object should not be treated as a new name for every
MusicalObject. One can be made from several detections; one detection can also
be a child or supporting detail of a larger Practice Object. The intended
first-view target is usually two to four useful Practice Objects when the
passage supports them. That is a design target, not a quota: return fewer when
the score gives fewer coherent options.

## Owner's readings so far

### Random 01 — Schubert, Minuet D 600, mm. 21–23

- **Observed:** left hand plays staccato octaves through a phrase. The right
  hand contains two voices, each of which is a monophonic melody.
- **Possible presentation:** the phrase itself is a meaningful parent unit.
  For a more detailed practice choice, expose three parts: left-hand staccato
  octaves, lower right-hand voice, and upper right-hand voice.
- **What this tests:** one hand can contain two separately practiceable voices;
  a useful Practice Object can be a phrase rather than one repeated gesture;
  a parent can be decomposed into coordinated or independent parts.

### Random 02 — Chopin, Mazurka in A-flat, Op. 7 No. 4, mm. 17–19

- **Observed:** the left hand plays a phrase of three-note chords with
  nontrivial movement. The right hand plays a monophonic melody with rhythmic
  variety. Crescendo and accents add musical shaping demands.
- **Possible presentation:** one phrase-level left-hand chord Practice Object
  and one right-hand melody Practice Object. The latter can expose the
  rhythmically more complex moments as child selections or practice focuses.
- **What this tests:** phrase-level units can coexist with smaller, optional
  focuses; dynamics and accents can affect how a unit is practiced without
  necessarily becoming separate note-group objects.

### Random 03 — Satie, Gnossienne No. 5, mm. 3–5

- **Observed:** the left hand repeatedly jumps into chords.
- **Possible presentation:** a phrase of chord jumps, rather than one
  user-facing Practice Object for every jump.
- **What this tests:** repeated local gestures should often be constituents of
  a single phrase-level unit. The Lab can still let the pianist work on one
  transition or a smaller run of transitions.

### Random 04 — Mozart, 12 Variations on “Ah, vous dirai-je Maman,” K. 265,
mm. 262–264

- **Observed:** the bass moves through changing harmony using octaves, making
  the hand travel. The right hand plays sixteenth-note figures that begin
  off the beat and call for rhythmic precision; the style also calls for
  exactness.
- **Possible presentation:** one phrase-level right-hand figure Practice
  Object and one bass Practice Object. The owner is still deciding whether the
  bass unit is best described as the octave phrase, the bass line, or a parent
  bass-line unit with an octave-focused child.
- **What this tests:** distinguish a musical-role container (bass line) from a
  salient practice feature (octave movement). Stylistic interpretation may
  inform a practice option, but should not be asserted as a detected score
  fact.

### Difficult 01–02 — Debussy excerpts

The owner reports that the rendered notation has apparent errors, including
missing notes and quarter notes where eighth notes are expected. Treat the
images for these excerpts as unreliable and do not use their apparent notation
to settle Practice Object boundaries.

**Known rendering provenance:** these review PNGs were created from cropped
MusicXML by converting through `musicxml2ly` and LilyPond after removing
directions and spanner marks to get around renderer failures. This pipeline is
not the GUI's normal notation renderer and is not yet verified as
notation-faithful. The mismatch may come from cropping, conversion, source
MusicXML, or their interaction; its cause is unresolved. Re-render from the
original score with a validated excerpt pipeline before interpreting these
two images.

### Random 05 — Mussorgsky, “Catacombae,” mm. 5–7

- **Observed:** left-hand octaves are sustained and move comparatively little,
  so they seem less practice-worthy than faster octaves with larger travel.
  The right hand plays chords with a separately notated inner voice, but the
  chord movement is limited. The passage's stronger focus is the quick
  dynamic contrast from *p* to *ff* and back to *p*. The right hand is also
  written in bass clef, placing it lower than usual.
- **Possible presentation:** do not rank the octave or chord texture as a
  primary practice object just because those patterns are detectable. Surface
  the abrupt dynamic plan and the unusual right-hand register as score-local
  context or practice focuses. Preserve the separately notated inner voice
  when describing the texture.
- **What this tests:** rank practice relevance using tempo, travel, and
  movement rather than occurrence count alone; include dynamic shape and
  register/clef as meaningful context even when they are not independent
  note-group objects.

### Difficult 03 — Chopin, Prelude in E minor, Op. 28 No. 4, mm. 17–18

- **Observed:** the left hand plays a moving chord sequence with frequent
  changes and accidentals; the right hand carries a monophonic melody. The
  left hand also makes a prominent jump at the start of the second measure.
- **Possible presentation:** treat the left-hand chord sequence as the parent
  Practice Object. The large jump is a salient child/sub-object that can be
  highlighted and given a focused exercise in the Practice Lab, while
  remaining part of the chord sequence. The right-hand melody is a separate
  phrase-level candidate.
- **What this tests:** a locally important event may deserve special treatment
  without becoming a top-level Practice Object separate from its phrase.
  Accidentals and frequent chord changes can describe the phrase's reading
  demand without requiring one object per chord.

### Difficult 04 — Beethoven, Für Elise, mm. 80–81

- **Observed:** the left hand makes one large jump with a short rest before it;
  the tempo makes the preparation time feel limited. The right hand plays an
  arpeggio figure in triplets. The second measure repeats the same right-hand
  figure an octave higher.
- **Possible presentation:** show the repeated arpeggio as a meaningful
  relationship within one two-measure figure (or as two linked occurrences),
  and explicitly tell the pianist that it returns an octave higher. Keep the
  left-hand jump as its own local focus if helpful.
- **What this tests:** detect exact or near-exact local recurrence under
  transposition and explain the transformation in plain musical language.
  Repetition can organize a Practice Object and help the pianist anticipate
  the second occurrence; it need not create a separate clickable object for
  every note group.

### Difficult 05 — Mozart, Sonata in C major, K. 545, I, mm. 32–33

- **Observed:** both hands contain rapid sixteenth-note scalar phrases. The
  material is idiomatic and relatively predictable in contour/intervals, but
  still needs clarity and evenness.
- **Possible presentation:** identify the scalar phrases in both hands and
  leave open whether to offer them as two hand-specific Practice Objects, a
  coordinated parent with two children, or both. The key concern is clarity,
  not a claim that the interval patterns are unusually complex.
- **What this tests:** do not equate note speed or density with unusual
  musical complexity. Practice choices should reflect the actual demand
  (clarity/evenness) and preserve the option to work hands separately or
  together.

### OKTAV 01 — Back to the Future, mm. 30–33

- **Observed:** the left hand has a string of half-note chords, followed by
  different material in m. 32. The right hand plays an octave-doubled melody
  that repeats in m. 31, with large jumps into chords and a distinctive rhythm
  (two sixteenths followed by quarter-note triplets, identified in m. 29).
- **Possible presentation:** one left-hand chord object for the half-note
  sequence and another for the m. 32 material. Treat the right-hand melody as
  its own object, with the large jumps and m. 29 rhythm as selectable
  sub-objects.
- **What this tests:** melodic repetition, hand-specific boundaries, and
  whether local technical/rhythmic challenges belong under a phrase-level
  parent.

### OKTAV 02 — Anti-Hero, mm. 64–67

- **Observed:** the piece is relatively easy overall, but the syncopated
  sixteenth-note rhythm may challenge beginners. The right hand forms two
  question-and-answer phrases, mm. 64–65 and 66–67. The repeated half-note
  bass line spans both; its largest leap is at m. 65, beat 3.
- **Possible presentation:** offer two right-hand phrase objects and one
  bass-line object spanning them, with the m. 65 leap highlighted as a
  sub-object or focused exercise.
- **What this tests:** different hands can have different object boundaries;
  learner level changes which features deserve attention.

### OKTAV 03 — Wild World, mm. 32–35

- **Observed:** in the right hand, mm. 33 through beat 2 of m. 34 form one
  unit around a recurring sixteenth-note pattern; beat 3 of m. 34 feels like a
  change. The remaining right-hand passage through m. 35 is another unit, with
  melodic leaps and syncopated sixteenths in its final two beats. The bass is
  simple and can remain one object across both right-hand units.
- **Possible presentation:** let the pianist work the two right-hand objects
  separately, add the bass line to each, then connect the right-hand units
  while retaining the bass as a continuous part.
- **What this tests:** the Practice Lab may need a practice sequence that
  relates objects with different boundaries, rather than forcing every part
  into one shared segmentation.

### OKTAV 04 — Rathlin from a Distance, mm. 28–31

- **Observed:** the left hand appears to have five quarter notes in m. 28
  despite a 4/4 marking; this needs score/render verification. The right hand
  plays a melody in thirds. The full snippet feels coherent as one object, but
  it is unclear where to subdivide. Longer notes may offer useful anchors.
- **Possible presentation:** keep the full passage selectable while testing
  longer-note boundaries as a subdivision cue, not an automatic rule.
- **What this tests:** sustained notes may mark useful practice boundaries;
  an extended, consistent texture still needs phrase-sized user-facing units.

### OKTAV 05 — Remembrance, mm. 41–45

- **Observed:** mm. 41–43 pair a left-hand triplet-arpeggio ostinato with
  stepwise right-hand sixteenth-note sextuplets. Each measure repeats the
  pattern four times. In mm. 44–45 the bass ostinato continues while the right
  hand changes to a more varied melody, with a syncopated/dotted moment on
  m. 44, beats 3–4, and a rolled chord in m. 45.
- **Possible presentation:** offer the repeated two-hand pattern as a
  coordinated unit with hand-specific subparts; continue the bass object into
  mm. 44–45 while exposing the changed right-hand line and its rhythmic and
  rolled-chord focuses.
- **What this tests:** repeated patterns can be isolated and connected, while
  a change in one hand need not end the other hand's object. Local expressive
  events can call for deliberate practice without becoming top-level objects.

### OKTAV 06 — Test Drive, mm. 25–32

- **Observed:** the left hand moves through large leaps, including m. 26,
  beat 4, into m. 27, beat 1, and the transition from m. 27 to 28. The first
  three measures feel like one bass practice unit; the later whole-note
  movement should be connected rather than split into one object per note.
- **Possible presentation:** retain a larger left-hand passage object, with
  the two measure-to-measure jumps as focused, separately exercisable targets.
  The exact boundary of the later whole-note section remains unresolved.
- **What this tests:** useful exercises can target transitions between notes
  or measures while remaining subparts of a continuous phrase. Practice
  targets may overlap and need not form a strict nested tree.

### OKTAV 07 — Sex and the City Theme, mm. 8–11

- **Observed:** the bass has a syncopated rhythmic figure that persists
  through the passage; the final three measures repeat one another. The right
  hand's first measure and a half forms one practice object, with small jumps
  and a later switch to octave doubling as useful sub-focuses. The final
  measure's 3-against-2 rhythm deserves its own focused practice.
- **Possible presentation:** group the bass as one long line, with the
  recurring rhythm and repeated final measures described as internal
  relationships. Keep the right-hand phrase separate and expose its jumps,
  texture change, and final polyrhythm as sub-objects or exercise targets.
- **What this tests:** a parent object can contain recurring rhythmic
  components, while separate hands keep distinct phrase boundaries and
  practice needs.

## Patterns emerging from the readings

1. **Present coherent practice units, not a flat inventory of detections.**
   The useful unit is usually a phrase or phrase-like figure with a clear
   musical identity. Individual notes, leaps, chord landings, and pattern
   matches are often evidence or constituent actions, not separate first-level
   choices.
2. **Allow hierarchy and flexible subdivision.** A phrase may be selected as
   a whole, split by hand or voice, or narrowed to a rhythmically difficult
   moment. Subdivision should be available when it helps, not imposed as a
   fixed tree for every score.
3. **Group by musical continuity and practice purpose.** Repeated chord jumps
   or a string of moving chords can form one phrase-level unit. Do not expose
   every repeated gesture as a separate item just because the detector found
   it.
4. **Represent voices and roles, not only hands.** One hand may carry two
   independently practiceable voices. A Practice Object may also span hands
   or staves when the sounding figure is coordinated across them.
5. **Keep musical material distinct from the chosen practice focus.** Rhythm,
   articulation, dynamics, voicing, and stylistic exactness may be settings or
   child focuses for a phrase. They need not all be separate Practice Objects.
6. **Make the Lab feel user-directed.** A score label should lead to a Practice
   Lab selection; there the pianist can choose the whole unit, a child part, or
   an exercise mode such as reducing a chord to outer notes or practicing a
   sequence in altered rhythms. The system should offer controls over the
   material it generates, not only a fixed list of prescribed exercises.
7. **Retain broad pattern analysis as evidence, but filter presentation.**
   Finding many recurrences may help explain a local figure, but it should not
   create a long user-facing pattern list or show locations outside the
   selected passage. The ideal first view remains a small, useful set, often
   two to four, without padding or an “and N more” overflow message.
8. **Rank features by musical/practice significance, not detection frequency.**
   Sustained, nearby octaves may matter less than fast, wide octave travel;
   a striking dynamic change or unusual register can matter more than the
   most numerous note-pattern detections.
9. **Keep important sub-events inside their phrase-level parent.** A large
   leap in the middle of a chord phrase can be singled out for an exercise
   without splitting the phrase into unrelated top-level objects.
10. **Describe relations between occurrences.** A repeated figure an octave
    higher is more useful to the pianist when the system says how it returns,
    not merely that two pattern matches exist.
11. **Separate musical complexity from execution demand.** A scalar run can be
    idiomatic and predictable yet still need evenness and clarity at speed.
    The practice focus should state which of those demands is being addressed.
12. **Treat dynamic and register evidence as first-class context.** Dynamic
    contrast, clef, and register may shape the practice plan even when they are
    not themselves standalone note-membership objects.
13. **Let each hand or voice have its own boundaries.** A bass line may span
    multiple right-hand phrases; each hand can still be practiced separately,
    then recombined through a deliberate sequence.
14. **Represent transitions as practice targets.** A jump from one measure to
    the next can be worth isolating without becoming a standalone musical
    phrase. This suggests exercise targets may be overlapping relations or
    subranges, not only child objects with strict containment.
15. **Support boundaries inside measures.** A phrase or practice unit may
    end at a beat within a measure. Longer notes are a possible boundary cue,
    but need testing against phrase continuity and what the pianist would
    actually connect.
16. **Separate object hierarchy from practice order.** One accompaniment
    object may span multiple melody objects, while a useful learning sequence
    introduces and recombines those parts in stages.
17. **Tune salience to the learner and passage.** Even an easy passage may
    merit a practice object for a beginner's rhythmic challenge; detectability
    and general difficulty alone do not determine what to surface.
18. **Describe repetition inside a longer object.** A bass line may remain
    one practice object while its rhythm and repeated measures are called out
    as internal patterns; recurrence need not fragment the object into many
    separate choices.

## Open questions to carry forward

- How can the model represent a useful transition exercise (for example,
  m. 26 beat 4 into m. 27 beat 1) without implying that the transition is a
  standalone phrase?
- When do longer notes signal a genuine subdivision boundary, and when are
  they simply part of a phrase the pianist should connect?
- How can the system keep a texture spanning much of a piece selectable while
  presenting manageable phrase-sized choices rather than one enormous object?
- How should a practice sequence connect objects whose hand-specific
  boundaries differ, such as one bass object under two melody phrases?
- Is the apparent extra quarter note in Rathlin from a Distance m. 28 present
  in the source MusicXML, or introduced by parsing/rendering?

## Comparison with current code

### What already exists

- The active score-understanding layer produces `MusicalObject` occurrences,
  `MusicalPassage` groupings, and `PracticeUnit` selections. These preserve
  event/occurrence links, exact spans, and uncertainty.
- `build_practice_structure` creates overlapping event windows and
  stream-based subdivisions. The stream subdivision code can use phrase marks,
  rests, contour changes, and repeated interval evidence; these are useful
  foundations for candidate children or subunits.
- The pedagogy layer has initial chord-landing and arpeggio practice
  progressions, including reducing a landing chord to outer or top notes and
  restoring the source passage after practice.
- Score-understanding/narration code already has some labels for scalar runs,
  octave patterns, and repeated-pattern changes. The dashboard adapter also
  carries dynamics-span context, and normalized events carry clef information.
  These are useful signals to reuse rather than claims that the requested
  user-facing grouping is already solved.
- The GUI already selects a passage from the difficulty graph and requests
  notation and exercise generation for the active selection.

### Where current behavior differs

- The GUI's visible “Patterns highlighted in the score” list is created by
  `select_practice_ideas(view.objects, max_ideas=5)` in
  `src/gradus/app/assistant_server.py`. It consumes `MusicalObject`
  occurrences, not the existing `PracticeUnit` hierarchy.
- `src/gradus/assistant/practice_ideas.py` initially recognizes mainly large
  leaps, arpeggios, scalar runs, and a few accompaniment patterns. It excludes
  broad melody labels and groups only exact duplicates with the same catalog
  kind, hand, and event membership. It does not combine adjacent or overlapping
  detections into a phrase-level Practice Object or attach a salient event as a
  selectable child of that parent.
- The selector ranks pattern kinds, caps the visible list at five, and returns
  an omitted count. `renderPracticeIdeas` in
  `src/gradus/app/assistant_server.py` displays that count as “And N more
  patterns.” This directly matches the unhelpful behavior the owner flagged.
- That formatter also displays measure labels supplied by each idea. The
  presentation layer itself does not constrain these labels to the selected
  passage; it relies on upstream objects to be local. Any whole-piece
  recurrence references must be kept out of this passage-facing display.
- Existing `PracticeUnit` generation has meaningful occurrence provenance,
  but its current units are mostly fixed-size onset windows or heuristic
  subdivisions. `PracticeUnit` has no parent/child links or practice-option
  schema, and the GUI's current idea list does not use it as its primary
  presentation model.
- Some code can describe scalar runs, octave patterns, a repeated-pattern
  change, dynamic spans, and clef metadata, but these capabilities are split
  across narration, score context, and difficulty evidence. They do not yet
  form a local, user-facing explanation such as “the same triplet arpeggio
  returns an octave higher,” nor do they feed a Lab option such as “practice
  the jump inside this chord phrase.”
- `build_exercises` currently makes generic isolated, combined, and return-to-
  passage steps from active occurrence IDs. The chord/arpeggio practice
  progressions provide a few more specific ideas, but there is not yet a
  user-controlled transformation/workshop model covering phrase, hand, voice,
  rhythm, dynamics, articulation, and chord-reduction choices.
- Current GUI text and controls still frame the choices as detected objects
  and checkboxes. The desired interaction is clickable phrase-level labels
  around the excerpt, hover-to-note linking, click-to-scroll/focus, followed by
  a configurable Practice Lab.

### Implications to explore next

- Add a presentation-layer Practice Object that can group one or more
  occurrence IDs and exact event IDs, while preserving source occurrence
  identity and uncertainty. It should support optional child units rather
  than flattening all candidate detections.
- Prefer phrase/voice/gesture groupings with human-readable action labels,
  such as “Left-hand chord jumps,” “Lower right-hand voice,” or “Offbeat
  sixteenth-note figure.” Keep labels tied to score-local evidence.
- Design rules that decide when to expose phrase-level units and when to offer
  subunits: phrase/marking spans, event continuity, voice/staff identity,
  repeated local gesture, rests, texture changes, rhythmic/expressive
  landmarks, tempo/travel, dynamic contrast, and relative register are
  candidate evidence, not accepted rules yet.
- Treat phrase markings and beaming patterns as potentially valuable boundary
  evidence. Phrase markings may suggest a larger musical sentence; beams may
  reveal smaller rhythmic groupings within or across voices. Test both against
  how pianists describe and practice the passage rather than equating either
  notation convention with a Practice Object boundary by itself. This is a
  priority for the next review round, especially when a local gesture sits
  inside a longer phrase or crosses a notated grouping.
- Let a user-facing label summarize a relation or practice focus when it is
  more helpful than naming an isolated detector category: “same arpeggio, an
  octave higher,” “left-hand chord phrase, with a large jump at the start of
  m. 18,” or “quick *p–ff–p* contrast.” Preserve event-level evidence beneath
  those descriptions.
- Keep difficulty selection, object detection, practice grouping, and
  exercise generation separate. A high graph peak can open the relevant
  passage, but it should not dictate that every detected pattern is a separate
  practice choice.
- Repair and verify the Debussy excerpt renderer before using those outputs as
  visual ground truth for object grouping.

## Batch 2 owner readings — 2026-11-22

These are owner judgments about the user-facing bubble hierarchy, not validated
detector labels. A Practice Object may cover an entire hand or line while
exposing standout moments as smaller focuses; top-level bubbles should not
multiply just because several local events are detectable.

### Random — River Flows in You, mm. 42–45 (OK00181)

- **Top-level Practice Objects:** (1) the complete bass line; (2) the right-hand
  melody in the first measure (E–F–G–E–D); (3) the middle section of sixteenth-
  note material; and (4) the final measure.
- **Grouping rationale:** the bass line is one continuous user-facing object.
  The right-hand material earns three distinct bubbles because its melody,
  sixteenth-note section, and closing measure have different local identities.
- **Presentation implication:** keep local spot selection available beneath a
  line-level bubble without surfacing every event as another top-level choice.

### Difficult — Sail, shown mm. 63–67 (OK00336)

- **Right hand:** one octave-doubled, patterned melody, with rough measure-level
  focus points available because the pattern repeats.
- **Left hand:** one continuous bass-line Practice Object containing repeated
  jumps, octave landings, and other large leaps. These are focus spots within
  the bass-line bubble rather than separate top-level objects.
- **Grouping rationale:** repetition and hand/line identity support broad
  parent objects; local leaps remain selectable children.

### Random — Alaska, mm. 21–24 (OK00202)

- **Review status:** intentionally skipped because the excerpt appears to
  contain only right-hand material. No bubble breakdown was given.

### Random — Light of the Seven, mm. 34–37 (OK00183)

- **Review status:** intentionally skipped because the excerpt consists of
  whole notes. No bubble breakdown was given.

### Random — Bad Romance, mm. 79–82 (OK00298)

- **Right hand:** the first two measures form one Practice Object; the final two
  measures form another. The rest between them makes the question-and-answer
  phrasing boundary clear.
- **Left hand:** the complete bass line is one Practice Object across the
  excerpt.
- **Grouping rationale:** a clear phrase/rest boundary can split a melodic
  line, while the bass may remain one coherent object over the same span.

### Grouping principles reinforced

- A Practice Object can span a whole line or hand even when it contains several
  noteworthy local events. Expose those as nested focus spots.
- Repetition can support a single parent with measure-level focuses when the
  pattern remains recognizably the same.
- Split a line when phrasing or texture makes a real boundary, such as a rest
  separating question and answer.
- Different hands can have different useful grouping boundaries in the same
  passage. Do not force both hands into matching measure-sized bubbles.
- A simple excerpt can warrant fewer or no bubbles; do not manufacture choices
  to hit a target count.

## Review status

This note captures owner readings for the initial five random and five
difficult examples, plus five OKTAV piano excerpts. Five excerpts from the
first OKTAV batch and all 50 excerpts in batch 2 remain queued below. Phrase
markings and beaming are explicit boundary cues to investigate. The rules
above remain working patterns to test, not an implementation specification.


## Running review queue

The PNG links open each score image; the batch index provides the full gallery. Queue status is “awaiting owner notes” until you comment on that excerpt.

### Batch 1 — remaining excerpts

| Piece | Type | Piece ID | Image | Status |
|---|---|---:|---|---|
| La Havane (Sofiane Pamart) - piano MSMT OK00168.musx | difficult | OK00168 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22/difficult_OK00168_m050-055_la_havane_sofiane_pamart_piano_msmt_ok00168_musx.png) | Awaiting notes |
| Tour de France (The Piano Guys) - P-int MSMT OK00320 | difficult | OK00320 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22/difficult_OK00320_m144-148_tour_de_france_the_piano_guys_p_int_msmt_ok00320.png) | Awaiting notes |
| Airam (Nil Ciuró) - piano MSMT OK00141 | difficult | OK00141 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22/difficult_OK00141_m073-077_airam_nil_ciuro_piano_msmt_ok00141.png) | Awaiting notes |
| Test Drive (John Powell) - piano beginner MSMT OK00347 | difficult | OK00347 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22/difficult_OK00347_m025-032_test_drive_john_powell_piano_beginner_msmt_ok00347.png) | Awaiting notes |
| You_ve Got A Friend In Me (Randy Newman) - piano beginner MSMT OK00230 - 01 | random | OK00230 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22/random_OK00230_m011-014_you_ve_got_a_friend_in_me_randy_newman_piano_beginner_msmt_ok00230_0.png) | Awaiting notes |

### Batch 2 — 50 new excerpts

[Open the batch 2 gallery](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/index.md) · [Download all 50 PNGs and the index](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/oktav_batch2_50_snippets.zip).

These are 25 difficult hotspots and 25 random windows from 50 distinct pieces. All ten IDs from batch 1 were excluded. Difficulty scores are sample-ranking evidence, not a calibrated comparison between pieces.

| Piece | Type | Hotspot / shown measures | Piece ID | Image | Status |
|---|---|---|---:|---|---|
| Cantaloupe Island (Herbie Hancock) - P-adv MSMT OK00317 | difficult | mm. 78–81 / shown 77–82 | OK00317 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00317_i077-082.png) | Awaiting notes |
| Asia (Sofiane Pamart) - piano MSMT OK00236 | difficult | mm. 47–49 / shown 46–50 | OK00236 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00236_i046-050.png) | Awaiting notes |
| Sail (Awolnation) - P-int MSMT OK00336 | difficult | mm. 64–66 / shown 63–67 | OK00336 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00336_i063-067.png) | Notes recorded |
| Nara (Sofiane Pamart) - piano MSMT OK00145 | difficult | mm. 39–41 / shown 38–42 | OK00145 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00145_i038-042.png) | Awaiting notes |
| A Dark Knight (Hans Zimmer _ James Newton Howard) - Piano MSMT OK00008 - 01 | difficult | mm. 73–76 / shown 72–77 | OK00008 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00008_i072-077.png) | Awaiting notes |
| Next To You (Ken Arai - from Parasyte) - piano MSMT OK00213 | difficult | mm. 73–75 / shown 72–76 | OK00213 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00213_i072-076.png) | Awaiting notes |
| Call of Silence (Hiroyuki Sawano_Rie Sawano) - P-int MSMT OK00312 | difficult | mm. 19–22 / shown 18–23 | OK00312 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00312_i018-023.png) | Awaiting notes |
| Requiem For A Dream (Clint Mansell) - piano MSMT OK00103 | difficult | mm. 51–55 / shown 50–56 | OK00103 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00103_i050-056.png) | Awaiting notes |
| Nagasaki (Sofiane Pamart) - piano MSMT OK00201 | difficult | mm. 30–32 / shown 29–33 | OK00201 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00201_i029-033.png) | Awaiting notes |
| Le Onde (Ludovico Einaudi) - piano MSMT OK00027 | difficult | mm. 46–49 / shown 45–50 | OK00027 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00027_i045-050.png) | Awaiting notes |
| Elizabeth Taylor (Taylor Swift) - P-int MSMT OK00359 2 | difficult | mm. 50–55 / shown 49–56 | OK00359 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00359_i049-056.png) | Awaiting notes |
| Time (Hans Zimmer) - P-Int MSMT OK00007 | difficult | mm. 48–52 / shown 47–53 | OK00007 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00007_i047-053.png) | Awaiting notes |
| Dear (Sofiane Pamart) - piano MSMT OK00235 | difficult | mm. 47–49 / shown 46–50 | OK00235 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00235_i047-051.png) | Awaiting notes |
| Vogel im Käfig (Hiroyuki Sawano- Rie Sawano) - P-int MSMT OK00311 | difficult | mm. 67–70 / shown 66–71 | OK00311 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00311_i066-071.png) | Awaiting notes |
| Arrival of the Birds (Dominic Peter Smith _ Jason Swinscoe) - Piano int MSMT OK00243 | difficult | mm. 232–237 / shown 231–238 | OK00243 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00243_i231-238.png) | Awaiting notes |
| Le Caire (Sofiane Pamart) - piano MSMT OK00196 | difficult | mm. 28–29 / shown 27–29 | OK00196 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00196_i027-029.png) | Awaiting notes |
| Obito_s Theme (Yasuharu Takanashi - from Naruto Shippuden) - piano MSMT OK00215 | difficult | mm. 31–33 / shown 30–34 | OK00215 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00215_i030-034.png) | Awaiting notes |
| Right Here Right Now (Fatboy Slim) - piano MSMT OK00092 | difficult | mm. 33–37 / shown 32–38 | OK00092 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00092_i032-038.png) | Awaiting notes |
| Under The Sea (Alan Menken) - Piano MSMT OK00231 | difficult | mm. 105–106 / shown 104–107 | OK00231 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00231_i104-107.png) | Awaiting notes |
| Idea 22 (Gibran Alcocer) - P-int MSMT OK00344 | difficult | mm. 63–64 / shown 62–65 | OK00344 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00344_i062-065.png) | Awaiting notes |
| Nocturnal (Joep Beving) - piano MSMT OK00193 | difficult | mm. 50–52 / shown 49–53 | OK00193 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00193_i049-053.png) | Awaiting notes |
| Aria (Matteo Myderwyk) - piano MSMT OK00136 | difficult | mm. 10–13 / shown 9–14 | OK00136 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00136_i009-014.png) | Awaiting notes |
| Sadness And Sorrow (Musashi Purojekuto) - piano MSMT OK00217 | difficult | mm. 15–16 / shown 14–17 | OK00217 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00217_i014-017.png) | Awaiting notes |
| Sunset Bird (Yurima) - piano MSMT OK00113 | difficult | mm. 61–63 / shown 60–64 | OK00113 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00113_i060-064.png) | Awaiting notes |
| Sublime (Dardust) - piano MSMT OK00143 | difficult | mm. 41–44 / shown 40–45 | OK00143 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/difficult_OK00143_i040-045.png) | Awaiting notes |
| Feather Theme (Alan Silvestri) - P-ezzz MSMT OK00294 | random | mm. 55–58 | OK00294 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00294_i055-058.png) | Awaiting notes |
| All Of Me (Jon Schmidt) - piano MSMT OK00319 | random | mm. 3–6 | OK00319 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00319_i003-006.png) | Awaiting notes |
| Alaska (Sofiane Pamart) - piano MSMT OK00202 | random | mm. 21–24 | OK00202 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00202_i021-024.png) | Intentionally skipped — only right hand |
| Feels Like Home (Randy Newman) - P-ezzz MSMT OK00362 | random | mm. 29–32 | OK00362 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00362_i029-032.png) | Awaiting notes |
| Forever Young (Alphaville) - P-ezzz MSMT OK00352 | random | mm. 16–19 | OK00352 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00352_i016-019.png) | Awaiting notes |
| Fix You (Coldplay) - piano beginner MSMT OK00179 - 01 | random | mm. 4–7 | OK00179 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00179_i005-008.png) | Awaiting notes |
| Light Of The Seven (Ramin Djawadi) - piano beginner MSMT OK00183 | random | mm. 34–37 | OK00183 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00183_i034-037.png) | Intentionally skipped — whole notes only |
| Ha Long Bay (Sofiane Pamart) - piano MSMT OK00195 | random | mm. 51–54 | OK00195 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00195_i051-054.png) | Awaiting notes |
| The Imitation Game (Alexandre Desplat) - P-adv MSMT OK00117 | random | mm. 12–15 | OK00117 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00117_i012-015.png) | Awaiting notes |
| Hey Jude (The Beatles) - piano beginner MSMT OK00293 | random | mm. 61–64 | OK00293 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00293_i062-065.png) | Awaiting notes |
| Comptine D_un Autre Été (Yann Tiersen) - easy piano MSMT OK00001- 01 | random | mm. 49–52 | OK00001 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00001_i049-052.png) | Awaiting notes |
| Sex And The City Theme (Groove Armada) - piano MSMT OK00044 | random | mm. 8–11 | OK00044 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00044_i008-011.png) | Notes recorded |
| Dawn (Dario Marianelli) - piano MSMT OK00064 | random | mm. 39–42 | OK00064 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00064_i039-042.png) | Awaiting notes |
| Stargazing (Myles Smith) - P-ezzz MSMT OK00332 | random | mm. 80–83 | OK00332 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00332_i080-083.png) | Awaiting notes |
| Samba De Uma Nota Só (Jobim) - piano MSMT OK00071 | random | mm. 58–61 | OK00071 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00071_i058-061.png) | Awaiting notes |
| The Scientist (Coldplay) - Piano beginner MSMT OK00245 - 01 | random | mm. 7–10 | OK00245 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00245_i007-010.png) | Awaiting notes |
| Your Song (Elton John) - piano beginner MSMT OK00170 - 01 2 | random | mm. 40–43 | OK00170 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00170_i040-043.png) | Awaiting notes |
| Spirit. Stallion Of The Cimarron (Hans Zimmer) - piano MSMT OK00104 - 01 | random | mm. 82–85 | OK00104 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00104_i082-085.png) | Awaiting notes |
| Bad Romance (Lady Gaga) - P-ezzz MSMT OK00298 | random | mm. 79–82 | OK00298 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00298_i080-083.png) | Notes recorded |
| Clubbed to Death (Rob Rougan) - piano MSMT OK00101 | random | mm. 6–9 | OK00101 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00101_i006-009.png) | Awaiting notes |
| Lose Yourself (Eminem) - piano beginner MSMT OK00327 | random | mm. 4–7 | OK00327 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00327_i004-007.png) | Awaiting notes |
| Peaches (Jack Black) - piano beginner MSMT OK00310 | random | mm. 19–22 | OK00310 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00310_i019-022.png) | Awaiting notes |
| Out of Africa (John Barry) - piano MSMT OK00070 | random | mm. 59–62 | OK00070 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00070_i059-062.png) | Awaiting notes |
| River Flows in You (Yiruma) - piano beginner MSMT OK00181 - 01 | random | mm. 42–45 | OK00181 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00181_i042-045.png) | Notes recorded |
| Make You Feel My Love (Adele) - piano beginner MSMT OK00340 | random | mm. 37–40 | OK00340 | [PNG](../artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/random_OK00340_i037-040.png) | Awaiting notes |
