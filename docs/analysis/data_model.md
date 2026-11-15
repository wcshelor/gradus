# Data Model

This document defines the parser-independent intermediate representation used by
the repository.

## Design goals

- Preserve enough score detail for both direct descriptor extraction and later
  higher-level analysis.
- Separate written notation facts from logical attack events.
- Keep source locations traceable so features can point back to measures and
  time ranges.
- Avoid coupling feature extractors directly to any parser library.

## Core objects

### `ScoreIR`

Top-level container for one score. It should eventually hold:

- source metadata,
- score metadata,
- measures,
- notes,
- directions,
- onset groups,
- diagnostics.

### `MeasureIR`

Represents a measure with both stable indexing and printed numbering. It should
retain active meter, key, and tempo context when available.

### `WrittenNoteIR`

Represents notated note tokens before tie-collapsing. This is the right object
for notation-sensitive features such as accidentals, tuplets, or ledger-line
burden.

### `LogicalNoteIR`

Represents tie-collapsed attack-level events. This is the right object for
physical and rhythmic analyses such as leap size, hand span, and attack density.

### `DirectionIR`

Represents dynamics, tempo changes, pedal markings, and free-text or symbolic
directions attached to a score region.

### `ClefIR`

Represents a clef declaration tied to a staff and measure. This supports
notation features such as clef changes and ledger-line burden without making
extractors parse raw MusicXML.

### `OnsetGroupIR`

Represents a simultaneity or near-simultaneity grouping used by span, texture,
and coordination features.

### `DiagnosticIR`

Represents warnings, unsupported notation notices, ambiguity markers, and
validation failures.

## Stable design choices

- Time should be represented with exact rational values, not floats.
- Written and logical note views should coexist rather than being derived
  ad hoc inside every extractor.
- Hand labels should be stored separately from staff labels and should support
  confidence levels.


## Source grouping provenance (2026-11-03)

WrittenNoteIR retains primary/secondary beam declarations and source visibility.
A selected ScoreIR retains `grouping_written_notes` as separate full written
context for pairing source markings and beams. This context does not add logical
attacks, rests or events to the selected interval. Runtime grouping reads it
without mutating source note records.

MusicalPassage can record `grouping_basis` and `grouping_evidence`: source kind,
original endpoints/timing, clipping state and overlapping occurrence references.
Its primary IDs still reference only selected events. Source parents and their
practice selections are produced by `score_understanding/source_groups.py`;
review presentation derives hierarchy through exact membership containment.
