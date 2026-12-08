# Assistant dashboard implementation plan

**Status:** agent execution plan; implement one phase at a time.  
**Product goal:** [Integrated AI piano teacher demo](assistant_demo_goal.md).  
**Passage review notes:** [Clair de lune passage discussion](assistant_demo_passage_discussion.md).  
**Current component inventory:** [Assistant implementation status](assistant_implementation_status.md).  
**Analysis progress contract:** [Piece-analysis progress](assistant_analysis_progress.md).

This plan turns the demo goal into small, reviewable implementation passes. Each
pass must leave the app runnable, preserve unrelated working-tree changes, and
update this document and the implementation status with what actually shipped.
Do not ask one agent to implement every phase at once.

## Score-centered target flow

```text
Piece library
  -> choose a piece
  -> readable, scrollable PDF opens while analysis runs in the background
  -> corner progress overlay reports real analysis status
  -> after analysis, click a measure spanning both staves
  -> transition to a page-independent horizontal practice view
  -> expand contiguously or shift the selected range
  -> close to return to the same PDF position
```

The score is the main control surface. The graph remains available as a
secondary view. The complete Walkthrough Workshop, layer selection and fingering
entry are future work. Chat should remain contextual, but its final placement in
the score-first flow is not part of the current UI slice.

## Score-centered implementation track (Beads epic `gradus-ad2`)

| Beads task | Deliverable | Current verified state |
| --- | --- | --- |
| `gradus-ad2.1` | Deterministic MXL/MusicXML PDF and canonical measure geometry | **Complete.** Verovio renders the PDF and `gradus.measure_geometry.v1`; see [PDF rendering and geometry](analysis/score_pdf_rendering.md). |
| `gradus-ad2.2` | Piece list opens score immediately; analysis runs in background | **Complete.** Add New Piece remains supported; PDF and analysis errors are visible. |
| `gradus-ad2.3` | Corner progress and readiness gate | **Complete.** Uses real tracker status; measure interaction waits for both analysis and geometry. |
| `gradus-ad2.4` | Both-staff measure targets and flagged cues | **Complete.** Canonical, page-aware placements; subtle hover and restrained difficult-passage cues. |
| `gradus-ad2.5` | Transition to horizontal practice view | **Implemented, pending live review.** Click opens a page-independent horizontal SVG-measure workspace with subdued context measures, animated transition, reduced-motion support and keyboard close. |
| `gradus-ad2.6` | Contiguous expansion and fixed-size range navigation | **Implemented, pending live review.** Plus controls extend either edge; arrows shift the complete range and disable at piece boundaries. |
| `gradus-ad2.7` | Return to source location and preserve annotations | **Implemented, pending live review.** X/Escape closes the overlay and restores the score viewport offsets; engraved source notation stays untouched. Learner-annotation persistence remains future work. |
| `gradus-ad2.8` | Difficult-passage walkthrough and documentation/review | **Documentation updated; browser review remains.** Exact Clair de lune cases and a repeatable visual review are listed below. |

### Clair de lune visual acceptance walkthrough

Use the registered Clair de lune score `debussy_clair_de_lune` and the current
renderer geometry. The reference render has 72 measures across six pages. These
cases exercise known difficult material and layout boundaries:

| Case | Measures | Why this case matters |
| --- | --- | --- |
| Ordinary measure | m. 5 | Baseline selection and close without a flagged cue. |
| Flagged passage | mm. 11–12 | Reviewed difficult case; crosses a system boundary on page 1. |
| Flagged passage | mm. 27–28 | Reviewed difficult case; verify the flagged cue and multi-measure expansion. |
| Page boundary | mm. 17–18 | Adjacent measures move from page 1 to page 2; focused framing must stay continuous. |
| First measure | m. 1 | Previous-arrow and left-expansion controls must be disabled. |
| Final measure | m. 72 | Next-arrow and right-expansion controls must be disabled. |

Repeatable review sequence:

1. Open the piece library, choose Clair de lune, and confirm the vector score is
   readable before analysis finishes. Verify the corner progress follows real
   analysis events and measure targets activate only after readiness.
2. Click m. 5, inspect both-staff selection, view the focused transition, and
   close with X. Repeat with Escape and confirm the original score scroll
   position is restored.
3. Click m. 11 or m. 12 and confirm the focused measure crop is not clipped by
   the system boundary. Verify the flagged cue appears when the selected range
   intersects an analyzed flagged measure.
4. Start at m. 27, expand right to m. 28, then shift the two-measure range in
   both directions. Confirm the range length stays two and measures stay
   contiguous. Expand once across the m. 17–18 page boundary and confirm no page
   seam appears in the horizontal workspace.
5. Open m. 1 and m. 72 separately. Confirm endpoint controls disable without
   wrapping. Expand at the endpoints and confirm expansion also disables.
6. Scroll the score to a nonzero horizontal position, open a measure, navigate
   or expand, then close. Confirm the same score position and source notation
   return.

The focused score GUI consumes geometry and analysis state; canonical selection
and analysis remain server-owned. This review verifies that separation through
visible behavior, not by duplicating backend calculations in the browser. The
full color-coded object breakdown, Walkthrough Workshop, fingerings, and
learner-owned annotation persistence are not acceptance criteria for this
visual slice.

Live review performed 2026-12-06 in Chrome 152 at 1000×700 CSS px (DPR 2)
against the main-checkout demo. Verified: piece library → Clair de lune opens a
six-page vector score with 72 two-staff measure targets; analysis reaches
readiness; m.5 and m.11 crop inside page/system bounds; mm.27–28 expand and
shift without changing length; mm.17–18 cross the page boundary without a seam;
m.1/m.72 disable the correct arrows and expansion edges; Escape and X close;
and a nonzero score scroll position returns after close. The review found and
fixed one sizing defect: expanded selections overflowed the strip and selected
cards rendered at different heights. Selected cards now share a fitted height
and stay inside the horizontal strip. Automated coverage for the layout and
open/close round trip is in `tests/unit/test_assistant_practice_focus.py`.

The graph-first dashboard phases below describe reusable components and earlier
integration work; they no longer define the main user flow. Implement the open
score-centered tasks in dependency order. Backend analysis work can proceed
alongside the GUI where both sides use the existing PDF/geometry and
revision-bound analysis contracts.

## Existing graph-first dashboard foundation

The graph dashboard remains implemented and useful as a secondary analysis
surface. It includes canonical measure controls, hotspot-driven passage
selection, notation rendering and practice-object components. These controls
are not the main entry point in the new score-first flow.

The analysis pipeline streams named, monotonic stages from
`POST /api/analysis/stream`; see [the progress contract](assistant_analysis_progress.md)
for event fields, real boundaries, cached stages, and failure behavior. The
score-first piece-open path reuses these analysis stages and does not require an
Analyze button.

## Shared requirements for every phase

- Inspect the current implementation and working tree before editing. Preserve
  unrelated edits; do not reset or overwrite work to make a task easier.
- Follow `AGENTS.md`. Reusable analysis belongs in `src/gradus/`; UI and local
  service changes belong in their current app modules; tests belong in `tests/`;
  generated review outputs stay under `artifacts/`.
- Keep difficulty measurements, detector interpretations, assistant proposals,
  and learner reports distinguishable. Never turn a temporal overlap into a
  causal claim.
- Bind state and evidence to the score revision and analysis run. Preserve exact
  timing, event IDs, MusicalObject occurrence IDs, caveats, and uncertainty.
- Reuse the canonical difficulty registry/taxonomy and current score/object
  pipelines. Do not introduce a second feature taxonomy, a second object ID
  scheme, or a new opaque “hardest passage” score.
- For this demo slice, do not infer or recommend fingering or claim exact
  physical motion. Future fingering-aware import, learner annotation, analysis,
  and practice subdivision work has a separate phased plan in
  `docs/analysis/fingering_support_implementation_plan.md`. Do not pull that
  lane into a dashboard phase without explicitly rescoping it. Do not claim to
  hear or grade a performance unless a separate audio capability actually did
  so.
- Make one focused commit-sized change per phase, but do not create commits
  unless the user asks. Run the focused checks specified for that phase and
  report commands and results. Do not update expected values simply to silence
  a failure; explain changed results with evidence.

## Phase 0 — Reliable local demo startup

**Why first:** the demo has recently failed to start because the package was
invoked outside its `src/` layout and because port 8765 was already occupied.
The documented command currently is:

```bash
PYTHONPATH=src:. python scripts/assistant_demo.py --server --port 8765
```

**Tasks**

1. Keep one canonical launch command in the README and assistant demo docs; do
   not tell users to run `python -m gradus.app.assistant_server` unless the
   package installation path makes that command work in a clean environment.
2. On bind failure, show a concise message with the requested address/port and
   safe next steps. If the existing listener responds as this demo, print its
   URL and explain that it is already running. Never terminate an arbitrary
   process automatically.
3. Support port `0` for an OS-assigned free port and print the actual URL. Keep
   the default port stable unless an existing project decision says otherwise.
4. Ensure graceful Ctrl+C shutdown closes the listener and report startup errors
   without dumping an avoidable traceback.

**Acceptance gate**

- The documented command works from the repo root using the documented setup.
- Starting a second copy on the same port gives a helpful message and does not
  kill the first process.
- Starting with port `0` prints a usable URL.
- A stopped server releases its port and can be restarted.

## Phase 1 — Original piece library and explicit analysis entry (superseded)

This graph-first interaction has been superseded by the score-first flow in
`gradus-ad2.2`. The current implementation opens a selected piece directly into
its PDF and starts or attaches to analysis in the background. The piece list,
Add New Piece import, source provenance and actionable error handling remain
requirements; a separate Analyze button is no longer part of the main flow.

## Phase 2 — Shared dashboard analysis payload

**Current starting point:** the difficulty pipeline, semantic bundle, assistant
`AnalysisView`, and a thin `src/gradus/passage_analysis.py` compatibility
surface exist. An alias or wrapper is not by itself proof that the outputs have
been integrated. Verify actual fields and data flow before extending them.

**Tasks**

1. Define one revision-bound dashboard/workspace response assembled from the
   existing score, difficulty, and score-understanding results.
2. Include the canonical piece identity, score revision, analysis run ID,
   measure labels and exact boundaries, graph samples, hotspot intervals,
   per-dimension/per-aspect evidence, MusicalObject occurrences, and diagnostics.
3. Add or preserve source references from each graph value to its contributing
   feature evidence and from each MusicalObject to exact score events. Mark
   whether a relationship is direct feature support, temporal overlap, broader
   context, or unsupported.
4. Add a documented **average difficulty** series for the graph. Reuse the
   existing canonical aggregate if one exists. Otherwise define it explicitly
   from available canonical graph dimensions, state how missing values are
   handled, and label it as a relative score signal rather than a calibrated
   grade. Do not revive retired taxonomies or create a parallel one.
5. Ensure stale revisions are rejected or trigger a fresh analysis rather than
   mixing graph and object results from different revisions.

**Acceptance gate**

- One response supplies the graph and objects for the same piece revision and
  run; serialization round-trips preserve identities and exact timing.
- Every visible graph dimension can expose its underlying evidence or an
  explicit “no evidence available” state.
- Existing assistant selection/evidence tools remain compatible or receive an
  explicit migration and tests.

## Phase 3 — Graph-first dashboard and passage selection

**Tasks**

1. Put the interactive difficulty graph at the top of the dashboard.
2. Show the documented average series by default. Provide checkboxes for
   supported individual aspects/dimensions; adding or removing a check toggles
   that series without losing passage selection.
3. Mark designated noteworthy/hotspot regions as clickable. A click selects the
   exact interval returned by analysis and shows why it was surfaced.
4. Add editable start/end measure fields below or beside the graph. Validate
   integer labels against the selected score, handle nonconsecutive/printed
   labels through the canonical resolver, and give clear errors for reversed,
   missing, or out-of-range values.
5. Keep passage selection separate from surrounding context. Show nearby
   measures when useful, but make the exact selected interval visually clear.
6. Update URL/session/UI state and all lower panels from one selected interval;
   prevent stale asynchronous responses from replacing a newer selection.

**Acceptance gate**

- Average is the only visible series on first dashboard load; aspect checkboxes
  add/remove series.
- Clicking a hotspot and entering the same measure range produce the same
  canonical selection and lower-panel state.
- Changing the passage updates the score, object list, exercises, and chat
  context together.
- A graph tooltip/detail view names actual contributing features and does not
  present an opaque score as a diagnosis.

## Phase 4 — Score rendering and selectable object callouts

**Tasks**

1. Render the selected passage from the score using the repository’s supported
   notation/rendering path. Preserve measure labels, staff layout, ties,
   beaming, and cross-staff object membership as far as that renderer supports.
2. Color-code objects with a stable color mapping for the current selection.
   Provide a legend/list so color is not the only signal.
3. Display a callout for each relevant object beside the score, connected to
   its event span when the renderer supports reliable anchors. If exact spatial
   anchors are unavailable, use a clearly linked side list rather than drawing
   misleading connector lines.
4. Clicking a callout or score highlight toggles that occurrence’s active
   selection; support multiple active objects and keyboard-accessible controls.
5. Distinguish objects overlapping the chosen passage from objects included
   only as surrounding context.

**Acceptance gate**

- The notation shown corresponds to the exact selected measures.
- Each callout resolves to a stable occurrence ID and highlights the correct
  score events; clicking again deselects it.
- Cross-staff and cross-barline membership is preserved; uncertain detection is
  labeled rather than silently split or overstated.
- If renderer limitations prevent a reliable connector, the side-list fallback
  is still selectable and synchronized.

## Phase 5 — Object-conditioned exercises and teaching explanations

**Tasks**

1. Add an exercise panel below the score, driven by the active occurrence IDs
   and the shared workspace evidence.
2. With one active object, generate a focused decomposition/progression for
   that object. With multiple active objects, generate a combined progression;
   do not automatically clutter it with a separate single-object breakdown for
   every selection. Keep this policy configurable for later experimentation.
3. Each exercise step must include its purpose, which source object(s) it uses,
   the transformation applied, and concise guidance about what to listen for or
   notice in the body. Avoid unsupported physical/fingering prescriptions.
4. Render exercise notation only through supported, validated transformations.
   If a transformation is unavailable, show a useful textual exercise and
   explain the limitation instead of fabricating notation.
5. Keep each exercise linked to its source occurrence IDs and score revision.

**Acceptance gate**

- Zero active objects gives a clear prompt to select an object.
- One active object yields a grounded exercise sequence.
- Multiple active objects yield combined work grounded in all selected IDs,
  without an unsolicited atomic breakdown for each object.
- Exercise explanation and notation agree about the source events and target.

## Phase 6 — Contextual teacher panel

**Tasks**

1. Keep chat visible beside the dashboard on wide screens and collapsible on
   narrow screens. Do not make chat a prerequisite for selecting a piece,
   passage, or object.
2. Send the active piece, revision, selected measure interval, relevant graph
   evidence, selected occurrence IDs, current exercise, and learner-reported
   feedback as structured context to the existing assistant.
3. Let the user ask follow-up questions about a callout, feature, passage, or
   exercise without restating its identity. Ensure a context change is reflected
   in the next request.
4. Clearly distinguish score facts, detector interpretations, teaching
   suggestions, and user reports in the response and evidence display.
5. Preserve provider privacy and current secret-handling boundaries. Chat
   failures must not block dashboard navigation or erase selected work.

**Acceptance gate**

- Chat can explain the current selection and cite actual workspace evidence.
- Switching piece/passage/object changes chat context; reset clears conversation
  state without corrupting analysis state.
- Chat never claims to have heard the user play based only on notation.

## Phase 7 — Passage acceptance review and demo readiness

Use the documented Clair de lune notes as review scenarios, not as hard-coded
ground truth. Reinspect current score data and feature evidence before setting
expected outputs.

- **mm. 26–27:** distinguish the high-register arpeggiated chords and
  diminuendo in m. 26 from the new layered melody and shared-hand accompaniment
  in m. 27; preserve transition context; do not label ordinary arpeggiation as
  polyrhythm without evidence of competing rhythmic layers.
- **mm. 35–40:** surface the active crescendo over its full written span, the
  key change at m. 37, continuing shared-hand arpeggio texture, and melody
  layer; distinguish a local peak at mm. 35–36 from a possible broader teaching
  priority in mm. 37–40.
- **mm. 65–67:** explain large but relatively slow leaps in mm. 65–66 and show
  the right-hand melody entering in m. 67; do not assign m. 66 the same
  coordination interpretation as the later layered texture without evidence.
- Include existing focused object cases **mm. 11–12** and **mm. 27–28** from
  `assistant_demo_goal.md` where the current detector supports them.

**Acceptance gate**

- The complete happy path works from piece library through exercise and chat.
- Regression tests cover graph selection/manual range equivalence, revision
  alignment, object callout identity, multi-selection behavior, and key musical
  contrasts above.
- A fresh local start is documented, including the URL, stop command, and
  occupied-port behavior. No old server/process is killed automatically.
- Remaining unsupported capabilities are visible and documented.

## Agent handoff protocol

For each pass, the implementation agent should:

1. Read this plan, the root `AGENTS.md`, the relevant scoped `AGENTS.md`, and
   linked goal/architecture docs.
2. Inspect `git status` and the current code before editing. Report relevant
   pre-existing edits; preserve them.
3. Implement only the named phase and its prerequisites. If a prerequisite is
   missing, make the smallest safe prerequisite change or stop with a concrete
   blocker; do not silently expand scope.
4. Add focused tests at the closest boundary, then run the focused tests and the
   documented launch/smoke check appropriate to the phase.
5. Update this plan's phase status and `assistant_implementation_status.md` with
   files, verified behavior, exact commands/results, and remaining limitations.
6. Report the next phase that is unblocked. Do not mark a phase complete because
   a contract alias, stub, mock-only UI, or unverified claim exists.

## Phase tracking

| Phase | Deliverable | Status |
| --- | --- | --- |
| 0 | Reliable local startup and port behavior | Complete: `scripts/assistant_demo.py` uses repo bootstrap; `src/gradus/app/assistant_server.py` binds with port 0 support, prints URL, detects existing Gradus via `/api/health`, reports conflicts safely, shuts down cleanly. Tests: `tests/unit/test_assistant_server_startup.py` (4 passed) plus `tests/unit/test_assistant_gui.py` (4 passed). |
| 1 | Original piece library and explicit Analyze transition | Superseded by score-first Beads task `gradus-ad2.2`: selecting a piece now opens its PDF and starts or attaches to background analysis. Add New Piece/import remains available. |
| 2 | Revision-bound shared dashboard analysis payload | Complete: `src/gradus/assistant/dashboard_analysis.py` assembles score revision, analysis run, measures, graph samples, graph/aspect series, average series, hotspots, objects, diagnostics; `build_analysis_view` now populates `graph_samples`/`hotspots`; server exposes `/api/analysis` (aliases `/api/dashboard`, `/api/workspace`) with stale-revision flag. Tests: `tests/unit/test_assistant_gui.py`, `tests/unit/test_assistant_a0_a1.py` (round-trip) plus direct serialization checks. |
| 3 | Graph-first dashboard, aspect toggles, manual passage fields | Complete: dashboard renders difficulty graph (average by default + dimension checkboxes), clickable hotspot regions, editable start/end measure fields with canonical resolution and nearby-measure context, stale-response guarding, and `/api/passage/select`. JS syntax validated via node. Tests: server startup/GUI/piece library/passage contract. |
| 4 | Rendered score, object colors, selectable callouts | Complete: object callout list with stable color mapping, multi-select, `/api/notation/object` renders SVG via Verovio with diagnostics; side-list fallback (no misleading connectors). |
| 5 | Object-conditioned exercises and explanations | Complete: `/api/exercises` builds object-conditioned steps with purpose, source IDs, transformation, guidance, optional notation SVG; combined progression default for multi-selection, configurable individual breakdowns. |
| 6 | Persistent contextual teacher panel | Complete: chat sends active object IDs/exercise context as structured UI context, orchestrator includes it in system prompt; collapsible/narrow-screen CSS; chat failures do not block dashboard. |
| 7 | Passage review, regression, and demo readiness | Partial: endpoints smoke-tested and JS syntax validated; remaining passage-specific review and full browser E2E not executed in this environment. |
| 8 | GUI pass: automatic notation + practice ideas | In progress: star markers on graph, hotspot click auto-selects passage, deterministic hotspot grouping, automatic full-passage notation rendering, automatic 3-5 idea selection (leaps/arpeggios first), color-coded highlights + legend. |
| 9 | UI simplification + truthful staged progress | Complete: library measure-list removed; graph-adjacent canonical passage controls; removed mock/review controls and duplicate section; monotonic stage events with cached/failed states; selection no longer preanalyzes. Tests: `test_assistant_dashboard_ui.py`, `test_assistant_analysis_progress.py`. |
