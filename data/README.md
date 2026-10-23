# Data inputs

- `scores/reference/`: the existing curated 12-score reference collection and
  its provenance, relocated from the historical David demo.
- `evaluation/known_levels/`: existing labeled, commit-safe evaluation inputs.
- `evaluation/manifests/`: corpus identity, labels and relative paths.
- `evaluation/ad_hoc/`: ignored local corpus staging; never a generated-output root.

Tiny synthetic test scores remain in `tests/fixtures/`. Do not duplicate large
external corpora. Resolve them through `.local/datasets.toml` or `GRADUS_*` root
configuration. Moving an existing score does not grant new redistribution rights;
retain its source/license notes. Generated evidence belongs in `artifacts/`.
