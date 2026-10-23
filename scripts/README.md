# Workflow entry points

Run these commands from the Gradus repository root. Scripts bootstrap `src/` and
repository experiments without relying on an old editable installation.

- `python scripts/review_score_understanding.py --all-clair`: regenerate all
  reference passage/unit reviews in `artifacts/score_understanding/reviews/`.
- `python scripts/review_score_understanding.py --source data/scores/reference/debussy_clair-de-lune.musicxml --measures 27-28 --output-dir artifacts/runs/review-27-28`: isolated review.
- `python scripts/generate_local_inspection.py --help`: semantic evidence report.
- Dataset and experiment runners use `run_*` / `build_*`; use `--help` for scope.

Keep new entry points thin. The review entry point delegates to `experiments/score_understanding/review.py`;
its renderer can be subdivided further without changing the command.
Legacy parity wrappers are preserved under `archive/scripts/`; comparison engines
are in `experiments/scoreanalyzer/comparison/`.
