"""Deterministic grouping of nearby hotspot intervals.

A combined passage is a navigation/presentation selection only. It never
replaces the underlying hotspot detections: every combined result keeps its
constituent hotspot intervals and evidence.
"""
from __future__ import annotations

from typing import Any


# Conservative defaults, documented and tunable. Units are printed measure
# labels/indices as carried by hotspot intervals.
DEFAULT_MAX_GAP_MEASURES = 1
DEFAULT_MAX_SPAN_MEASURES = 6


def _measure_value(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            return None


def _interval(hotspot: Any) -> tuple[int | None, int | None]:
    if isinstance(hotspot, dict):
        start = hotspot.get("measure_start")
        end = hotspot.get("measure_end")
        if start is None:
            start = hotspot.get("start")
        if end is None:
            end = hotspot.get("end")
    else:
        start = getattr(hotspot, "measure_start", None)
        end = getattr(hotspot, "measure_end", None)
        if start is None:
            start = getattr(hotspot, "start", None)
        if end is None:
            end = getattr(hotspot, "end", None)
    return _measure_value(start), _measure_value(end)


def _copy_hotspot(hotspot: Any) -> dict[str, Any]:
    if isinstance(hotspot, dict):
        return dict(hotspot)
    # Best-effort dataclass/object conversion.
    out: dict[str, Any] = {}
    for attr in ("hotspot_id", "id", "piece_id", "measure_start", "measure_end",
                 "measure_numbers", "window_index", "score_value", "score",
                 "supporting_dimension_ids", "supporting_dimensions",
                 "constituent_hotspots", "evidence"):
        if hasattr(hotspot, attr):
            val = getattr(hotspot, attr)
            if val is not None:
                out[attr] = val
    return out


def _span(start: int, end: int) -> int:
    if end < start:
        start, end = end, start
    return end - start + 1


def group_hotspot_intervals(
    hotspots: list[Any],
    *,
    max_gap_measures: int = DEFAULT_MAX_GAP_MEASURES,
    max_span_measures: int = DEFAULT_MAX_SPAN_MEASURES,
) -> list[dict[str, Any]]:
    """Group hotspot intervals deterministically.

    Merge rules (documented):
    - hotspots are processed in ascending measure order;
    - a candidate merges into the current group only when the gap between the
      current group's end and the candidate's start is <= ``max_gap_measures``
      (a gap of 0 means adjacent measures);
    - a merge is rejected when it would make the combined span exceed
      ``max_span_measures`` (hard cap; chains stop rather than grow
      indefinitely);
    - merging never crosses a gap larger than ``max_gap_measures``, so a low-
      difficulty gap separates groups.

    Original hotspot intervals and evidence are preserved under
    ``constituent_hotspots``. The returned interval is the bounded union.
    """
    if not hotspots:
        return []

    items = []
    for original_index, hotspot in enumerate(hotspots):
        start, end = _interval(hotspot)
        if start is None or end is None:
            # Keep unlocatable hotspots as singletons rather than dropping them.
            items.append((original_index, hotspot, None, None))
        else:
            if end < start:
                start, end = end, start
            items.append((original_index, hotspot, start, end))

    # Sort locatable first by start/end; keep unlocatable at the end in input order.
    locatable = [x for x in items if x[2] is not None]
    unlocatable = [x for x in items if x[2] is None]
    locatable.sort(key=lambda x: (x[2], x[3], x[0]))

    grouped: list[dict[str, Any]] = []

    def _new_group(hotspot, start, end, original_index):
        base = _copy_hotspot(hotspot)
        base.setdefault("measure_start", start)
        base.setdefault("measure_end", end)
        constituents = [base.get("hotspot_id") or base.get("id") or f"hotspot_{original_index}"]
        # Preserve a copy of the original hotspot payload.
        base["constituent_hotspots"] = [_copy_hotspot(hotspot)]
        base["constituent_hotspot_ids"] = list(constituents)
        base["grouped"] = False
        base["group_span_measures"] = _span(start, end) if (start is not None and end is not None) else None
        return base

    for original_index, hotspot, start, end in locatable:
        if start is None or end is None:
            continue
        if not grouped:
            grouped.append(_new_group(hotspot, start, end, original_index))
            continue
        current = grouped[-1]
        cur_start = _measure_value(current.get("measure_start"))
        cur_end = _measure_value(current.get("measure_end"))
        if cur_start is None or cur_end is None:
            grouped.append(_new_group(hotspot, start, end, original_index))
            continue
        gap = start - cur_end - 1
        new_span = _span(cur_start, max(cur_end, end))
        can_merge = (
            gap <= max_gap_measures
            and new_span <= max_span_measures
        )
        if can_merge:
            # Merge into current group.
            current["measure_start"] = min(cur_start, start)
            current["measure_end"] = max(cur_end, end)
            current["grouped"] = True
            current["group_span_measures"] = _span(current["measure_start"], current["measure_end"])
            # Update measure_numbers if present as a list of labels.
            nums = current.get("measure_numbers")
            if isinstance(nums, (list, tuple)):
                seen = set(nums)
                for n in range(current["measure_start"], current["measure_end"] + 1):
                    s = str(n)
                    if s not in seen:
                        seen.add(s)
                # Keep sorted unique original labels plus filled range? Preserve labels as range strings.
                current["measure_numbers"] = [str(n) for n in range(current["measure_start"], current["measure_end"] + 1)]
            # Constituents.
            current.setdefault("constituent_hotspots", [])
            current["constituent_hotspots"].append(_copy_hotspot(hotspot))
            hid = _copy_hotspot(hotspot).get("hotspot_id") or _copy_hotspot(hotspot).get("id")
            if hid is None:
                hid = f"hotspot_{original_index}"
            current.setdefault("constituent_hotspot_ids", [])
            if hid not in current["constituent_hotspot_ids"]:
                current["constituent_hotspot_ids"].append(hid)
            # Preserve evidence union (best effort).
            for key in ("supporting_dimension_ids", "supporting_dimensions", "supporting_feature_ids"):
                if key in hotspot if isinstance(hotspot, dict) else hasattr(hotspot, key):
                    val = hotspot.get(key) if isinstance(hotspot, dict) else getattr(hotspot, key, None)
                    if isinstance(val, (list, tuple)):
                        cur_val = current.get(key)
                        if not isinstance(cur_val, list):
                            cur_val = list(cur_val) if isinstance(cur_val, (list, tuple)) else []
                        for v in val:
                            if v not in cur_val:
                                cur_val.append(v)
                        current[key] = cur_val
            # Score: keep max score-like value if present.
            for key in ("score_value", "score"):
                val = hotspot.get(key) if isinstance(hotspot, dict) else getattr(hotspot, key, None)
                if isinstance(val, (int, float)):
                    cur_val = current.get(key)
                    if not isinstance(cur_val, (int, float)) or val > cur_val:
                        current[key] = val
        else:
            grouped.append(_new_group(hotspot, start, end, original_index))

    # Append unlocatable singletons.
    for original_index, hotspot, _, _ in unlocatable:
        grouped.append(_new_group(hotspot, None, None, original_index))

    # Mark grouped flag false for singletons already set. Ensure constituent ids for singletons.
    for g in grouped:
        if not g.get("constituent_hotspot_ids"):
            hid = g.get("hotspot_id") or g.get("id")
            g["constituent_hotspot_ids"] = [hid] if hid is not None else []
        if len(g.get("constituent_hotspot_ids", [])) <= 1 and not g.get("grouped"):
            g["grouped"] = False
    return grouped


# Alias names for discoverability.
combine_hotspots = group_hotspot_intervals
group_hotspots = group_hotspot_intervals
merge_hotspot_intervals = group_hotspot_intervals
