# Audit fixes — 2026-11-03

The user authorized implementation of the outstanding observations. “Fixed” below
means the identified mechanism now has an implementation and regression evidence;
it does not mean every heuristic is a verified musical interpretation. Original
observations remain unchanged as historical evidence. New reviews live under
`artifacts/runs/audit_fixes_2026-11-03/`.

## What changed in this pass

### Shared voices: source facts versus visible engraving

The located m.36 shared Db3 is n929/n947. In m.37 the three upper quarter notes
n950/n952/n954 are explicitly hidden in the original MusicXML, sharing positions
with dotted eighths in another voice. In m.47 n1263 is a hidden sixteenth sharing
the opening Eb5 position with n1260, a dotted half. These are distinct written
occurrences, not duplicates to deduplicate by pitch/onset.

`shared_notation.py` exposes hidden unisons only in an engraving copy when a
visible note at the exact written pitch/onset/staff exists in another voice.
Exported MusicXML, normalized events and object membership remain unchanged.
Verovio output noteheads receive explicit selection color, including visible
representative heads at shared positions; unrelated context stems keep their
source role. SVG metadata identifies selected heads, visual proxies and revealed
written IDs. Engraving fails explicitly when selected pitched notes have no
visible head or unison representative. Hidden notes without a supported unison
are not globally unhidden.

Actual-score renderer tests cover n929/n947, all three m.37 pairs, n847/n852 and
n1263/n1260. They assert actual visible head IDs and red glyph groups, separate
written membership and retained source MusicXML. These extend the existing clef
and source timing/voice mutation tests.

### Source groups above local detections

Written beams are preserved by normalization. Region selection retains a separate
full written grouping context, not additional logical events. `source_groups.py`
constructs source-slur/phrase and primary-beam MusicalPassages with practice units.

A source-marked group is allowed to contain different local patterns; it need not
be an arpeggio. Slurs with fewer than four distinct source attacks remain local
articulation evidence. Beam groups include hidden shared attacks and octave
approaches; cross-staff continuation follows the source's written voice/beam.
Malformed/unpaired beams are not guessed.

Source span identities and original endpoints survive review-window clipping;
selected membership contains only events actually present in that bundle. The
mm.3–4 parent therefore retains its m.2→m.4 slur identity and is explicitly clipped.
Practice units preserve a selection at this grouping level and links to contained
smaller selections.

Review hierarchy uses exact membership containment. Comparable source beams can
form a bounded series, including the three-figure series in mm.37–38. Children
keep their original occurrences and narrower pattern memberships. In m.47 the
six-note beamed parent includes n1263 while the five-note arpeggio/slur child
retains n1264–n1268. This completes the larger figure without expanding the local
thirds-only pattern arbitrarily. The same mechanism covers n929 in m.36.

Largest root groups appear first, by selected note coverage then temporal extent;
children appear directly beneath them. Source groups, repetition groups, local
objects and component traits keep distinct identities. Clipped spans and remaining
source notes without a detector child are visible rather than silently omitted.

### Bass function and sustained-tone evidence

Bass role is inferred separately from interval shape. A line needs at least three
attacks and must be the lowest active line against independent upper material
on at least 80% of its notes, with durational support relative to that material.
There is no absolute pitch, clef or left-hand requirement. The m.33–34 candidate
n874/n895/n896/n897 is now a bassline with mixed interval character and an explicit
heuristic caveat. Generic contrapuntal lines are not universally relabeled bass.

Fresh stable-tone evidence is emitted as the additive `sustained_tone` attribute,
with harmonic function unresolved. The previous detector established stability
and changing concurrent pitches, not changing harmony or accompaniment function.
It therefore no longer automatically emits `pedal_point_accompaniment`. Historical
pedal payloads remain readable. This deliberately reduces claim strength; a full
harmonic pedal classifier remains outside this fix. Upper pedals are not declared
musically invalid.

## Verification and limits

`tests/unit/test_audit_resolution.py` tests concrete source identities, clipped
parent stability, full beamed coverage, unchanged local child membership, exact
series unions, bass-role evidence, neutral sustained-tone labels, payload round
trips and actual shared-note SVGs. Existing semantic-policy, pattern, clef, review,
source-preservation and orchestration tests protect the earlier observations.

The original OBS-01 report did not name its selected occurrence. Closure covers
the now-identified hidden shared Db3 pair and its full beamed parent in m.36; it
is not a claim to have reconstructed an unspecified historical object selection.
General melodic-role inference, asynchronous/partial doubling, ambiguous marking
scope and full harmonic function remain research limitations, not silently solved
by these targeted fixes.


Final verification: 592 unit tests passed, 5 skipped. All eight refreshed review
windows passed source/export checks and SVG selected-head coverage checks.
`verification.json` and the reproducible `verify.py` in the run directory retain
per-window group/preview counts and exact-union checks. The original source and
historical reports were preserved; no commits or uploads were made.
