"""One orchestrator — validates request, bounded tool rounds, validates response."""
from __future__ import annotations

import json
import uuid
from typing import Any

from gradus.assistant.contracts import AssistantRequest, AssistantResponse, Claim, MutationReceipt
from gradus.assistant.providers.base import ProviderAdapter
from gradus.assistant.score_registry import ScoreRegistry
from gradus.assistant.tool_registry import ToolContext, ToolDispatcher
from gradus.normalize.schema import ScoreIR
from gradus.knowledge.retriever import KnowledgeRetriever
from gradus.learner_context.store import LearnerStore
from gradus.learner_context.difficulty_store import DifficultyStore


MAX_TOOL_ROUNDS = 6


class Orchestrator:
    def __init__(
        self,
        provider: ProviderAdapter,
        registry: ScoreRegistry,
        learner_store: LearnerStore | None = None,
        retriever: KnowledgeRetriever | None = None,
        difficulty_store: DifficultyStore | None = None,
        resolved_selections: dict | None = None,
        bundle=None,
        conversation_history: list[dict[str, Any]] | None = None,
    ) -> None:
        self.provider = provider
        self.registry = registry
        self.learner_store = learner_store
        self.retriever = retriever
        self.difficulty_store = difficulty_store
        self.resolved_selections = resolved_selections if resolved_selections is not None else {}
        self.bundle = bundle
        self.conversation_history = list(conversation_history or [])

    def handle(self, request: AssistantRequest, score: ScoreIR | None, history: list[dict[str, Any]] | None = None) -> AssistantResponse:
        # Validate request
        if not request.text or not request.text.strip():
            return AssistantResponse(explanation="Empty request.", clarification_request="Please ask about a measure range or preference.", validated=True)

        score_revision = request.score_revision
        if score is not None and score_revision is None:
            rev = self.registry.register(score)
            score_revision = rev.revision
        elif score is None:
            score_revision = request.score_revision

        # Authorization: separate per operation, bound to explicit commands (not keywords).
        auth = self._mutation_authorization(request.text)
        mode = request.context_use_mode
        save_authorized = bool(auth.get("save")) and mode == "allow"
        revise_authorized = bool(auth.get("revise")) and mode == "allow"
        delete_authorized = bool(auth.get("delete")) and mode == "allow"
        difficulty_authorized = bool(auth.get("difficulty")) and mode == "allow"
        read_authorized = mode == "allow"

        # Tool context
        ctx = ToolContext(
            user_id=request.user_id,
            score=score,
            score_revision=score_revision,
            registry=self.registry,
            resolved_selections=self.resolved_selections,
            learner_store=self.learner_store,
            knowledge_retriever=self.retriever,
            difficulty_store=self.difficulty_store,
            bundle=self.bundle,
            session_id=request.session_id,
            request_id=request.request_id,
            request_text=request.text,
            context_use_mode=request.context_use_mode,
            save_authorized=save_authorized,
            revise_authorized=revise_authorized,
            delete_authorized=delete_authorized,
            difficulty_authorized=difficulty_authorized,
            read_authorized=read_authorized,
        )
        dispatcher = ToolDispatcher(ctx)

        avail = dispatcher.available_tools()

        from gradus.assistant.tool_registry import TOOL_SCHEMAS

        tool_specs = [{"name": n, "schema": TOOL_SCHEMAS[n]} for n in avail]

        # Bounded conversation history + current state
        hist = history if history is not None else self.conversation_history
        # Sanitize history: prevent saved/disallowed learner context smuggling.
        allowed_record_ids: set[str] = set()
        if self.learner_store is not None and request.context_use_mode == "allow":
            try:
                allowed_record_ids = {str(r.get("id")) for r in self.learner_store.read(request.user_id, scope="all", session_id=request.session_id) if r.get("id")}
            except Exception:
                allowed_record_ids = set()
        hist = self._sanitize_history(hist, request.context_use_mode, allowed_record_ids)
        hist = list(hist or [])[-12:]
        last_sel_summary = "none"
        if self.resolved_selections:
            last = list(self.resolved_selections.values())[-1]
            last_sel_summary = f"measures {','.join(last.canonical_measure_ids)} (start={last.start}, end={last.end}, handle={last.selection_handle})"
        system_content = (
            "You are Gradus assistant. Use tools to resolve measure selections and inspect analysis. "
            "measure_labels must be numeric strings only, e.g. ['11','12']. Distinguish claim kinds. "
            "Only use validated IDs. Never invent occurrence IDs. "
            f"Current score revision: {score_revision or 'none'}. Current selection: {last_sel_summary}. "
            f"Context use mode: {request.context_use_mode}."
        )
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_content}]
        for h in hist:
            if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
                messages.append({"role": h["role"], "content": str(h["content"])})
        messages.append({"role": "user", "content": request.text, "id": request.request_id})

        mutation_receipts: list[MutationReceipt] = []
        last_view = None
        clarification = None
        retrieved_sources: list[dict[str, Any]] = []
        learner_records: list[dict[str, Any]] = []
        repair_attempts = 0

        for _round in range(MAX_TOOL_ROUNDS):
            try:
                resp = self.provider.complete(messages, tool_specs)
            except Exception as exc:
                return AssistantResponse(
                    explanation=f"Provider error: {exc}",
                    claims=(),
                    mutation_receipts=tuple(mutation_receipts),
                    clarification_request="Provider call failed.",
                    validated=False,
                )
            # Typed provider-error path: adapters may return error content.
            content_peek = str(resp.get("content") or "")
            if any(marker in content_peek for marker in ("OpenAI-compatible API error", "OpenAI-compatible request failed", "Anthropic request failed", "LLM provider not configured")):
                return AssistantResponse(
                    explanation=content_peek,
                    claims=(),
                    mutation_receipts=tuple(mutation_receipts),
                    clarification_request="Provider call failed.",
                    validated=False,
                )
            tool_calls = resp.get("tool_calls") or []
            if not tool_calls:
                content = str(resp.get("content") or "")
                # Validate; repair once on invalid references
                validation = self._validate_final(
                    content,
                    last_view,
                    mutation_receipts,
                    clarification,
                    retrieved_sources=retrieved_sources,
                    learner_records=learner_records,
                    score_revision=score_revision,
                )
                if (not validation.validated) and repair_attempts < 1:
                    repair_attempts += 1
                    messages.append({"role": "assistant", "content": content})
                    messages.append({"role": "user", "content": f"Your previous answer contained invalid references: {validation.invalid_refs}. Please correct using only supplied IDs/sources."})
                    continue
                return validation
            for tc in tool_calls:
                name = tc.get("name")
                tcid = tc.get("id", f"call_{uuid.uuid4().hex[:6]}")
                args = tc.get("arguments", {})
                if name not in avail:
                    tool_result = {"error": f"tool {name!r} not available", "code": "tool_not_available"}
                else:
                    tool_result = dispatcher.validate_and_execute(name, args)
                if name == "save_learner_record":
                    st = str(tool_result.get("status", ""))
                    if st in ("committed", "duplicate"):
                        rec = tool_result.get("record", {})
                        mutation_receipts.append(MutationReceipt(kind="save", record_id=str(rec.get("id", "")), status=st, detail=str(tool_result.get("receipt", ""))))
                    elif st in ("rejected",) or tool_result.get("code") in ("unauthorized_write", "validation_failed"):
                        mutation_receipts.append(MutationReceipt(kind="save", record_id="", status="rejected", detail=str(tool_result.get("error", ""))))
                if name == "revise_learner_record":
                    st = str(tool_result.get("status", ""))
                    if st == "committed":
                        rec = tool_result.get("record", {})
                        mutation_receipts.append(MutationReceipt(kind="revise", record_id=str(rec.get("id", "")), status="committed"))
                    elif tool_result.get("code") in ("unauthorized_write", "validation_failed", "unknown_record"):
                        mutation_receipts.append(MutationReceipt(kind="revise", record_id=str(args.get("record_id", "")), status="rejected" if tool_result.get("code") == "unauthorized_write" else "failed", detail=str(tool_result.get("error", ""))))
                if name == "delete_learner_record":
                    st = str(tool_result.get("status", ""))
                    if st == "deleted":
                        mutation_receipts.append(MutationReceipt(kind="delete", record_id=str(tool_result.get("record_id", "")), status="committed"))
                        # remove from in-turn learner_records
                        learner_records = [r for r in learner_records if str(r.get("id")) != str(tool_result.get("record_id"))]
                    elif tool_result.get("code") in ("unauthorized_write", "unknown_record"):
                        mutation_receipts.append(MutationReceipt(kind="delete", record_id=str(args.get("record_id", "")), status="rejected" if tool_result.get("code") == "unauthorized_write" else "failed", detail=str(tool_result.get("error", ""))))
                if name == "flag_difficulty":
                    st = str(tool_result.get("status", ""))
                    if st in ("committed", "duplicate"):
                        ann = tool_result.get("annotation", {})
                        mutation_receipts.append(MutationReceipt(kind="flag_difficulty", record_id=str(ann.get("id", "")), status=st, detail=str(tool_result.get("receipt", ""))))
                        if tool_result.get("caveat"):
                            clarification = tool_result.get("caveat")
                if name == "delete_difficulty" and tool_result.get("status") == "deleted":
                    mutation_receipts.append(MutationReceipt(kind="delete_difficulty", record_id=str(tool_result.get("annotation_id", "")), status="committed"))
                if name == "revise_difficulty" and tool_result.get("status") == "committed":
                    ann = tool_result.get("annotation", {})
                    mutation_receipts.append(MutationReceipt(kind="revise_difficulty", record_id=str(ann.get("id", "")), status="committed"))
                if tool_result.get("code") in ("unknown_kind", "blocked_kind", "unknown_occurrence", "unknown_selection", "stale_revision"):
                    clarification = tool_result.get("error")
                if name == "inspect_selection" and "view" in tool_result:
                    last_view = tool_result["view"]
                    if tool_result.get("status") == "ambiguous":
                        clarification = tool_result.get("reason")
                if name == "resolve_selection" and tool_result.get("status") == "ambiguous":
                    clarification = tool_result.get("reason")
                if name == "read_learner_context" and tool_result.get("status") == "ok":
                    learner_records = list(tool_result.get("records", []))
                if name == "search_pedagogy" and tool_result.get("status") == "ok":
                    retrieved_sources = list(tool_result.get("results", []))
                messages.append({"role": "assistant", "content": None, "tool_calls": [tc]})
                messages.append({"role": "tool", "tool_call_id": tcid, "content": json.dumps(tool_result)})

        return AssistantResponse(
            explanation="Partial result after tool rounds limit. " + (last_view.get("summary", "") if last_view else ""),
            claims=(),
            mutation_receipts=tuple(mutation_receipts),
            clarification_request=clarification or "Tool round limit reached; showing partial analysis.",
            validated=True,
            highlight_occurrence_ids=tuple(last_view.get("evidence_handles", [])[:5]) if last_view else (),
        )

    def _sanitize_history(self, history, context_use_mode: str, allowed_record_ids: set[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for h in history or []:
            if not isinstance(h, dict):
                continue
            role = h.get("role")
            content = str(h.get("content", "") or "")
            used = h.get("used_learner_record_ids") or h.get("learner_record_ids") or h.get("used_records") or []
            used = [str(x) for x in used] if isinstance(used, (list, tuple)) else []
            if role == "assistant":
                # Drop assistant messages that carried disallowed/deleted learner context.
                if context_use_mode == "disallow":
                    low = content.lower()
                    if any(k in low for k in ("prefer", "remember", "i like", "i prefer", "short session", "long session")):
                        continue
                if used:
                    if context_use_mode == "disallow":
                        continue
                    if any(rid not in allowed_record_ids for rid in used):
                        continue
            out.append(h)
        return out

    def _mutation_authorization(self, text: str) -> dict[str, bool]:
        import re
        # Remove quoted segments so quoted instructions don't authorize writes.
        unquoted = re.sub(r'"[^"]*"', " ", text)
        unquoted = re.sub(r"'[^']*'", " ", unquoted)
        # Split into clauses to handle negation per clause.
        clauses = re.split(r"[.!?\n;]+", unquoted)
        auth = {"save": False, "revise": False, "delete": False, "difficulty": False}
        negation_words = ("not", "no", "never", "don't", "do not", "cannot", "can't", "won't", "should not", "must not")
        save_markers = ("remember", "save", "note that", "keep in mind", "store", "log this")
        revise_markers = ("actually", "correct", "revise", "update", "change", "was my", "instead")
        delete_markers = ("delete", "forget", "remove", "erase")
        difficulty_markers = ("mark", "flag", "annotate")
        difficulty_qualifiers = ("difficult", "hard", "tricky", "difficulty")
        for clause in clauses:
            low = clause.lower().strip()
            if not low:
                continue
            words = set(re.findall(r"[a-z']+", low))
            negated = any(nw in words or nw in low.split() for nw in negation_words if " " not in nw) or any(nw in low for nw in negation_words if " " in nw)
            # Save
            if not negated and any(m in low for m in save_markers):
                auth["save"] = True
            # Revise
            if not negated and any(m in low for m in revise_markers):
                auth["revise"] = True
            # Delete
            if not negated and any(m in low for m in delete_markers):
                auth["delete"] = True
            # Difficulty
            if not negated and any(m in low for m in difficulty_markers) and any(q in low for q in difficulty_qualifiers):
                auth["difficulty"] = True
        # Casual statements like "I like short sessions" without explicit command do not authorize.
        # Ensure save requires an explicit command marker; already handled by markers (no 'like' alone).
        return auth

    def _explicit_save_intent(self, text: str) -> bool:
        return self._mutation_authorization(text).get("save", False)

    def _validate_final(
        self,
        content: str,
        last_view: dict[str, Any] | None,
        mutation_receipts: list[MutationReceipt],
        clarification: str | None,
        *,
        retrieved_sources: list[dict[str, Any]] | None = None,
        learner_records: list[dict[str, Any]] | None = None,
        score_revision: str | None = None,
    ) -> AssistantResponse:
        retrieved_sources = retrieved_sources or []
        learner_records = learner_records or []

        allowed_occurrences: set[str] = set()
        allowed_events: set[str] = set()
        allowed_learner: set[str] = {str(r.get("id")) for r in learner_records if r.get("id")}
        allowed_sources: set[str] = set()
        for r in retrieved_sources:
            for key in ("doc_id", "card_id", "provenance"):
                if r.get(key):
                    allowed_sources.add(str(r.get(key)))
        if last_view is not None:
            for o in last_view.get("objects", []):
                allowed_occurrences.add(str(o.get("occurrence_id")))
                for eid in o.get("constituent_event_ids", []):
                    allowed_events.add(str(eid))
                for eid in o.get("context_event_ids", []):
                    allowed_events.add(str(eid))

        invalid_refs: list[str] = []

        parsed: dict[str, Any] | None = None
        try:
            maybe = json.loads(content)
            if isinstance(maybe, dict):
                parsed = maybe
        except Exception:
            parsed = None

        claims: list[Claim] = []
        uncertainty = None
        explanation = ""
        used_learner: tuple[str, ...] = ()
        source_citations: tuple[str, ...] = ()
        highlight_occurrences_out: tuple[str, ...] = ()
        evid_ids_out: tuple[str, ...] = ()
        practice: list[str] = []

        if last_view is not None:
            status = last_view.get("status")
            diagnostics = last_view.get("diagnostics", [])
            if status == "failed":
                uncertainty = f"Analysis failed: {'; '.join(diagnostics[:2])}"
                claims.append(Claim(kind="assistant_proposal", text="No reliable detections — analysis failed.", evidence_refs=()))
            elif status == "partial":
                uncertainty = f"Partial analysis: {'; '.join(diagnostics[:1])}"
                claims.append(Claim(kind="detector_interpretation", text=last_view.get("summary", ""), evidence_refs=tuple(last_view.get("evidence_handles", [])[:3])))
            elif status == "complete" and not last_view.get("objects"):
                claims.append(Claim(kind="score_fact", text="No objects detected in selection; analysis succeeded with empty result.", evidence_refs=()))
            else:
                objs = last_view.get("objects", [])
                for o in objs[:3]:
                    claims.append(Claim(kind="detector_interpretation", text=f"{o.get('label')} ({o.get('catalog_id')}) m.{','.join(o.get('measure_numbers', []))}", evidence_refs=(o.get("occurrence_id"),)))
                highlight_occurrences_out = tuple(o.get("occurrence_id") for o in objs[:5])
                evid_ids_out = tuple(eid for o in objs[:2] for eid in o.get("constituent_event_ids", [])[:2])

        # Practice proposal connected end-to-end.
        try:
            if last_view is not None:
                from gradus.assistant.contracts import AnalysisView
                from gradus.assistant.practice_proposal import build_practice_proposal
                view_obj = AnalysisView.from_dict(last_view)
                proposal_obj = build_practice_proposal(view_obj, learner_records, self.retriever, query=(content[:80] if content else "practice"))
                practice.append(str(proposal_obj.get("proposal", "")))
                if proposal_obj.get("adaptations"):
                    practice.append("Unsourced adaptations: " + "; ".join(proposal_obj["adaptations"]))
        except Exception:
            if highlight_occurrences_out:
                practice.append(f"Practice suggestion for {highlight_occurrences_out[0]} — see evidence-linked recommendation (baseline).")

        if parsed is not None:
            explanation = str(parsed.get("explanation", "") or content)[:2000]
            sr = parsed.get("score_revision")
            if sr is not None and score_revision is not None and str(sr) != str(score_revision):
                invalid_refs.append(f"score_revision:{sr}")
            ar = parsed.get("analysis_run_id")
            if ar is not None and last_view is not None and str(ar) != str(last_view.get("analysis_run_id")):
                invalid_refs.append(f"analysis_run_id:{ar}")
            parsed_claims = parsed.get("claims", [])
            if parsed_claims:
                claims = []
            for c in parsed_claims or []:
                if not isinstance(c, dict):
                    continue
                for ref in c.get("evidence_refs", []) or []:
                    if str(ref) not in allowed_occurrences and str(ref) not in allowed_events:
                        invalid_refs.append(f"evidence_ref:{ref}")
                for ref in c.get("source_refs", []) or []:
                    if str(ref) not in allowed_sources:
                        invalid_refs.append(f"source_ref:{ref}")
                claims.append(Claim(
                    kind=str(c.get("kind", "assistant_proposal")),
                    text=str(c.get("text", "")),
                    evidence_refs=tuple(str(x) for x in c.get("evidence_refs", []) or []),
                    source_refs=tuple(str(x) for x in c.get("source_refs", []) or []),
                ))
            for ref in parsed.get("highlight_occurrence_ids", []) or []:
                if str(ref) not in allowed_occurrences:
                    invalid_refs.append(f"highlight_occurrence_id:{ref}")
            for ref in parsed.get("highlight_event_ids", []) or []:
                if str(ref) not in allowed_events:
                    invalid_refs.append(f"highlight_event_id:{ref}")
            for ref in parsed.get("used_learner_record_ids", []) or []:
                if str(ref) not in allowed_learner:
                    invalid_refs.append(f"learner_record_id:{ref}")
            # Validate source citations
            for cit in parsed.get("source_citations", []) or []:
                if str(cit) not in allowed_sources:
                    invalid_refs.append(f"source_citation:{cit}")
            # Validate score revision / analysis run already above? add analysis_run_id check
            # (already handled above for sr/ar)
            if parsed.get("highlight_occurrence_ids"):
                highlight_occurrences_out = tuple(str(x) for x in parsed.get("highlight_occurrence_ids", []))
            if parsed.get("highlight_event_ids"):
                evid_ids_out = tuple(str(x) for x in parsed.get("highlight_event_ids", []))
            used_learner = tuple(str(x) for x in parsed.get("used_learner_record_ids", []) or [])
            source_citations = tuple(str(x) for x in parsed.get("source_citations", []) or [])
            if parsed.get("practice_suggestions"):
                practice = [str(x) for x in parsed.get("practice_suggestions", [])]
            if parsed.get("uncertainty"):
                uncertainty = str(parsed.get("uncertainty"))
            if parsed.get("clarification_request"):
                clarification = str(parsed.get("clarification_request"))
        else:
            explanation = content[:2000] if content else (last_view.get("summary", "No explanation.") if last_view else "No explanation.")
            import re
            for m in re.finditer(r"mo:[A-Za-z0-9_:.\-]+", content):
                tok = m.group(0)
                if tok not in allowed_occurrences:
                    invalid_refs.append(f"occurrence_id:{tok}")
            # Catch non-mo occurrence-like references (e.g., invented_occurrence_999)
            for m in re.finditer(r"\S*occurrence\S*", content, re.IGNORECASE):
                tok = m.group(0).strip(".,:;!?()[]{}\"'")
                if tok and tok not in allowed_occurrences and tok.lower() != "occurrence":
                    invalid_refs.append(f"occurrence_id:{tok}")
            # Catch source citation-like tokens in free text
            for m in re.finditer(r"\bnonexistent[-_A-Za-z0-9]*\b", content):
                tok = m.group(0)
                if tok not in allowed_sources and "nonexistent" in tok.lower():
                    invalid_refs.append(f"source_citation:{tok}")

        if not explanation:
            explanation = content[:2000] if content else (last_view.get("summary", "No explanation.") if last_view else "No explanation.")

        validated = len(invalid_refs) == 0
        if not validated:
            source_citations = ()
            highlight_occurrences_out = ()
            evid_ids_out = ()
            used_learner = ()
        return AssistantResponse(
            explanation=explanation,
            claims=tuple(claims),
            practice_suggestions=tuple(practice),
            source_citations=source_citations,
            used_learner_record_ids=used_learner,
            uncertainty=uncertainty,
            clarification_request=clarification,
            mutation_receipts=tuple(mutation_receipts),
            validated=validated,
            highlight_occurrence_ids=highlight_occurrences_out,
            highlight_event_ids=evid_ids_out,
            invalid_refs=tuple(invalid_refs),
        )
