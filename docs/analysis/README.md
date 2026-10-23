# Score-analysis documentation

Current entry points:

- [Current score understanding](current_practice_chunking.md): runtime ownership,
  evidence and reference reviews.
- [Musical passages and practice units](practice_chunks.md): taxonomy, native
  subdivision and compatibility details.
- [Difficulty architecture](architecture.md), [analysis overview](overview.md),
  [research lanes](analysis_lanes.md), and [roadmap](roadmap.md).

The filenames `practice_chunks.md` and `current_practice_chunking.md` are retained
to preserve references; their current sections describe MusicalObjects,
MusicalPassages and PracticeUnits. Sections explicitly labeled historical are not
current requirements. Dated task lists, `tasks.md`, consolidation records and old
working rules preserve research history. Repository-wide ownership is defined in
[the main map](../repository_structure.md), not in those historical instructions.

Runtime is `src/gradus`; experiments are `experiments`; test verification is
`tests`; generated evidence is `artifacts`. No new difficulty-named umbrella
package or duplicate learning-support semantic layer should be introduced.
