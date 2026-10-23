# Experiments

Reusable research harnesses live here; this is the Python package `experiments`,
not part of the installed Gradus runtime distribution. Run from the repository
root through `scripts/` or `python -m experiments.<area>.<module>`.

| Area | Purpose |
| --- | --- |
| `score_understanding/` | Native evidence review, snippets and presentation harness |
| `shared/` | Dataset-root resolution, record contracts and matrix support |
| `yan2023/` | Yan-inspired feature reconstruction and evaluation |
| `difficulty_dynamics/` | Temporal profiling experiments over runtime algorithms |
| `difficulty_prediction/`, `difficulty_clustering/` | Matrix-based evaluation |
| `cipi_dataset/`, `oktav_dataset/` | Dataset cataloging and export adapters |
| `omr_pipeline/` | Rendering and recognition experiments |
| `david_walkthrough/` | Curated review harness, not the retired David web application |
| `scoreanalyzer/` | Explicit legacy parity and comparison tools |

Outputs belong under `artifacts/<area>/`; ad hoc experiments may use
`artifacts/runs/<area>/`. Existing evidence paths remain available.
[Analysis lanes](../docs/analysis/analysis_lanes.md) describe research scope.
