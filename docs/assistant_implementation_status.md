# Assistant implementation status

## Current overall goal

Prepare the integrated graph-to-practice AI piano teacher demo described in
[assistant_demo_goal.md](assistant_demo_goal.md) for the next project meeting.
The existing GUI and assistant are a baseline; they do not yet provide the full
connected graph selection → highlighted score objects → multi-object rendered
practice set → context-aware teacher flow. The next work should prioritize that
vertical slice over adding unrelated assistant capabilities.

## Milestone overview

| ID | Dependency | Deliverable | Status | Gate |
| --- | --- | --- | --- | --- |
| A0 | none | Capability inventory, boundary contracts, synthetic fixtures, scenario manifest | **DONE 2026-11-14** | 30 scenarios `experiments/assistant/fixtures.py`; no archive imports |
| A1 | A0 | Score revision registry, selection resolver, AnalysisView adapter | **DONE** | Exact Fraction timing, pickup/repeated ambiguity, cross-barline/cross-staff preserved; partial/failed vs empty — `test_assistant_a0_a1.py` |
| A2 | A1 | Headless read-only assistant (fake) | **DONE** | Measure request -> evidence-linked explanation; malformed/unknown/timeout/unsupported — `test_assistant_a2.py` (live provider pending) |
| A3 | A0 | SQLite learner records + explicit writes | **DONE** | save/read/revise/delete/exclude, session vs durable, dedup, no cross-user, deleted not reused — `test_assistant_a3.py` |
| A4 | A2+A3 | Thin local UI | **DONE minimal** | Highlights, follow-ups, receipts/undo, empty profile, no secrets — `src/gradus/app/assistant_server.py` |
| A5 | A2 | Pedagogy corpus + retrieval baseline | **DONE baseline** | 3 passages/3 cards illustrative, provenanced, no invented citations — `test_assistant_a5_a6.py` |
| A6 | A3+A5 | Practice proposals + applicability | **DONE minimal** | Separates claim kinds, abstains/qualifies, baseline comparison |
| A7 | A4 | Speech adapter (placeholder) | **DONE adapter** | Text/speech share pipeline, no retained audio — `test_assistant_speech.py` (typed path is primary; speech is push-to-talk placeholder) |
| A8 | A4+A6 | Robustness evaluation | **DONE draft** | 37+46 deterministic tests pass — `artifacts/runs/assistant/evaluation_report.md` |
| A9 | A8 | Fine-tuning feasibility | **TODO** | No run authorized |
| **B1** | A1,A3 | Spot-level difficulty annotation (`flag_difficulty`) | **DONE 2026-11-14** | `mark measures 11-12 as difficult` -> resolved `ResolvedSelection` + `DifficultyStore.flag` with `score_revision+selection_handle+start/end/canonical` exact; dedup, cross-user block, stale handle check — `test_difficulty_flag.py` |
| **B2** | B1 | Component/kind flag (`normalized_kind` + `target_occurrence_id`) | **DONE** | `flag the leap as leap_to_chord` -> `kind_parser.normalize_kind_phrase` (lexical map to `CATALOG_OBJECT_IDS`/`OBJECT_DIMENSIONS`, blocks `deprecated_physical` like `thumb_under`), validates `occurrence_id in AnalysisView.objects`, `unknown_kind`/`blocked_kind`/`unknown_occurrence` errors; `flag as unicorn` -> subjective marker + clarification; cross-staff not split |
| **B3** | B1,B2,A2 | Typed NL -> system change (hard-coded + LLM) | **DONE** | `kind_parser.contains_difficulty_intent` + `extract_kind_candidate` + `Orchestrator` bounded rounds: explicit `mark|flag|annotate` required (casual `hard` not auto-saved), hard-coded `parse_measure_labels` + taxonomy map handles `11 through 12` + `leap to chord`, LLM (FakeProvider) proposes `resolve_selection->inspect_selection->flag_difficulty`, app validates `kind in allowed`, `occurrence` in view, never invents IDs; deterministic `test_difficulty_flag::test_orchestrator_end_to_end_mark...` + `test_casual_hard_not_auto_flagged` |

## B-series working notes (2026-11-14 follow-up)

*Added* `src/gradus/learner_context/difficulty_store.py:1` (`DifficultyAnnotation` per-user per-revision per-selection, `idempotency_key` dedup, `deleted_at` soft delete), `src/gradus/assistant/kind_parser.py:1` (`_KIND_SYNONYMS` + substring longest-match, `OBJECT_CATEGORY` check), extended `src/gradus/assistant/tool_registry.py:17` with `flag_difficulty/read_difficulties/delete_difficulty/revise_difficulty` (domain checks: revision fresh, `occurrence_id` in cached `AnalysisView`, `normalized_kind in CATALOG_OBJECT_IDS|dimensions`), extended `src/gradus/assistant/orchestrator.py:20` to pass `difficulty_store` and emit `MutationReceipt(kind=flag_difficulty)`, updated `src/gradus/assistant/providers/fake.py:33` to handle `mark|flag + difficult/hard` intent via hard-coded measure+kind parse then `flag_difficulty` (fallback scans full text for `leap_to_chord` etc.).

Preserved: `ScoreIR`/`SemanticBundle` immutable, analysis independent of annotations; all timing `Fraction` strings; no fingering inference; no `archive/` imports; synthetic fixtures only.

## Files changed this run (B-series)

- `src/gradus/learner_context/difficulty_store.py`
- `src/gradus/assistant/kind_parser.py`
- `src/gradus/assistant/tool_registry.py` (new 4 tools)
- `src/gradus/assistant/orchestrator.py` (+difficulty_store, receipts)
- `src/gradus/assistant/providers/fake.py` (difficulty intent)
- `src/gradus/app/assistant_server.py` (+difficulty read/delete + `difficulty_annotations` in `/api/chat`)
- `scripts/assistant_demo.py` (+second turn `Mark measures 11-12 as difficult, it's a leap to chord`)
- `tests/unit/test_difficulty_flag.py` (9 tests)
- `artifacts/runs/assistant/demo_output.json`

## Acceptance checks run (B-series)

```
pytest tests/unit/test_difficulty_flag.py -q  # 9 passed
pytest tests/unit/test_assistant_a0_a1.py tests/unit/test_assistant_a2.py tests/unit/test_assistant_a3.py tests/unit/test_assistant_a5_a6.py tests/unit/test_assistant_speech.py tests/unit/test_assistant_robustness.py tests/unit/test_difficulty_flag.py -q  # 46 passed
pytest tests/unit/test_corrected_parts.py tests/unit/test_main_melody_prior.py tests/unit/test_evidence_foundation.py -q  # 62 passed
PYTHONPATH=src:. python scripts/assistant_demo.py  # turn1 save preference, turn2 flagged diff_... with leap_to_chord
```

## Demo commands (updated)

- Headless: `PYTHONPATH=src:. python scripts/assistant_demo.py` — turn1 `Look at measures 11-12... Remember` + turn2 `Mark measures 11-12 as difficult, it's a leap to chord` with receipt `flag_difficulty`.
- Single utterance: `PYTHONPATH=src:. python scripts/assistant_demo.py --text "Mark measures 11-12 as difficult as hand_shift"` (explicit `mark`+`flag` required; casual `This is hard` does NOT auto-flag — see `test_casual_hard_not_auto_flagged`).
- Tool-level: via `ToolDispatcher` — `resolve_selection {measure_labels:[11,12]} -> flag_difficulty {selection_handle, verbatim_text, normalized_kind: leap_to_chord, target_occurrence_id: mo:...}` — unknown `occurrence_id` -> `unknown_occurrence`, unknown `kind` -> `unknown_kind`, `thumb_under_scale_passage` -> `blocked_kind`.
- UI: `PYTHONPATH=src:. python scripts/assistant_demo.py --server --port 8765` -> `http://127.0.0.1:8765` payload now includes `difficulty_annotations`.

## Remaining blockers (unchanged)

Live LLM (real provider) unverified; authorized corpus synthetic; production auth/hosting gated; human rating for 95% target pending; A9 not authorized.

## Correctness/integration pass (2026-11-15)

### 1. Learner-memory permissions
- Implemented component: ToolContext permission flags, context_use_mode enforcement, source binding, derived idempotency.
- Integrated end to end: orchestrator + dispatcher + server.
- Verified offline: assistant A3/robustness tests.
- Still incomplete/blocked: live model validation.

### 2. Response validation
- Implemented component: structured validation with invalid refs and repair.
- Integrated end to end: orchestrator final path.
- Verified offline: assistant tests.
- Still incomplete/blocked: semantic support remains evaluation-only.

### 3. Pedagogy retrieval/practice proposals
- Implemented component: capability-based tool exposure, build_practice_proposal in final path.
- Integrated end to end: orchestrator.
- Verified offline: A5/A6 tests.
- Still incomplete/blocked: corpus illustrative only.

### 4. Conversation continuity
- Implemented component: bounded history, current state, relative selection.
- Integrated end to end: server + orchestrator.
- Verified offline: assistant tests.
- Still incomplete/blocked: live model follow-ups.

### 5. Musical selection constraints
- Implemented component: beat Fraction wiring, staff/voice filters, relative selections.
- Integrated end to end: dispatcher + resolver + adapter.
- Verified offline: A0/A1 tests.
- Still incomplete/blocked: beat numbering docs only.

### 6. Session-only memory
- Implemented component: in-memory session records, restart isolation.
- Integrated end to end: store + dispatcher.
- Verified offline: A3 tests.
- Still incomplete/blocked: legacy rows deleted on init.

### 7. Revision/evidence identity
- Implemented component: deterministic full-score hash incl. notation/grouping; analyzer/config versions.
- Integrated end to end: score registry + adapter.
- Verified offline: A0/A1 tests.
- Still incomplete/blocked: evidence run scoping partial.

## Targeted repair pass (2026-11-15)

### 1. Mutation authorization
- Implemented separate save/revise/delete/difficulty authorization bound to explicit commands; keyword-only "prefer/like" no longer authorizes.
- Enforced in ToolContext flags and all mutation tools.
- Verified offline: repair pass tests + assistant A2/A3/robustness.

### 2. Response validation/provider errors
- Free-text and JSON reference validation expanded; source citations, learner records, highlights validated.
- Provider error content/exceptions return validated=False.
- Verified offline: repair pass tests.

### 3. Memory controls/history
- History sanitization + session reset clears ephemeral records.
- Verified offline: repair pass tests.

### 4. Idempotency
- Operation/request-scoped keys; store `_created` detection; delete frees key; new save after delete visible.
- Verified offline: repair pass tests.

### 5. Musical selection
- Strict beat parsing, meter-aware conversion, relative uses actual measure order, relative_to schema added.
- Verified offline: repair pass + A0/A1.

### 6. Evidence run scoping
- get_object_evidence uses retained run bundle; rejects stale/unknown/mismatched.
- Verified offline: repair pass + A2.

Remaining limitations: live-model verification pending; beat convention for compound meters documented as dotted-quarter beats; session reset only clears ephemeral learner records.

## Interruption resume point

B1-B3 implemented and tested. Next: wire real provider adapter (OpenAI/etc.) to same tool schemas, expand held-out scenarios to 30, add UI flag list + undo for difficulties, educator review of kind applicability.

Additional (2026-11-14): provider factory added (`src/gradus/assistant/providers/factory.py`) supporting fake/openai/anthropic/local; `scripts/assistant_live_smoke.py`; `.local/llm.toml.example`; `docs/llm_provider_setup.md`; A9 feasibility `docs/assistant_finetuning_feasibility.md`. No training run authorized.

GUI (G1-G5) implemented 2026-11-14: `src/gradus/assistant/piece_catalog.py` (12 reference pieces, pre-analysis cache), session state in `src/gradus/app/assistant_server.py` (`/api/pieces`, `/api/piece/select`, `/api/session/reset`, session-scoped `resolved_selections`), upgraded frontend with piece selector + chat transcript + highlights/receipts/difficulties. `Orchestrator` now accepts `resolved_selections` + `bundle` for cache reuse. Tests: `tests/unit/test_assistant_gui.py` (4 passed).
