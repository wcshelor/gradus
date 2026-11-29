# Clair de lune measure-by-measure difficulty review

The working review table is
`artifacts/runs/clair_de_lune_difficulty_by_measure.csv`. Regenerate it with
`PYTHONPATH=src:. python scripts/generate_clair_de_lune_measure_review.py`.

## What the table represents

- One row is one printed measure.
- `overall_normalized` and every `*_normalized` column are scaled within this
  piece to support comparison between measures. They are not absolute claims
  about difficulty or learner performance.
- Each `*_raw` value is the current aggregate for that user-facing aspect.
  It is still a constructed score, not a physical unit.
- Each `*_top_signals` cell lists up to three underlying features contributing
  most strongly to that aspect for the measure. These are the first place to
  inspect when an aggregate looks musically implausible.
- Counts and rates use attacks beginning in the printed measure. Immediate
  boundary transitions may use the preceding attack as context and are
  attributed to the arrival measure. Context does not add attacks to the row.

## Review record

Keep three layers distinct:

1. **Observation:** what Camp hears, sees, or experiences in the score and what
   looks surprising in the values.
2. **Finding:** a reproducible mismatch or supported relationship, tied to
   exact measures, aspect columns, and feature signals.
3. **Action:** a bounded experiment, definition change, validation task, or
   implementation proposal. Track accepted work in Beads rather than turning
   this document into a task list.

For each reviewed measure, use the CSV's blank columns:

- `camp_observation`: concrete musical or pianistic judgment.
- `expected_higher_lower_or_same`: direction relative to the current value or
  a named comparison measure.
- `suspected_reason`: optional hypothesis; preserve uncertainty.
- `review_status`: `unreviewed`, `reviewed`, or `needs_comparison`.

Do not infer fingering or exact physical motion from notation alone. A review
may identify a fingering-sensitive passage, but learner fingering remains a
separate evidence source.

## Synthesis protocol

When feedback accumulates, synthesize it across measures by aspect and by
failure mode: missing evidence, misleading proxy, aggregation/normalization,
boundary attribution, score parsing, or construct-definition disagreement.
Promote a claim to a finding only when the score evidence and current feature
trace can be reproduced. Compare proposed formula changes against unaffected
control measures and, before architectural adoption, against additional pieces
or external difficulty labels.
