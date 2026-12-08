# Documentation

Start with [repository structure](repository_structure.md), [architecture](architecture.md),
[project direction](project_direction.md) and [the migration record](repository_migration.md).

The current product target is the [integrated AI piano teacher demo](assistant_demo_goal.md),
intended to be ready for the next project meeting. The [learning-assistant
architecture plan](assistant_architecture_plan.md) records the evidence,
component boundaries and staged implementation approach; see the
[implementation status](assistant_implementation_status.md) for what is already
implemented versus what remains for the demo.
Fingering import, learner-entered assignments, fingering-aware practice
subdivisions, and later recommendation research are scoped separately in the
[fingering support plan](analysis/fingering_support_implementation_plan.md);
they are not part of the current demo acceptance gate.
The proposed practice-track domain and its relationship to musical objects and
optional fingering are described in the
[practice tracks design](analysis/practice_tracks_design.md); no track routes
or recommendation model are implemented by that design.

`analysis/` contains detailed score/difficulty analysis methods, registries,
evaluation and semantic documentation. The current semantic map is
[score understanding](analysis/current_practice_chunking.md); its filename is
retained to preserve existing links. The active taxonomy is MusicalObject,
MusicalPassage and PracticeUnit. Older task lists describe historical sequencing,
not additional active implementations.
