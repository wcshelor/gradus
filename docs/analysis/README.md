# Score-analysis documentation

Current entry points:

- [Audit resolution, 2026-11-03](audit_resolution_2026-11-03.md): per-observation fixes, concrete regressions and remaining limits.

- [Musical-part detection policy](semantic_detection_policy.md): implemented
  continuity, role, grouping, arrival and pedal rules, with verification and limits.

- [Semantic review synthesis](semantic_review_synthesis.md): code causes,
  policy/representation gaps and a proposed general direction across examples.

- [Semantic review observations](semantic_review_observations.md): ongoing user
  listening/score feedback and provisional cross-example hypotheses.

- [Object notation remaining implementation work](isolated_object_notation_plan.md):
  active fidelity and verification follow-up after implementation review.

- [Current score understanding](current_practice_chunking.md): runtime ownership,
  evidence and reference reviews.
- [Fingering-aware score support](fingering_support_implementation_plan.md):
  proposed phased plan for MusicXML fingering, learner annotations, movement
  analysis, and fingering-informed practice subdivisions. This is future work,
  not current runtime behavior.
- [Fingering support contract](fingering_contract.md): Phase F0 record shapes,
  hand provenance, stale-revision behavior, and synthetic fixture expectations.
- [Musical passages and practice units](practice_chunks.md): taxonomy, native
  subdivision and compatibility details.
- [MusicalObject notation](object_notation.md):
  current audit report links, full source measures with red object notes, SVG caching
  and verification. Isolated-note review is retired; retained only for diagnostics.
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

- [Presentation series](presentation_groups.md): bounded, expandable review groups; exact children and source-score previews remain inspectable.
