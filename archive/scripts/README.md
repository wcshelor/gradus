# Retired workflow entry points

These scripts were moved out of `scripts/` on 2026-11-30 after a cross-reference
review found no active callers, tests or current documentation. They are kept
for provenance, not maintained as workflows: do not use them as models for new
entry points. The underlying `experiments/*` modules remain in place and can
still be called as `python -m experiments.<area>.<module>` where applicable.
Retirements are reversible; nothing here was deleted.

| Moved from `scripts/` | Reason for retirement | Live equivalent / evidence |
| --- | --- | --- |
| `run_scoreanalyzer_normalization_battery.py` | ScoreAnalyzer parity is an archival lane, not an active one. | `experiments/scoreanalyzer/comparison/scoreanalyzer_normalization_battery.py`; verified by `tests/unit/test_scoreanalyzer_normalization_battery.py`. |
| `run_omr_aspect_trace_plots.py`, `run_omr_bulk_aspect_experiment.py` | Undocumented OMR probes; `run_omr_pdf_export.py` is the lane's canonical runner. | `experiments/omr_pipeline/aspect_trace_plots.py`, `experiments/omr_pipeline/omr_bulk_aspect_experiment.py`. |
| `run_yan2023_boundary_report.py` | Misnamed thin wrapper: it invoked the feature-inventory main, not a boundary report. | `experiments/yan2023/yan2023_feature_inventory.py`. |
| `run_yan2023_dataset_comparison.py` | Misnamed thin wrapper: it invoked a difficulty-prediction module, not Yan work. | `experiments/difficulty_prediction/dataset_comparison.py`. |
| `run_feature_set_comparison_grid.py`, `run_targeted_grid.py` | One-off batch drivers that executed full grids even for `--help`; no callers. | `experiments/difficulty_prediction/runner.py`; grid evidence under `artifacts/difficulty_prediction/comparisons/`. |
| `generate_feature_set_comparison_summary.py`, `generate_yan_runtime_feature_gap.py` | One-off evidence generators for the completed 2026-09-16 gap experiment. | `experiments/difficulty_prediction/yan_runtime_gap.py`; `docs/analysis/difficulty_label_validation.md`. |
| `generate_label_validation_summary.py`, `generate_label_validation_errors.py`, `generate_targeted_summary.py` | Generators of already-committed CSV evidence; retained for provenance only. | `artifacts/difficulty_prediction/*.csv`; `docs/analysis/difficulty_label_validation.md`. |
| `extract_embedding_features.py` | Large standalone extraction attempt with no documented workflow or committed outputs. | No current equivalent; revive only with a scoped experiment brief. |
| `pre_render_snippets.py` | David walkthrough no longer maintains pre-rendered snippet PNGs. | Current score-notation/review rendering in `experiments/score_understanding/`. |
| `setup_local.sh` | Machine-specific interpreter path and destructive `.venv` recreation; not documented. | Environment setup in the root `README.md`. |

Deferred, not retired: consolidating `scripts/benchmark_semantic_extraction.py`
into `scripts/analyze_score.py --timing-only`, and inlining
`scripts/measure_audit_report.py` into its only caller. Both are documented or
imported and need separate decisions.
