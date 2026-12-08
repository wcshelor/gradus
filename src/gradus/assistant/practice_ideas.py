"""Presentation-layer selection of useful practice ideas for a passage.

This module does not mutate detections. It ranks and groups existing
MusicalObject occurrences into a small number (3-5) of display ideas, with a
stable mapping back to source occurrence IDs and score-event IDs.

Initial focus: large leaps and arpeggio figures. Broad texture labels such as
"melody with accompaniment" are not surfaced as practice ideas unless they have
a more specific supported interpretation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


IDEA_COLORS = ["#e41a1c", "#377eb8", "#4daf4a", "#984ea3", "#ff7f00"]

# Catalog ids that point to specific, actionable practice ideas. Broad texture
# labels are intentionally excluded.
_LEAP_IDS = {
    "leap_to_chord",
    "wide_broken_chord",
    "intervallic_melody",
}
_ARPEGGIO_IDS = {
    "arpeggiated_accompaniment",
    "broken_chord_accompaniment",
    "arpeggiated",  # defensive
}
# A component that merely restates a strict subset of a part's notes is not a
# separate idea; the part's label is the head noun for those notes.
_CONTAINED_COMPONENT_IDS = frozenset({"wide_broken_chord"})
# Recurrence is a relation between occurrences, not an object identity. An
# occurrence whose role is still unresolved stays detector evidence; it must not
# become a learner-facing idea just because the same sonority recurs.
_UNRESOLVED_ROLE_CAVEATS = frozenset({
    "accompaniment_role_unresolved",
    "role_unresolved",
    "function_unresolved",
})
_SPECIFIC_ACCOMPANIMENT_IDS = {
    "alberti_bass",
    "waltz_bass",
    "oom_pah_bass_chord_pattern",
    "left_hand_stride_like_motion",
}
_SCALAR_OR_LEAP_IDS = {
    "ascending_scalar_run",
    "descending_scalar_run",
    "leap_to_chord",
    "wide_broken_chord",
    "intervallic_melody",
    "chord_landing",
}
_BROAD_LABELS = {
    "melody_with_accompaniment",
    "melody_voicing_over_accompaniment",
    "chordal_homophonic_texture",
    "sustained_tone",
    "melodic_line",
}


def _as_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict):
        # dict(obj) already carries payload and caveats; they are needed for
        # the unresolved-role gate and for debugging the selected idea.
        out = dict(obj)
        if "event_ids" not in out:
            ce = out.get("constituent_event_ids") or out.get("evidence_event_ids") or ()
            out["event_ids"] = list(ce) if not isinstance(ce, (tuple, list)) else list(ce)
        if "catalog_id" not in out and "object_id" in out:
            out["catalog_id"] = out["object_id"]
        if "object_id" not in out and "catalog_id" in out:
            out["object_id"] = out["catalog_id"]
        return out
    out: dict[str, Any] = {}
    for attr in (
        "occurrence_id", "catalog_id", "object_id", "kind", "label", "hand",
        "measure_numbers", "constituent_event_ids", "evidence_event_ids",
        "context_event_ids", "confidence", "category", "caveats", "payload",
    ):
        if hasattr(obj, attr):
            val = getattr(obj, attr)
            if val is not None:
                out[attr] = val
    if "catalog_id" not in out and "object_id" in out:
        out["catalog_id"] = out["object_id"]
    if "object_id" not in out and "catalog_id" in out:
        out["object_id"] = out["catalog_id"]
    if "event_ids" not in out:
        ce = out.get("constituent_event_ids") or out.get("evidence_event_ids") or ()
        out["event_ids"] = tuple(ce) if not isinstance(ce, tuple) else ce
    return out


def _is_supported_idea(obj: dict[str, Any]) -> bool:
    catalog_id = str(obj.get("catalog_id") or obj.get("object_id") or obj.get("kind") or "")
    category = str(obj.get("category") or "")
    caveats = {str(c) for c in (obj.get("caveats") or ())}
    if caveats & _UNRESOLVED_ROLE_CAVEATS:
        return False
    if catalog_id in _BROAD_LABELS:
        return False
    if category == "texture" and catalog_id not in (_LEAP_IDS | _ARPEGGIO_IDS | _SPECIFIC_ACCOMPANIMENT_IDS | _SCALAR_OR_LEAP_IDS):
        return False
    if catalog_id in _LEAP_IDS or catalog_id in _ARPEGGIO_IDS or catalog_id in _SPECIFIC_ACCOMPANIMENT_IDS or catalog_id in _SCALAR_OR_LEAP_IDS:
        return True
    if "leap" in catalog_id or "arpeggio" in catalog_id:
        return True
    return False


def _idea_kind(catalog_id: str) -> str:
    cid = catalog_id.lower()
    if "leap" in cid or "wide_broken" in cid:
        return "large_leap"
    if "arpeggio" in cid or "broken_chord" in cid:
        return "arpeggio_figure"
    if "scalar" in cid:
        return "scalar_run"
    return "specific_accompaniment"


def _event_ids(obj: dict[str, Any]) -> list[str]:
    return [str(x) for x in (obj.get("event_ids") or obj.get("constituent_event_ids") or ())]


def _family_key(obj: dict[str, Any]) -> tuple | None:
    """Evidence-backed shape identity for instances of one figure.

    Only payload shape descriptors can merge otherwise-distinct occurrences.
    Without them, objects stay grouped by exact event membership.
    """
    payload = obj.get("payload") or {}
    for field in ("interval_pattern", "pattern_descriptors"):
        value = payload.get(field)
        if not value:
            continue
        if isinstance(value, (list, tuple)):
            flat: list[str] = []
            for item in value:
                if isinstance(item, (list, tuple)):
                    flat.extend(str(x) for x in item)
                else:
                    flat.append(str(item))
            return ("shape", field, tuple(flat))
        return ("shape", field, str(value))
    if payload.get("span") is not None:
        return ("shape", "span", str(payload["span"]))
    return None


def _group_key(obj: dict[str, Any]) -> tuple:
    catalog_id = str(obj.get("catalog_id") or "")
    hand = obj.get("hand")
    family = _family_key(obj)
    if family is not None:
        return ("family", catalog_id, hand, family)
    return ("exact", catalog_id, hand, tuple(sorted(_event_ids(obj))))


def _drop_contained_components(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop components whose notes are a strict subset of a different part."""
    memberships = [(o, set(_event_ids(o))) for o in candidates]
    kept: list[dict[str, Any]] = []
    for obj in candidates:
        if str(obj.get("catalog_id") or "") not in _CONTAINED_COMPONENT_IDS:
            kept.append(obj)
            continue
        ids = set(_event_ids(obj))
        contained = any(
            other is not obj
            and str(other.get("catalog_id") or "") != str(obj.get("catalog_id") or "")
            and ids and ids < other_ids
            for other, other_ids in memberships
        )
        if not contained:
            kept.append(obj)
    return kept


def _instance_note(group: dict[str, Any]) -> str:
    """Describe distinct instances already held inside one idea family."""
    instances = group.get("instances") or []
    if len(instances) < 2:
        return ""
    measures: list[str] = []
    for inst in instances:
        for m in inst.get("measure_numbers") or ():
            sm = str(m)
            if sm not in measures:
                measures.append(sm)
    place = f" (m. {', '.join(measures[:3])})" if measures else ""
    return f"{len(instances)} instances{place}"


def _recurrence_note(groups: list[dict[str, Any]], target: dict[str, Any]) -> str:
    """Sibling instances of the same figure within the presented object set.

    Recurrence is a relation between occurrences: a modifier on the idea's
    role/shape label, never a label in its own right. Only groups sharing the
    catalog id and hand count as siblings, so unrelated matching sonorities
    elsewhere in the piece cannot manufacture a local pattern claim.
    """
    family = [
        g for g in groups
        if g is not target
        and g["catalog_id"] == target["catalog_id"]
        and g["hand"] == target["hand"]
    ]
    if not family:
        return ""
    measures: list[str] = []
    for g in family:
        for m in g["measure_numbers"]:
            sm = str(m)
            if sm not in measures:
                measures.append(sm)
    place = f" (m. {', '.join(measures[:3])})" if measures else ""
    return f"recurring ×{len(family) + 1}{place}"


def select_practice_ideas(
    objects: list[Any],
    *,
    max_ideas: int = 5,
) -> dict[str, Any]:
    """Return a presentation-layer selection of up to ``max_ideas`` ideas.

    Result keys:
    - ``ideas``: list of idea dicts with stable mapping to source occurrence IDs
      and score-event IDs, plus color, rank, the constituent ``instances`` and
      an optional ``recurrence_note``. Instances of the same evidence-backed
      shape share one idea and one color. The label names the role/shape;
      recurrence is appended as a modifier.
    - ``omitted_count``: number of qualifying candidates not shown.
    - ``message``: human-readable status (empty string when ideas found).
    """
    normalized = [_as_dict(o) for o in (objects or [])]
    candidates = [o for o in normalized if _is_supported_idea(o)]
    candidates = _drop_contained_components(candidates)

    # Group instances of one figure. An evidence-backed shape key lets distinct
    # occurrences share a single idea; without one, require exact membership.
    groups: list[dict[str, Any]] = []
    seen_keys: dict[tuple, int] = {}
    for obj in candidates:
        instance = {
            "occurrence_id": str(obj.get("occurrence_id")),
            "measure_numbers": list(obj.get("measure_numbers") or []),
            "event_ids": _event_ids(obj),
        }
        key = _group_key(obj)
        if key in seen_keys:
            idx = seen_keys[key]
            group = groups[idx]
            group["occurrence_ids"].append(instance["occurrence_id"])
            group["instances"].append(instance)
            for e in instance["event_ids"]:
                if e not in group["event_ids"]:
                    group["event_ids"].append(e)
            known = {str(m) for m in group["measure_numbers"]}
            for m in instance["measure_numbers"]:
                if str(m) not in known:
                    group["measure_numbers"].append(m)
                    known.add(str(m))
            conf = float(obj.get("confidence", 0.0) or 0.0)
            if conf > group["confidence"]:
                group["confidence"] = conf
        else:
            seen_keys[key] = len(groups)
            groups.append({
                "catalog_id": str(obj.get("catalog_id") or ""),
                "label": str(obj.get("label") or obj.get("catalog_id") or "Practice idea"),
                "kind": _idea_kind(str(obj.get("catalog_id") or "")),
                "hand": obj.get("hand"),
                "measure_numbers": list(obj.get("measure_numbers") or []),
                "occurrence_ids": [instance["occurrence_id"]],
                "event_ids": list(instance["event_ids"]),
                "instances": [instance],
                "confidence": float(obj.get("confidence", 0.0) or 0.0),
                "_sort": obj,
            })

    # Ranking criteria (documented, deterministic):
    # 1. Kind priority: large_leap before arpeggio_figure before specific accompaniment.
    kind_priority = {"large_leap": 0, "arpeggio_figure": 1, "scalar_run": 2, "specific_accompaniment": 3}
    # 2. Confidence descending.
    # 3. Event-count descending (more concrete evidence).
    # 4. Occurrence id ascending for stability.
    def sort_key(g):
        return (
            kind_priority.get(g["kind"], 9),
            -g["confidence"],
            -len(g["event_ids"]),
            (g["occurrence_ids"][0] if g["occurrence_ids"] else ""),
        )

    groups.sort(key=sort_key)

    # Cap
    shown = groups[:max_ideas]
    omitted = max(0, len(groups) - len(shown))

    ideas = []
    for i, g in enumerate(shown):
        ideas.append({
            "idea_id": f"idea_{i+1}",
            "rank": i + 1,
            "label": g["label"],
            "recurrence_note": _instance_note(g) or _recurrence_note(groups, g),
            "instances": g["instances"],
            "kind": g["kind"],
            "catalog_id": g["catalog_id"],
            "hand": g["hand"],
            "measure_numbers": g["measure_numbers"],
            "occurrence_ids": g["occurrence_ids"],
            "event_ids": g["event_ids"],
            "confidence": g["confidence"],
            "color": IDEA_COLORS[i % len(IDEA_COLORS)],
            "ranking_reason": (
                f"kind={g['kind']}; confidence={g['confidence']:.2f}; "
                f"events={len(g['event_ids'])}"
            ),
        })

    if not ideas:
        message = "No supported practice ideas (large leaps or arpeggio figures) could be identified confidently."
    else:
        message = ""

    return {
        "ideas": ideas,
        "omitted_count": omitted,
        "total_candidates": len(groups),
        "message": message,
        "max_ideas": max_ideas,
    }
