# Local Semantic Inspection: Measures A-B

<!-- Copy this template for each inspected passage. Fill spans, evidence, and instruction units deterministically from SemanticBundle. No LLM prose. -->
<!-- Builder: src/gradus/score_understanding/local_inspection.py → build_local_inspection() + render_markdown() -->
<!-- Runner: scripts/generate_local_inspection.py -->

## Passage Scope
- Report span: A-B
- Flagged measures: ...
- Source score: ...

## Instruction Units

### 1. LH Leap To Chord
Instruction sentence.
- Hand / voice: LH — left hand
- Interval / distance: ... semitones
- Context: single note → chord, landing beat ...
- Evidence: component: leap_interval=..., token: leap@ m.X [...]
- Caveats: ...

### 2. RH Chord Shape / Voicing
Instruction sentence.
- Hand / voice: RH
- Shape: ...-note chord, span ... semitones
- Repetition / shift: ...
- Evidence: component: target_span=..., token: chord_shape@ m.Y [...]
- Caveats: ...

## Supporting Local Objects

| # | Object | Measures | Local reason | Why not promoted |
|---|--------|----------|--------------|------------------|
| S1 | ... | A | ... | below threshold / not top-ranked |
| S2 | ... | ... | ... | ... |

## Broad Context / Low Local Specificity

| Object | Span | Reason for exclusion |
|--------|------|----------------------|
| ... | 1-N | piece-level statistic, no measure-specific action |
| ... | 1-N | broad context, not a local driver here |

## Evidence Summary
- Token kind counts: ...
- Gesture kind counts: ...
- Component type counts: ...
- Musical objects in span: ...
- Components in span: ...
- Top components: ...

## Candidate practice progressions (two-object pilot)
<!-- Kept separate from score-derived instruction/evidence; only summarize strategies for target object families. -->

### Chord transition / landing
- Detected instances and whether the departure is supported: ...
1. Landing chord alone; optionally reduce to outer notes or top note.
2. Source chord into landing chord slowly, with preparation time.
3. Restore pulse and rhythm; gradually reduce extra pauses.
4. Restore the surrounding passage and intended tempo.

### Arpeggio-like figure
- Detected instances: ... (if none, mark the progression as a pilot proposal only).
1. Group using phrase, direction, and clear pattern-break cues; treat large jumps as possible boundaries.
2. Practice groups slowly and evenly.
3. Optionally use dotted or swung rhythms for precision, then return to even rhythm.
4. Reconnect groups and restore context and tempo.

<details>
<summary>Raw object/component evidence</summary>

```json
{
  "span": "A-B",
  "musical_objects": [],
  "object_components": [],
  "derived_tokens": [],
  "gestures": []
}
```

</details>
