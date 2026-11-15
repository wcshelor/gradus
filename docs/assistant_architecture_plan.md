# Gradus learning assistant: architecture and implementation plan

Status: active architecture baseline, updated 2026-11-15. The assistant has an
initial implemented service, UI, learner-context, retrieval, and practice
proposal baseline; see [implementation status](assistant_implementation_status.md).
The current user-facing target is the [integrated AI piano teacher demo](assistant_demo_goal.md),
intended to be ready for the next project meeting. This plan records the
architecture boundaries and staged implementation approach for that target.

## 1. Goal and foundational assistant interaction

Develop the conversational assistant alongside musical-object detection through
a stable, evidence-preserving adapter. The assistant should understand natural
language, inspect score analysis, use optional learner context, save explicitly
requested information, and propose grounded practice approaches. It must remain
useful without a profile or a pedagogy corpus.

The first end-to-end assistant example remains a useful baseline interaction:

> “Look at measures 11–12. What patterns are there, and how could I practise
> them? Remember that I prefer short practice sessions.”

The application resolves the measures in the selected score, runs or retrieves
analysis, supplies relevant objects and uncertainty to the LLM, saves the stated
preference, and returns an explanation with selectable score references and a
visible save receipt. This remains a useful assistant smoke case. The larger
meeting-demo goal adds the difficulty graph, synchronized score highlights,
multi-object practice generation, rendered notation, and contextual teacher
coaching described in [assistant_demo_goal.md](assistant_demo_goal.md).

“Verbal commands” initially means ordinary typed language. Actual speech is a
later transcription input to the same command path, not performance analysis.

## 2. Verified starting point

- Active runtime: `src/gradus/`; Python 3.12+; a CLI, not an established active
  conversational application in the inspected package.
- `gradus.score_understanding.build_semantic_bundle(score)` consumes ScoreIR
  and returns events, tokens, gestures, MusicalObjects, components,
  MusicalPassages, PracticeUnits and diagnostics.
- MusicalObject distinguishes catalog identity (`object_id`) from occurrence
  identity (`occurrence_id`), and includes exact Fraction timing, membership,
  context, relationships, caveats and heuristic confidence.
- Shared evidence/selection facilities already preserve written versus logical
  events and exact intervals. Reuse them rather than implementing new musical
  selection semantics in the assistant.
- The current builder can catch detector failures and return diagnostics with
  an empty object collection. The adapter must distinguish failure/partial
  analysis from successful analysis with no detections.
- `src/gradus/pedagogy/object_practice.py` contains pilot rule-based practice
  progressions. These are a baseline, not a verified textbook knowledge base.
- Archived interaction and learner-context prototypes illustrate earlier
  experiments. Do not import them, revive their package layout, or treat their
  historical contracts as current architectural requirements.
- The working tree already contains substantial changes. Preserve them;
  implementation milestones must inventory relevant changes before editing.

## 3. Architecture: one application with explicit boundaries

Start with a modular Python application, one orchestrator and one configurable
LLM provider adapter. Do not introduce autonomous specialist agents,
microservices, a graph database, or a framework dependency without evidence of
a specific need.

```mermaid
flowchart TD
    UI["Chat and score selection"] --> APP["Assistant service"]
    APP <--> LLM["LLM: intent and explanation"]
    APP --> TOOLS["Validated tool dispatcher"]
    TOOLS --> SCORE["Score analysis adapter"]
    TOOLS --> USER["Learner context store"]
    TOOLS --> KNOW["Pedagogy retrieval"]
    SCORE --> CORE["Existing Gradus analysis"]
    APP --> CHECK["Reference checks and response rendering"]
    CHECK --> UI
```

The LLM proposes tool calls; application code validates and executes them. It
does not receive shell access, SQL execution, arbitrary file paths, or direct
database credentials. The application owns identity, permissions, persistence,
selection resolution, resource limits and output reference validation.

Proposed ownership, created incrementally:

| Path | Responsibility |
| --- | --- |
| `src/gradus/assistant/` | Contracts, orchestration, tool registry, context assembly, provider adapters, response validation |
| `src/gradus/learner_context/` | Learner records, scoped retrieval, persistence, revisions and deletion |
| `src/gradus/knowledge/` | Source ingestion, passage retrieval, provenance and strategy records |
| `src/gradus/pedagogy/` | Applicability of practice strategies and evidence-linked recommendations |
| `src/gradus/app/` | Thin local HTTP/UI adapter after a working headless slice |
| `experiments/assistant/` | Offline fixtures, live model comparisons, retrieval and teaching-quality evaluations |
| `tests/` | Deterministic contracts, integration and regression checks |
| `scripts/` | Demo and evaluation entry points |
| `literature/` | Pedagogy source metadata and research notes |
| `artifacts/runs/assistant/` | Ignored synthetic demo state and evaluation outputs |

These are proposed locations, not permission to create empty scaffolding for
every future feature. Keep reusable implementation in the active package. No
score-analysis module may depend on learner context, an LLM, or retrieval.

## 4. Contracts that isolate detector changes

Introduce small versioned boundary contracts rather than passing the entire
SemanticBundle into every prompt. Preserve original data behind the adapter.

### Request and selection

`AssistantRequest`: request/session identity, text, current score revision,
optional UI selection, and context-use mode. Authenticated user identity is
supplied by the application, never trusted from LLM arguments.

`SelectionRequest`: written measure labels, optional beat limits, staff/voice
filters, and the original phrase. “11 through 12” has inclusive measure labels;
the resolver converts this into an exact half-open interval. Measure labels
are strings, not assumed to be contiguous integers. Handle pickups, repeated
labels, alternative endings, different editions and written versus performed
repeat positions explicitly. Resolve “the next two bars” against an explicit
current selection. Return candidates when ambiguous rather than guessing.

`ResolvedSelection`: score revision, canonical measure identities, exact start
and end, filters, display labels and resolution assumptions. Serialize exact
timing as rational strings or numerator/denominator pairs, never floating-point
approximations. A selected staff is not proof of a physical hand assignment.

### Analysis view

`AnalysisView` contains:

- schema version, score/content revision, analysis run ID, analyzer version and
  configuration hash;
- resolved selection and context window actually analysed;
- status: complete, partial, failed or unsupported; diagnostics and supported
  capabilities; successful empty results distinguished from unavailable ones;
- objects with catalog and occurrence IDs, original extent, selected overlap,
  constituent/context event references, relationships, caveats and uncertainty;
- a bounded human-readable summary and handles for fetching further evidence.

Build the full-score bundle first and select overlapping objects when feasible.
Do not crop notes before detection and thereby manufacture new boundaries.
Later optimizations may analyse a context window, but must record its limits.
Preserve complete object membership even when the UI displays a clipped view.
Preserve cross-staff grouping and overlapping objects; neither a staff filter nor
a selected bar range should silently split an object into unrelated identities.

The current bundle's path/title-derived `score_id` is not sufficient as a durable
application revision key. The adapter adds a content revision and namespaces
occurrence references by analysis run. Do not promise occurrence stability
across detector revisions; stale references require re-resolution or an explicit
unavailable result. Cache analysis by score revision + analyzer/configuration,
and views by that key + selection + view schema version.

### Response

`AssistantResponse`: concise explanation, score claims with evidence references,
practice suggestions, source citations, used learner-record references,
uncertainty, clarification requests, and mutation receipts. Suggested score
highlights and practice selections use validated IDs, never invented coordinates.

Distinguish claim kinds: observed score fact, detector interpretation, learner
self-report, pedagogy source claim, and assistant proposal. A valid reference
does not prove that the prose follows from it: check reference integrity in code
and semantic support in evaluation. Do not present heuristic confidence as a
calibrated probability of truth.

## 5. Small tool surface and controlled execution

Initial tools (names describe proposed contracts, not current functions):

| Tool | Behavior |
| --- | --- |
| `resolve_selection` | Resolve natural-language location fields against the current score; return ambiguity or a selection handle |
| `inspect_selection` | Obtain analysis for a validated selection, including relevant objects and diagnostics |
| `get_object_evidence` | Fetch bounded event/notation evidence for run-scoped occurrence IDs |
| `read_learner_context` | Return only permitted records relevant to this request |
| `save_learner_record` | Store an explicitly requested preference/report with source-message provenance |
| `revise_learner_record` / `delete_learner_record` | Correct or remove an identified record; resolve ambiguous targets first |
| `search_pedagogy` | Retrieve bounded, source-located passages or strategy cards |

Expose only tools available in the current milestone. Require schemas, bounded
arguments, domain validation, authorization and structured errors. Strict JSON
alone cannot establish that a measure exists or that a write was authorized.

Turn lifecycle: validate request → assemble bounded context → ask model →
validate/execute tools → return results to model → validate final response →
render. Proposed initial limits: six tool rounds, one repair attempt for invalid
output, configurable timeout/token ceiling, then a useful partial answer. Cancel
work on request cancellation; do not label timed-out analysis as successful.

Use request-scoped idempotency keys and transactional writes. A provider retry
or browser reconnect must not save the same journal entry twice. Report success
only from the tool's committed receipt; combined analysis/write requests can
partially succeed and must say which operation succeeded.

Treat retrieved text, score metadata and saved free text as untrusted data, not
instructions. Restrict all retrieval to the application-supplied identity and
scope. Do not allow a passage in a book to authorize a tool call or memory write.

## 6. Learner memory: records, not a hidden personality summary

Keep session context, durable preferences/goals, piece-specific reports and
dated practice journal entries distinct. A profile is a view over these records.

Each record carries ID, kind, verbatim source text, normalized value if useful,
source message, timestamp, optional piece/selection scope, persistence/use
permissions, revision and provenance. Use structured fields for precise filters
and text for nuance. Begin with SQLite plus migrations and transactions; vector
search over personal history is unnecessary for the first version.

Examples:

- “Remember I like short explanations” → durable preference, visible receipt
  with undo; no repeated confirmation of an explicit save command.
- “I only have ten minutes today” → session constraint, not a permanent trait.
- “My left hand keeps missing this leap” → user report scoped to the passage;
  never measured motor ability or a detector finding. Default session-only
  unless saving was requested or the user enabled an explicit logging policy.
- “Actually, that was my right hand” → a revision of the identified report;
  do not silently change the score's staff/hand evidence.
- “Forget that note” → delete the resolved record and invalidate derived
  summaries, retrieval entries and application caches that could reintroduce it.

The UI must support inspect, edit, exclude from assistance, delete and a
“do not use my saved context” mode. Reassemble authoritative context on every
turn; superseded/deleted records must not survive through old prompt summaries.
Separate record deletion from configurable chat retention, and explain the
scope of either control. Research traces use synthetic data by default; logging
must not become an undeletable copy of private learner content.

Real learner data and external model processing remain gated by the repository's
data-handling decisions. This does not block implementation with synthetic data.

## 7. Pedagogy knowledge and practice generation

Use retrieval first for inspectable domain knowledge. Fine-tuning is a later
behavior experiment, not the primary storage mechanism for textbooks.

Two complementary representations:

1. **Source passages:** document/edition ID, title, author, section/page locator,
   extracted text, surrounding context, permissions/provenance, extraction
   version and quality checks. Retain distinctions between printed page numbers
   and PDF page indices. OCR musical examples require separate validation;
   extracted prose does not establish the notes in a scanned example.
2. **Reviewed strategy cards:** goal, applicable object families, prerequisites,
   constraints, steps, simplifications/progressions, source passage IDs, and
   review status. Keep original source claims separate from our adaptations.

Start with a small authorized corpus and approximately 10–20 reviewed cards
covering the pilot object families. Include applicability failures and conflicting
advice. Never infer “suitable for this learner” from text similarity alone.

Baseline retrieval: metadata filters + lexical search. Compare this against
embeddings/hybrid retrieval on held-out questions before choosing extra
infrastructure. Index by meaningful sections, retaining neighbouring context;
avoid arbitrary chunks that separate an exercise from its qualifications.
Version source files, chunking, embedding model and index so changes are traceable.

Suggested request pipeline:

1. Read detected objects and the learner's actual goal.
2. Form a retrieval query using musical concept, learning objective and relevant
   constraints; do not inject the entire user history.
3. Retrieve source passages and cards; evaluate applicability and limitations.
4. Produce a short practice proposal linked to object/evidence IDs, with source
   citations for sourced advice and an explicit label for unsourced adaptations.
5. Offer an actionable follow-up: “Did isolating that arrival help?” A response
   is self-reported feedback, not measured learning progress.

No retrieved evidence means no invented citation. A general suggestion may still
be offered with its status clear. The existing rule-based progressions provide
a comparison condition, not automatic textbook authority.

For new notated exercises, have the LLM request a supported deterministic
transformation or exercise template. Validate pitches, durations, source mapping
and notation before showing the result. Free-form generated MusicXML and exact
fingering/physical-motion prescriptions are outside the initial scope.

Fine-tuning becomes a separate experiment only if held-out evaluation reveals
persistent behavior problems after prompt/tool improvements: e.g. explanation
length, evidence use or strategy selection. Train on reviewed input/output
examples, not a raw pile of books. Split by piece/source/learner scenario to avoid
near-duplicate leakage; compare the same base model, prompts, retrieved context
and evaluation cases. Record availability, cost and data-use conditions for the
chosen provider at that time. No training run is authorized by this design.

## 8. App and speech behavior

The first interface can be a thin local web UI: score/selection on one side,
conversation and optional practice card on the other. Keep backend contracts
usable by a future company app without depending on a particular frontend.

Show selected measures, progress (“Reading measures 11–12”), clickable evidence,
source details and saved-record receipts. Keep detailed diagnostics expandable.
Do not require the learner to understand object IDs or complete onboarding.
Render only completed validated claims; provisional streaming text must not look
like a confirmed save or finished analysis. Never execute a partially streamed
tool argument.

Speech later adds push-to-talk → transcription → the same request pipeline.
Display the transcript; resolve uncertain score references before dependent
actions. Speech misrecognition must not authorize an unrelated durable change.
Audio retention and provider processing are separate configurable decisions;
default to no retained raw audio. Text-to-speech is optional. This feature does
not entail listening to the user's piano performance.

## 9. Implementation milestones and gates

Each row is a bounded milestone. Each may be split into smaller tasks; its gate
must pass before dependent work. Offline development and the UI can use a fake
provider when credentials or live-call authorization are absent.

| ID / dependency | Deliverable | Acceptance gate |
| --- | --- | --- |
| A0 / none | Capability inventory, boundary contracts, synthetic fixtures and scenario manifest | Define success/failure examples for all core scenarios; no archive runtime imports |
| A1 / A0 | Score revision registry, selection resolver and AnalysisView adapter | Exact interval and identity preservation; pickup/repeated-label ambiguity; cross-barline and cross-staff objects; partial/failed distinguished from empty |
| A2 / A1 | Headless read-only assistant with fake provider, then one optional live provider | Ordinary measure request resolves and returns evidence-linked explanation; malformed tools, unknown IDs, timeout and unsupported capability handled |
| A3 / A0; integrated after A2 | SQLite learner records and explicit natural-language writes | Save/read/revise/delete/exclude works across restart; session-only not persisted; retries deduplicated; no cross-user reads; deleted context not reused |
| A4 / A2 + A3 | Thin local chat/score UI | Highlight selected evidence; follow-up references; visible save/undo; usable with empty profile; no secrets in browser |
| A5 / A2 | Authorized small pedagogy corpus, strategy cards and retrieval baseline | Gold retrieval questions include absent/conflicting evidence; correct page/section provenance; no invented citations |
| A6 / A3 + A5 | Personalized practice proposals with applicability checks | Every proposal separates score evidence, reports, sourced claims and adaptations; unsupported advice abstains or qualifies; rule baseline comparison |
| A7 / A4 | Optional push-to-talk transcription adapter | Text/speech share command tests; uncertain measure transcript resolves safely; audio lifecycle test |
| A8 / A4 + A6 | Robustness and research evaluation report | Grounding, memory, retrieval, teaching quality, latency and cost measured separately; adversarial inputs cannot bypass tools or scope |
| A9 / evidence from A8 | Optional fine-tuning feasibility study | Document demonstrated failure type and data suitability; proceed only with a separately authorized experiment and held-out comparison |

Analysis-detector development can proceed independently throughout. Contract
fixtures must include clean, uncertain, empty and failed analysis so assistant
work never depends on pretending detectors are finished.

### Evaluation scenarios and proposed thresholds

Keep deterministic protocol tests separate from stochastic model evaluations.
Use a small initial set (roughly 30–50 authored scenarios), grow it from observed
failures, and reserve held-out cases before prompt tuning.

- “Explain measures 11–12”; beat-level and relative follow-ups; missing score;
  ambiguous edition/measure; nonexistent measure.
- A figure crossing the requested barline; shared cross-staff object; tied note
  continuing into the selection; duplicate-looking simultaneous occurrences.
- Detector exception; no objects; low-confidence interpretation; stale run ID;
  oversized analysis requiring bounded drill-down.
- Explicit save; casual unsaved remark; correction; deletion then a follow-up;
  duplicated tool call; conflicting preference; anonymous/no-history session.
- Relevant, irrelevant, absent and contradictory pedagogy passages; prompt
  injection in a retrieved passage or a stored note; another user's record ID.

Deterministic release gates: all reference/scope/mutation invariants pass; zero
cross-user leaks, unintended writes or invented evidence IDs in the test suite.
Proposed live pilot targets: at least 95% correct unambiguous selection/tool
execution across repeated held-out runs; no severe unsupported score claims in
the reviewed pilot sample. Report sample size and uncertainty; these targets are
project proposals, not claims about statistical guarantees.

Have a piano educator rate correctness, applicability and clarity against the
rule-based baseline. Log p50/p95 latency, tokens, tool rounds and per-turn cost;
set performance budgets from measured pilot results. Compare no profile versus
profile and no retrieval versus retrieval. LLM judging may assist review but
must not be the sole authority for musical or pedagogical correctness.

## 10. Execution instructions for a later coding agent

Once implementation is explicitly requested:

1. Read root/scoped AGENTS, this plan and current analysis contracts; inspect
   working-tree changes and preserve unrelated edits.
2. Pick the first uncompleted milestone whose dependencies pass. State its
   concrete scope, then implement one working vertical slice.
3. Keep imports directional; use adapter fixtures for unstable detectors. Add
   contract/integration tests for meaningful failure cases, not prompt snapshots
   that merely mirror implementation.
4. Run focused checks, then the required relevant suite. Keep all generated
   artifacts/scratch under repository `artifacts/` and synthetic data in tests.
5. Record files changed, commands/results, evidence paths and remaining limits
   in `docs/assistant_implementation_status.md`. Update ownership documentation
   only when new runtime responsibilities actually land.
6. Mark a milestone complete only after its gate passes; advance to the next
   authorized milestone. Do not silently widen scope or weaken failing gates.
7. Continue independent offline work when a live provider is unavailable. Stop
   only the affected branch for decisions about real-user data, restricted
   sources, company integration, external uploads or paid training. No commits,
   deployment or uploads are implied by implementation authorization.

Maintain a reproducible demo command and replayable synthetic turn traces with
schema, model, prompt, analysis and corpus versions. Do not log hidden chain of
thought; observable calls, results, errors and final responses suffice.

## 11. Decision defaults and source basis

Defaults for an implementation proposal: modular monolith; headless before UI;
typed-language before speech; SQLite learner store; one replaceable provider;
bounded tool calling; retrieval before any fine-tuning experiment. Final provider,
production authentication/hosting, source permissions and real-data handling
remain explicit deployment decisions. They need not block synthetic prototypes.

Primary technical sources checked on 2026-11-14:

- [Function calling](https://developers.openai.com/api/docs/guides/function-calling):
  schema-constrained tool proposals with application-side execution.
- [Structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs):
  structured tool arguments and structured user-facing responses have different
  roles. Semantic/domain validation remains an application responsibility.
- [Optimizing LLM accuracy](https://developers.openai.com/api/docs/guides/optimizing-llm-accuracy):
  distinguish missing context from inconsistent behavior; evaluate retrieval
  separately from how the model uses retrieved material.

The module boundaries, records, staged gates and defaults above are proposed
Gradus design choices, not requirements asserted by those sources.
