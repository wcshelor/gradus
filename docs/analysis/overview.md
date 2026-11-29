> Current repository ownership: [Gradus map](../repository_structure.md). This
> document describes analysis workflows; runtime is `src/gradus` and experiments
> are `experiments/`. Difficulty is one capability, not the project boundary.

# Score and difficulty analysis

This research area owns symbolic score extraction, the public difficulty
overview, and the score-derived practice payload for Gradus. Analyze a piece
to inspect the 9-aspect difficulty framework, the conservative overview slice,
local peaks, and candidate high-demand sections.

## Current score-understanding capability

Current semantic extraction and practice-chunk work lives in
`src/gradus/score_understanding/`, with the design direction documented in
[`docs/practice_chunks.md`](practice_chunks.md). The current Clair de Lune
review artifacts live under:

```text
artifacts/score_understanding/reviews/clair_de_lune_15_16/
artifacts/score_understanding/reviews/clair_de_lune_25_26/
artifacts/score_understanding/reviews/clair_de_lune_27_28/
artifacts/score_understanding/reviews/clair_de_lune_31_32/
artifacts/score_understanding/reviews/clair_de_lune_58_62/
artifacts/score_understanding/semantic_breakdown/clair_de_lune_current/
```

Manifest/default span list: `scripts/clair_de_lune_review_manifest.json` and `CLAIR_DE_LUNE_REVIEW_SPANS` in `scripts/review_score_understanding.py`.

Use [`docs/current_practice_chunking.md`](current_practice_chunking.md) to
distinguish these current artifacts from older learning-support demo outputs.

## Setup

From the repository root:

```bash
conda env create -f ./environment.yml
conda run -n gradus python -m pip install -e '.[dev]'
conda run -n gradus python -m pytest -q
```

The explicit editable install also repairs an environment left over from the
repository move. Existing environments need only the last two commands.
For external replication tools, initialize the pinned submodules with
`git submodule update --init --recursive`. The overview itself needs neither
the external corpora nor the research harness.

## Analyze a piece

```bash
conda run -n gradus gradus analyze piece.mxl --out-dir analysis
```

The command prints a readable overview and writes:

- `analysis.json`: canonical extraction and versioned overview;
- `analysis.md`: factor summaries, sections, factor peaks, and diagnostics;
- `analysis.html`: standalone timeline with raw values available on hover;
- `analysis.csv`: factor tracks and exact score locations.

Supported inputs: `.musicxml`, `.xml`, and `.mxl`.

The learner-facing dashboard uses one printed measure per sample with stride
one. Measure-local counts exclude contextual notes; movement features may use
the immediate preceding attack within two beats to describe the transition
into the measure. Scores with a single or constant window still show raw
demands but have no distinct local peak. The five reviewed overview factors cover onset density, pitch
transitions, simultaneous spans, hand timing mismatch, and accidentals.
All existing raw descriptors remain in the extraction output. A selectable
measure audit with explicit boundary attribution is documented in
[measure_audit.md](measure_audit.md). Wider overlapping windows remain
available as comparison views.

The main Gradus vocabulary is the 9-aspect difficulty taxonomy documented in
[difficulty_aspect_taxonomy.md](difficulty_aspect_taxonomy.md). The default
analysis now emits `difficulty_aspects.v1` first, followed by the smaller
`difficulty_overview.v1` compatibility slice used for timeline exports and
older demo reports.

```bash
gradus analyze piece.mxl --format json
gradus analyze piece.mxl --hand right --window-size 1
gradus analyze piece.mxl --window beat --window-size 4 --stride 1
gradus analyze-batch scores/ --out-dir analyses/ --write-csv
gradus extract piece.mxl
gradus analyze piece.mxl --profile scoreanalyzer_reference --format json
gradus analyze piece.mxl --profile difficulty_aspects --format json
gradus analyze piece.mxl --gradus --format json
gradus analyze piece.mxl --explain-events --format json  # post-process flagged passages into difficulty events
```

Beat units are quarter notes. Regions use exact rational half-open intervals.
Explicit `--profile` choices replace the default; repeat the flag to compare
profiles. Batch runs continue after individual input failures and return a
nonzero exit code when any score fails.

## Python API

```python
from gradus import analyze_score, extract_score
from gradus.difficulty_analysis.overview import OverviewOptions

result = analyze_score("piece.mxl", overview_options=OverviewOptions(window_size=2))
payload = result.to_json_payload()
```

`extract_score` retains the existing direct descriptor contract.
`analyze_score` now defaults to `difficulty_aspects` only. The six
front-facing graph dimensions in `front_graph_taxonomy` drive the visible graph;
the nine aspects are descriptive backend groupings. Request
`profile_ids=("difficulty_overview",)` only for the deprecated/legacy 5-factor
overview, or `profile_ids=("scoreanalyzer_reference",)` to reproduce the legacy
analysis.
`AnalysisResult.to_gradus_payload()` builds the opt-in
`gradus.practice_payload.v1` payload for practice cards, hotspots, routines,
feedback-derived recommendations, and learner-visible demand labels.
`analyze_score(..., explain_events=True)` adds `difficulty_events.v1` that
subdivides already-flagged passages into overlapping playable events with
metric evidence, optional note evidence, confidence, and explicit uncertainty
without changing difficulty scores.

## Interpretation

Ranks describe the selected within-piece profile. They are not calibrated
difficulty grades or estimates for an individual learner. Raw units,
normalization, window settings, support windows, source event IDs, and caveats
remain available in JSON. Section contributions refer to a named representative
window; region event IDs identify inputs, not a semantic diagnosis.

The overview uses exact attack selection. Incoming sustains and transitions
across a window start are not counted as new attacks. Hand inference remains
conservative and staff-based. See [difficulty_model.md](difficulty_model.md)
for the complete method and limitations.

Gradus practice output should use musically precise, student-visible language:
not plain-language simplification, but also not teacher-only framing. The
canonical conceptual vocabulary is the 9-aspect taxonomy; any practice-demand
labels should map back to those aspects and preserve limitations/provenance.

## Architecture and research lanes

- [Architecture](../architecture.md): module ownership and dependency direction.
- [Factor registry](feature_registry.md): selected factors and retained descriptors.
- [Difficulty aspect taxonomy](difficulty_aspect_taxonomy.md): canonical
  9-aspect framework and validation boundaries.
- [Research lanes](analysis_lanes.md): Yan reconstruction, datasets, OMR,
  Difficulty Dynamics experiments, matrix evaluation, and legacy parity.
- [Dataset adapter cleanup task plan](dataset_adapters_cleanup_task_plan.md):
  focused cleanup tasks after the external dataset adapter implementation.
- [Consolidation record](consolidation.md): preservation map and migration evidence.
- [Evaluation](evaluation.md): automated checks and remaining expert review.
- [Roadmap](roadmap.md): current follow-up work.
- [PracticeChunks](practice_chunks.md): hierarchical grouping model for score understanding and practice (traits, hierarchy, fallback grouping, notation markings).
- [Consolidation task list — 2026-09-05](Task_list_2026-09-05_difficulty_analysis_consolidation.md): detailed implementation handoff and acceptance checks.
- [Legacy workflows](legacy_workflows.md): preserved historical commands.

Runtime code lives in `src/gradus/`. Configured experiments and
dataset loops live in `experiments/`; thin wrappers stay in `scripts/`.
Generated research evidence stays in `artifacts/`. Corpus manifests and
labels stay in `data/evaluation/`.

Difficulty Dynamics now consumes the promoted runtime engine. Its old imports
remain compatibility wrappers; its experimental defaults retain the legacy
whole-overlapping-measure selection policy, recorded in its metadata.
Prediction, clustering, Yan, dataset and OMR workflows remain research lanes.
