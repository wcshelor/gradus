# Measure-level difficulty audit

Executable contract: `src/gradus/difficulty_analysis/measure_audit.py`.
Review table: `artifacts/runs/clair_de_lune_measure_audit_20_50.csv` plus
`clair_de_lune_measure_audit_20_50.md` in the same directory.
Regenerate with `scripts/generate_measure_audit.py`.

## Resolution contract

- Primary resolution is one printed measure. Counts and rates use exact attack
  selection (`start <= onset < end`) on the primary interval only.
- Each measure may consult up to two quarter-note beats before and after it for
  transition calculations (leaps, centre shifts). Context never enters counts.
- Cross-boundary leaps/centre shifts are attributed to the arrival measure with
  departure and arrival note IDs, both offsets, the interval, and
  `boundary_transition=True`.
- Sustained notes and ties are listed (`sustained_in`), never counted as new
  attacks. Tie-collapsed durations and exact offsets are preserved. No fingering
  or physical motion is inferred.
- Meter changes, pickup (first measure < 75% of median duration), and score
  start/end truncation are flagged per row. The two-beat radius stays
  quarter-based for comparability.
- Score-understanding links (MusicalObject occurrence IDs, MusicalPassage IDs,
  PracticeUnit IDs) overlap the measure interval. They are inspection-only and
  never enter the numerical score. Objects and selections may cross barlines.

## Defaults

- The visible dashboard uses one printed measure per sample (size 1, step 1).
  Counts and rates use only attacks owned by that measure. Movement features
  may inspect the immediate preceding attack in each hand within two beats and
  attribute the resulting transition to the arrival measure.
- Two- and four-measure overlapping views remain comparison/trend views. They
  are not labelled as if they were isolated-measure scores.
