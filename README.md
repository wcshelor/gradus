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

Gradus requires Python 3.12+. The canonical environment is defined by
`environment.yml` (Python 3.12) plus the `dev` extras in `pyproject.toml`:

```bash
conda env create -f environment.yml
conda run -n gradus python -m pip install -e '.[dev]'
conda run -n gradus python -m pytest -q
```

An existing Python 3.12+ environment can instead run `python -m pip install -e
'.[dev]'`. A repository-local `.venv` (git-ignored) is also acceptable when it
contains the full `dev` extras. The installed package and command are both
`gradus`; reinstall after migrating an old editable installation. Do not
uninstall old environments merely to inspect this checkout. Initialize optional
references with `git submodule update --init --recursive` after recording the
moved gitlinks.

Verify the environment before running the suite:

```bash
python -m pytest --version   # pytest 8+
python -c "import partitura, yaml, sklearn, pandas, matplotlib, verovio; print('deps ok')"
```

The canonical complete test command, run from the repository root with no
exclusions, is:

```bash
python -m pytest -q
```

(`pytest.ini` sets `testpaths = tests` with `pythonpath = src .`, excludes
`archive`, `external`, `.local` and `artifacts`, and directs pytest scratch
files to `artifacts/_scratch/pytest`.) The expected baseline includes 10
intentional skips; each requires an optional local resource that is not part
of a fresh checkout (restricted corpus roots via
`GRADUS_OKTAV_ROOT`/`GRADUS_CIPI_ROOT` or `.local/datasets.toml`, the optional
Alla Turca corpus, or a ScoreAnalyzer reference fixture). The related
ScoreAnalyzer integration also requires the `php` executable when that corpus
is present. No `--deselect`, `--ignore`, `-k` filtering, or other exclusion is
part of the normal workflow.

Task Box verification (`.taskbox/project-policy.json`, tracked in Git) runs
the same full suite with the repository `.venv` executable. That absolute
`.venv` path is machine-local: on a machine without
`/Users/campshelor/repos/gradus/.venv`, recreate an equivalent Python 3.12+
environment with the `dev` extras (commands above) and point the policy check
at its interpreter. The policy declares `verification_scope.scope` as `full`
and uses the full, unfiltered test command.

```bash
gradus analyze data/scores/reference/debussy_clair-de-lune.musicxml --out-dir artifacts/runs/analysis
python scripts/review_score_understanding.py --all-clair
```

## Assistant demo (local)

Run from the repository root:

```bash
python scripts/demo.py
```

The main demo is the polished, user-facing experience. For lightweight internal
experiments with the analysis and musical-object system, run the simpler
development test bench:

```bash
python scripts/demo_dev.py
```

The development test bench opens Clair de lune by default and uses port 8766 so
it can run alongside the main demo. Choose another catalog piece with
`--piece PIECE_ID`.

The command prints a usable URL, default `http://127.0.0.1:8765`, and opens it
in Brave Browser after the server is ready. Stop the server with Ctrl+C. Use
`--no-open` to suppress browser launch, `--port 8766` for a different port, or
`--port 0` for an OS-assigned port. The equivalent option on the general demo entry point is
`PYTHONPATH=src:. python scripts/assistant_demo.py --server --port 8765`. Both
demo scripts automatically restart under the repository `.venv/bin/python` if
the launching interpreter cannot parse MusicXML (for example a broken `expat`
or missing `partitura`); you can also invoke that interpreter directly. If the requested port is already occupied, the second copy does
not terminate anything: it reports the existing Gradus URL when the listener is
this demo, otherwise it reports the address/port and safe next steps.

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
