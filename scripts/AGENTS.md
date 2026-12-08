# Repository workflows

Use `scripts._bootstrap` for source-checkout imports. Keep new scripts thin and
put reusable algorithms in `gradus` or experimental logic in `experiments`.
Retained outputs must be inside `artifacts/`; review defaults must be repo-root
anchored and use `data/scores/reference/`, not archived demo inputs.

Keep the polished, user-facing assistant demo's public launcher named
`scripts/demo.py`, including during major rewrites. Keep the lightweight
internal analysis test bench named `scripts/demo_dev.py`; it is for quickly
inspecting internals and iterating on behavior, not the primary product UI.
Update documentation and tests if either launcher changes; do not rename these
entry points to versioned or implementation-based filenames.
