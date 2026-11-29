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
    "repeated_chord_accompaniment",
}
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
        "context_event_ids", "confidence", "category",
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
    if "arpeggio" in cid or "broken_chord" in cid or "repeated_chord" in cid:
        return "arpeggio_figure"
    if "scalar" in cid:
        return "scalar_run"
    return "specific_accompaniment"


def _group_key(obj: dict[str, Any]) -> tuple:
    catalog_id = str(obj.get("catalog_id") or "")
    hand = obj.get("hand")
    events = tuple(sorted(str(x) for x in (obj.get("event_ids") or obj.get("constituent_event_ids") or ())))
    # Group only when exact same idea and exact same event membership.
    return (catalog_id, hand, events)


def select_practice_ideas(
    objects: list[Any],
    *,
    max_ideas: int = 5,
) -> dict[str, Any]:
    """Return a presentation-layer selection of up to ``max_ideas`` ideas.

    Result keys:
    - ``ideas``: list of idea dicts with stable mapping to source occurrence IDs
      and score-event IDs, plus color and rank.
    - ``omitted_count``: number of qualifying candidates not shown.
    - ``message``: human-readable status (empty string when ideas found).
    """
    normalized = [_as_dict(o) for o in (objects or [])]
    candidates = [o for o in normalized if _is_supported_idea(o)]

    # Group exact duplicates (same idea + same event membership).
    groups: list[dict[str, Any]] = []
    seen_keys: dict[tuple, int] = {}
    for obj in candidates:
        key = _group_key(obj)
        if key in seen_keys:
            idx = seen_keys[key]
            groups[idx]["occurrence_ids"].append(str(obj.get("occurrence_id")))
            # union event ids (already same, but keep stable)
            evs = groups[idx]["event_ids"]
            for e in (obj.get("event_ids") or ()):
                if e not in evs:
                    evs.append(e)
            # confidence: max
            conf = float(obj.get("confidence", 0.0) or 0.0)
            if conf > groups[idx]["confidence"]:
                groups[idx]["confidence"] = conf
        else:
            seen_keys[key] = len(groups)
            groups.append({
                "catalog_id": str(obj.get("catalog_id") or ""),
                "label": str(obj.get("label") or obj.get("catalog_id") or "Practice idea"),
                "kind": _idea_kind(str(obj.get("catalog_id") or "")),
                "hand": obj.get("hand"),
                "measure_numbers": list(obj.get("measure_numbers") or []),
                "occurrence_ids": [str(obj.get("occurrence_id"))],
                "event_ids": [str(x) for x in (obj.get("event_ids") or ())],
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
