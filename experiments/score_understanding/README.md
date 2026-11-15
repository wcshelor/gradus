# Score-understanding review and benchmark

`review.py` owns excerpt preparation, notation snippets, native passage/unit HTML
and Markdown review outputs. Musical extraction remains in
`gradus.score_understanding`; this module does not own recognition algorithms.
Rendering is separated: `render_review(bundle, source, measures, output_dir, ...)`
accepts an already-built `SemanticBundle` and does not load or extract; the
existing `run(source, measures, output_dir)` is a thin wrapper: load → normalize
→ whole-score `build_semantic_bundle` → `render_review` with
`analysis_scope="whole_score_excerpt"` (whole-score extraction filtered for
presentation).

Run the thin entry point `python scripts/review_score_understanding.py --all-clair`
from the repository root, or invoke its absolute path from another directory.
The manifest is `scripts/clair_de_lune_review_manifest.json`; inputs are under
`data/scores/reference` and outputs under `artifacts/score_understanding/reviews`.
The legacy rendering branch is retained only for old payload inspection. Further
presentation-module subdivision is separate from this structural migration.

## Generic piece analysis (`benchmark.py` + `scripts/analyze_score.py`)

`benchmark.py` is the shared window orchestration. It provides one general-purpose
path:

MusicXML/MXL → normalized `ScoreIR` → `MeasureWindowSpec` regions → `select_region`
(selected `ScoreIR` via explicit `ScoreIR` interface) → `build_semantic_bundle` →
saved bundle JSON + debug review (from exact bundle, no re-extraction).

- Loads and normalizes once per repetition; extracts once per window.
- Target-window selection is explicit; no context padding is implemented in this
  change (modest padding could be added later without another pipeline).
- `analysis_scope="independent_window"` is recorded; reports note that objects
  crossing window boundaries may be truncated or undetected (no cross-window merging).
- Uses measure indices for coverage; printed measure labels are preserved
  separately and shown where they differ (do not assume consecutive integers).

**Thin CLIs:**

- Benchmark (timing-focused, reviews off by default, explicit warmups/repetitions/profiling):
  `python scripts/benchmark_semantic_extraction.py --input data/scores/reference/debussy_clair-de-lune.musicxml [--window-size 2 --window-step 2 --repetitions 3 --warmup 1 --profile]`
- Generic analysis (debug reviews enabled by default, generic labels, window step defaults to size):
  `python scripts/analyze_score.py --input data/scores/reference/debussy_clair-de-lune.musicxml [--window-size 2 --window-step 3 --output-root artifacts/runs/score_analysis]`
  Add `--timing-only` / `--no-reviews` to disable reviews. Both CLIs use `scripts._bootstrap`; orchestration lives in `experiments.score_understanding.benchmark` (no duplicated window loop).

## Windowed semantic extraction benchmark (`benchmark.py`)

`benchmark.py` performs a reproducible windowed extraction benchmark over every
non-overlapping two-measure window of a MusicXML/MXL score (default Clair de lune).
It loads the score once, normalizes once to `ScoreIR`, builds `MeasureWindowSpec(size=2, step=2, include_partial_final=True)` regions, selects each window via `select_region` with attack-based policy, and calls the full `build_semantic_bundle` independently per window. Serialization and profiling artifacts are written to unique run directories.

**Thin CLI:** `python scripts/benchmark_semantic_extraction.py --input data/scores/reference/debussy_clair-de-lune.musicxml [--window-size 2 --window-step 2 --repetitions 3 --warmup 1 --profile]`
Uses `scripts._bootstrap`; orchestration lives in `experiments.score_understanding.benchmark`.

**Selection policy:** `logical_mode=starts_within`, `written_mode=starts_within`, rests via attack semantics, no hand filter. Carried-in sustains are not new attacks; written continuations use independent onset/duration rule; inherited staff/voice from chord continuations is preserved post-normalization; source ScoreIR is unchanged. Recorded in run metadata per window.

**Limitation:** independent windows have limited musical context and may differ from whole-score extraction; cross-window objects are not preserved; window results do not equal whole-score results. Documented in metadata and CLI help.

### Metrics and artifacts

- **Timers:** monotonic wall-clock (`time.monotonic`) and process CPU (`time.process_time`) separately for: loading, normalization, region construction, per-window selection, semantic extraction (+ nested stage timings), bundle serialization, review generation, and overall elapsed (immediately before loading to completed output). Review generation and file writing do not inflate extraction timings; nested `stage_timings` (`events`, `tokens`, `gestures`, `objects`, `marking_spans`, `components`, `micro_moments`, `practice_structure`, `evidence_validation` + `_total_stages`) are nested within per-window extraction and must not be summed twice (preserved via `stage_timings` dict without changing default behavior).
  - *Note on serialization:* `serialization_wall_s` now includes bundle JSON writing plus CSV/JSONL (previously bundle writes were untimed before the serialization timer). `bundle_serialization_wall_s` and `csv_serialization_wall_s` are also recorded separately; review timing is `review_generation_wall_s`. Compatibility note preserved.
- **Profiling:** optional separate cProfile run (`--profile`). Saves raw `profile.prof` and machine-readable `profile_stats.json` / `profile_pstats.txt` with call counts, self time (`tottime`), cumulative time (`cumtime`) per function. Cumulative times overlap; profiling adds overhead and is not mixed with normal timing samples.
- **Memory:** process peak RSS if available via `resource.getrusage(RUSAGE_SELF)` (Darwin: bytes, Linux: kilobytes) with platform units and process-lifetime scope. Not labeled per-window or as energy; no joules estimated.
- **Repetitions:** `repetitions` measured samples plus `warmup` excluded samples; every sample retained; aggregates report median, p95, max (and count) per total and per-window. Warm-up exclusion is labeled explicitly; a fresh process is not described as OS-cold-cache.
- **Analysis scope:** `independent_window` for windowed analysis, `whole_score_excerpt` for whole-score review; recorded in metadata and review header with truncation note for window scope.
- **Data path:** `MusicXML/MXL → normalized ScoreIR → measure-region selection → selected ScoreIR → build_semantic_bundle → saved bundle JSON and debug review` (explicit, one load/normalization per repetition, one extraction per window).
- **Artifacts per unique run dir** `artifacts/runs/semantic_extraction/<timestamp>/` (benchmark) or `artifacts/runs/score_analysis/<timestamp>/` (generic analysis):
  - `run_metadata.json` / `summary.json` (versioned `1.0.0`) with source SHA-256, input format/size, timestamp, command/configuration, Python/platform/CPU info, git revision/dirty state, repetition counts, selection policy, analysis scope, exact window bounds (measure indices, printed numbers, Fraction offsets, floats), per-window counts, diagnostics, success/degraded/failure status, data path, and `reviews_generated_for_rep` (first measured rep only; warmups/profiling not duplicated).
  - `per_window_timings.csv` / `per_window_timings.jsonl` (one record per window with `selection_wall_s`, `extraction_wall_s`, `bundle_serialization_wall_s`, `review_generation_wall_s`, `total_window_wall_s`, counts, diagnostics, bundle path, review path, stage timings).
  - `bundles/window_*.json` serialized semantic bundles (via `SemanticBundle.to_dict()` including evidence validation diagnostics; degraded retained; failures retain partial and return nonzero; review failures do not erase bundles and are reported as `review_status` distinct from extraction `status`).
  - `reviews/window_*/review.md` + `index.html` + `chunks.json` + `snippets/` per successfully rendered window (from exact bundle, no re-extraction; supports generic source-derived labels; external PNG rendering remains optional).
  - `index.md` run-level markdown index linking each window’s bundle and review with timing/status and printed-label vs index distinction.
  - Optional `profile.prof`, `profile_stats.json`, `profile_pstats.txt` when `--profile`.

Output roots must resolve inside repository `artifacts/`; paths escaping through symlinks are rejected before creating directories.

Bundle serialization failures have separate `serialization_status`/`serialization_error` fields and `any_serialization_failure` per repetition. They preserve extraction status, counts, and the in-memory bundle for review generation; incomplete JSON files are removed where possible. Exit codes: 2 for selection/extraction failure, 4 for bundle serialization failure, 3 for review failure (in that precedence order).

Failure handling: bundle-internal exceptions become `degraded` diagnostics retained in bundle; selection/extraction exceptions become `failure` records with error message, partial results retained, and benchmark exits nonzero.

### Reference run (Clair de lune)

Observed on macOS (no performance target): 72 measures → 36 windows (size 2, step 2, partial kept); coverage verified every measure exactly once. Example 3+1 warmup run median total wall ≈2.65 s (p95/max ≈2.72 s) with per-rep breakdown load ~0.02–0.03 s, normalization ~0.07–0.10 s, region ~0.0003 s, selection+extraction ~1.3–2.2 s, serialization ~0.002 s. Slowest windows typically around measures 45-46, 41-42, 43-44, 23-24 (varies per machine). Each window invokes extraction on its selected ScoreIR; whole-score bundle not filtered. See `artifacts/runs/semantic_extraction/<run>/summary.json` for exact counts.

### Tests

`tests/unit/test_benchmark_semantic_extraction.py` verifies: coverage exactly once and partial retention, per-window selection invoking extraction, tie/sustain not new attack, inherited staff/voice, exact Fraction timing, identity preservation and source immutability, timing nonnegativity and stage nesting, schema/metadata fields, genuine MXL loading via `real_mxl_basic_grand_staff.mxl`, degraded/success/failure distinguishability, profile stats distinguishing call counts/self/cumulative times, repetitions warm-up labeling and p95/median/max aggregates.

The `analyze_score.py` command prints live, flushed completion messages for every window, including extraction/JSON/review status, timings, and the generated Markdown path. Benchmark API calls remain quiet unless `verbose=True`.

## Score-context object notation

Optional Verovio SVG previews showing complete source measures with object notes in red (default), with notes-only isolation retained solely for diagnostics via `--notation-view isolated`, for exact constituent membership (`src/gradus/output/object_notation.py` + `notation_renderer.py`).

- Source index is built once per repetition from the full `ScoreIR` (hash, selected part, raw note info, measure timing, effective key/time/clef). Strict resolver expands `constituent_event_ids` → `source_note_ids` via the full source, never falling back to `evidence_event_ids` or window-truncated ScoreIR; deduplicates by verified identity and records expansion beyond the window.
- MusicXML is built from raw written content (spelling, type/dots, ties, tuplets, grace, staff/voice) with correct measure labels, divisions-derived ticks, chord regrouping, hidden filler rests, and cross-staff preservation. An independent raw-source/export audit gates success for membership, exact timing, staff/voice, chord relationships, grace order, ties and explicit stems. Unsupported within-voice overlaps are rejected. Dangling slur/tuplet and other engraving limitations remain documented in `docs/analysis/object_notation.md`.
- Rendering uses a lazy Verovio adapter (`verovio>=6,<7` via `gradus[notation]`), one toolkit per serial session, and digest-based caching on source hash, membership, bounds, builder/renderer versions and options (not solely occurrence_id). Cache hits invoke no engraving. Paths are validated to stay inside `artifacts/`.
- CLI: `python scripts/render_object_notation.py --input SCORE --bundle BUNDLE --occurrence-id ID --output-root artifacts/runs/...` (repeatable `--notation-occurrence-id`, bundle-scoped). Windowed: `python scripts/analyze_score.py --input SCORE --object-notation [--notation-occurrence-id ID]` (requires reviews; off by default; unknown selectors reported). Assets are `reviews/window_*/notation/object_<hash>.{musicxml,json,svg}` plus `object_notation.json` inventory; `review.md` embeds context SVGs (or the requested isolated view) directly under objects in the primary passage and unassigned-object lists, with MusicXML/evidence links and explicit unavailable messages. Repeated references reuse assets; the secondary list stays compact. `index.html` retains its notation section. Review generation itself does not reload or re-extract.
- Isolated-note semantic review is retired. Current audit entry points are in `artifacts/runs/audit_fixes_2026-11-03/reviews/`; preserve older reports as historical evidence.
- Full details: `docs/analysis/object_notation.md` (installation, commands, output locations, limitations, troubleshooting, performance).


## Presentation series

`presentation.py` derives one bounded grouping layer from distinct occurrences.
The primary Markdown/HTML overview shows groups or individuals once, with original
figures shown directly under clearly separated groups, largest groups first;
passage and chronological details remain available. Group
metadata is saved separately as `presentation_groups.json`. Notation uses exact
child unions in source context; temporary export selections never modify the
saved semantic bundle. See [policy and limitations](../../docs/analysis/presentation_groups.md).


Source-backed parents are produced by `gradus.score_understanding.source_groups`:
source slurs/phrases and complete primary beams become parent passages/practice
selections. Full written marking context survives clipped selection separately
from selected attacks. Review hierarchy preserves exact child selections, including
hidden shared onsets and cross-staff source beams. See the
[audit resolution](../../docs/analysis/audit_resolution_2026-11-03.md).
