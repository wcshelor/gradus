# Object notation: remaining fidelity work

Status: active follow-up after implementation review, 2026-10-25. This replaces
the prematurely retired handoff; it is not a claim of completed notation fidelity.
Current usage and limitations are in [object notation](object_notation.md).
The filename is historical. Isolated-note semantic review is retired; the current
workflow retains source measures with red object notes. This checklist does not
authorize restoring isolation as the review default.

## Completed review fixes

- Saved-bundle CLI imports its filename hashing dependency and has a direct test.
- Recorded source hash mismatches abort before writing previews. For older bundles,
  resolved events must match written-source pitches, exact timing, staff and voice.
- Grace sequences preserve written order and do not chord with principal notes.
- Integer divisions preserve note lengths and onset/gap denominators exactly;
  conversion rejects inexact ticks. Builder version 1.1.0 invalidates old caches.
- Generated filler rests are hidden; documentation no longer claims unimplemented
  endpoint repair, direction diagnostics or reliable legacy-membership detection.

- Follow-up timing/voice fixes (2026-10-27): gap advancement and voice resets now
  preserve quarter offsets; voices span staves, chords retain source membership,
  and explicit source stem directions are kept. Independent raw-source and output
  audits gate preview success. Mutation tests exercise the gate. Builder 1.2.0
  invalidates earlier images; selected reports are regenerated with audit status.

- Context-view follow-up (2026-10-29): default previews now copy complete source
  measures and highlight only object notes in red. A separate context gate checks
  raw source note/measure notation and coloring. Notes-only reconstruction remains
  optional; the remaining fidelity work below primarily concerns that mode and
  importer/crop-boundary limitations, not permission to discard source notation
  in the default context view.

## Remaining work and acceptance criteria

Read the exact files being modified and their focused tests. Runtime ownership is
`src/gradus/output/object_notation.py` and `notation_renderer.py`; orchestration is
`experiments/score_understanding/benchmark.py`, with thin scripts. Preserve existing
working-tree edits and musical identities. Do not change detector membership to
make previews look plausible.

1. Repair or explicitly reject dangling slur/phrase endpoints and incomplete
   tuplet brackets. Preserve concurrent spans and source identities; demonstrate
   synthetic and visual tests rather than counting endpoints alone.
2. Verify accidental carry after removed notes and add explicit accidentals when
   required. Preserve complete clef information, including line, octave and
   changes within a measure. Diagnose missing notation state rather than guessing.
3. Extend the timing/voice gate to additional notation variants as they are
   encountered. Unsupported independent overlapping attacks within a source voice
   are currently rejected. Keep visual engraving verification separate from the
   MusicXML structural audit; neither audit establishes detector completeness.
4. Retain explicit legacy membership provenance during deserialization. Record
   omitted directions and unsupported constructs in manifests. Construction and
   engraving statuses must accurately reflect fidelity limitations.
5. Verify multi-page excerpts are fully represented or explicitly rejected;
   ensure renderer options/cache identity, artifact-copy failure statuses and
   atomic output writes match documented behavior.
6. Rebenchmark representative short excerpts with retained machine/version,
   sample counts, median/p95, setup/index/build/render/cache stages and unsupported
   rates. Reuse source indexes and renderer sessions; semantic extraction timing
   must stay separate. Inspect melody, accompaniment, partial chord, tie and
   polyphonic/cross-staff SVGs against source notation.

## Verification and retirement

Extend `tests/unit/test_object_notation.py`, `test_notation_renderer.py`, and the
focused native review/orchestration tests. Ordinary tests must work without
Verovio; include optional real-renderer verification and manual visual evidence.
Keep all outputs under repository `artifacts/` and scratch under
`artifacts/_scratch/`. Do not commit restricted-score excerpts.

Retire this document only when the remaining acceptance checks pass. Transfer
supported behavior, measured performance and explicit limitations into maintained
documentation, remove this plan, and update its incoming documentation links.
