"""Practice/teacher integration for fingering evidence (Phase F6)."""
from __future__ import annotations

from typing import Any

def build_fingering_practice_context(
    *,
    parent_occurrence_id: str | None,
    subunits: list[Any],
    analysis: Any,
    accepted_assignments: list[dict[str, Any]],
    score_revision: str,
    current_score_revision: str | None = None,
) -> dict[str, Any]:
    """Assemble selected, current-revision evidence for teacher context.

    `analysis` is expected to have already been filtered to the selected
    subdivision/parent. Detector candidates are not silently treated as
    accepted learner facts.
    """
    current_revision = current_score_revision if current_score_revision is not None else score_revision
    selected_subunits = [
        getattr(s, "to_dict", lambda: s)() if hasattr(s, "to_dict") else s
        for s in subunits
    ]
    accepted = [
        a for a in accepted_assignments
        if a.get("state") in ("accepted", "active")
        and a.get("score_revision", current_revision) == current_revision
        and a.get("deleted_at") is None
    ]
    analysis_payload = getattr(analysis, "to_dict", lambda: analysis)() if hasattr(analysis, "to_dict") else analysis
    if isinstance(analysis_payload, dict):
        selected_event_ids = {
            event_id
            for subunit in selected_subunits
            for event_id in (
                list(subunit.get("primary_event_ids", []))
                + list(subunit.get("context_event_ids", []))
            )
            if isinstance(subunit, dict)
        }
        analysis_payload = {
            "score_revision": analysis_payload.get("score_revision"),
            "annotation_revision": analysis_payload.get("annotation_revision"),
            "transitions": [
                transition for transition in analysis_payload.get("transitions", [])
                if {transition.get("from_event_id"), transition.get("to_event_id")} & selected_event_ids
            ],
            "repeated_finger_patterns": [
                pattern for pattern in analysis_payload.get("repeated_finger_patterns", [])
                if set(pattern.get("event_ids", [])) & selected_event_ids
            ],
            "chord_summaries": [
                chord for chord in analysis_payload.get("chord_summaries", [])
                if set(chord.get("event_ids", [])) & selected_event_ids
            ],
            "substitutions": [
                substitution for substitution in analysis_payload.get("substitutions", [])
                if substitution.get("event_id") in selected_event_ids
            ],
        }
    return {
        "score_revision": current_revision,
        "parent_occurrence_id": parent_occurrence_id,
        "subunits": selected_subunits,
        "accepted_assignments": accepted,
        "fingering_analysis": analysis_payload,
        "teacher_language": {
            "conditional": True,
            "template": "With the chosen fingering, this transition may require repositioning; does that match what you feel?",
        },
    }


def build_fingering_exercise_steps(
    subunits: list[Any],
    *,
    score_revision: str | None = None,
) -> list[dict[str, Any]]:
    steps = []
    for su in subunits:
        sid = getattr(su, "unit_id", None) or (su.get("unit_id") if isinstance(su, dict) else None) or "subunit"
        event_ids = list(getattr(su, "primary_event_ids", []) or (su.get("primary_event_ids", []) if isinstance(su, dict) else []))
        context_event_ids = list(getattr(su, "context_event_ids", []) or (su.get("context_event_ids", []) if isinstance(su, dict) else []))
        occurrence_ids = list(getattr(su, "source_occurrence_ids", []) or (su.get("source_occurrence_ids", []) if isinstance(su, dict) else []))
        steps.append({
            "step_id": f"prepare:{sid}",
            "purpose": "Prepare the approach to the transition.",
            "source_occurrence_ids": occurrence_ids,
            "event_ids": event_ids,
            "context_event_ids": context_event_ids,
            "transformation": "fingering_preparation",
            "score_revision": score_revision,
        })
        steps.append({
            "step_id": f"transition:{sid}",
            "purpose": "Practise the transition (crossing/relocation/landing).",
            "source_occurrence_ids": occurrence_ids,
            "event_ids": event_ids,
            "context_event_ids": context_event_ids,
            "transformation": "fingering_transition",
            "score_revision": score_revision,
        })
        steps.append({
            "step_id": f"landing:{sid}",
            "purpose": "Stabilise the landing after the transition.",
            "source_occurrence_ids": occurrence_ids,
            "event_ids": event_ids,
            "context_event_ids": context_event_ids,
            "transformation": "fingering_landing",
            "score_revision": score_revision,
        })
    # source run
    if subunits:
        steps.append({
            "step_id": "source_run",
            "purpose": "Return to the full source passage.",
            "source_occurrence_ids": list(dict.fromkeys(
                oid for su in subunits
                for oid in (getattr(su, "source_occurrence_ids", []) or (su.get("source_occurrence_ids", []) if isinstance(su, dict) else []))
            )),
            "event_ids": [],
            "transformation": "source_passage",
            "score_revision": score_revision,
        })
    return steps
