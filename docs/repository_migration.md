# Repository organization migration — 2026-10-19

## Purpose

The former difficulty subproject had become the active Gradus system. This
migration moves working files without discarding pre-existing edits or evidence.
It changes organization, imports and workflow paths, not musical definitions or
serialized schema versions. No commit is created automatically.

| Previous location/name | Current location/name |
| --- | --- |
| `research/piano_difficulty/src/piano_difficulty` | `src/gradus` |
| `piano_difficulty.semantic_tokens` | `gradus.score_understanding` |
| `research/piano_difficulty/tests` | `tests` |
| `tests/harness`, `tests.harness` | `experiments`, `experiments` |
| `tests/scripts`, `tests.scripts` | `scripts`, `scripts` |
| large practice review generator | `experiments/score_understanding/review.py`, thin `scripts/review_score_understanding.py` entry point |
| `research/piano_difficulty/tests/artifacts` | `artifacts` |
| `practice_chunk_review` artifact area | `artifacts/score_understanding/reviews` |
| `semantic_breakdown` artifact area | `artifacts/score_understanding/semantic_breakdown` |
| `research/piano_difficulty/evaluation_scores` | `data/evaluation` |
| `research/piano_difficulty/music` | `data/scores` |
| David demo `data/source_scores` | `data/scores/reference` (provenance retained) |
| `research/piano_difficulty/docs` | `docs/analysis` |
| `research/piano_difficulty/external` | `external` |
| `research/learning_support` | `archive/learning_support` |
| runtime `comparison` | `experiments/scoreanalyzer/comparison` |
| runtime PracticeChunk builder | `archive/legacy_runtime/practice_chunks.py` |
| old top-level parity wrappers | `archive/scripts` |
| installed package/command `piano-difficulty` | `gradus` |

## Updating a checkout

Reinstall the editable package using `python -m pip install -e '.[dev]'` from the
root. Existing conda environments may remain named `piano-difficulty`; new setup
uses `environment.yml` with the name `gradus`. No environment is renamed or deleted
automatically. Shell commands, imports, experiment configurations and current docs
use the new names. There is no duplicate forwarding runtime package.

Existing generated research artifacts retain original path/provenance fields.
Regenerated reference reviews use current paths. Archived reports are historical,
not evidence of current defaults. Machine corpus configuration moves to
`.local/datasets.toml`; original incidental metadata is preserved under ignored
`.local/reorganization/previous_subproject/`.

Active tests run with `python -m pytest`. The root pytest configuration excludes
archived applications; their explicit configuration lives under
`pytest.archive.ini`. Pytest scratch is repository-local.
Git submodule paths must move with `.gitmodules`; pinned commits and local
submodule edits must be preserved. Existing tracked evidence is retained rather
than mass-untracked during this structural change.

## Remaining work

- Implement the full multi-resolution evidence index as a separately verified change.
- Further subdivide the review harness and large inspection modules in focused follow-ups.
- Review artifact retention scientifically before deleting historical exports.
- Resolve the previously known Clair de Lune chordal-promotion assertion separately;
  do not weaken it as part of migration.

## Verification record

- Active suite after relocation: 368 passed, 10 skipped, three known failures.
- Both ScoreAnalyzer snapshot failures reproduce against the committed code
  extracted into an isolated repository-local baseline; their feature snapshots
  already predate hand-shape descriptor output. No snapshots were weakened.
- The Clair de Lune chordal-promotion expectation remains the previously recorded
  failure. Its source now resolves deterministically to the reference score.
- Gradus wheel builds with runtime only; no tests, experiments or archive code
  is bundled. CLI help and experiment runner help resolve the new imports.
- Both pinned submodules resolve at their original commits. Their path moves and
  `.gitmodules` updates are staged by `git mv`; other pre-existing edits remain
  uncommitted. No commit was made.
- All five Clair de Lune reference reviews were regenerated under
  `artifacts/score_understanding/reviews/` with native records and resolving
  MusicXML links. Old research evidence elsewhere retains original provenance.
- Markdown local links are audited after relocation. New layout tests cover
  ownership, package metadata, schema compatibility, artifact destinations and
  command execution from another working directory.

Detailed local test/build logs are under ignored `artifacts/_scratch/`; maintenance
move records and the isolated baseline are under ignored `.local/reorganization/`.
These are local verification aids, not accepted research results.

The archived application suite passes all 666 tests using `pytest.archive.ini`.
Its tests are explicitly separated from the active suite; archived source remains
maintainable without becoming an implicit dependency of current development.
