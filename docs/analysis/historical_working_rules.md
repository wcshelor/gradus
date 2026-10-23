# AGENTS

Working rules scoped to the `./` subproject:

- Treat `src/` as runtime code only.
- The public difficulty overview owns the promoted Dynamics core/models in
  `src/gradus/difficulty_analysis/dynamics/` and exporters in
  `src/gradus/output/`. Harness imports are compatibility wrappers;
  experiment configs, runners, plots and piece labs remain test-scoped.
- Use `docs/roadmap.md` for current work; `docs/tasks.md` is historical.
- Treat `experiments/scoreanalyzer/` as the OG-parity lab.
- Treat `experiments/yan2023/` as the Yan-inspired experimental lab.
- Treat `experiments/difficulty_dynamics/` as the temporal difficulty
  profiling lab.
- Treat `experiments/oktav_dataset/` as the thesis-scoped Oktav dataset lab.
- Treat `experiments/cipi_dataset/` as the thesis-scoped CIPI dataset lab.
- Treat `experiments/omr_pipeline/` as the OMR prototyping lab for rendered
  score-page and readback experiments.
- Treat `experiments/difficulty_prediction/` as the reusable prediction lab.
- Treat `experiments/difficulty_clustering/` as the reusable unsupervised
  clustering lab.
- Treat `src/gradus/score_understanding/` and
  `artifacts/score_understanding/reviews/` as the current practice-chunk lane;
  use `docs/current_practice_chunking.md` and `docs/practice_chunks.md` before
  changing that work.
- Keep runner scripts thin and located in `scripts/`. A legacy
  `scripts/` directory at the project root still contains public-facing
  wrappers from earlier workflow iterations; prefer `scripts/` for new
  harness work and migrate or retire root scripts when touching them.
- Keep generated evidence under `artifacts/`.
- Treat `music/` as the canonical score asset library and prefer it over the
  legacy `external/ScoreAnalyzer/pieces` tree. The directory is being
  populated; see `music/README.md` for the current migration status and for
  where scores live while the move is in progress.
- Treat `data/evaluation/` as the corpus-and-label area:
  - `known_levels/` for commit-safe labeled corpora
  - `ad_hoc/` for local-only ignored corpora
  - `manifests/` for committed catalog and label tables
- Do not reintroduce parity or probe machinery into `src/` unless the runtime
  genuinely needs it.
- Prefer explicit, test-scoped diagnostics over hidden behavior changes.
- Keep lane boundaries explicit:
  - Sebastien parity code belongs in `experiments/scoreanalyzer/`
  - Yan-inspired work belongs in `experiments/yan2023/`
  - temporal difficulty profiling belongs in
    `experiments/difficulty_dynamics/`
  - Oktav thesis dataset mechanics belong in `experiments/oktav_dataset/`
  - CIPI thesis dataset mechanics belong in `experiments/cipi_dataset/`
  - OMR prototyping belongs in `experiments/omr_pipeline/`
  - reusable difficulty-prediction experiments belong in
    `experiments/difficulty_prediction/`
  - reusable unsupervised difficulty-clustering experiments belong in
    `experiments/difficulty_clustering/`
- If a change adds, removes, or repurposes a research lane, update the lane
  roadmap in `README.md`, `docs/analysis_lanes.md`, this file, and the
  affected directory README files in the same change.

## Repo Roadmap

- `src/gradus/`
  - reusable runtime extraction, normalization, analysis, and CLI code
- `src/gradus/score_understanding/`
  - current semantic-token and practice-chunk runtime
- `experiments/scoreanalyzer/`
  - OG PHP `ScoreAnalyzer` parity harness and probes
- `experiments/yan2023/`
  - Yan-inspired experiments that stay out of runtime until intentionally
    promoted
- `experiments/difficulty_dynamics/`
  - experiments over the promoted runtime temporal engine; compatibility imports
    preserve historical defaults and configured runs
- `experiments/oktav_dataset/`
  - thesis-scoped local dataset tooling for catalog building and OG batch
    export over the Oktav corpus
- `experiments/cipi_dataset/`
  - thesis-scoped local dataset tooling for movement-manifest catalog checks
    and repo-native runtime export over the CIPI corpus
- `experiments/omr_pipeline/`
  - small OMR prototyping workflow for rendered score pages and readback
    experiments
- `experiments/difficulty_prediction/`
  - reusable modeling experiments over exported feature matrices
- `experiments/difficulty_clustering/`
  - reusable unsupervised clustering experiments over exported feature matrices
- `artifacts/score_understanding/reviews/`
  - current visual QA artifacts for practice chunks, including Clair de Lune
    spans
- `scripts/`
  - thin runnable wrappers only; no heavy logic
- `artifacts/`
  - generated evidence only, grouped by lane
- `artifacts/difficulty_prediction/`
  - run outputs, metrics, fold predictions, and comparison tables
- `artifacts/difficulty_clustering/`
  - clustering run outputs, PCA tables, cluster assignments, and reports
- `artifacts/difficulty_dynamics/`
  - JSON, CSV, and plot outputs for temporal difficulty profile runs
- `artifacts/omr_pipeline/`
  - rendered PDFs, manifests, logs, and future OMR readback evidence
- `data/evaluation/`
  - real corpora, local-only corpora, and manifest tables
- `music/`
  - canonical score asset library for committed reference material; currently
    being populated (see `music/README.md`)
- `docs/`
  - lane definitions, findings logs, and methodology notes
