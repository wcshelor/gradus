# Repository structure and ownership

Gradus has one reusable runtime package. Research topics are not separate installed
applications merely because they started as separate experiments.

## Boundaries

- `src/gradus`: deterministic score processing, reusable models and public APIs.
  `score_understanding` owns musical extraction and practice representations;
  `difficulty_analysis` owns demand profiles. `io` and `normalize` own score facts.
  `evidence` (`src/gradus/evidence/`) is the shared written-vs-logical index and selection layer (depends only on `normalize`, usable by both `score_understanding` and `difficulty_analysis`).
- `tests`: executable verification and small synthetic fixtures. It does not own
  experiment implementations or generated research reports.
- `experiments`: research harnesses and experiment-specific configurations.
  `shared` here means shared experiment infrastructure, not speculative runtime.
- `scripts`: repository command entry points, bootstrapped from any working directory.
- `data`: score inputs, provenance, corpus manifests and labels.
- `artifacts`: generated outputs. Reference evidence can be tracked; `runs` and
  `_scratch` are ignored. Every project output stays inside the checkout.
- `archive`: preserved historical applications and evidence; opt-in verification.
- `external`: third-party repositories/references, including two pinned submodules.
- `docs`: current cross-cutting maps; `docs/analysis` holds detailed analysis methods.
- `research`: research framing and notes; no duplicate active runtime.
- `literature`, `brainstorm`, `prompts`, `thesis`: retain their documented purposes.

## Names and relationships

`MusicalObject` identifies recognizable structure; an occurrence has its own ID.
`MusicalPassage` groups material; `PracticeUnit` selects repeatable material.
Selections may overlap, bridge objects and cross barlines. They are not a strict
single-parent hierarchy. Fingering is not current runtime behavior; its
proposed future import, annotation, analysis, and practice-subdivision lane is
scoped in `docs/analysis/fingering_support_implementation_plan.md`. Exact
physical motion remains outside score-only inference.

The Python import is `gradus`; the installed command is `gradus`. Historical
serialized names such as `piano_difficulty.score_payload` remain for compatibility,
not as current module names. `chunks.json` remains a historical artifact filename.
Avoid introducing new piano-difficulty or PracticeChunk naming for active work.

## Adding work

Add runtime only when a stable reusable responsibility exists. Keep experiments
local until promoted deliberately. Add documentation and verification with an
ownership change; update README and scoped instructions together. Record run
inputs, settings and uncertainty. Do not make advice generation the organizing
principle of musical analysis.
