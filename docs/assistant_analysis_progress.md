# Piece-analysis progress contract

This document records the non-LLM progress contract used by the local assistant
demo. It covers the **Analyze** action only; chat/LLM request progress is a
separate stream and is unchanged.

## Flow

1. `POST /api/piece/select` only loads the score for its identity and metadata.
   It does **not** build a semantic bundle or difficulty payload.
2. `POST /api/analysis/stream` runs one reusable analysis job
   (`gradus.assistant.analysis_runner.run_piece_analysis`) and streams its real
   pipeline milestones as newline-delimited JSON.
3. `POST /api/analysis` remains the synchronous JSON form of the same job for
   compatibility. Its response includes `analysis_progress` milestones.

One request owns one `analysis_run_id`. That identifier appears on every
progress milestone and on the dashboard payload's `analysis_run_id`.

## Event shapes

Streamed lines use one of three types:

```json
{"type": "analysis_progress", "progress": { ... }}
{"type": "result", "data": { ...dashboard payload... }}
{"type": "error", "analysis_run_id": "...", "error": "...", "progress": 0.30}
```

A progress event contains:

| Field | Meaning |
| --- | --- |
| `run_id` / `analysis_run_id` | Stable identifier of this analysis attempt. |
| `stage` | Named pipeline boundary from the table below. |
| `stage_index`, `stage_count`, `stages` | Explicit ordering of stages. |
| `status` | `active`, `completed`, `cached`, or `failed`. |
| `progress` | Normalized 0–1 percentage. |
| `message` | Human-readable label for the current stage. |
| `cached` | True when the stage reused existing work. |
| `error` | Failure detail, present only for `failed`. |

## Stages and boundaries

| Index | Stage | Boundary | Real work |
| --- | --- | --- | --- |
| 0 | `loading_score` | 0.00 | MusicXML/MXL document read. |
| 1 | `normalizing_score` | 0.00 | `build_score_ir` and score revision registration. |
| 2 | `score_understanding` | 0.70 | `build_semantic_bundle` (MusicalObject occurrences). |
| 3 | `difficulty_calculation` | 0.85 | Canonical feature/aspect/graph computation. |
| 4 | `dashboard_preparation` | 0.95 | Graph samples, hotspots, objects, payload assembly. |
| 5 | `complete` | 1.00 | Dashboard payload fully serialized and ready. |

Loading and normalization normally finish in a fraction of a second, so their
boundaries are both 0.00: they still emit milestones for traceability, but they
do not consume any of the bar's percentage or animation. The bar starts moving
with `score_understanding`, the first stage that represents substantial work.

An `active` event from `emit()` reports the **last completed** boundary, never a
timer-based interpolation. A `completed` or `cached` event advances to that
stage's boundary. The server and the browser both clamp to a monotonic,
non-decreasing value. Only the `complete` stage reaches 1.0, and it is emitted
after the dashboard payload has been prepared.

Long stages can additionally emit `active` **detail** events from
`AnalysisProgressTracker.report_detail()`. Each one represents a named sub-step
that has actually finished (for example one derived-token detector or one
musical-object detector), and its percentage stays within the current stage's
boundary window, at most reaching its end. Details are never time-based, never
go backwards, and
never advance a stage to its boundary; they only make visible the work already
done between boundaries. The `score_understanding` stage reports event-table,
token, gesture, object-detector, component, passage and validation sub-steps.
The `difficulty_calculation` stage reports notation features, score summaries,
aspect grouping, per-region and per-feature difficulty passes, graph and
payload sub-steps.

## Cached and failed work

- If the catalog already holds the normalized score, `loading_score` and
  `normalizing_score` are reported as `cached` instead of recomputing or
  sleeping. The same applies to `score_understanding` when a matching revision
  of the semantic bundle is already cached.
- A failure emits `status: "failed"` at the stage that failed, then an `error`
  stream event. The percentage retains its last real completed boundary and is
  always below 1.0; no `result` event is sent.
- Cached runs use the same contract and still produce one complete dashboard
  payload with the current run ID.

The reusable modules (`analysis_progress.py`, `analysis_runner.py`) contain no
HTTP or browser code; the local server only translates their events into the
stream and the browser renders them as a progress bar plus stage label.
