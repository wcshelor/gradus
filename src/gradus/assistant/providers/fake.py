"""Fake provider for deterministic tests — no LLM.

Implements a simple rule-based intent: if text mentions measure range, emit
resolve_selection + inspect_selection sequence; if explicit save phrase, emit save_learner_record.
Otherwise return explanation.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .base import ProviderAdapter
from gradus.assistant.selection_resolver import parse_measure_labels_from_text


class FakeProvider(ProviderAdapter):
    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], **kwargs) -> dict[str, Any]:
        # Look at last user content and previous tool results to decide next action
        last_user = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                last_user = str(m.get("content", ""))
                break
        # Current selection handle from system state
        sys_text = " ".join(str(m.get("content", "")) for m in messages if m.get("role") == "system")
        handle_match = re.search(r"handle=(sel_[A-Za-z0-9_]+)", sys_text)
        current_handle = handle_match.group(1) if handle_match else None
        # Check if we already have tool results pending
        has_selection = any(m.get("role") == "tool" and "selection" in str(m.get("content", "")) for m in messages)
        has_view = any(m.get("role") == "tool" and '"objects"' in str(m.get("content", "")) for m in messages)
        has_flag = any(m.get("role") == "tool" and "flagged" in str(m.get("content", "")) for m in messages)

        low = last_user.lower()

        # Difficulty intent
        if any(kw in low for kw in ("mark", "flag", "annotate")) and not has_flag:
            parsed_labels2 = parse_measure_labels_from_text(last_user)
            has_selection2 = any(m.get("role") == "tool" and "selection" in str(m.get("content", "")) for m in messages)
            if parsed_labels2 and not has_selection2:
                if len(parsed_labels2) > 1:
                    s, e = parsed_labels2
                    phrase = f"measures {s} through {e}"
                    labels = [s, e]
                else:
                    s = parsed_labels2[0]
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
            has_view2 = any(m.get("role") == "tool" and '"objects"' in str(m.get("content", "")) for m in messages)
            handle = None
            for m in reversed(messages):
                if m.get("role") == "tool":
                    c = str(m.get("content", ""))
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
                try:
                    from gradus.assistant.kind_parser import extract_kind_candidate, normalize_kind_phrase
                    cand = extract_kind_candidate(last_user)
                    kind = None
                    if cand is not None:
                        k, _ = normalize_kind_phrase(cand)
                        kind = k
                    if kind is None and " as " in low:
                        after = last_user.lower().split(" as ", 1)[1].split(".")[0].split(",")[0]
                        kk, _ = normalize_kind_phrase(after.strip())
                        kind = kk
                    if kind is None:
                        kk2, _ = normalize_kind_phrase(last_user)
                        kind = kk2
                except Exception:
                    kind = None
                target_occ = None
                view_data = None
                for m in reversed(messages):
                    if m.get("role") == "tool" and '"objects"' in str(m.get("content", "")):
                        try:
                            d = json.loads(str(m.get("content", "")))
                            view_data = d.get("view")
                        except Exception:
                            pass
                        break
                if view_data is not None and kind is not None:
                    for o in view_data.get("objects", []):
                        if o.get("catalog_id") == kind or kind in (o.get("catalog_id") or ""):
                            target_occ = o.get("occurrence_id")
                            break
                args: dict[str, Any] = {
                    "selection_handle": handle,
                    "verbatim_text": last_user[:300],
                    "basis": "subjective",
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
            if not handle:
                return {"role": "assistant", "content": "Which measures should I mark? Please specify measure numbers.", "tool_calls": []}

        # Save preference intent
        if ("remember" in low or "prefer" in low or "save" in low) and not any(m.get("role") == "tool" and "receipt" in str(m.get("content", "")) for m in messages):
            m = re.search(r"remember[^.]*", last_user, re.IGNORECASE)
            verbatim = m.group(0).strip() if m else last_user[:200]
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
                        "persistence": "durable",
                    }
                }]
            }

        # Measure parsing (including en/em dash)
        parsed_labels = parse_measure_labels_from_text(last_user)

        portion = None
        if "second half" in low:
            portion = "second_half"
        elif "first half" in low:
            portion = "first_half"
        beat_start = None
        beat_end = None
        bm = re.search(r"beat\s*([0-9]+)\s*(?:through|to|-|–)\s*([0-9]+)", low)
        if bm:
            beat_start, beat_end = int(bm.group(1)), int(bm.group(2))
        else:
            bm = re.search(r"beat\s*([0-9]+)\b", low)
            if bm:
                b = int(bm.group(1))
                beat_start, beat_end = b, b + 1
        if not parsed_labels:
            beat_start = beat_end = None
            portion = None

        # Explicit measure request
        if parsed_labels:
            if not has_selection:
                if len(parsed_labels) > 1:
                    s, e = parsed_labels
                    phrase = f"measures {s} through {e}"
                    labels = [s, e]
                else:
                    s = parsed_labels[0]
                    phrase = f"measure {s}"
                    labels = [s]
                args: dict[str, Any] = {"original_phrase": phrase, "measure_labels": labels}
                if beat_start is not None:
                    args["beat_start"] = str(beat_start)
                    args["beat_end"] = str(beat_end)
                if portion is not None:
                    args["portion"] = portion
                return {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_resolve_1",
                        "name": "resolve_selection",
                        "arguments": args
                    }]
                }
            if has_selection and not has_view:
                handle = None
                for m in reversed(messages):
                    if m.get("role") == "tool":
                        c = str(m.get("content", ""))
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

        # Follow-up: reuse current selection
        if not parsed_labels and current_handle and not has_view:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_inspect_followup",
                    "name": "inspect_selection",
                    "arguments": {"selection_handle": current_handle},
                }],
            }

        # No current selection and no measure ref -> ask
        if not parsed_labels and not current_handle and not has_view:
            return {"role": "assistant", "content": "Which measures should I focus on? Please specify a measure or range.", "tool_calls": []}

        # If we have view, produce grounded answer
        if has_view:
            view = None
            for m in reversed(messages):
                if m.get("role") == "tool" and '"objects"' in str(m.get("content", "")):
                    try:
                        d = json.loads(str(m.get("content", "")))
                        view = d.get("view")
                    except Exception:
                        pass
                    break
            view = view or {}
            objects = view.get("objects", []) or []
            clarification = None
            rs = view.get("resolved_selection", {}) or {}
            measures = rs.get("canonical_measure_ids") or rs.get("display_labels") or []
            measure_set = set(str(x) for x in measures)
            # Keep objects that intersect the requested passage; preserve
            # cross-boundary objects whose measure list spans the focus.
            relevant = [o for o in objects if (set(str(x) for x in (o.get("measure_numbers") or [])) & measure_set)] if measure_set else objects
            if not relevant:
                relevant = objects
            # Prioritise more local objects for a concise, focus-specific answer.
            relevant = sorted(relevant, key=lambda o: (len(o.get("measure_numbers") or []), 0 if set(str(x) for x in (o.get("measure_numbers") or [])) <= measure_set else 1))
            measure_str = ", ".join(str(x) for x in measures) if measures else "selected passage"

            practice = any(k in low for k in ("practise", "practice", "exercise", "how would", "how to"))
            longer = len(measures) > 2

            # Identify landing objects and a primary cross-boundary landing.
            landings = [o for o in relevant if "landing" in str(o.get("catalog_id", "")).lower() or "landing" in str(o.get("label", "")).lower()]
            sel_start = None
            try:
                sel_start = __import__("fractions").Fraction(str(rs.get("start")))
            except Exception:
                sel_start = None
            cross_landings = []
            for o in landings:
                try:
                    if sel_start is not None and __import__("fractions").Fraction(str(o.get("start"))) < sel_start:
                        cross_landings.append(o)
                except Exception:
                    pass
            strong_cross = [o for o in cross_landings if str((o.get("payload") or {}).get("continuity_status", "")).lower() == "strong"]
            primary_landing = strong_cross[0] if strong_cross else (cross_landings[0] if cross_landings else (landings[0] if landings else None))

            # Ambiguity: multiple strong cross-boundary landings without a qualifier.
            hist_text = " ".join(str(m.get("content", "")) for m in messages if m.get("role") in ("user", "assistant"))
            prior_landing_ref = any((lo.get("occurrence_id") or "") in hist_text for lo in landings)
            ambiguous_landing = len(landings) > 1 and "landing" in low and not any(q in low for q in ("right", "left", "hand", "rh", "lh")) and not prior_landing_ref

            labels = [o.get("label") for o in relevant[:4] if o.get("label")]
            # Deduplicate labels while preserving order.
            seen_labels = set()
            uniq_labels = []
            for lb in labels:
                if lb not in seen_labels:
                    seen_labels.add(lb)
                    uniq_labels.append(lb)
            labels = uniq_labels

            if ambiguous_landing:
                opts = ", ".join(str(o.get("occurrence_id")) for o in landings[:4])
                explanation = f"I found several possible landings in measures {measure_str}. Which one do you mean?"
                clarification = f"Multiple landings detected ({opts}); please specify right/left hand or measure."
            else:
                clarification = None
                if practice:
                    target = primary_landing.get("label") if primary_landing else (relevant[0].get("label") if relevant else "the passage")
                    approach_note = ""
                    if primary_landing is not None and primary_landing in cross_landings:
                        approach_note = " starting from the approach in the previous measure"
                    explanation = (
                        f"For measures {measure_str}: practise {target}{approach_note} slowly, "
                        f"then connect it back to the approach. Listen for an even landing and balanced voicing."
                    )
                elif longer:
                    explanation = (
                        f"Across measures {measure_str}, the passage develops through {len(relevant)} detected objects, "
                        f"including {', '.join(labels)}."
                    )
                else:
                    if primary_landing is not None and "landing" in low:
                        explanation = f"In measure {measure_str}, the music features a {primary_landing.get('label', 'chord landing').lower()} arriving from the preceding measure, along with {', '.join([l for l in labels if l != primary_landing.get('label')][:3])}."
                    else:
                        explanation = f"In measure {measure_str}, the music includes {', '.join(labels)}."

            claims = []
            for o in relevant[:5]:
                claims.append({
                    "kind": "detector_interpretation",
                    "text": f"{o.get('label')} ({o.get('catalog_id')}) m.{','.join(o.get('measure_numbers', []))}",
                    "evidence_refs": [o.get("occurrence_id")],
                })

            practice_suggestions = []
            if practice and not ambiguous_landing:
                target = primary_landing.get("label") if primary_landing else "the passage"
                practice_suggestions.append(
                    f"Exercise for measures {measure_str}: play {target} slowly four times, then add the approach from the previous measure; listen for togetherness and tone balance."
                )

            uncertainty = None
            status = view.get("status")
            if status in ("partial", "failed"):
                uncertainty = view.get("summary")
            if not relevant:
                uncertainty = "No musical objects detected in this selection; analysis succeeded but returned an empty result."

            highlights = [o.get("occurrence_id") for o in relevant[:5] if o.get("occurrence_id")]

            payload = {
                "explanation": explanation,
                "claims": claims,
                "practice_suggestions": practice_suggestions,
                "highlight_occurrence_ids": highlights,
                "highlight_event_ids": [],
                "uncertainty": uncertainty,
                "clarification_request": clarification,
            }
            return {"role": "assistant", "content": json.dumps(payload), "tool_calls": []}

        # Default
        if current_handle and not has_view:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_inspect_followup",
                    "name": "inspect_selection",
                    "arguments": {"selection_handle": current_handle},
                }],
            }
        return {"role": "assistant", "content": "I can help explain measures or practice. Try 'What's happening in measure 12?'", "tool_calls": []}
