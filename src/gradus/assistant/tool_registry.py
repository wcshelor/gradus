"""Schema-validated tool dispatcher with authorization and domain validation."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from gradus.assistant.contracts import AnalysisView, ResolvedSelection
from gradus.assistant.analysis_adapter import build_analysis_view
from gradus.assistant.score_registry import ScoreRegistry
from gradus.assistant.selection_resolver import Ambiguity, resolve_selection
from gradus.assistant.contracts import SelectionRequest
from gradus.normalize.schema import ScoreIR
from gradus.score_understanding.models import SemanticBundle
from gradus.score_understanding import build_semantic_bundle


TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "resolve_selection": {
        "type": "object",
        "required": ["original_phrase"],
        "properties": {
            "original_phrase": {"type": "string", "maxLength": 500},
            "measure_labels": {"type": "array", "items": {"type": "string"}, "maxItems": 64, "description": "Numeric measure labels as strings. For a range, provide only the inclusive start and end labels, e.g. ['11','15']; never expand the range."},
            "staff": {"type": ["integer", "null"]},
            "voice": {"type": ["string", "null"]},
            "beat_start": {"type": ["string", "null"]},
            "beat_end": {"type": ["string", "null"]},
            "relative_to": {"type": ["string", "null"]},
            "portion": {"type": ["string", "null"], "enum": ["first_half", "second_half", None]},
        },
        "additionalProperties": False,
    },
    "inspect_selection": {
        "type": "object",
        "required": ["selection_handle"],
        "properties": {
            "selection_handle": {"type": "string"},
        },
        "additionalProperties": False,
    },
    "get_object_evidence": {
        "type": "object",
        "required": ["occurrence_ids"],
        "properties": {
            "occurrence_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
            "analysis_run_id": {"type": ["string", "null"]},
        },
        "additionalProperties": False,
    },
    "read_learner_context": {
        "type": "object",
        "required": [],
        "properties": {
            "scope": {"type": "string", "enum": ["preferences", "reports", "journal", "all"]},
            "piece_id": {"type": ["string", "null"]},
        },
        "additionalProperties": False,
    },
    "save_learner_record": {
        "type": "object",
        "required": ["kind", "verbatim_text", "source_message_id"],
        "properties": {
            "kind": {"type": "string", "enum": ["preference", "goal", "report", "journal"]},
            "verbatim_text": {"type": "string", "maxLength": 1000},
            "normalized_value": {"type": ["string", "null"]},
            "source_message_id": {"type": "string"},
            "idempotency_key": {"type": "string"},
            "scope_piece_id": {"type": ["string", "null"]},
            "persistence": {"type": "string", "enum": ["durable", "session"]},
        },
        "additionalProperties": False,
    },
    "revise_learner_record": {
        "type": "object",
        "required": ["record_id", "new_text"],
        "properties": {
            "record_id": {"type": "string"},
            "new_text": {"type": "string", "maxLength": 1000},
        },
        "additionalProperties": False,
    },
    "delete_learner_record": {
        "type": "object",
        "required": ["record_id"],
        "properties": {
            "record_id": {"type": "string"},
        },
        "additionalProperties": False,
    },
    "search_pedagogy": {
        "type": "object",
        "required": ["query"],
        "properties": {
            "query": {"type": "string", "maxLength": 300},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 10},
        },
        "additionalProperties": False,
    },
    "flag_difficulty": {
        "type": "object",
        "required": ["selection_handle", "verbatim_text"],
        "properties": {
            "selection_handle": {"type": "string"},
            "verbatim_text": {"type": "string", "maxLength": 1000},
            "normalized_kind": {"type": ["string", "null"]},
            "target_occurrence_id": {"type": ["string", "null"]},
            "target_component_id": {"type": ["string", "null"]},
            "basis": {"type": "string", "enum": ["subjective", "detector_grounded"]},
            "idempotency_key": {"type": "string"},
        },
        "additionalProperties": False,
    },
    "read_difficulties": {
        "type": "object",
        "required": [],
        "properties": {
            "selection_handle": {"type": ["string", "null"]},
        },
        "additionalProperties": False,
    },
    "delete_difficulty": {
        "type": "object",
        "required": ["annotation_id"],
        "properties": {
            "annotation_id": {"type": "string"},
        },
        "additionalProperties": False,
    },
    "revise_difficulty": {
        "type": "object",
        "required": ["annotation_id", "new_text"],
        "properties": {
            "annotation_id": {"type": "string"},
            "new_text": {"type": "string", "maxLength": 1000},
            "new_kind": {"type": ["string", "null"]},
        },
        "additionalProperties": False,
    },
}


def _validate_schema(schema: dict[str, Any], args: dict[str, Any]) -> tuple[bool, str]:
    # Minimal validation without jsonschema dependency
    required = schema.get("required", [])
    for r in required:
        if r not in args:
            return False, f"missing required field {r!r}"
    props = schema.get("properties", {})
    for k, v in args.items():
        if k not in props:
            if not schema.get("additionalProperties", True):
                return False, f"unexpected field {k!r}"
            continue
        spec = props[k]
        typ = spec.get("type")
        if typ is not None:
            # typ may be list
            types = [typ] if isinstance(typ, str) else typ
            ok = False
            for t in types:
                if t == "string" and isinstance(v, str):
                    ok = True
                elif t == "integer" and isinstance(v, int):
                    ok = True
                elif t == "array" and isinstance(v, list):
                    ok = True
                elif t == "null" and v is None:
                    ok = True
                elif t == "object" and isinstance(v, dict):
                    ok = True
            if not ok:
                return False, f"field {k!r} wrong type {type(v).__name__} expected {typ}"
        if "maxLength" in spec and isinstance(v, str):
            if len(v) > spec["maxLength"]:
                return False, f"field {k!r} exceeds maxLength {spec['maxLength']}"
        if "maxItems" in spec and isinstance(v, list):
            if len(v) > spec["maxItems"]:
                return False, f"field {k!r} exceeds maxItems"
        if "enum" in spec:
            if v not in spec["enum"]:
                return False, f"field {k!r} value {v!r} not in enum"
        if "minimum" in spec and isinstance(v, int):
            if v < spec["minimum"]:
                return False, f"field {k!r} below minimum"
        if "maximum" in spec and isinstance(v, int):
            if v > spec["maximum"]:
                return False, f"field {k!r} above maximum"
    return True, ""


@dataclass(slots=True)
class ToolContext:
    user_id: str
    score: ScoreIR | None
    score_revision: str | None
    registry: ScoreRegistry
    resolved_selections: dict[str, ResolvedSelection]
    learner_store: Any | None = None
    knowledge_retriever: Any | None = None
    difficulty_store: Any | None = None
    bundle: Any | None = None
    analysis_cache: dict[str, AnalysisView] = None  # type: ignore
    session_id: str | None = None
    request_id: str | None = None
    request_text: str = ""
    context_use_mode: str = "allow"
    save_authorized: bool = False
    revise_authorized: bool = False
    delete_authorized: bool = False
    difficulty_authorized: bool = False
    read_authorized: bool = True
    # Target binding for mutation authorization (empty => legacy allow when flags true)
    authorized_record_ids: set[str] | None = None
    authorized_difficulty_ids: set[str] | None = None
    authorized_selection_handles: set[str] | None = None
    # retained analysis runs for evidence scoping
    analysis_runs: dict[str, Any] = None  # type: ignore
    occurrence_run: dict[str, str] = None  # type: ignore

    def __post_init__(self) -> None:
        if self.analysis_cache is None:
            object.__setattr__(self, "analysis_cache", {})
        if self.analysis_runs is None:
            object.__setattr__(self, "analysis_runs", {})
        if self.occurrence_run is None:
            object.__setattr__(self, "occurrence_run", {})
        if self.authorized_record_ids is None:
            object.__setattr__(self, "authorized_record_ids", set())
        if self.authorized_difficulty_ids is None:
            object.__setattr__(self, "authorized_difficulty_ids", set())
        if self.authorized_selection_handles is None:
            object.__setattr__(self, "authorized_selection_handles", set())
        # Derive permissions from mode if not explicitly set
        if self.context_use_mode == "disallow":
            object.__setattr__(self, "read_authorized", False)
            object.__setattr__(self, "save_authorized", False)
            object.__setattr__(self, "revise_authorized", False)
            object.__setattr__(self, "delete_authorized", False)
            object.__setattr__(self, "difficulty_authorized", False)


class ToolDispatcher:
    def __init__(self, context: ToolContext) -> None:
        self.context = context
        # Track idempotency keys for save_learner_record dedup within this dispatcher lifetime
        self._seen_idempotency: set[str] = set()
        # Operation counter for deriving stable per-operation idempotency keys.
        self._mutation_counter: int = 0

    def available_tools(self, milestone: str = "A2") -> list[str]:
        # Expose tools according to actual configured capabilities (not milestone labels).
        tools = ["resolve_selection", "inspect_selection", "get_object_evidence"]
        if self.context.learner_store is not None:
            tools += ["read_learner_context", "save_learner_record", "revise_learner_record", "delete_learner_record"]
        if self.context.knowledge_retriever is not None:
            tools += ["search_pedagogy"]
        if self.context.difficulty_store is not None:
            tools += ["flag_difficulty", "read_difficulties", "delete_difficulty", "revise_difficulty"]
        return tools

    def validate_and_execute(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool not in TOOL_SCHEMAS:
            return {"error": f"unknown tool {tool!r}", "code": "unknown_tool"}
        ok, msg = _validate_schema(TOOL_SCHEMAS[tool], args)
        if not ok:
            return {"error": msg, "code": "schema_validation_failed"}
        # Authorization: all tools scoped to context.user_id
        # Retrieve learner records already scoped by store
        if tool == "resolve_selection":
            return self._exec_resolve_selection(args)
        if tool == "inspect_selection":
            return self._exec_inspect_selection(args)
        if tool == "get_object_evidence":
            return self._exec_get_object_evidence(args)
        if tool == "read_learner_context":
            return self._exec_read_learner_context(args)
        if tool == "save_learner_record":
            return self._exec_save_learner_record(args)
        if tool == "revise_learner_record":
            return self._exec_revise_learner_record(args)
        if tool == "delete_learner_record":
            return self._exec_delete_learner_record(args)
        if tool == "search_pedagogy":
            return self._exec_search_pedagogy(args)
        if tool == "flag_difficulty":
            return self._exec_flag_difficulty(args)
        if tool == "read_difficulties":
            return self._exec_read_difficulties(args)
        if tool == "delete_difficulty":
            return self._exec_delete_difficulty(args)
        if tool == "revise_difficulty":
            return self._exec_revise_difficulty(args)
        return {"error": "not implemented", "code": "not_implemented"}

    def _exec_resolve_selection(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.context.score is None or self.context.score_revision is None:
            return {"error": "no score selected", "code": "no_score"}
        # Defensive coercion for LLMs that send "null" strings or "measure 11"
        def _coerce_null(v):
            if isinstance(v, str) and v.strip().lower() in ("null", "none", ""):
                return None
            return v
        labels = []
        for x in args.get("measure_labels", ()) or ():
            s = str(x).strip()
            # extract trailing numeric token if LLM sent "measure 11"
            import re as _re
            m = _re.search(r"(\d+(?:[-.]\d+)?)", s)
            if m and ("measure" in s.lower() or "bar" in s.lower()):
                s = m.group(1)
            labels.append(s)
        # Some models expand a range into every label. The resolver's contract
        # is endpoint based, so collapse only a clearly ordered numeric list.
        if len(labels) > 2:
            try:
                nums = [int(label) for label in labels]
            except ValueError:
                nums = []
            if nums and all(b > a for a, b in zip(nums, nums[1:])):
                labels = [labels[0], labels[-1]]
        staff = _coerce_null(args.get("staff"))
        if isinstance(staff, str):
            try:
                staff = int(staff)
            except ValueError:
                staff = None
        voice = _coerce_null(args.get("voice"))
        from fractions import Fraction
        def _parse_beat(v):
            v = _coerce_null(v)
            if v is None:
                return None, None
            try:
                f = Fraction(str(v))
            except Exception:
                return None, "invalid_beat"
            if f < 1:
                return None, "invalid_beat"
            return f, None
        bs_raw = args.get("beat_start")
        be_raw = args.get("beat_end")
        beat_start, bs_err = _parse_beat(bs_raw)
        beat_end, be_err = _parse_beat(be_raw)
        if bs_err or be_err:
            return {"error": "invalid beat limit", "code": "invalid_beat", "detail": bs_err or be_err}
        current_sel = None
        rel = args.get("relative_to")
        if rel is not None:
            rel = _coerce_null(rel)
        if rel is not None and str(rel) in self.context.resolved_selections:
            current_sel = self.context.resolved_selections.get(str(rel))
        elif not labels and self.context.resolved_selections:
            current_sel = list(self.context.resolved_selections.values())[-1]
        portion = _coerce_null(args.get("portion"))
        if portion is not None and portion not in ("first_half", "second_half"):
            portion = None
        req = SelectionRequest(
            original_phrase=str(args.get("original_phrase", "")),
            measure_labels=tuple(labels),
            staff=staff,
            voice=voice,
            beat_start=beat_start,
            beat_end=beat_end,
            relative_to=rel,
            portion=portion,
        )
        res = resolve_selection(self.context.score, self.context.score_revision, req, current_selection=current_sel)
        if isinstance(res, Ambiguity):
            return {"status": "ambiguous", "reason": res.reason, "candidates": [c.to_dict() for c in res.candidates]}
        # Store handle
        self.context.resolved_selections[res.selection_handle] = res
        # Bind mutation authorization to selections resolved in this authorized request.
        if getattr(self.context, "difficulty_authorized", False):
            hs = getattr(self.context, "authorized_selection_handles", None)
            if hs is None:
                hs = set()
                object.__setattr__(self.context, "authorized_selection_handles", hs)
            hs.add(res.selection_handle)
        return {"status": "resolved", "selection": res.to_dict()}

    def _exec_inspect_selection(self, args: dict[str, Any]) -> dict[str, Any]:
        handle = str(args["selection_handle"])
        sel = self.context.resolved_selections.get(handle)
        if sel is None:
            return {"error": f"unknown selection_handle {handle!r} (stale or invalid)", "code": "unknown_selection"}
        # Check that score revision matches stored score
        if self.context.score is None:
            return {"error": "no score", "code": "no_score"}
        # Validate that handle's revision hasn't become stale due to score update
        if sel.score_revision != self.context.score_revision:
            return {"error": "stale revision", "code": "stale_revision", "detail": f"selection revision {sel.score_revision} != current {self.context.score_revision}"}
        cache_key = f"{sel.score_revision}:{handle}:{sel.start}:{sel.end}"
        if cache_key in self.context.analysis_cache:
            view = self.context.analysis_cache[cache_key]
            return {"status": view.status, "view": view.to_dict()}
        bundle = getattr(self.context, "bundle", None)
        if bundle is None or getattr(bundle, "_score_revision", None) not in (None, sel.score_revision):
            # build bundle once and retain
            from gradus.score_understanding import build_semantic_bundle
            try:
                bundle = build_semantic_bundle(self.context.score)
            except Exception as exc:
                bundle = None
            self.context.bundle = bundle
        view = build_analysis_view(self.context.score, sel, self.context.registry, bundle=bundle)
        self.context.analysis_cache[cache_key] = view
        # Register retained analysis run
        try:
            run_entry = {
                "score_revision": view.score_revision,
                "analysis_run_id": view.analysis_run_id,
                "view": view.to_dict(),
                "bundle": bundle,
                "occurrence_ids": {o.occurrence_id for o in view.objects},
            }
            self.context.analysis_runs[view.analysis_run_id] = run_entry
            for o in view.objects:
                self.context.occurrence_run[o.occurrence_id] = view.analysis_run_id
        except Exception:
            pass
        # Bound retained runs deliberately.
        try:
            while len(self.context.analysis_runs) > 20:
                old_rid = next(iter(self.context.analysis_runs))
                del self.context.analysis_runs[old_rid]
                for k in [k for k, v in self.context.occurrence_run.items() if v == old_rid]:
                    del self.context.occurrence_run[k]
        except Exception:
            pass
        return {"status": view.status, "view": view.to_dict()}

    def _exec_get_object_evidence(self, args: dict[str, Any]) -> dict[str, Any]:
        ids: list[str] = [str(x) for x in args.get("occurrence_ids", [])]
        if self.context.score is None:
            return {"error": "no score", "code": "no_score"}
        run_id_arg = args.get("analysis_run_id")
        if run_id_arg is not None:
            run_id_arg = str(run_id_arg)
        # Determine retained analysis run for these references.
        run_ids: set[str] = set()
        for oid in ids:
            rid = self.context.occurrence_run.get(oid)
            if rid is not None:
                run_ids.add(rid)
        if run_id_arg is not None:
            run_ids = {run_id_arg}
        if len(run_ids) > 1:
            return {"error": "references span multiple analysis runs", "code": "mismatched_analysis_run", "missing_ids": []}
        run_id = next(iter(run_ids), None)
        if run_id is None:
            missing = list(ids)
            return {"status": "rejected", "code": "unknown_or_stale_reference", "evidence": [], "missing_ids": missing, "error": f"unknown or stale occurrence_ids {missing}"}
        if run_id not in self.context.analysis_runs:
            missing = list(ids)
            return {"status": "rejected", "code": "unknown_or_stale_reference", "evidence": [], "missing_ids": missing, "error": f"unknown or stale occurrence_ids {missing}"}
        run = self.context.analysis_runs[run_id]
        if str(run.get("score_revision")) != str(self.context.score_revision):
            return {"status": "rejected", "code": "stale_reference", "evidence": [], "missing_ids": list(ids), "error": "stale score revision"}
        bundle = run.get("bundle")
        view = run.get("view", {})
        allowed_ids = set(run.get("occurrence_ids", set()))
        occ_map = {}
        if bundle is not None:
            occ_map = {o.occurrence_id: o for o in getattr(bundle, "musical_objects", [])}
        # If an id not in retained run -> stale/unknown
        missing: list[str] = []
        out: list[dict[str, Any]] = []
        for oid in ids:
            if oid not in allowed_ids:
                missing.append(oid)
                continue
            obj = occ_map.get(oid)
            if obj is None:
                # try view objects for label but no events
                missing.append(oid)
                continue
            ev_ids = list(obj.constituent_event_ids or obj.evidence_event_ids)[:20]
            ev_map = {e.event_id: e for e in getattr(bundle, "events", [])}
            events = []
            for eid in ev_ids:
                ev = ev_map.get(eid)
                if ev is not None:
                    events.append(ev.to_dict())
            out.append({
                "occurrence_id": oid,
                "object_id": obj.object_id,
                "label": obj.label,
                "analysis_run_id": run_id,
                "score_revision": run.get("score_revision"),
                "evidence_events": events[:10],
                "payload": dict(obj.payload),
                "caveats": list(obj.caveats),
            })
        if missing:
            return {"status": "partial", "evidence": out, "missing_ids": missing, "error": f"unknown occurrence_ids {missing}"}
        return {"status": "ok", "evidence": out, "analysis_run_id": run_id, "score_revision": run.get("score_revision")}

    def _exec_read_learner_context(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.context.learner_store is None:
            return {"error": "learner store unavailable", "code": "no_store"}
        if not self.context.read_authorized:
            return {"error": "context read not permitted for this request", "code": "context_read_not_allowed", "records": []}
        scope = args.get("scope", "all")
        records = self.context.learner_store.read(self.context.user_id, scope=scope, session_id=self.context.session_id)
        return {"status": "ok", "records": records[:10]}

    def _exec_save_learner_record(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.context.learner_store is None:
            return {"error": "learner store unavailable", "code": "no_store"}
        if not self.context.save_authorized:
            return {"error": "saving learner context not authorized for this request", "code": "unauthorized_write"}
        # Bind source message to actual request; ignore model-supplied provenance.
        source_message_id = self.context.request_id or self.context.session_id or "unknown_request"
        # Derive idempotency entirely in application code: stable request identity
        # plus a deterministic per-operation counter. Model-supplied keys ignored.
        self._mutation_counter += 1
        idem = f"{self.context.request_id or self.context.session_id or 'unknown_request'}:save_learner_record:{self._mutation_counter}"
        if idem in self._seen_idempotency:
            return {"status": "duplicate", "detail": "idempotency key already seen"}
        try:
            rec = self.context.learner_store.save(
                user_id=self.context.user_id,
                kind=str(args["kind"]),
                verbatim_text=str(args["verbatim_text"]),
                normalized_value=args.get("normalized_value"),
                source_message_id=source_message_id,
                idempotency_key=str(idem),
                scope_piece_id=args.get("scope_piece_id"),
                persistence=str(args.get("persistence", "durable")),
                session_id=self.context.session_id,
            )
        except ValueError as exc:
            return {"error": str(exc), "code": "validation_failed"}
        # Detect duplicate by comparing? Store returns existing row for duplicate key.
        self._seen_idempotency.add(str(idem))
        status = "duplicate" if not rec.get("_created", True) else "committed"
        return {"status": status, "record": rec, "receipt": f"saved {rec['kind']} {rec['id']}" + (" (duplicate)" if status == "duplicate" else "")}

    def _exec_revise_learner_record(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.context.learner_store is None:
            return {"error": "no_store", "code": "no_store"}
        if not self.context.revise_authorized:
            return {"error": "revising learner context not authorized", "code": "unauthorized_write"}
        auth_ids = getattr(self.context, "authorized_record_ids", set()) or set()
        if auth_ids and str(args.get("record_id")) not in auth_ids:
            return {"error": "mutation target not authorized for this request", "code": "unauthorized_target"}
        try:
            rec = self.context.learner_store.revise(self.context.user_id, str(args["record_id"]), str(args["new_text"]), session_id=self.context.session_id)
        except KeyError:
            return {"error": "unknown record_id", "code": "unknown_record"}
        return {"status": "committed", "record": rec}

    def _exec_delete_learner_record(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.context.learner_store is None:
            return {"error": "no_store", "code": "no_store"}
        if not self.context.delete_authorized:
            return {"error": "deleting learner context not authorized", "code": "unauthorized_write"}
        auth_ids = getattr(self.context, "authorized_record_ids", set()) or set()
        if auth_ids and str(args.get("record_id")) not in auth_ids:
            return {"error": "mutation target not authorized for this request", "code": "unauthorized_target"}
        try:
            self.context.learner_store.delete(self.context.user_id, str(args["record_id"]), session_id=self.context.session_id)
        except KeyError:
            return {"error": "unknown record_id", "code": "unknown_record"}
        return {"status": "deleted", "record_id": str(args["record_id"])}

    def _exec_search_pedagogy(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.context.knowledge_retriever is None:
            return {"error": "knowledge unavailable", "code": "no_knowledge"}
        query = str(args["query"])
        max_results = int(args.get("max_results", 5))
        results = self.context.knowledge_retriever.search(query, max_results=max_results)
        return {"status": "ok", "results": results}

    def _exec_flag_difficulty(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.context.difficulty_store is None:
            return {"error": "difficulty store unavailable", "code": "no_store"}
        if not self.context.difficulty_authorized:
            return {"error": "difficulty annotation not authorized", "code": "unauthorized_write"}
        auth_handles = getattr(self.context, "authorized_selection_handles", set()) or set()
        handle = str(args["selection_handle"])
        if auth_handles and handle not in auth_handles:
            return {"error": "mutation target not authorized for this request", "code": "unauthorized_target"}
        sel = self.context.resolved_selections.get(handle)
        if sel is None:
            return {"error": f"unknown selection_handle {handle!r}", "code": "unknown_selection"}
        if sel.score_revision != self.context.score_revision:
            return {"error": "stale revision", "code": "stale_revision"}
        # Validate occurrence if supplied — must be in view
        occ = args.get("target_occurrence_id")
        if occ is not None:
            # Build view (or use cache) to validate
            cache_key = f"{sel.score_revision}:{handle}:{sel.start}:{sel.end}"
            view = self.context.analysis_cache.get(cache_key)
            if view is None:
                view = build_analysis_view(self.context.score, sel, self.context.registry, bundle=getattr(self.context, "bundle", None))  # type: ignore
                self.context.analysis_cache[cache_key] = view
            valid_ids = {o.occurrence_id for o in view.objects}
            if occ not in valid_ids:
                return {"error": f"unknown occurrence_id {occ!r} for this selection (stale or not in view)", "code": "unknown_occurrence"}
        # Validate normalized_kind against allowlist if provided
        kind = args.get("normalized_kind")
        if kind is not None:
            from gradus.score_understanding.models import CATALOG_OBJECT_IDS, OBJECT_DIMENSIONS
            dims = set()
            for v in OBJECT_DIMENSIONS.values():
                dims.update(v)
            allowed = set(CATALOG_OBJECT_IDS) | dims
            if kind not in allowed:
                # Block deprecated physical
                from gradus.score_understanding.models import OBJECT_CATEGORY
                if OBJECT_CATEGORY.get(kind) == "deprecated_physical":
                    return {"error": f"deprecated kind {kind!r} blocked (no fingering inference)", "code": "blocked_kind"}
                return {"error": f"unknown kind {kind!r}", "code": "unknown_kind"}
            # Also block deprecated physical even if allowed via synonym path — already handled
            from gradus.score_understanding.models import OBJECT_CATEGORY
            if OBJECT_CATEGORY.get(kind) == "deprecated_physical":
                return {"error": f"blocked kind {kind!r}", "code": "blocked_kind"}
        # Validate kind parser fallback — keep store as is
        self._mutation_counter += 1
        _diff_idem = f"{self.context.request_id or self.context.session_id or 'unknown_request'}:flag_difficulty:{self._mutation_counter}"
        try:
            from gradus.learner_context.difficulty_store import DifficultyAnnotationError

            ann = self.context.difficulty_store.flag(
                user_id=self.context.user_id,
                score_revision=sel.score_revision,
                selection_handle=handle,
                start=str(sel.start),
                end=str(sel.end),
                canonical_measure_ids=list(sel.canonical_measure_ids),
                verbatim_text=str(args["verbatim_text"]),
                normalized_kind=kind,
                target_occurrence_id=occ,
                target_component_id=args.get("target_component_id"),
                basis=str(args.get("basis", "subjective")),
                idempotency_key=_diff_idem,
            )
        except Exception as exc:
            return {"error": str(exc), "code": "validation_failed"}
        status = "duplicate" if not ann.get("_created", True) else "committed"
        return {"status": status, "annotation": ann, "receipt": f"flagged {ann['id']}" + (" (duplicate)" if status == "duplicate" else "")}
    def _exec_read_difficulties(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.context.difficulty_store is None:
            return {"error": "no_store", "code": "no_store"}
        sel_handle = args.get("selection_handle")
        anns = self.context.difficulty_store.read(self.context.user_id, score_revision=self.context.score_revision, selection_handle=sel_handle)  # type: ignore
        return {"status": "ok", "annotations": anns[:20]}

    def _exec_delete_difficulty(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.context.difficulty_store is None:
            return {"error": "no_store", "code": "no_store"}
        if not self.context.difficulty_authorized:
            return {"error": "difficulty annotation not authorized", "code": "unauthorized_write"}
        auth_ids = getattr(self.context, "authorized_difficulty_ids", set()) or set()
        if auth_ids and str(args.get("annotation_id")) not in auth_ids:
            return {"error": "mutation target not authorized for this request", "code": "unauthorized_target"}
        try:
            self.context.difficulty_store.delete(self.context.user_id, str(args["annotation_id"]))
        except KeyError:
            return {"error": "unknown annotation_id", "code": "unknown_annotation"}
        return {"status": "deleted", "annotation_id": str(args["annotation_id"])}

    def _exec_revise_difficulty(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.context.difficulty_store is None:
            return {"error": "no_store", "code": "no_store"}
        if not self.context.difficulty_authorized:
            return {"error": "difficulty annotation not authorized", "code": "unauthorized_write"}
        auth_ids = getattr(self.context, "authorized_difficulty_ids", set()) or set()
        if auth_ids and str(args.get("annotation_id")) not in auth_ids:
            return {"error": "mutation target not authorized for this request", "code": "unauthorized_target"}
        try:
            ann = self.context.difficulty_store.revise(self.context.user_id, str(args["annotation_id"]), str(args["new_text"]), args.get("new_kind"))
        except KeyError:
            return {"error": "unknown annotation_id", "code": "unknown_annotation"}
        except Exception as exc:
            return {"error": str(exc), "code": "validation_failed"}
        return {"status": "committed", "annotation": ann}
