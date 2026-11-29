"""Object-conditioned exercise planning for the dashboard.

Produces a structured, revision-bound exercise progression from active
MusicalObject occurrence IDs. Does not invent notation; notation is rendered
separately through the supported notation pipeline.
"""
from __future__ import annotations

from typing import Any

from gradus.score_understanding.models import SemanticBundle


def _obj(bundle: SemanticBundle | None, occurrence_id: str):
    if bundle is None:
        return None
    for o in getattr(bundle, "musical_objects", []) or []:
        if o.occurrence_id == occurrence_id:
            return o
    return None


def build_exercises(
    active_occurrence_ids: list[str],
    bundle: SemanticBundle | None = None,
    *,
    include_individual: bool = False,
    score_revision: str | None = None,
) -> list[dict[str, Any]]:
    ids = [str(x) for x in (active_occurrence_ids or []) if x]
    if not ids:
        return []
    steps: list[dict[str, Any]] = []
    # Single object or explicit individual policy: focused decomposition.
    if len(ids) == 1 or include_individual:
        for oid in ids:
            obj = _obj(bundle, oid)
            label = getattr(obj, "label", oid) if obj is not None else oid
            measures = list(getattr(obj, "measure_numbers", []) or []) if obj is not None else []
            steps.append({
                "step_id": f"focus:{oid}",
                "purpose": f"Isolate and stabilise {label}.",
                "source_occurrence_ids": [oid],
                "transformation": "isolated_object",
                "guidance": "Listen for an even, connected execution of this object before adding context.",
                "measure_numbers": measures,
                "score_revision": score_revision,
            })
    # Combined progression for multiple selections (default policy avoids clutter).
    if len(ids) > 1:
        labels = []
        measures = []
        for oid in ids:
            obj = _obj(bundle, oid)
            labels.append(getattr(obj, "label", oid) if obj is not None else oid)
            measures.extend(list(getattr(obj, "measure_numbers", []) or []) if obj is not None else [])
        steps.append({
            "step_id": "combine:" + "+".join(ids),
            "purpose": "Combine the selected objects in source order.",
            "source_occurrence_ids": list(ids),
            "transformation": "combined_progression",
            "guidance": "Work each object separately, then join adjacent objects gradually; finally return to the source passage.",
            "measure_numbers": sorted(set(measures), key=lambda x: str(x)),
            "score_revision": score_revision,
        })
        steps.append({
            "step_id": "return:" + "+".join(ids),
            "purpose": "Return to the original passage with the combined work.",
            "source_occurrence_ids": list(ids),
            "transformation": "source_passage",
            "guidance": "Play the full passage and notice whether the combined work transfers.",
            "measure_numbers": sorted(set(measures), key=lambda x: str(x)),
            "score_revision": score_revision,
        })
    if len(ids) == 1:
        steps.append({
            "step_id": "return:" + ids[0],
            "purpose": "Return to the source passage.",
            "source_occurrence_ids": list(ids),
            "transformation": "source_passage",
            "guidance": "Play the full passage and notice whether the isolated work transfers.",
            "measure_numbers": list(getattr(_obj(bundle, ids[0]), "measure_numbers", []) or []),
            "score_revision": score_revision,
        })
    return steps
