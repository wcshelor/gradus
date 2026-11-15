# MusicalObject notation: red highlights in source-score context

Status: current review workflow, 2026-11-03. Full source-measure context with
red object notes supersedes isolated-note previews for semantic review. Source
notation is retained and re-engraved; this is not a pixel-identical scan.
See [remaining fidelity work](isolated_object_notation_plan.md) for limitations.

## Current review entry points and retired reports

Use `artifacts/runs/audit_fixes_2026-11-03/` for the current audit review:

- [Measures 3–4: clipped marked parent](../../artifacts/runs/audit_fixes_2026-11-03/reviews/window_001_m3-4/review.md)
- [Measures 33–34: bass role and sustained tones](../../artifacts/runs/audit_fixes_2026-11-03/reviews/window_016_m33-34/review.md)
- [Measures 35–36: shared bass onset](../../artifacts/runs/audit_fixes_2026-11-03/reviews/window_017_m35-36/review.md)
- [Measures 37–38: source figures and visible upper quarters](../../artifacts/runs/audit_fixes_2026-11-03/reviews/window_018_m37-38/review.md)
- [Measures 47–48: full beamed parent](../../artifacts/runs/audit_fixes_2026-11-03/reviews/window_023_m47-48/review.md)

The same run includes mm.19–20, 57–58 and 63–64 for regression review. See
[audit resolution](audit_resolution_2026-11-03.md) for status and limits.
Earlier grouped, random and targeted-fix reports remain historical snapshots;
they do not include these source-parent and shared-engraving fixes.

Retired as review entry points: `semantic_context_review_2026-10-29/`
(superseded extraction), `semantic_policy_review_2026-10-29/`,
`random_analysis_review_2026-10-27/`, and isolated previews in
`object_notation_validation/`. Preserve them as historical evidence; do not link
them as current analyses or overwrite them. A presentation refresh does not itself
establish a new detector run. Always identify the report's extraction provenance
separately from its rendering format.

For future review runs, request `--object-notation` and use the default context
view (or explicitly `--notation-view context`). Confirm that `review.md` says
“Object notes in red; surrounding score retained” and the notation inventory has
`view_mode: context`. Append observations to
[the running audit log](semantic_review_observations.md), retaining measure and
occurrence IDs and the exact reviewed report path.

## Goal

Let a reviewer select a detected `MusicalObject` occurrence and see the complete source measures in both hands, with its exact constituent notes highlighted in red. This context view is the default. The optional isolated view removes other sounding notes. Previews are integrated into the existing chronological Markdown/HTML review as a visual audit of event membership and notation, not proof of heuristic interpretation.

Scope: single selected piano part (both staves/voices, where present) via Verovio SVG. No web service, new semantic pipeline, advice, editor, passage rendering, playback, fingering, PNG/PDF export, or broad legacy snippet replacement.

## Installation

Base dependency is `partitura`. Score-context SVG notation requires Verovio:

```sh
pip install gradus[notation]   # installs verovio>=6.0,<7.0
# or: pip install verovio==6.3.0  # tested version 6.3.0-425dd7b on macOS arm64 / Python 3.13
python -c "import verovio; print(verovio.toolkit().getVersion())"
```

Verovio is imported lazily only when SVG rendering is requested. Base tests and `analyze_score` without `--object-notation` work without it. If missing, rendering fails with an installation hint and leaves ordinary analysis usable.

## Commands

### Thin saved-bundle workflow

```sh
python scripts/render_object_notation.py \
  --input data/scores/reference/debussy_clair-de-lune.musicxml \
  --bundle artifacts/runs/score_analysis/<run>/bundles/window_000_m001-002.json \
  --occurrence-id mo:ascending_scalar_run:right:0:0001 \
  --output-root artifacts/runs/object_notation_review
# repeatable selector: --notation-occurrence-id ID (bundle-scoped)
# --no-svg  # only MusicXML + manifest
# --view isolated  # optional notes-only view (default: context, object notes red)
```

Loads/normalizes the source once, deserializes the saved bundle without re-extraction, rejects source hash mismatches when a hash is present (hashes refer to the decoded MusicXML payload; older bundles require matching source note IDs, pitches, rational timing, staff and voice), and writes `notation/object_<hash>.musicxml`, `notation/object_<hash>.json`, `notation/object_<hash>.svg` (cache-key based) plus `notation/object_notation.json` inventory. Filenames are digest-based, never raw occurrence_id paths. Unknown selectors are reported as errors.

### Windowed analysis with opt-in notation

```sh
python scripts/analyze_score.py \
  --input data/scores/reference/debussy_clair-de-lune.musicxml \
  --window-size 2 \
  --output-root artifacts/runs/score_analysis \
  --object-notation
# Limit: --notation-occurrence-id <id>  (repeatable, bundle-scoped; without it every object in each window is rendered)
# Optional: --notation-view isolated  (default is context)
# Validation: --object-notation requires reviews (conflicts with --timing-only/--no-reviews)
```

```sh
python scripts/benchmark_semantic_extraction.py \
  --input data/scores/reference/debussy_clair-de-lune.musicxml \
  --window-size 2 --repetitions 1
# (benchmark notation currently via analyze_score --object-notation; benchmark orchestration reuses source index)
```

Orchestration loads and normalizes once per repetition, builds a reusable `NotationSourceIndex`, reuses it for all windows/objects, and does not reload per object. No extra source parse, normalization, semantic extraction, or external MuseScore process per object.

### Reuse in review generation

`render_review(bundle, source, measures, output_dir, ...)` remains valid without notation. With `--object-notation`, orchestration builds the score-context excerpts once per occurrence. Each object's entry in the primary passage section of `review.md` includes its score-context excerpt directly below the label, location, hand and confidence, plus MusicXML and evidence-manifest links. Unassigned objects also show previews. Objects referenced in multiple passages reuse the same asset; the secondary chronological/debug lists remain text-only. Failed previews show an explicit unavailable message and diagnostics instead of a broken image.

Direct callers can pass a prebuilt `object_notation_inventory` to `render_review`; this never loads a score or reruns extraction. The analysis orchestrator uses the same presentation helper after rendering. SVG paths are relative to the report, so keep the adjacent `notation/` directory when moving or sharing Markdown. Each SVG contains an opaque white paper background so the notation remains readable in dark-themed Markdown viewers. HTML reports retain their notation section. Rendering stays opt-in to preserve the speed of ordinary analysis.

## Output locations

Per-window review (when `--object-notation`):

- `artifacts/runs/score_analysis/<run>/reviews/window_XXX_mA-B/notation/object_<hash>.musicxml`
- `.../notation/object_<hash>.svg` (cache-key `6c95…` digest, not occurrence_id)
- `.../notation/object_<hash>.json` (manifest)
- `.../notation/object_notation.json` (versioned inventory, builder `1.5.0`, source hash, selector, artifact map)
- `.../review.md` and `.../index.html` now include notation image links

Standalone `render_object_notation.py`:

- `artifacts/runs/object_notation_review/notation/...` (same layout)

Cache identity is `sha256(source_hash | sorted written ids | display bounds | builder version | renderer version | options)` – not solely occurrence_id. Writes are atomic (tmp → rename) under `artifacts/`; escaping paths (e.g., `..`) are rejected. Warm cache hits invoke no engraving.

## Default: complete source measures, red object notes

The context view copies the original MusicXML measures from the selected piano
part. It does not reconstruct them from detected event sequences. Both hands,
other voices, rests, original cursor commands, note spelling, note types/dots,
stem directions, beam begin/continue/end data, tuplets, articulations, slurs,
directions and layout hints inside those measures remain present. Only object
constituents are highlighted (`#D32F2F`); supporting evidence is not automatically
red. All written segments of a selected tied event are included and highlighted.
Bounds cover the complete measures containing those segments.

Inherited divisions, key, meter, full clef declarations (including line and octave
information), and other preceding attribute declarations are supplied at the cut's
start. Original attributes and changes within the first measure remain in place.
Source notes without IDs receive deterministic IDs using the existing importer
convention. No source document or normalized note is mutated.

The manifest distinguishes `resolved_written_ids` (the object/highlight) from
`rendered_written_ids` and `displayed_context_written_ids`. `view_mode` identifies
context versus isolated output; context mode keeps original divisions rather than
claiming a single reconstructed divisions value. Cache identity distinguishes the
view and highlight color as well as source, membership, bounds and versions.

The context gate audits **every displayed source note** and the highlight selection,
not merely the red notes. It additionally compares the original source measure
bodies and note notation after removing permitted ID/color changes and the initial
inherited-attributes block. Mutated beams, stems, directions, missing context notes,
wrong highlighting or changed timing invalidate the excerpt.

Verovio still re-engraves MusicXML. Source notation retention is not a promise of
pixel-identical spacing, fonts, page breaks or engraving to another notation
program or printed edition. The toolkit uses a continuous excerpt layout, ignores
page/system breaks for pagination, and rejects multi-page output instead of
silently returning only page one. Marks whose other endpoints lie outside the
cut can remain incomplete and generate importer warnings. The crop does not
invent missing outside notation or turn a short slur into a musical phrase.
Unsupported importer features still need visual review.

## Retired review workflow: notes-only isolation (diagnostics only)

Use `--view isolated` in the saved-bundle command, `--notation-view isolated` in
analysis, or `build_object_excerpt(..., options={"mode": "isolated"})` in Python.
This mode is retained for explicit diagnostics and compatibility, not routine semantic
review. Do not use it for new audit report links. It rebuilds notation with exact source-backed note membership,
voice timelines and hidden time fillers. It is useful for inspecting a part alone,
but does not retain all original beams, directions, or dangling span repairs.
Accidental carry and complex engraving limitations in that reconstructed mode
remain follow-up work. Older payload membership provenance also remains imperfect.

No new packages are needed beyond the existing optional Verovio dependency.

## Timing and voice validation gate

The isolated builder's timing fixes correct a gap-cursor bug that shifted later notes and voice resets.
The cursor now advances through inserted time gaps; chord cursor movement follows
its anchor duration rather than the longest chord member. Never use older cached
previews as evidence of beat placement.

`src/gradus/output/notation_validation.py` independently reads the selected raw
MusicXML part, without calling the normalizer or excerpt builder. It then reads
actual exported MusicXML, following integer divisions, backups, forwards, chords
and zero-time grace notes with exact fractions. Generated notes carry source IDs;
validation does not trust the builder's output mapping as proof of correctness.

Every excerpt must pass (context mode audits the entire displayed measure content; isolated mode audits its selected notes):

- selected normalized written records versus raw source records;
- exact exported membership (including missing, extra or duplicate notes/rests);
- measure index/label, measure-relative quarter offset, duration, spelled pitch,
  staff, voice, ties, grace order, source chord grouping and explicit stem hints;
- complete displayed measure extents, inherited meter and valid cursor movements.

The manifest's `validation` records status, checked-note count and expected/actual
errors, with a nested `source_to_normalized` result. Inventories retain that result;
Markdown shows its timing/voice audit status beneath each object. A failed audit
sets construction status to `invalid`, retains MusicXML for diagnosis, and blocks
SVG engraving and cache reuse. Unsupported within-voice overlaps produce an
explicit construction diagnostic. No validation step reruns semantic detection.

Passing proves the selected written notes were preserved under these checks. It
**does not** prove that the detector selected every musically relevant note, that
its inferred line is a correct musical interpretation, or that every engraving
feature is faithful. Source-declared voice IDs and inferred musical lines remain
separate concepts. Slur endpoints, clef changes and engraving-specific issues
still require the follow-up work and visual review described above. Horizontal
spacing in engraved notation is not a linear ruler of beats.

Mutation tests deliberately alter durations, voices, staves, chord membership,
grace order, remove notes and corrupt voice resets. They must cause validation
failure; a deliberately broken builder must not obtain a successful preview.

## Troubleshooting

- `Verovio not available; install with pip install gradus[notation]` – missing optional dep, ordinary analysis still works.
- `unknown occurrence_ids` – selector is bundle-scoped; each window has independent objects; occurrence_ids are not globally stable across runs.
- `invalid_path` – output must stay inside repository `artifacts/`; symlinks escaping are rejected before creation.
- `missing written source ids (source mismatch)` – source file differs from bundle's source (e.g., re-run with different file or legacy bundle); structural mapping failed.
- SVG warnings about slurs/ties – compare with the original source; dangling endpoints are not yet consistently removed or diagnosed.

## Performance (development machine, macOS arm64, Python 3.13, Verovio 6.3)

Earlier implementation measurements below are indicative, not a new verified benchmark
for this revision. They lack a retained sample distribution and do not establish
universal latency bounds. Rebenchmark after the remaining fidelity work:

- Source indexing (load+normalize): 0.02–0.10 s for Clair de lune (72 measures, 1718 written notes)
- Excerpt construction (isolated MusicXML, ~15 notes): <20 ms
- First renderer setup: ~30 ms (toolkit init + options)
- Warm uncached SVG engraving per object (1–4 bars): median ~15–30 ms, p95 <150 ms on dev machine (target <250 ms median / 1 s p95)
- Cached lookup: <1 ms median (target <20 ms)
- Per-window notation (8 objects, 4 measures): ~0.8–1.3 s cold, dominated by per-object engraving; no extra source parse/normalization/extraction per object

No wall-clock thresholds are enforced in ordinary unit tests. Use `tests/unit/test_notation_renderer.py` with `FakeRenderer` for cache/error timing without Verovio.

## Verification

```sh
/Users/campshelor/miniconda3/bin/python -m pytest tests/unit/test_context_notation.py tests/unit/test_notation_validation.py tests/unit/test_object_notation.py tests/unit/test_notation_renderer.py -v
/Users/campshelor/miniconda3/bin/python -m pytest tests/unit/test_native_practice_review.py tests/unit/test_piece_analysis_orchestration.py tests/unit/test_benchmark_semantic_extraction.py -v
/Users/campshelor/miniconda3/bin/python -m pytest tests/unit/test_normalization.py tests/unit/test_musicxml_io.py -v
python scripts/analyze_score.py --input data/scores/reference/debussy_clair-de-lune.musicxml --window-size 2 --object-notation --output-root artifacts/runs/object_notation_validation
```

Inspect representative SVGs (melody-only, accompaniment-only, partial chord, tie, polyphonic/cross-staff) against the source; see `artifacts/runs/object_notation_validation/*/reviews/window_*/notation/*.svg` and `artifacts/_scratch/object_notation_probe.md` for the feasibility note, version, and unsupported list.

Fresh context-view review evidence: `artifacts/runs/semantic_context_review_2026-10-29/`.
The semantic detection bundles are unchanged from the preceding policy review.

## Plan status

The earlier handoff was retired before its fidelity requirements were met. An
[active follow-up plan](isolated_object_notation_plan.md) now tracks the remaining
requirements. Retire it only after its acceptance checks pass, and transfer any
lasting behavior/limitations here.

Review regression coverage includes the real saved-bundle CLI, hash mismatch
rejection, reused-ID source mismatch, ordered grace sequences, exact septuplet
lengths/gaps and onset denominators absent from selected note lengths. Generated
time fillers are hidden; actual constituent rests remain visible. Builder version
1.3.0 invalidates cached excerpts produced by the earlier builder.


## Group previews and clef checks — 2026-10-30

Review series use exact unions of child constituents for red highlighting; the
children and their original previews appear directly beneath the group, under
numbered component headings. Largest groups are presented first. These are
presentation selections, not additional detected musical objects. See
[presentation series](presentation_groups.md).

Builder 1.4.0 adds an independent comparison of inherited source clefs by staff,
sign, line and octave displacement. Original in-measure clef declarations and
their positions remain covered by whole-measure comparison. Tests mutate inherited
clefs and include a real SVG double-treble fixture. This invalidates prior preview
cache identities; older exports remain historical evidence.


## Shared voices — builder 1.5.0

Exported/source MusicXML retains its original note identities, durations, voices,
visibility, stems, beams and marking positions. The renderer uses a separate
engraving copy to reveal source-hidden unisons that share the same written
pitch/onset/staff with a visible occurrence in another voice. This makes differing
voice durations readable without changing musical membership.

The SVG explicitly colors selected and shared representative heads red. Its
`data-gradus-visible-selected-heads`, `data-gradus-visual-proxy-heads` and
`data-gradus-revealed-written-notes` metadata distinguish those roles. A proxy
head's color does not make its separate written event a constituent. A missing
selected head/representative fails engraving rather than returning a misleading
successful preview. This supplements the raw source/export timing and voice audit.
New builder and SVG presentation versions invalidate old cache identities.
