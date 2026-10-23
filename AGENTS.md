# Working agreement

Gradus is a thesis repository containing one active Python package plus research
experiments, literature and historical evidence. Follow the user's requested role:
design and review by default; implement when explicitly asked.

## Ownership

- Active reusable software belongs in `src/gradus/`.
- Score understanding belongs in `src/gradus/score_understanding/`. It produces
  MusicalObject occurrences, MusicalPassages and PracticeUnits. PracticeChunk is
  historical; only its payload-reading compatibility remains in active models.
- Difficulty analysis is a capability, not the umbrella project name.
- Experimental harnesses and dataset loops belong in `experiments/`; verification
  belongs in `tests/`; executable repository workflows belong in `scripts/`.
- Generated outputs, including previews and manual review pages, must stay in
  the Gradus repository under `artifacts/`. Use `artifacts/runs/` for ad hoc runs
  and `artifacts/_scratch/` for disposable intermediate and pytest files. Do not
  use system temporary directories for project outputs.
- Reference scores and provenance belong in `data/scores/`; corpus manifests and
  labels belong in `data/evaluation/`. Resolve machine-specific corpus roots via
  `.local/datasets.toml` or `GRADUS_*` configuration. Do not copy entire corpora.
- `archive/` is historical, not architectural authority. Preserve source,
  evidence and provenance there; keep its application suites out of default tests.
- Never modify `external/` reference implementations to make native tests pass.
- Keep current maps consistent in README, scoped AGENTS and docs when ownership
  changes. See `docs/repository_structure.md` and `docs/repository_migration.md`.

## Research and implementation discipline

Preserve exact score timing, event and occurrence identities, uncertainty and
supporting evidence. Objects and selections may overlap and cross barlines.
Do not infer fingerings or exact physical motion. Keep analysis independent of
advice generation. Small explicit experiments precede architectural commitments.
Do not commit restricted scores, credentials or participant-identifiable data.
Keep literature metadata and notes in `literature/`; exploratory ideas are not
accepted requirements. Preserve pre-existing working-tree edits. No unsolicited
commits, uploads or external messages.
