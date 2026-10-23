# Archive

This is preserved historical work, excluded from default test discovery. It is
not the specification of current Gradus behavior.

- `learning_support/`: retired passage-practice, learner-context, interaction
  and David web-demo implementations, their tests, plans and generated evidence.
- `legacy_runtime/`: retired mixed PracticeChunk builder; active historical
  payload deserialization remains in `gradus.score_understanding.models`.
- `scripts/`: former ScoreAnalyzer command wrappers.
- `plans/`: earlier extractor plans.
- `tests/`, `migration_remnants/`: retired probes and layout remnants.

Original generated evidence is preserved, including original path metadata.
It may reference historical locations; regenerate a new run rather than rewriting
scientific provenance. Shared reference score inputs now live in
`data/scores/reference/`, with their original provenance README retained.
See [migration record](../docs/repository_migration.md) for historical locations.

To explicitly run the archived application suite, use the archived pytest
configuration described in `learning_support/README.md`. Archive maintenance may
be needed as active APIs evolve; its results are separate from the active suite.
