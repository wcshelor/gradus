# Gradus

Gradus is the working repository for the master's thesis **AI-Assisted Learning
of Piano Pieces: A Pedagogically Grounded Approach**. It combines reusable score
software, research experiments, evidence, literature, and thesis work.

## Start here

- [Repository map and ownership](docs/repository_structure.md)
- [Architecture](docs/architecture.md)
- [Current score understanding](docs/analysis/current_practice_chunking.md)
- [Research experiments](experiments/README.md)
- [Generated evidence](artifacts/README.md)
- [Migration record](docs/repository_migration.md)

## Layout

| Directory | Owns |
| --- | --- |
| `src/gradus/` | Active reusable Python software |
| `tests/` | Unit, integration, regression tests and small fixtures |
| `experiments/` | Research harnesses, configurations and dataset workflows |
| `scripts/` | Repository workflow entry points |
| `data/scores/` | Reference scores with provenance |
| `data/evaluation/` | Corpus manifests, labels and evaluation inputs |
| `artifacts/` | Generated reviews, analyses and experiment evidence |
| `docs/` | Architecture, ownership, direction and current documentation |
| `archive/` | Retired applications, legacy builders and historical plans |
| `external/` | Third-party reference code and pinned submodules |
| `literature/` | Source metadata, reading lists, papers and original notes |
| `research/` | Research framing and cross-experiment notes |
| `brainstorm/`, `prompts/`, `thesis/` | Exploratory ideas, prompts and manuscript work |
| `.local/` | Ignored machine configuration and maintenance scratch files |

## Setup and tests

```bash
conda env create -f environment.yml
conda run -n gradus python -m pip install -e '.[dev]'
conda run -n gradus python -m pytest -q
```

An existing Python 3.12+ environment can instead run `python -m pip install -e
'.[dev]'`. The installed package and command are both `gradus`; reinstall after
migrating an old editable installation. Do not uninstall old environments merely
to inspect this checkout. Initialize optional references with
`git submodule update --init --recursive` after recording the moved gitlinks.

```bash
gradus analyze data/scores/reference/debussy_clair-de-lune.musicxml --out-dir artifacts/runs/analysis
python scripts/review_score_understanding.py --all-clair
```

Score understanding lives in `gradus.score_understanding`: events, derived
relationships, MusicalObject occurrences, MusicalPassages and PracticeUnits.
Difficulty analysis remains a distinct capability under `gradus.difficulty_analysis`.
The complete multi-level evidence foundation is planned, not claimed complete.
The public difficulty API and semantic bundle remain explicit entry points.

Project outputs belong inside this repository. Current score reviews are under
`artifacts/score_understanding/reviews/`; ad hoc runs go under ignored
`artifacts/runs/`. See [artifact policy](artifacts/README.md).
Retired learning-support prototypes are preserved in `archive/learning_support/`
and are excluded from default test discovery.
