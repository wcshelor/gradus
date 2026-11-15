"""Fake provider for deterministic tests — no LLM.

Implements a simple rule-based intent: if text mentions measure range, emit
resolve_selection + inspect_selection sequence; if explicit save phrase, emit save_learner_record.
Otherwise return explanation.
"""
from __future__ import annotations

import re
from typing import Any

from .base import ProviderAdapter


class FakeProvider(ProviderAdapter):
    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], **kwargs) -> dict[str, Any]:
        # Look at last user content and previous tool results to decide next action
        last_user = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                last_user = str(m.get("content", ""))
                break
        # Current selection handle from system state
        import re as _re
        sys_text = " ".join(str(m.get("content","")) for m in messages if m.get("role")=="system")
        handle_match = _re.search(r"handle=(sel_[A-Za-z0-9_]+)", sys_text)
        current_handle = handle_match.group(1) if handle_match else None
        # Check if we already have tool results pending — continue workflow
        # Simple state machine via messages
        has_selection = any(m.get("role") == "tool" and "selection" in str(m.get("content", "")) for m in messages)
        has_view = any(m.get("role") == "tool" and '"objects"' in str(m.get("content", "")) for m in messages)

        # Difficulty intent: mark/flag ... difficult/hard/tricky — do before save to avoid overlap
        low = last_user.lower()
        # helper to check if difficulty intent already handled
        has_flag = any(m.get("role") == "tool" and "flagged" in str(m.get("content","")) for m in messages)
        # Explicit mark/flag required to avoid casual "hard" becoming permanent — per plan: casual remarks not silently persisted
        if any(kw in low for kw in ("mark","flag","annotate")) and any(kw in low for kw in ("difficult","hard","tricky","mark","flag","annotate")) and not has_flag:
            # Need selection first if measure mentioned
            measure_pat2 = re.search(r"measure[s]?\s*([0-9]+).*(?:through|to|-)\s*([0-9]+)", last_user, re.IGNORECASE)
            single_pat2 = re.search(r"measure[s]?\s*([0-9]+)\b", last_user, re.IGNORECASE)
            # Extract handles already
            has_selection2 = any(m.get("role") == "tool" and "selection" in str(m.get("content", "")) for m in messages)
            if (measure_pat2 or single_pat2) and not has_selection2:
                if measure_pat2:
                    s, e = measure_pat2.group(1), measure_pat2.group(2)
                    phrase = f"measures {s} through {e}"
                    labels = [s, e]
                else:
                    s = single_pat2.group(1)
                    phrase = f"measure {s}"
                    labels = [s]
                return {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_resolve_1",
                        "name": "resolve_selection",
                        "arguments": {"original_phrase": phrase, "measure_labels": labels}
                    }]
                }
            # If we have selection but no view yet, inspect first
            has_view2 = any(m.get("role") == "tool" and '"objects"' in str(m.get("content", "")) for m in messages)
            handle = None
            for m in reversed(messages):
                if m.get("role") == "tool":
                    c = str(m.get("content", ""))
                    import json
                    try:
                        data = json.loads(c) if isinstance(m.get("content"), str) and c.startswith("{") else {}
                        if "selection" in data:
                            handle = data["selection"].get("selection_handle")
                    except Exception:
                        pass
                    if handle:
                        break
            if handle and not has_view2:
                return {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_inspect_1",
                        "name": "inspect_selection",
                        "arguments": {"selection_handle": handle}
                    }]
                }
            if handle:
                # Determine kind via hard-coded parser
                try:
                    from gradus.assistant.kind_parser import extract_kind_candidate, normalize_kind_phrase
                    cand = extract_kind_candidate(last_user)
                    kind = None
                    if cand is not None:
                        k, _ = normalize_kind_phrase(cand)
                        kind = k
                    # Also check explicit kind after 'as'
                    if kind is None and " as " in low:
                        after = last_user.lower().split(" as ",1)[1].split(".")[0].split(",")[0]
                        kk, _ = normalize_kind_phrase(after.strip())
                        kind = kk
                    # Fallback: scan full text for any kind substring
                    if kind is None:
                        kk2, _ = normalize_kind_phrase(last_user)
                        kind = kk2
                except Exception:
                    kind = None
                # Determine target occurrence if mention like "the leap" — for now leave None unless we can map via view
                # Try to pick first occurrence of matching catalog if kind known and view available
                target_occ = None
                # Look for view to pick occurrence
                view_data = None
                for m in reversed(messages):
                    if m.get("role") == "tool" and '"objects"' in str(m.get("content","")):
                        import json
                        try:
                            d = json.loads(str(m.get("content","")))
                            view_data = d.get("view")
                        except Exception:
                            pass
                        break
                if view_data is not None and kind is not None:
                    for o in view_data.get("objects", []):
                        if o.get("catalog_id") == kind or kind in o.get("catalog_id", ""):
                            target_occ = o.get("occurrence_id")
                            break
                args: dict[str, Any] = {
                    "selection_handle": handle,
                    "verbatim_text": last_user[:300],
                    "basis": "subjective",
                    "idempotency_key": f"flag_{hash(last_user) & 0xFFFF}",
                }
                if kind is not None:
                    args["normalized_kind"] = kind
                if target_occ is not None:
                    args["target_occurrence_id"] = target_occ
                return {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_flag_1",
                        "name": "flag_difficulty",
                        "arguments": args
                    }]
                }
            # If no handle but measure not mentioned, cannot flag — ask clarification
            if not handle:
                return {"role": "assistant", "content": "Which measures should I mark? Please specify measure numbers.", "tool_calls": []}
        # If explicit save phrase and no save yet, propose save
        if ("remember" in low or "prefer" in low or "save" in low) and not any(m.get("role") == "tool" and "receipt" in str(m.get("content","")) for m in messages):
            # Extract preference phrase
            # Look for "remember that I prefer short practice sessions" pattern
            m = re.search(r"remember[^.]*", last_user, re.IGNORECASE)
            verbatim = m.group(0).strip() if m else last_user[:200]
            # Choose kind preference
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_save_1",
                    "name": "save_learner_record",
                    "arguments": {
                        "kind": "preference",
                        "verbatim_text": verbatim,
                        "normalized_value": "short_sessions",
                        "source_message_id": messages[-1].get("id", "msg_1") if messages else "msg_1",
                        "idempotency_key": f"idem_{hash(verbatim) & 0xFFFF}",
                        "persistence": "durable",
                    }
                }]
            }

        low = last_user.lower()
        # Follow-up: reuse current selection
        if current_handle and ("why" in low or "difficult" in low or "that" in low) and not has_view:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_inspect_followup",
                    "name": "inspect_selection",
                    "arguments": {"selection_handle": current_handle},
                }],
            }
        # Relative follow-up: next two bars
        if "next" in low and ("bar" in low or "measure" in low):
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_resolve_rel",
                    "name": "resolve_selection",
                    "arguments": {"original_phrase": last_user, "measure_labels": []},
                }],
            }
        # Measure request handling
        measure_pat = re.search(r"measure[s]?\s*([0-9]+).*(?:through|to|-)\s*([0-9]+)", last_user, re.IGNORECASE)
        single_pat = re.search(r"measure[s]?\s*([0-9]+)\b", last_user, re.IGNORECASE)
        if measure_pat or single_pat:
            if not has_selection:
                # First step: resolve selection
                if measure_pat:
                    s, e = measure_pat.group(1), measure_pat.group(2)
                    phrase = f"measures {s} through {e}"
                    labels = [s, e]
                else:
                    s = single_pat.group(1)
                    phrase = f"measure {s}"
                    labels = [s]
                return {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_resolve_1",
                        "name": "resolve_selection",
                        "arguments": {"original_phrase": phrase, "measure_labels": labels}
                    }]
                }
            if has_selection and not has_view:
                # Need to extract handle from previous tool result
                handle = None
                for m in reversed(messages):
                    if m.get("role") == "tool":
                        c = str(m.get("content", ""))
                        import json
                        try:
                            data = json.loads(c) if isinstance(m.get("content"), str) and c.startswith("{") else {}
                            if "selection" in data:
                                handle = data["selection"].get("selection_handle")
                        except Exception:
                            pass
                        if handle:
                            break
                if handle:
                    return {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "call_inspect_1",
                            "name": "inspect_selection",
                            "arguments": {"selection_handle": handle}
                        }]
                    }
        # If we have view, produce final explanation
        if has_view:
            if has_flag:
                return {
                    "role": "assistant",
                    "content": "Marked as difficult with evidence-linked annotation. See highlights and receipts.",
                    "tool_calls": []
                }
            return {
                "role": "assistant",
                "content": "Measures requested contain the following detected objects. See evidence highlights. Practice suggestions linked to occurrence IDs.",
                "tool_calls": []
            }
        # Default
        return {"role": "assistant", "content": "I can help explain measures or save preferences. Try 'Look at measures 11-12'.", "tool_calls": []}
