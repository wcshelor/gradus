# Score-understanding review and benchmark

`review.py` owns excerpt preparation, notation snippets, native passage/unit HTML
and Markdown review outputs. Musical extraction remains in
`gradus.score_understanding`; this module does not own recognition algorithms.

Run the thin entry point `python scripts/review_score_understanding.py --all-clair`
from the repository root, or invoke its absolute path from another directory.
The manifest is `scripts/clair_de_lune_review_manifest.json`; inputs are under
`data/scores/reference` and outputs under `artifacts/score_understanding/reviews`.
The legacy rendering branch is retained only for old payload inspection. Further
presentation-module subdivision is separate from this structural migration.

## Windowed semantic extraction benchmark (`benchmark.py`)

`benchmark.py` performs a reproducible windowed extraction benchmark over every
non-overlapping two-measure window of a MusicXML/MXL score (default Clair de lune).
It loads the score once, normalizes once to `ScoreIR`, builds `MeasureWindowSpec(size=2, step=2, include_partial_final=True)` regions, selects each window via `select_region` with attack-based policy, and calls the full `build_semantic_bundle` independently per window. Serialization and profiling artifacts are written to unique run directories.

**Thin CLI:** `python scripts/benchmark_semantic_extraction.py --input data/scores/reference/debussy_clair-de-lune.musicxml [--window-size 2 --window-step 2 --repetitions 3 --warmup 1 --profile]`
Uses `scripts._bootstrap`; orchestration lives in `experiments.score_understanding.benchmark`.

**Selection policy:** `logical_mode=starts_within`, `written_mode=starts_within`, rests via attack semantics, no hand filter. Carried-in sustains are not new attacks; written continuations use independent onset/duration rule; inherited staff/voice from chord continuations is preserved post-normalization; source ScoreIR is unchanged. Recorded in run metadata per window.

**Limitation:** independent windows have limited musical context and may differ from whole-score extraction; cross-window objects are not preserved; window results do not equal whole-score results. Documented in metadata and CLI help.

### Metrics and artifacts

- **Timers:** monotonic wall-clock (`time.monotonic`) and process CPU (`time.process_time`) separately for: input loading/decompression/XML parsing, ScoreIR normalization, region construction, per-window selection and semantic extraction, serialization/writing, and total elapsed (immediately before loading to completed output).
- **Stage timings:** optional nested timings inside `build_semantic_bundle` for `events`, `tokens`, `gestures`, `objects`, `marking_spans`, `components`, `micro_moments`, `practice_structure`, `evidence_validation` (+ `_total_stages`). They are nested within per-window extraction totals and must not be summed twice. Preserved via `stage_timings` dict argument without changing default behavior.
- **Profiling:** optional separate cProfile run (`--profile`). Saves raw `profile.prof` and machine-readable `profile_stats.json` / `profile_pstats.txt` with call counts, self time (`tottime`), cumulative time (`cumtime`) per function. Cumulative times overlap; profiling adds overhead and is not mixed with normal timing samples.
- **Memory:** process peak RSS if available via `resource.getrusage(RUSAGE_SELF)` (Darwin: bytes, Linux: kilobytes) with platform units and process-lifetime scope. Not labeled per-window or as energy; no joules estimated.
- **Repetitions:** `repetitions` measured samples plus `warmup` excluded samples; every sample retained; aggregates report median, p95, max (and count) per total and per-window. Warm-up exclusion is labeled explicitly; a fresh process is not described as OS-cold-cache.
- **Artifacts per unique run dir** `artifacts/runs/semantic_extraction/<timestamp>/`:
  - `run_metadata.json` / `summary.json` (versioned `1.0.0`) with source SHA-256, input format/size, timestamp, command/configuration, Python/platform/CPU info, git revision/dirty state, repetition counts, selection policy, exact window bounds (measure indices, printed numbers, Fraction offsets, floats), event/object/component/passage/unit counts, diagnostics, success/degraded/failure status.
  - `per_window_timings.csv` / `per_window_timings.jsonl` (one record per window with wall/cpu, counts, diagnostics, bundle path, stage timings).
  - `bundles/window_*.json` serialized semantic bundles (via `SemanticBundle.to_dict()` including evidence validation diagnostics; degraded bundles retained; failures retain partial results and return nonzero exit code).
  - Optional `profile.prof`, `profile_stats.json`, `profile_pstats.txt` when `--profile`.

Failure handling: bundle-internal exceptions become `degraded` diagnostics retained in bundle; selection/extraction exceptions become `failure` records with error message, partial results retained, and benchmark exits nonzero.

### Reference run (Clair de lune)

Observed on macOS (no performance target): 72 measures → 36 windows (size 2, step 2, partial kept); coverage verified every measure exactly once. Example 3+1 warmup run median total wall ≈2.65 s (p95/max ≈2.72 s) with per-rep breakdown load ~0.02–0.03 s, normalization ~0.07–0.10 s, region ~0.0003 s, selection+extraction ~1.3–2.2 s, serialization ~0.002 s. Slowest windows typically around measures 45-46, 41-42, 43-44, 23-24 (varies per machine). Each window invokes extraction on its selected ScoreIR; whole-score bundle not filtered. See `artifacts/runs/semantic_extraction/<run>/summary.json` for exact counts.

### Tests

`tests/unit/test_benchmark_semantic_extraction.py` verifies: coverage exactly once and partial retention, per-window selection invoking extraction, tie/sustain not new attack, inherited staff/voice, exact Fraction timing, identity preservation and source immutability, timing nonnegativity and stage nesting, schema/metadata fields, genuine MXL loading via `real_mxl_basic_grand_staff.mxl`, degraded/success/failure distinguishability, profile stats distinguishing call counts/self/cumulative times, repetitions warm-up labeling and p95/median/max aggregates.
