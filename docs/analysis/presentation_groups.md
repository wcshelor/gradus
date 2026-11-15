# Musical review: source parents and presentation series

Current policy: 2026-11-03. Source groups, repeated series, detected objects and
component traits are different layers. Grouping preserves original occurrences,
exact event membership, overlaps and uncertainty; it does not rewrite score facts.

## Reading a review

The overview starts with the largest root groups, ordered by selected-note
coverage then time extent and child count. Each group is clearly separated and
its components appear immediately beneath it. Source parents can contain smaller
source figures or repeated series, which in turn reference original detections.
Remaining source notes without a local detector child are listed explicitly.
Uncontained individual objects remain visible after the groups.

Source slurs retain their notation kind; a slur group is not automatically called
a musical phrase. Short articulation arcs do not create phrase-level parents.
A complete source marking may extend outside the two-measure review window: its
identity/endpoints are retained and the displayed group is labelled clipped.
Only selected events become members; outside notes are never invented as attacks.
Source-level and contained practice selections remain available.

Group previews highlight exact constituent unions in red, with surrounding score
retained. Shared noteheads can visually represent membership in either written
voice; the underlying occurrences and durations remain independent. Engraving
copies expose supported hidden unisons, while exported/source MusicXML retains
its original visibility settings. Original child previews appear under their
component headings. Detailed traits, passage relationships and chronological
findings remain inspectable without dominating the primary view.

## Repetition policy

Ordinary presentation series require at least two distinct, nonoverlapping
occurrences with the same catalog type, role, written stream, duration and attack
rhythm. Pitches may vary. Explicit alternatives, identical membership claims,
uncertain separation and parent-linked local cells are not counted as independent
repetitions. Source-beam figures can also form series when written voice,
staff trajectory and rhythmic shape agree.

A half-quarter-unit maximum gap, explicit-rest/interruption boundaries and an
eight-quarter-unit total span limit prevent unlimited chain merging. These are
review heuristics, not universal musical phrase laws. A source-marked span may
legitimately be longer; it derives its bounds from notation, not repeated proximity.
Hierarchy follows exact membership containment. Equivalent source selections are
deduplicated and a marked parent can retain a repeated series covering the same
selection. No arbitrary recursively generated series-of-series are manufactured.

mm.37–38 now has complete source-beam figures, supplying the missing grouping
level that the previous local arpeggio detections could not provide. m.47's
hidden sixteenth and octave departure belong to its full beamed parent while
the narrower five-note arpeggio/slur child remains unchanged.

## Ownership and evidence

- `src/gradus/score_understanding/source_groups.py`: source-backed parent passages
  and practice selections, including original/clipped marking provenance.
- `experiments/score_understanding/presentation.py`: review hierarchy, bounded
  repetition and temporary notation-export selections.
- `review.py`: Markdown/HTML layout and exact selection interaction.
- `benchmark.py`: bundle extraction, rendering orchestration and inventories.
- `src/gradus/output/shared_notation.py`: engraving-only shared-voice visibility
  and explicit selected-head/proxy coloring, with missing-head rejection.

`presentation_groups.json` stores review-group identities and child references;
source passages and practice units are stored in semantic bundles. Temporary
MusicalObject adapters exist only to reuse the notation exporter and are not
saved as extra semantic detections. Actual source marking identities survive
window clipping; ordinary series IDs remain derived from their child IDs.

See [audit resolution](audit_resolution_2026-11-03.md) for concrete source IDs,
regressions and residual limits. Ambiguous marking scope, partial/asynchronous
doubling and full harmonic pedal analysis remain explicitly uncertain.
