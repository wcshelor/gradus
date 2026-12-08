# Assistant implementation status

## Current overall goal

Prepare the score-centered Clair de lune demo described in
[assistant_demo_goal.md](assistant_demo_goal.md). The PDF is the main surface;
the difficulty graph is secondary. Current score-first status and dependency
order are tracked under Beads epic `gradus-ad2` and summarized in the
[dashboard implementation plan](assistant_dashboard_implementation_plan.md).

### Score-first demo status (verified 2026-12-01)

| Area | Status | Evidence / remaining work |
| --- | --- | --- |
| MXL/MusicXML PDF rendering and measure geometry | **Complete** | `gradus.output.score_pdf`, CLI `scripts/render_score_pdf.py`, and [renderer contract](analysis/score_pdf_rendering.md). Beads `gradus-ad2.1` closed. |
| Piece list, immediate score open, background analysis | **Complete** | Piece selection opens vector score pages immediately, keeps the matching PDF available, and starts or attaches to analysis. Beads `gradus-ad2.2` closed. |
| Corner progress and interaction readiness | **Complete** | Real progress status; targets activate when analysis and geometry are both ready. Beads `gradus-ad2.3` closed. |
| Clickable measure targets | **Complete** | Horizontal page-aware overlay consumes `gradus.measure_geometry.v1`, selects by canonical identity, spans both staves, and marks flagged passages subtly. Beads `gradus-ad2.4` closed. |
| Horizontal focused practice view and animation | **Complete, live-reviewed** | Measure clicks open an animated, page-independent vector-measure strip with quieter neighboring measures, reduced-motion handling, keyboard close, and X. Source markings are reused from the cached score SVG. Reviewed in Chrome 152 at 1000×700 CSS px (DPR 2) on 2026-12-06. Beads `gradus-ad2.5` closed. |
| Contiguous expansion and range navigation | **Complete, live-reviewed** | Edge plus controls extend the contiguous range; arrows shift the full range without changing its size and disable at piece boundaries. Selected cards now share one fitted height and stay inside the strip for one-, two-, and three-measure ranges, including the m.17–18 page boundary. Beads `gradus-ad2.6` closed. |
| Return to prior score position and annotation preservation | **Complete, live-reviewed** | Closing restores the score viewport's horizontal and vertical offsets and never rebuilds the engraving. No learner-annotation store exists in this view yet, so annotation persistence is not exercised. Automated round-trip and layout tests live in `tests/unit/test_assistant_practice_focus.py`. Beads `gradus-ad2.7` closed. |
| Difficult-passage end-to-end walkthrough | **Complete, live-reviewed** | Performed 2026-12-06 against the main-checkout demo (Chrome 152, 1000×700 CSS px, DPR 2). Verified library open, vector pages, analysis readiness, m.5/m.11 focus and cropping, mm.27–28 expansion, mm.17–18 page boundary, range shifts, m.1/m.72 endpoint disabling, Escape close, scroll restoration, and the flagged cue. Beads `gradus-ad2.8` closed. |

The focused local host run on 2026-12-06 reported **835 passed, 5 skipped, 1
failed**. The single failure is the pre-existing, unrelated
`test_difficulty_overview.py::test_known_density_and_leap_peak_with_source_evidence`
assertion about candidate-section bounds. The score UI tests, including the
ad2.6/ad2.7 layout and restoration regressions, pass. Earlier sandbox socket
errors are avoided by running the demo server on the host. Earlier Beads close
notes record live browser verification for the PDF/progress integration and
measure-target overlay. No commit was made as part of this status update.

The full graph-to-practice AI teacher remains the longer-term product direction.
The older milestones below document reusable foundations; they do not mean the
score-centered practice transition, range controls, or restoration flow already
exist.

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

## Future research queue (after the current demo slice)

Detailed phase gates and the agent handoff prompt are in the
[fingering-aware score support plan](analysis/fingering_support_implementation_plan.md).

- **Fingering-aware score support — explore.** From a selected section, an
  **Enter fingering** action opens a score popup with one active note highlighted.
  Entering a finger displays its number above/below that note and advances to
  the next unassigned note; support correction, skip, undo, and finish. For
  chords, keep all chord tones visible as one onset group but assign each
  notehead individually, stepping through its tones in a predictable order.
  Offer direct 1–5 input and a configurable five-key/controller mapping. A
  standard MIDI piano reports note number and velocity, not which finger played
  the key, so it cannot identify a finger by itself. Preserve imported
  MusicXML/MXL markings and learner edits as separate, note-linked data; bind
  edits to a score revision and learner. Analyze only what explicit assignments
  support (e.g. rapid finger changes, repeated-finger use, crossing candidates,
  and fingered hand crossings). Define an inspectable rule-based baseline before
  considering any difficulty weighting.
- **AI fingering recommendations — research TODO.** Explore optional,
  clearly labeled suggestions that can be accepted, edited, or dismissed in the
  same popup. Keep suggested, accepted, and learner-edited assignments visibly
  distinct; consider the learner's own prior choices only with their control.
  Evaluate suggestions against pianist/teacher judgment before presenting them
  as useful guidance. This is not a current demo deliverable.

### Candidate analyses from explicit fingering

Treat left/right hand assignment as separate note-level input, defaulting from
staff only as a user-correctable suggestion. Current staff-based assignment
cannot represent redistributed or cross-staff playing reliably. Keep each
output linked to the exact notes, fingering source, hand source, and score
revision. Start with measurements and named candidates rather than an opaque
fingering difficulty score:

- **Finger transitions:** per-hand sequences of pitch interval, finger-number
  change, elapsed onset time, duration/overlap, and repeated-finger use. Pair
  these with Gradus's existing pitch-leap measurements to distinguish a large
  pitch leap from a finger change that appears to require repositioning.
- **Crossing candidates:** flag likely thumb-under/over patterns when the
  pitch direction and finger order reverse in a way consistent with crossing.
  Separately flag hands whose explicitly assigned pitch ranges cross or overlap
  in time. Do not equate either pattern with a confirmed physical motion.
- **Chord assignment:** describe which hand and fingers are assigned to each
  chord tone, the pitch span, missing/duplicate finger numbers, and whether the
  assignment changes between nearby chords. Do not label a span uncomfortable
  without learner-specific evidence.
- **Finger-use patterns:** summarize use and rapid transitions involving each
  finger, especially fingers 4 and 5, in context such as repeated notes,
  sustained notes, chord tones, and melodic-object roles. Call this finger
  demand or use, not weakness. A learner report such as “my fourth finger feels
  weak here” is separate evidence that can personalize the explanation.
- **Consistency and substitutions:** compare finger patterns across repeated
  or similar passages; retain alternate fingerings and substitutions as
  alternatives or changes over a held note rather than flattening them into one
  number.

The research literature supports testing this as a real analysis lane: a
Mikrokosmos study found fingering-derived features improved difficulty
classification over a note-only baseline on its dataset, while fingering
estimation work reports meaningful pianist variation and identifies hand
interdependence, phrase context, and the gap between prediction probability and
ergonomic cost as unresolved issues. Treat those findings as motivation for a
Gradus experiment, not proof that a given finger pattern is difficult for this
learner.

### Fingering-informed practice subdivisions

Keep the detected musical object (for example, one arpeggio run) as the parent
musical identity. Fingering and hand assignments can suggest selectable
subsections at meaningful transitions: a large same-hand relocation, a
thumb-pass candidate, a hand crossing, or a clearly different fingering
position/pattern. Do not create a boundary at every finger-number change.

Represent each transition as an evidence-linked anchor between exact note
events, with its reason and confidence. Build learner-specific `PracticeUnit`
selections from those anchors, linked back to the parent occurrence. Let
neighboring units overlap around the transition so the learner can practice
the approach and landing together; a cut exactly between two notes can remove
the movement Gradus is trying to help with. In the GUI, show the parent object
and its proposed subsections, let the learner select, merge, or adjust them,
and keep the source object intact. This uses the existing object-versus-practice
selection distinction rather than turning fingering into a new global object
taxonomy.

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
- UI: `PYTHONPATH=src:. python scripts/assistant_demo.py --server --port 8765` -> prints `http://127.0.0.1:8765`; stop with Ctrl+C. Use `--port 8766` for a different port or `--port 0` for an OS-assigned port. If 8765 is occupied, a second copy reports the existing Gradus URL or explains the conflict without terminating anything.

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

## GUI pass (2026-11-19)

- Graph: hotspot stars rendered on difficulty line at actual window positions; clickable/accessible; auto-select on click.
- Grouping: `src/gradus/pedagogy/hotspot_grouping.py` merges nearby hotspots with configurable gap and hard max span; preserves constituents.
- Notation: `/api/passage/notation` renders complete selected passage; no required render button; auto-render on selection and piece open.
- Practice ideas: `src/gradus/assistant/practice_ideas.py` selects up to 3-5 specific ideas (leaps/arpeggios first), excludes broad labels, stable mapping; color-coded legend; omitted count reported.
- Tests: `tests/unit/test_hotspot_grouping.py` added; existing GUI/notation tests pass.
- Limitations: multi-color SVG post-processing depends on Verovio note ids; manual browser E2E not run in this environment.

## Interruption resume point

B1-B3 implemented and tested. Next: wire real provider adapter (OpenAI/etc.) to same tool schemas, expand held-out scenarios to 30, add UI flag list + undo for difficulties, educator review of kind applicability.

Additional (2026-11-14): provider factory added (`src/gradus/assistant/providers/factory.py`) supporting fake/openai/anthropic/local; `scripts/assistant_live_smoke.py`; `.local/llm.toml.example`; `docs/llm_provider_setup.md`; A9 feasibility `docs/assistant_finetuning_feasibility.md`. No training run authorized.

## Final correctness pass (2026-11-15)

### Exact failures reproduced
1. Mutation authorization was coarse-grained; a malicious provider could substitute another record ID (e.g. delete B when user asked delete A).
2. ToolContext defaulted mutation permissions to True, allowing direct dispatcher writes without an authorized request.
3. Response validation returned validated=True for provider errors, malformed payloads, and fabricated evidence IDs/citations (e.g. fake_event_123, Smith2020p42).
4. History sanitization relied on keyword filtering, allowing learner-memory content to leak when context use was disabled or after deletion/revision.
5. Idempotency derived keys from request+tool only, so distinct mutations in one request collided; model-supplied keys were trusted.
6. Evidence run scoping accepted occurrences merely present in the full bundle, bypassing view boundaries.

### Files changed
- src/gradus/assistant/tool_registry.py (fail-closed defaults, target-bound authorization, idempotency derivation, run scoping, beat validation)
- src/gradus/assistant/orchestrator.py (target-aware authorization, typed provider errors, structured validation, history metadata sanitization, receipts)
- src/gradus/assistant/providers/openai_compat.py, anthropic.py (typed provider-error results)
- src/gradus/app/assistant_server.py (stable request ID retention, persisted analysis run state, session metadata/reset)
- tests/unit/test_assistant_a3.py, test_difficulty_flag.py (explicit authorization grants)
- tests/unit/test_assistant_final_correctness.py (new regression/service-level tests)

### Tests and results
- tests/unit/test_assistant*.py tests/unit/test_difficulty_flag.py: 70 passed
- tests/unit/test_corrected_parts.py test_main_melody_prior.py test_evidence_foundation.py test_piece_analysis_orchestration.py: 77 passed
- tests/unit/test_assistant_final_correctness.py: 8 passed

### Offline versus live-model verification
Offline deterministic tests pass. Live provider adapters were updated to typed error results but not exercised against live endpoints.

### Remaining limitations
- Target resolution for natural-language mutations uses lexical heuristics; ambiguous requests may be denied rather than clarified via UI.
- Analysis run persistence is in-memory per server session.
- Semantic support of claims remains evaluation-only.

GUI (G1-G5) implemented 2026-11-14; Phase 2 dashboard analysis payload implemented 2026-11-18 (`src/gradus/assistant/dashboard_analysis.py`, `/api/analysis`).: `src/gradus/assistant/piece_catalog.py` (12 reference pieces, pre-analysis cache), session state in `src/gradus/app/assistant_server.py` (`/api/pieces`, `/api/piece/select`, `/api/session/reset`, session-scoped `resolved_selections`), upgraded frontend with piece selector + chat transcript + highlights/receipts/difficulties. `Orchestrator` now accepts `resolved_selections` + `bundle` for cache reuse. Tests: `tests/unit/test_assistant_gui.py` (4 passed).

## Fingering Phase F0 (2026-11-22)

- Contract: `docs/analysis/fingering_contract.md` defines printed fingering,
  learner assignment, model proposal, hand provenance, alternate/substitution,
  tied-note, and stale-score-revision records, plus fact/default/proposal/
  interpretation boundaries.
- Fixtures: six self-authored synthetic MusicXML/MXL pairs under
  `tests/fixtures/fingering_*.{musicxml,mxl}` covering simple scale, tie
  substitution, chord individual fingerings, cross-staff, alternate, and
  malformed finger text.
- Verification: `tests/unit/test_fingering_fixtures.py` (5 passed);
  `git diff --check`.
- F0 does not change runtime behavior or parse fingering. Next unblocked
  phase: F1 (MusicXML/MXL source fingering preservation).

## Fingering Phase F1 (2026-11-22)

- Source fingering model: `SourceFingeringIR` + `WrittenNoteIR.source_fingerings`.
- Parsing: namespaced/unnamespaced MusicXML, verbatim text, diagnostics for
  uninterpretable values, alternate/substitution/placement/print-style preserved.
- Tie identity and revision hashing verified.
- Tests: `tests/unit/test_fingering_source_import.py` (8 passed).
- Next unblocked phase: F2 (learner annotation persistence and service boundary).

## Fingering Phase F2 (2026-11-22)

- Store: `src/gradus/learner_context/fingering_store.py` (`FingeringStore` /
  `FingeringAnnotationStore`), separate SQLite tables, not free-text memory.
- Operations: create/update/delete/accept-proposal/undo plus list/get; validation
  against current revision and source note IDs; idempotency and soft delete.
- Tests: `tests/unit/test_fingering_annotations.py` (13 passed).
- Next unblocked phase: F3 (enter-fingering popup).

## Fingering Phase F3 (2026-11-22)

- Service: `src/gradus/fingering/entry.py` (`FingeringEntrySession`,
  `build_fingering_slots`) with keyboard entry, chord ordering, save/reload,
  stale handling.
- Manual browser checklist: `docs/analysis/fingering_f3_browser_checklist.md`.
- Tests: `tests/unit/test_fingering_entry.py` (10 passed).
- Next unblocked phase: F4 (deterministic fingering-aware descriptors and candidates).

## Fingering Phase F4 (2026-11-22)

- Analysis: `src/gradus/fingering/analysis.py` (`analyze_fingering`) with
  transitions, candidates, chord summaries, finger-use, repeated-finger patterns,
  substitutions, explicit empty/partial/unresolved/missing states.
- Tests: `tests/unit/test_fingering_analysis.py` (12 passed).
- Next unblocked phase: F5 (fingering-informed practice subdivisions).

## Fingering Phases F5-F7 (2026-11-22)

- F5 service hardening: event-proximity grouping, parent-constituent-bounded
  subunits, and validated manual event selections. Focused tests cover those
  invariants. Manual state persistence/reload, lifecycle controls, and rendered
  highlighting remain unimplemented; F5 acceptance is partial.
- F6 service hardening: current-revision accepted assignments only, detector
  candidates omitted from teacher facts, and exercise steps linked to event IDs.
  UI feedback and evaluation remain open; F6 acceptance is partial.
- F7 remains recommendation baseline scaffolding, not a validated recommender.
  Annotation protection is scoped to user/piece/revision, and comparisons
  report exact overlap and abstention separately. Dataset, expert evaluation,
  and accept/edit/dismiss UI remain open; training remains unauthorized.
- Service-level code exists for F0-F7, but the end-to-end acceptance gates are
  not all met. See the phase plan for the remaining gaps.

## Demo UI simplification and analysis progress (2026-11-29)

- `src/gradus/app/assistant_server.py`: removed the library's raw measure-label
  line; removed the dashboard's "Notation & Practice Objects", "Clear
  selection", "Load reviewed example", "Hotspot N"/dimension detail, and
  duplicate "Passage selection" section. Start/end measure inputs now sit
  directly under the graph legend. Hotspot clicks and manual entry both call
  `selectPassage()`, which renders notation and optionally scrolls to it.
- `src/gradus/assistant/analysis_progress.py`: ordered stage names, stable run
  ID, monotonic normalized progress, explicit `active`/`completed`/`cached`/
  `failed` statuses.
- `src/gradus/assistant/analysis_runner.py`: real pipeline instrumentation for
  score load, normalization, semantic bundle, difficulty, dashboard assembly,
  and completion. Completion is reported only after the payload is serialized.
- `src/gradus/assistant/piece_catalog.py` and
  `src/gradus/assistant/dashboard_analysis.py`: instrumentation hooks at the
  actual boundaries; no timers or fabricated percentages.
- `/api/piece/select` is selection-only; `/api/analysis/stream` streams
  milestones, and `/api/analysis` keeps the synchronous JSON form. Cached
  stages are labeled as reused; failures emit `failed` plus `error` and never
  reach 100%.
- Contract and stage table: [assistant_analysis_progress.md](assistant_analysis_progress.md).
- Tests: `tests/unit/test_assistant_dashboard_ui.py`,
  `tests/unit/test_assistant_analysis_progress.py`; existing GUI, start-up, and
  piece-library tests preserved.
- Follow-up UX fix: the library/dashboard piece headers now show title and
  composer only (no measure text). Demo entry points use
  `scripts/_bootstrap.ensure_usable_python()` to restart under the repository
  `.venv` when the launching interpreter has broken `expat` or missing
  `partitura`, and analysis errors report an actionable message instead of the
  raw XML-parser failure. Covered by `tests/unit/test_demo_interpreter_guard.py`.
