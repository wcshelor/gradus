# Workflow entry points

Run these commands from the Gradus repository root. Scripts bootstrap `src/` and
repository experiments without relying on an old editable installation.

- `python scripts/review_score_understanding.py --all-clair`: regenerate all
  reference passage/unit reviews in `artifacts/score_understanding/reviews/` (whole-score extraction filtered for presentation; `analysis_scope=whole_score_excerpt`).
- `python scripts/review_score_understanding.py --source data/scores/reference/debussy_clair-de-lune.musicxml --measures 27-28 --output-dir artifacts/runs/review-27-28`: isolated review (via reusable `render_review` from an already-built bundle).
- `python scripts/benchmark_semantic_extraction.py --input data/scores/reference/debussy_clair-de-lune.musicxml [--window-size 2 --window-step 2 --repetitions 3 --warmup 1 --profile]`: windowed benchmark, timing-focused, reviews off by default.
- `python scripts/analyze_score.py --input data/scores/reference/debussy_clair-de-lune.musicxml [--window-size 2 --window-step 3 --output-root artifacts/runs/score_analysis]`: generic piece analysis, debug reviews enabled by default (`--timing-only` disables). Loads once, splits into configurable measure windows, analyzes each window independently via existing extractor, saves bundle JSON and debug review from exact bundle, records analysis/reporting timings separately, writes `index.md` linking all window reviews. Defaults to two-measure non-overlapping windows and Clair de Lune but supports any MusicXML/MXL; step defaults to size, partial kept. Add `--object-notation` to render full source-measure SVGs with object notes in red (requires `pip install gradus[notation]`); optional repeatable `--notation-occurrence-id ID` limits to bundle-scoped occurrence(s), otherwise every object per window.
- `python scripts/render_object_notation.py --input SCORE --bundle BUNDLE --occurrence-id ID --output-root artifacts/runs/object_notation_review`: thin saved-bundle workflow (no re-extraction) for score-context notation with red object notes and source-hash validation; repeatable `--notation-occurrence-id`.
- `python scripts/generate_local_inspection.py --help`: semantic evidence report.
- Dataset and experiment runners use `run_*` / `build_*`; use `--help` for scope.

Keep new entry points thin. The review entry point delegates to `experiments/score_understanding/review.py` via `render_review(bundle, ...)` (no reload/re-extraction); the analysis/benchmark CLIs delegate to `experiments/score_understanding/benchmark.py` window orchestration (no duplicated window loop). Data path: `MusicXML/MXL → ScoreIR → selection → selected ScoreIR → build_semantic_bundle → bundle + review`. Independent-window scope is default; truncation of cross-boundary objects is noted.
Legacy parity wrappers are preserved under `archive/scripts/`; comparison engines
are in `experiments/scoreanalyzer/comparison/`.

Object-notation previews default to complete source measures with object notes in red.
Use `analyze_score.py --object-notation --notation-view isolated` or
`render_object_notation.py --view isolated` only for explicit diagnostics/compatibility. Notes-only semantic review is retired.
Current audit links and historical-report policy: [object notation](../docs/analysis/object_notation.md).
