# Repository workflows

Use `scripts._bootstrap` for source-checkout imports. Keep new scripts thin and
put reusable algorithms in `gradus` or experimental logic in `experiments`.
Retained outputs must be inside `artifacts/`; review defaults must be repo-root
anchored and use `data/scores/reference/`, not archived demo inputs.
