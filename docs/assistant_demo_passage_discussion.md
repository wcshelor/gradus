# Clair de lune passage discussion notes

**Purpose:** Capture Camp's teaching-oriented reading of passages highlighted by
the current difficulty graph. These notes are a discussion aid, not validated
ground truth or a replacement for score evidence. The graph reports score
signals; the teacher-facing explanation should describe those signals and add
musical context without claiming that a signal proves why a passage is hard.

## Measures 26–27

### Larger musical context (Camp's reading, 2026-11-27)

- **Measures 19–24:** A crescendo through a texture whose measures tend to
  begin with a long left-hand bass note, under an octave-doubled melody with
  inner voices. Treat the bass entry and the layered melody as related but
  distinct practice material. The current full-score extraction has seven
  octave-doubled-melody objects with evidence in this range, plus nine
  single-hand multi-voice texture objects; their voice assignments remain
  heuristic rather than a complete pianist-approved grouping.
- **Measures 25–26:** Delicate high rolled chords at the peak of that build;
  the sound diminishes during the chords. The graph registers chord span,
  register, and diminuendo evidence. This is a different practical task from
  the following arpeggiated texture. The extraction finds chord landings and
  a wide-broken-chord candidate in m. 26, but these labels do not yet express
  the desired continuous two-measure practice unit.
  Camp groups the chord sequence as **one musical/practice object** primarily
  because its chord events are close together and pianistically salient as one
  transition before the new m. 27 texture. Both hands play simultaneously in
  the same overall rhythm, so their different chord shapes still feel like one
  coordinated event at each attack. The chords are also relatively similar in
  sound. Their printed roll signs are useful supporting evidence, but should
  not receive outsized weight in the grouping rule: nearby shared timing and
  coherent local gesture matter more. The parent should include both hands and
  the whole sequence in mm. 25–26; each chord remains an identifiable child,
  and the transitions between chords remain available to later practice
  processing. Similarity should not require identical pitch sets, and a
  distant rolled chord should not be pulled into this local parent.
- **Measure 27 onward:** A new section with left-hand arpeggiated-like support,
  some figures shared across the hands, and layered right-hand melody. The
  extraction has source-marked cross-hand arpeggio parents in m. 27 and local
  multi-voice candidates. Do not equate these detections with verified
  accompaniment role or a finished Practice Object grouping.

### M. 27 ascending groups and their return in m. 28 (Camp's review)

Camp hears the three nearby groups of six sixteenth notes as one accompaniment
object with three identifiable cells. Their starts rise D-flat, F, A-flat,
outlining a D-flat-major triad; the cells have related ascending contours and
roughly chordal collections: D-flat major, F minor, then a collection heard as
F-flat major over A-flat. The three related figures look like one visual group.
The repetition in m. 28 reinforces their identity as a recurring figure; it
should be linked as an occurrence of the pattern, without making a distant
pitch-set match into a local snippet bubble. This grouping is a reviewed
musical interpretation, not yet an accepted automatic segmentation rule.

Source check in `data/scores/reference/debussy_clair-de-lune.musicxml`:
primary beams and voice 5 give three six-note groups in m. 27:
`n689–n694` (Db2 Ab2 Db3 F3 Ab3 Db4), `n695–n700` (F2 C3 F3
Ab3 C4 F4), and `n701–n706` (Ab2 Fb3 Ab3 Cb4 Fb4 Ab4). The
opening notes in m. 28 are again Db2 (`n715`), F2 (`n721`) and Ab2
(`n727`), with the same bass-staff voice-5 sequence. The last two
upper-staff notes of its third group are Ab4 then Fb4 (`n731–n732`),
reversing their m. 27 order; thus the full cross-staff stream is not an
identical note-for-note repetition. Staff location alone does not resolve
which hand plays the upper notes of this beam; preserve the continuous
source voice and flag hand allocation for pianist confirmation.

Grouping decision (Camp, 2026-11-28): **m. 27 is one local instance**, with
three six-note cells; **m. 28 is a separate, adjacent repeated instance** of
the same accompaniment idea. Give each occurrence its own exact source-note
IDs and boundary, and relate them through a repeated/variant pattern family.
Do not enlarge one local Practice Object merely because its pattern returns
immediately, and do not require note-for-note identity for the family link.
The concurrent right-hand harmonized melody remains a separate musical
object related to the accompaniment as a texture.

For that melody, Camp hears the upper line in m. 27 as Ab–Cb–Db with other
notes supporting it. The idea loops/repeats and then links into a following
phrase; the exact phrase endpoint and the best extent of one local melodic
object are still open. Preserve the m. 27 instance and possible recurrence
links without asserting a phrase boundary from the two-measure graph window.
Display decision (Camp, 2026-11-28): when this harmonized-melody object is
highlighted, color the supporting notes too, in a lighter shade of the same
color. The singing upper line stays visually prominent; both note roles remain
linked to one selectable object and retain their individual event identities.

### Historical two-measure graph explanation

The earlier `difficulty_aspects` graph ranked overlapping two-measure windows
by the mean of six normalized dimensions. In this score, mm. 25–26 score
0.286, mm. 26–27 score 0.426 (second among the graph's top five), and
mm. 27–28 score 0.382. The middle window mixes m. 26's large span/register
and diminuendo context with m. 27's sustained short-note demand and
asynchronous/subdivision activity. Its finger-dexterity, hand-movement,
layers-coordination, rhythm-timing, expression and notation values are
0.703, 0.480, 0.471, 0.429, 0.241 and 0.233 respectively. In the
mm. 25–26 window, short-note demand is 0.138 normalized; in mm. 26–27 it
is 0.833, while max melodic leap and register range reach 1.0. This explains
the local composite peak; it does not establish a coherent practice boundary.

The dashboard now uses one owned measure per sample with bounded incoming
transition context. Retain these figures only as provenance for the superseded
two-measure display.

Presentation principle to investigate: retain the hotspot as a traceable
graph observation, but check structural/texture boundaries before making its
window the first practice selection. Offer mm. 25–26 and the m. 27 onward
texture as separate entry points, with the transition and preceding crescendo
available as context. Do not split or move an object's exact event membership
merely to make a neat visual range.

### Repeated-chord false positives in this selection

Fresh full-score extraction of the reference MusicXML yields 88 objects whose
*time spans* overlap mm. 26–27, including four
`repeated_chord_accompaniment` occurrences. None of those four has a
constituent score event in mm. 26–27 (or in mm. 19–28). The detector groups
identical pitch sets in a staff/voice across distant measures, then gives the
group one span from the first to the last attack. For example, one occurrence
has attacks in mm. 1, 9, 35, 36, 56 and 59. The analysis-view adapter admits
it by span overlap, preserving all remote event IDs. The practice-idea selector
accepts its object ID without checking its `accompaniment_role_unresolved`
caveat, and the bubble view renames it “Repeating chord pattern,” dropping
the warning. In the mm. 26–27 idea ranking, two wide-broken-chord candidates
are followed by three of these unrelated repeated-chord groups; the bubble
view takes the first four. Its current view object also lacks a hand field,
so these ideas show `hand=None` despite the underlying detections being
hand-specific. This is a presentation and occurrence-scope failure, not
evidence of repeated chords in the selected passage.

General correction to evaluate: a repeated pattern occurrence needs bounded
local recurrence in one stream and a genuinely corresponding rhythmic profile.
Selection of a practice idea should require intersecting constituent events
within the requested passage; a broad context object may still be available
separately. An unresolved accompaniment role must stay visible for debugging
and cannot silently become a learner-facing accompaniment bubble. Whether a
resolved repeated-chord pattern deserves its own bubble remains a musical
design decision.

### What I notice

- **Measure 26:** A series of arpeggiated chords. There is no polyrhythm. The
  chords are large and in a high register. They need delicate attention
  because they happen during a diminuendo and lead into a new section.
- **Measure 27:** Begins the new section. It has a multi-voice melodic figure
  in the right hand, supported by accompaniment arpeggios. The arpeggio
  material is shared between the left and right hands.

### What I would want the system to say

Explain that this is a transition containing two different kinds of work:
large, high-register arpeggiated chords under a diminuendo in m. 26, followed
by layered, multi-voice right-hand writing and shared-hand accompaniment
arpeggios in m. 27. Make the contrast between the measures clear instead of
describing the whole range as one uniform difficulty.

### Context the system should include

Show a little more surrounding music because this passage crosses a section
boundary. The student should see that m. 26 is a transition and that m. 27
starts a different texture. The analysis should distinguish the written
diminuendo from the arpeggio and voice-layer evidence.

## Measures 31–35, with measures 37–40 as continuation/context

### What I notice

- My first impression is that **m. 37–40 may be harder than m. 32–36**, even
  though the graph flagged moments around m. 31–32 and m. 34–36.
- Measure 37 introduces a key change, which complicates reading.
- Measures 37–40 contain sweeping arpeggios shared by the hands. They need to
  sound smooth and connected, while the right hand also carries a melody over
  the supporting arpeggio.
- The passage is under a crescendo, increasing the need for expressive
  clarity.
- Measures 35–36 also have accidentals and a more complex combination of
  right-hand activity, so it is reasonable that they register as locally
  demanding.
- In the broader teaching context, the arpeggio pattern continues into
  following measures. A student may recognize the recurring pattern, so
  m. 35–36 may not be the best isolated introduction to what they should
  prepare for in the piece.

### What I would want the system to say

Describe both the local demands in m. 35–36 and the larger pattern that
emerges in m. 37–40. Explain that the later passage combines a key change,
shared-hand arpeggio motion, a right-hand melody, and a continuing crescendo.
Present m. 35–36 as a locally dense/accidental-heavy moment, while considering
m. 37–40 as a potentially more useful early teaching focus because it previews
a recurring texture and asks for coordinated musical shaping.

### Context the system should include

Use the surrounding measures to identify pattern continuation and section or
key changes. Explain why a passage is noteworthy: a local peak, a recurring
pattern, a transition, or a combination. Do not present the highest local
window as automatically the most important passage to teach first.

**Follow-up:** The active crescendo wedge was found in the notation from m. 35
through its stop in m. 40, with “più cresc.” at m. 37. The temporal feature was
updated to represent active wedge coverage across windows; rerun the analysis
to confirm how the graph changes.

### Current pipeline check (2026-11-28)

The rerun confirms a raw peak at **mm. 35–36 (0.434)**, with adjacent windows
mm. 34–35 (0.408) and mm. 36–37 (0.406). Navigation groups these into one
mm. 34–37 hotspot. The separate mm. 30–31 window scores 0.402. Windows
mm. 37–38, 38–39, and 39–40 score 0.336, 0.348, and 0.359 respectively.
These are composite graph scores, not judgments of teaching priority.

The mm. 35–36 window scores 0.772 for finger dexterity, 0.543 for notation
reading, and 0.482 for layer coordination. Sustained short-note passagework is
the largest contributor to finger dexterity; notation reading is driven by 11
accidentals in the window (42.3% accidental ratio). At mm. 37–38, finger
dexterity is 0.630 and layer coordination remains 0.445, while notation
reading drops to 0.076 (one written accidental). The crescendo coverage stays
active across both windows; expression/sound control is 0.191 versus 0.192.
The graph therefore does not express the pianist's experience of adjusting to
the new key/texture at m. 37 simply by counting written accidentals.

The semantic bundle has many overlapping detections: 222 objects with at least
one constituent event in mm. 34–36 and 247 in mm. 37–40. Most are sequence or
repeated-position-pattern detections (67 + 78, and 59 + 79 respectively). It
also detects short melody/accompaniment textures in both areas and several
arpeggiated-accompaniment occurrences in mm. 37–40, but these raw counts are
not distinct practice objects. One supposed two-voice-counterpoint occurrence
spans mm. 1–72, demonstrating that span and constituent membership must be
checked before promoting any detector result to a local clickable object.

Open for Camp's close reading: where to place the first useful practice-unit
boundary; which notes/voices form the parent objects in mm. 34–36 and 37–40;
whether m. 37 is the beginning of the recurring arpeggio object or its own
transition; and what the local peak misses about preparing the later texture.

## Measures 65–66

### Why this graph selection is questionable

This is a transition between sections, but it seems less challenging than
other parts of the piece. The large hand leaps are relatively slow, although
they are worth isolating in practice.

Measure 66 contains the arpeggio accompaniment pattern from m. 27 without the
right-hand melody. That makes it substantially easier in coordination terms
for this measure. The melody joins the right hand in m. 67, so the more
coordinated texture begins there.

### What I would want the system to say

If it flags m. 65–66, explain the specific evidence behind the flag, likely
including the large but relatively slow hand leaps. Do not imply that m. 66
has the same coordination demand as m. 27: the right-hand melody is absent
there. Point out that the texture changes in m. 67, where the melody returns.

### Context the system should include

Compare the passage with nearby and other high-demand passages before
presenting it as a top recommendation. Distinguish a practice-worthy leap
from a passage that deserves early attention in a piece overview.

**Open question:** Which exact graph features and score evidence caused
m. 65–66 to rank highly? Inspect the contributing features before deciding
whether the selection is musically justified or reflects a limitation in the
current ranking.

## Cross-passage requirements suggested by these notes

- Separate a local feature peak from a teaching-priority recommendation.
- Detect recurring patterns and show their continuation across measures.
- Represent transitions and key changes as contextual evidence.
- Distinguish single-hand or accompaniment patterns from their layered,
  coordinated form when another voice or melody enters.
- Explain each highlight with traceable score evidence and state uncertainty
  where voice or pattern identification is heuristic.
