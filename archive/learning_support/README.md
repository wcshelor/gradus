# Archived learning support

This application is historical. Current ownership is documented in
[the repository map](../../docs/repository_structure.md). Shared score inputs now
live in `data/scores/reference/`; use `src/gradus/score_understanding` for current
MusicalObjects, MusicalPassages and PracticeUnits.

Run this archive explicitly from the repository root:

```bash
python -m pytest -c pytest.archive.ini
```

It is excluded from default active tests. The original application description
and experiment-specific documentation follow as historical context.

# Learning support

This area contains retired exploratory systems that investigated how someone
might learn a piano piece. The old implementation was a bounded, deterministic
research slice: score-derived passage selection, optional learner context, one
semantic observation family, one grounded text aid, a local interaction harness,
and evaluation documentation.

Current semantic-layer and PracticeChunk implementation work lives in
`src/gradus/score_understanding/`, with current
Clair de Lune review artifacts under
`artifacts/score_understanding/reviews/`. See
[`../../docs/analysis/current_practice_chunking.md`](../../docs/analysis/current_practice_chunking.md)
before using any older learning-support material as evidence.

Do not treat `passage_practice/` semantic contracts, work packages, or docs as
active architecture for PracticeChunks. They are preserved for historical
comparison only.

No particular AI mechanism or application architecture is assumed here. Early
work should begin with a clear learning problem, the information available to
the system, the intended user, and a way to judge whether the result is useful
and pedagogically responsible.

Possible questions include:

- What does a learner need help with at a particular moment?
- Which aspects of a score can be inferred reliably, and which require input
  from the learner or a teacher?
- How might a system turn musical observations into something actionable?
- How should assistance change with experience, goals, time, or progress?
- What should remain under the control of the learner or teacher?
- What evidence would show that an intervention helps rather than merely sounds
  convincing?

Experiments should create their own documented subfolder when they become
concrete. Broader ideas still belong in the repository's `brainstorm/` area
until they are promoted into a scoped plan.

## Retired experiments

The repository-wide
[three-area plan](../../docs/Task_list_2026-09-05_flexible_piano_learning_support.md)
is now a historical sequencing record. LS-01 through LS-11 were implemented as
a bounded research slice, but this area no longer defines the active semantic
layer.

Supported planning entry points are a whole-piece request, a user-selected
passage, a question, an optional journal entry, or an analyzer-suggested region.
Hotspot detection is not a gate to assistance. Optional learner context may
include goals, preferences, self-described habits, practice attempts, and exactly
what feels difficult in a section. Reports remain distinct from score facts and
unverified system hypotheses; no live-playing feedback or MIDI/audio capture is
part of this phase.

The implemented slice uses synthetic data and explicit
save/use/correction/deletion behavior. It includes in-memory learner-context
runtime and a deterministic local interaction harness, but no app integration,
real learner data, external model processing, or product persistence.

- `passage_practice/` preserves the documentation-first program for turning
  difficulty hotspots into traceable passage diagnoses and generated practice
  exercises. It also contains LS passage-selection, investigation, observation,
  and text-aid modules from the retired learning-support slice. Do not use it
  to interpret current PracticeChunk behavior.
- `learner_context/` contains minimal request, journal, permission, summary,
  assistance-result, and context-store contracts.
- `interaction/` contains `InteractionSession`, the local deterministic harness
  that composes context, passage selection, observations, and the text aid.
- `first_slice.md` specifies the bounded LS-01 slice: one-hand broken-chord
  help from user-selected or whole-piece entry, journal-only and returning
  scenarios, disagreement handling, abstention, exclusions, and a reviewable
  success rubric.
- `evaluation_ls10.md` is the reproducible technical evaluation of the first
  slice. It explicitly states that pedagogical effectiveness is unproven and
  no real learner data has been used.
- `david_demo_milestone_2026-09-06.md` records the older thin local David
  walkthrough prototype plan. Treat it as presentation/history, not the current
  practice-chunk evidence path.

The existing passage-practice program is preserved as a bounded experiment, not
the complete learning-support architecture. Difficulty component hardening can
proceed alongside independent semantic and interaction design; it is not a
global prerequisite.

Current verified baseline after LS-11: full suite `594 passed, 10 skipped`
with optional local-corpus skips unchanged.
