# Assistant GUI architecture plan (piece selection + conversation)

Status: the initial G0–G5 piece-selection/chat GUI is implemented. Its original
non-goals below scoped that baseline milestone; the current broader target is
the [integrated AI piano teacher demo](assistant_demo_goal.md), which includes
difficulty-graph navigation, score overlays, rendered exercises, and contextual
coaching.

## Goal

Small local GUI for a pre-analyzed piece list and a chat with the LLM about the selected piece.
Build on the active runtime (`src/gradus/assistant`, `src/gradus/app`); do **not** import or revive
`archive/learning_support/david_demo`. The existing thin server (`src/gradus/app/assistant_server.py`)
is the starting point; this plan scales it to multi-piece sessions.

## Non-goals (initial)

- No score editing or notation rendering changes.
- No authentication/company hosting (local 127.0.0.1 only).
- No new musical analysis; reuse `build_semantic_bundle` + `AnalysisView`.

## Core components

1. **Piece catalog & pre-analysis cache**
   - Source: `data/scores/reference/` (or a small manifest JSON under `data/evaluation/`).
   - `PieceCatalog` (new module `src/gradus/assistant/piece_catalog.py`):
     - lists `{piece_id, title, composer, source_path, difficulty?}`.
     - `load_piece(piece_id) -> ScoreIR` via `load_musicxml_document` + `build_score_ir`.
     - `preanalyze(piece_id) -> (ScoreRevision, SemanticBundle)` cached in memory + optional
       `artifacts/runs/assistant/pieces/<piece_id>.bundle.json` (ignored runs dir).
   - Cache key: `score_revision` (content hash) + analyzer version/config hash.
   - Build bundle once per piece; never rebuild on every chat turn.

2. **Session state (in-memory, per browser session)**
   - `SessionState` keyed by `session_id` (cookie or query param):
     - `current_piece_id`, `score`, `score_revision`, `bundle`
     - `resolved_selections: dict[handle, ResolvedSelection]` (so follow-ups like
       "that leap" can reuse prior handles)
     - `conversation: list[message]` (bounded window, e.g. last 12 turns)
     - `user_id` (default `synthetic_user` for local demo)
   - Store persists learner/difficulty records across restarts; session state does not.

3. **Backend API (extend `src/gradus/app/assistant_server.py`)**
   - `GET /api/pieces` -> list catalog entries.
   - `POST /api/piece/select {piece_id}` -> load+preanalyze, set session current piece, return
     `{piece_id, title, measures: [numbers], revision}`.
   - `POST /api/chat {session_id, text, context_use_mode}` -> run `Orchestrator.handle()` with
     session's score/revision/resolved_selections; update session conversation and cache new
     handles; return `AssistantResponse` + `difficulty_annotations`.
   - `GET/POST /api/learner/*`, `/api/difficulty/*` already present.
   - `POST /api/session/reset` -> clear conversation + selections (keep piece).

4. **Orchestrator changes**
   - Add optional `session_state` / `resolved_selections` injection to `ToolContext` so handles
     survive across turns (currently `resolved_selections={}` per request).
   - Keep bounded context: inject last N turns, not entire history.
   - Pre-assemble score revision + cached bundle; `inspect_selection` uses cached bundle instead
     of rebuilding.

5. **Frontend (single HTML page, no framework)**
   - Left column: piece selector dropdown, measure list, selected measures, progress.
   - Center/right: chat transcript, input, send, "use saved context" toggle.
   - Panels: evidence highlights (clickable occurrence IDs), claims, receipts (save/flag) with
     undo, uncertainty/clarification, difficulty annotations list.
   - Follow-up references: display last resolved selection handle + measures.

6. **Learner/difficulty integration**
   - `LearnerStore` and `DifficultyStore` remain user-scoped; UI shows receipts and allows
     delete/exclude. "Do not use my saved context" passes `context_use_mode=disallow`.

7. **Pre-analysis artifact**
   - On first select, build bundle and cache to `artifacts/runs/assistant/pieces/<piece_id>.json`
     (ignored). On subsequent runs load if revision matches; else rebuild.

## Data flow

```
GET /api/pieces -> catalog
POST /api/piece/select -> load ScoreIR -> register revision -> build bundle (cached) -> session
POST /api/chat -> Orchestrator.handle(text, score, revision, session.resolved_selections)
  -> LLM proposes tools -> dispatcher validates -> mutate stores -> return response
  -> session stores new handles + conversation
```

## Milestones

- **G0 (now)**: plan + keep current thin server working (done).
- **G1**: `PieceCatalog` + pre-analysis cache + `/api/pieces`, `/api/piece/select`.
- **G2**: session state with persistent `resolved_selections` + bounded conversation.
- **G3**: upgraded frontend (piece selector, chat, highlights, receipts, difficulties).
- **G4**: cached bundle reuse in `inspect_selection` (performance).
- **G5**: tests (piece select, follow-up handle reuse, no cross-session leak, empty profile).

## Blockers / decisions

- Real score corpus location (`data/scores/reference`) and whether to commit manifests.
- Whether to persist chat history (default: session-only; learner records separate).
- Whether to expose difficulty annotations from other users (no—user-scoped).

## Files to touch (future)

- `src/gradus/assistant/piece_catalog.py` (new)
- `src/gradus/app/assistant_server.py` (extend)
- `src/gradus/assistant/orchestrator.py` (session injection)
- `tests/unit/test_assistant_gui*.py` (new)
- `docs/assistant_implementation_status.md` (update)
