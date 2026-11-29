"""Measure-level difficulty audit with explicit boundary attribution.

Primary resolution is one printed measure. Each measure's counts and rates use
exact attack selection (``starts_within``: ``start <= onset < end``) on the
primary interval only. Context of up to two quarter-note beats before and after
each measure is available for transition calculations (leaps, centre shifts)
but is never added to counts or rates.

Attribution rules (score facts only, no fingering or physical motion):

- Note attacks: a logical attack belongs to the measure containing its onset.
  Written tie continuations whose logical attack occurred earlier are not new
  attacks. Grace/zero-duration notes belong to the measure containing their
  onset and are never carried in.
- Durations: original written/logical durations are retained; rate denominators
  use the measure's actual duration (clipped measure bounds).
- Cross-boundary leap/centre shift: attributed to the arrival measure. The row
  retains departure and arrival note IDs, both offsets, the interval, and
  ``boundary_transition=True``. Only predecessors within two beats before the
  measure start use context; older predecessors are reported as phrase restart
  (no incoming transition) rather than inventing a leap.
- Sustained notes/ties: logical notes with ``onset < start`` and
  ``onset+duration > start`` are listed as ``sustained_in``. They are not
  counted as attacks. Tie-collapsed logical durations preserve exact offsets.
- Meter changes: recorded per measure from ``MeasureIR.time_signature``; the
  two-beat context radius stays quarter-based for comparability and is
  documented when a meter change is present.
- Pickup: first measure shorter than 75% of the median measure duration is
  flagged as a pickup; denominators still use actual duration.
- Score edges: the first measure has no incoming transition; context before the
  score start and after the score end is truncated and flagged.

Difficulty measurement stays separate from score understanding: MusicalObject
occurrence IDs, MusicalPassage IDs, and PracticeUnit IDs are links for
inspection only and never inflate the numerical score. Objects and selections
may cross barlines or overlap; overlap (not clipping) decides linkage.

Existing two- and four-measure overlapping views (size 2/4, step 1) are retained
for comparison and trend detection; this module does not change their meaning.
The visible dashboard uses the one-measure primary resolution.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

CONTEXT_BEATS = Fraction(2, 1)
DISAGREEMENT_THRESHOLD = 0.15

GRAPH_DIMENSION_IDS = (
    "finger_dexterity",
    "hand_movement_position",
    "layers_coordination",
    "rhythm_timing",
    "expression_sound_control",
    "notation_reading",
)


def _score_bounds(score) -> tuple[Fraction, Fraction]:
    starts = [m.start for m in score.measures]
    ends = [m.end for m in score.measures]
    return (min(starts), max(ends))


def _context_interval(
    measure, score_start: Fraction, score_end: Fraction
) -> tuple[Fraction, Fraction, bool, bool]:
    before = measure.start - CONTEXT_BEATS
    after = measure.end + CONTEXT_BEATS
    truncated_before = before < score_start
    truncated_after = after > score_end
    return (
        max(score_start, before),
        min(score_end, after),
        truncated_before,
        truncated_after,
    )


def _graph_resolution(score, size: int, step: int = 1) -> dict[str, Any]:
    """Build feature + graph series for one measure-window resolution."""
    from gradus.difficulty_analysis.aspects import TEMPORAL_FEATURE_IDS
    from gradus.difficulty_analysis.dynamics.core import build_difficulty_profile
    from gradus.difficulty_analysis.dynamics.models import (
        CompositeConfig,
        DifficultyDynamicsConfig,
        NormalizationConfig,
        PeakDetectionConfig,
        WindowStrategyConfig,
        region_to_payload,
    )
    from gradus.difficulty_analysis.front_graph_taxonomy import compute_graph_series

    config = DifficultyDynamicsConfig(
        experiment_name=f"measure_audit_{size}",
        score_path=score.source_path or Path("score.musicxml"),
        feature_ids=tuple(sorted(set(TEMPORAL_FEATURE_IDS))),
        hand_mode="both",
        window=WindowStrategyConfig(
            kind="measure", size=int(size), step=int(step),
            beat_size=float(size), beat_step=float(step),
        ),
        normalization=NormalizationConfig(method="min_max"),
        composite=CompositeConfig(enabled=False),
        peaks=PeakDetectionConfig(top_n=5),
        overview_mode=True,
    )
    profile = build_difficulty_profile(score, config)
    regions = list(profile.regions)
    feature_series = dict(profile.series)
    graph_series, contributors, composite = compute_graph_series(
        feature_series, regions, hand_mode="both"
    )
    return {
        "size": size,
        "step": step,
        "regions": regions,
        "regions_payload": [region_to_payload(r) for r in regions],
        "feature_series": feature_series,
        "graph_series": graph_series,
        "contributors": contributors,
        "composite": composite,
    }


def _hand_onset_index(score) -> dict[str, list[dict[str, Any]]]:
    """Per-hand sorted onset snapshots for transition attribution."""
    grouped: dict[str, dict[Fraction, list]] = {
        "right": defaultdict(list),
        "left": defaultdict(list),
    }
    for note in score.logical_notes:
        if note.hand in ("right", "left"):
            grouped[note.hand][note.onset].append(note)
    out: dict[str, list[dict[str, Any]]] = {}
    for hand, mapping in grouped.items():
        rows = []
        for onset in sorted(mapping.keys()):
            notes = mapping[onset]
            pitches = sorted(n.pitch_midi for n in notes)
            end = max(n.onset + n.duration for n in notes)
            if len(pitches) >= 2:
                center = (min(pitches) + max(pitches)) / 2.0
            elif pitches:
                center = float(pitches[0])
            else:
                center = 0.0
            rows.append(
                {
                    "onset": onset,
                    "end": end,
                    "note_ids": [n.note_id for n in notes],
                    "pitches": pitches,
                    "center": center,
                }
            )
        out[hand] = rows
    return out


def _closest_set_distance(a: list[int], b: list[int]) -> int | None:
    if not a or not b:
        return None
    return min(abs(x - y) for x in a for y in b)


def _measure_primary_notes(score, measure) -> list:
    return [
        n for n in score.logical_notes
        if measure.start <= n.onset < measure.end
    ]


def _measure_sustained_notes(score, measure) -> list:
    out = []
    for n in score.logical_notes:
        if n.duration <= 0:
            continue
        if n.onset < measure.start and (n.onset + n.duration) > measure.start:
            out.append(n)
    return out


def _measure_context_note_count(score, measure, context_start, context_end) -> int:
    return sum(
        1 for n in score.logical_notes
        if context_start <= n.onset < context_end
        and not (measure.start <= n.onset < measure.end)
    )


def _incoming_transitions(
    hand_rows: list[dict[str, Any]], measure, context_start: Fraction
) -> list[dict[str, Any]]:
    """Cross-boundary arrivals attributed to this measure."""
    by_onset = {r["onset"]: r for r in hand_rows}
    arrivals = [r for r in hand_rows if measure.start <= r["onset"] < measure.end]
    out = []
    for arrival in arrivals:
        predecessors = [r for r in hand_rows if r["onset"] < arrival["onset"]]
        if not predecessors:
            continue
        departure = max(predecessors, key=lambda r: r["onset"])
        if departure["onset"] >= measure.start:
            continue  # internal transition, not a boundary transition
        within_context = departure["onset"] >= context_start
        interval = _closest_set_distance(departure["pitches"], arrival["pitches"])
        shift = abs(arrival["center"] - departure["center"])
        out.append(
            {
                "departure_onset": departure["onset"],
                "arrival_onset": arrival["onset"],
                "departure_note_ids": list(departure["note_ids"]),
                "arrival_note_ids": list(arrival["note_ids"]),
                "interval_semitones": interval,
                "center_shift_semitones": shift,
                "gap_quarters": arrival["onset"] - departure["onset"],
                "boundary_transition": True,
                "within_context": bool(within_context),
                "no_context_predecessor": not bool(within_context),
            }
        )
    return out


def _linked_ids(bundle, measure) -> dict[str, list[str] | str]:
    """Overlap-based links; inspection only, never scored."""
    if bundle is None:
        return {
            "objects": "unavailable",
            "passages": "unavailable",
            "units": "unavailable",
            "reason": "semantic bundle unavailable",
        }
    objects: list[str] = []
    for obj in getattr(bundle, "musical_objects", []) or []:
        try:
            if obj.start_onset < measure.end and obj.end_onset > measure.start:
                objects.append(obj.occurrence_id)
            else:
                # event-level fallback: any constituent onset inside
                constituent = set(getattr(obj, "constituent_event_ids", ()) or ())
                for ev in getattr(bundle, "events", []) or []:
                    if ev.event_id in constituent and measure.start <= ev.onset < measure.end:
                        objects.append(obj.occurrence_id)
                        break
        except Exception:
            continue
    passages: list[str] = []
    for p in getattr(bundle, "musical_passages", []) or []:
        try:
            if p.start_onset < measure.end and p.end_onset > measure.start:
                passages.append(p.passage_id)
        except Exception:
            continue
    units: list[str] = []
    for u in getattr(bundle, "practice_units", []) or []:
        try:
            if u.start_onset < measure.end and u.end_onset > measure.start:
                units.append(u.unit_id)
        except Exception:
            continue
    return {"objects": objects, "passages": passages, "units": units}


def build_measure_audit(
    score,
    bundle=None,
    *,
    measure_numbers: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Build one row per printed measure with boundary attribution."""
    score_start, score_end = _score_bounds(score)
    durations = [m.end - m.start for m in score.measures]
    median_duration = sorted(durations)[len(durations) // 2] if durations else Fraction(4)

    res1 = _graph_resolution(score, 1, 1)
    res2 = _graph_resolution(score, 2, 1)
    res4 = _graph_resolution(score, 4, 1)

    # index size-1 windows by printed measure number
    g1_by_measure: dict[str, int] = {}
    for idx, region in enumerate(res1["regions"]):
        for num in region.measure_numbers:
            # overlapping size-1 step-1: exactly one window per measure
            g1_by_measure.setdefault(str(num), idx)

    hand_index = _hand_onset_index(score)
    by_printed = {str(m.measure_number): m for m in score.measures}

    if measure_numbers is None:
        wanted = [str(m.measure_number) for m in score.measures]
    else:
        wanted = [str(x) for x in measure_numbers]

    rows: list[dict[str, Any]] = []
    for printed in wanted:
        measure = by_printed.get(printed)
        if measure is None:
            rows.append({"measure_number": printed, "unavailable": True,
                         "reason": "printed measure not in score"})
            continue
        ctx_start, ctx_end, trunc_before, trunc_after = _context_interval(
            measure, score_start, score_end
        )
        primary = _measure_primary_notes(score, measure)
        sustained = _measure_sustained_notes(score, measure)
        context_excluded = _measure_context_note_count(score, measure, ctx_start, ctx_end)

        # one-measure graph values
        widx = g1_by_measure.get(printed)
        dims_raw: dict[str, Any] = {}
        dims_norm: dict[str, Any] = {}
        feat_detail: dict[str, Any] = {}
        top_summary: list[str] = []
        composite_raw = None
        composite_norm = None
        if widx is not None:
            for dim_id in GRAPH_DIMENSION_IDS:
                series = res1["graph_series"].get(dim_id)
                if series is None:
                    dims_raw[dim_id] = None
                    dims_norm[dim_id] = None
                    continue
                dims_raw[dim_id] = series["raw_values"][widx] if widx < len(series["raw_values"]) else None
                dims_norm[dim_id] = series["normalized_values"][widx] if widx < len(series["normalized_values"]) else None
            comp = res1["composite"]
            composite_raw = comp["raw_values"][widx] if widx < len(comp["raw_values"]) else None
            composite_norm = comp["normalized_values"][widx] if widx < len(comp["normalized_values"]) else None
            contribs = res1["contributors"][widx] if widx < len(res1["contributors"]) else {}
            for dim_id in GRAPH_DIMENSION_IDS:
                clist = contribs.get(dim_id, []) or []
                feat_detail[dim_id] = clist[:3]
            # concise top summary: top 2 dims by norm + top feature each
            ranked_dims = sorted(
                ((d, dims_norm.get(d)) for d in GRAPH_DIMENSION_IDS if dims_norm.get(d) is not None),
                key=lambda x: float(x[1]), reverse=True,
            )
            for dim_id, _ in ranked_dims[:2]:
                clist = feat_detail.get(dim_id, []) or []
                if clist:
                    top = clist[0]
                    top_summary.append(f"{dim_id}={float(dims_norm[dim_id]):.2f} via {top['feature_id']}={top.get('raw_value')}")
                else:
                    top_summary.append(f"{dim_id}={float(dims_norm[dim_id]):.2f}")

        # boundary transitions per hand
        transitions: list[dict[str, Any]] = []
        for hand in ("right", "left"):
            for t in _incoming_transitions(hand_index.get(hand, []), measure, ctx_start):
                transitions.append({"hand": hand, **t})

        # two-measure baseline: containing overlapping windows
        containing: list[int] = []
        for idx, region in enumerate(res2["regions"]):
            if region.start_offset < measure.end and region.end_offset > measure.start:
                containing.append(idx)
        comp2 = res2["composite"]
        vals2 = [comp2["normalized_values"][i] for i in containing
                 if i < len(comp2["normalized_values"]) and comp2["normalized_values"][i] is not None]
        two_mean = sum(float(v) for v in vals2) / len(vals2) if vals2 else None
        disagreement = None
        if composite_norm is not None and two_mean is not None:
            disagreement = abs(float(composite_norm) - float(two_mean)) > DISAGREEMENT_THRESHOLD

        prev_measure = next((m for m in score.measures if m.measure_index == measure.measure_index - 1), None)
        meter_change = prev_measure is not None and prev_measure.time_signature != measure.time_signature
        key_change = prev_measure is not None and prev_measure.key_signature != measure.key_signature
        is_first = measure.measure_index == min(m.measure_index for m in score.measures)
        is_last = measure.measure_index == max(m.measure_index for m in score.measures)
        is_pickup = is_first and (measure.end - measure.start) < (median_duration * Fraction(3, 4))

        links = _linked_ids(bundle, measure)

        rows.append(
            {
                "measure_number": printed,
                "measure_index": measure.measure_index,
                "start_offset": str(measure.start),
                "end_offset": str(measure.end),
                "duration_quarters": str(measure.end - measure.start),
                "time_signature": measure.time_signature,
                "key_signature": measure.key_signature,
                "is_first": is_first,
                "is_last": is_last,
                "is_pickup": bool(is_pickup),
                "meter_change": bool(meter_change),
                "key_change": bool(key_change),
                "context_start": str(ctx_start),
                "context_end": str(ctx_end),
                "context_truncated_before": trunc_before,
                "context_truncated_after": trunc_after,
                "composite_raw": composite_raw,
                "composite_normalized": composite_norm,
                "dims_raw": dims_raw,
                "dims_normalized": dims_norm,
                "top_contributors": top_summary,
                "feature_contributors": feat_detail,
                "attack_count_primary": len(primary),
                "primary_note_ids": [n.note_id for n in primary],
                "primary_note_offsets": [str(n.onset) for n in primary],
                "sustained_carried_in_count": len(sustained),
                "sustained_note_ids": [n.note_id for n in sustained],
                "context_notes_excluded": int(context_excluded),
                "boundary_transitions": [
                    {
                        **t,
                        "departure_onset": str(t["departure_onset"]),
                        "arrival_onset": str(t["arrival_onset"]),
                    }
                    for t in transitions
                ],
                "linked_objects": links.get("objects"),
                "linked_passages": links.get("passages"),
                "linked_units": links.get("units"),
                "link_reason": links.get("reason"),
                "two_measure_window_indices": containing,
                "two_measure_windows": [
                    "-".join(res2["regions"][i].measure_numbers) if res2["regions"][i].measure_numbers else ""
                    for i in containing
                ],
                "two_measure_composite_mean": two_mean,
                "two_measure_disagreement": disagreement,
            }
        )

    return {
        "measure_numbers": wanted,
        "rows": rows,
        "resolutions": {
            1: {"regions": len(res1["regions"]), "step": 1},
            2: {"regions": len(res2["regions"]), "step": 1},
            4: {"regions": len(res4["regions"]), "step": 1},
        },
        "context_beats": str(CONTEXT_BEATS),
        "disagreement_threshold": DISAGREEMENT_THRESHOLD,
        "res1": res1,
        "res2": res2,
        "res4": res4,
    }


def _fmt_float(value: Any) -> str:
    if value is None:
        return "unavailable"
    try:
        return f"{float(value):.4f}"
    except Exception:
        return "unavailable"


def _join_ids(ids: Any) -> str:
    if ids is None:
        return "unavailable"
    if isinstance(ids, str):
        return ids
    return ";".join(str(x) for x in ids)


def _transition_summary(transitions: list[dict[str, Any]]) -> str:
    if not transitions:
        return "none"
    parts = []
    for t in transitions:
        dep = ";".join(t.get("departure_note_ids", []) or [])
        arr = ";".join(t.get("arrival_note_ids", []) or [])
        parts.append(
            f"{t.get('hand')}: dep[{dep}@{t.get('departure_onset')}]"
            f" -> arr[{arr}@{t.get('arrival_onset')}]"
            f" iv={t.get('interval_semitones')} shift={t.get('center_shift_semitones')}"
            f" gap={t.get('gap_quarters')}"
            f" {'within-context' if t.get('within_context') else 'outside-context/phrase-restart'}"
        )
    return " | ".join(parts)


def _feature_detail_summary(feat_detail: dict[str, Any]) -> str:
    parts = []
    for dim_id in GRAPH_DIMENSION_IDS:
        for c in (feat_detail.get(dim_id, []) or [])[:2]:
            parts.append(
                f"{dim_id}:{c.get('feature_id')} raw={c.get('raw_value')} norm={c.get('normalized_value')}"
            )
    return " | ".join(parts) if parts else "unavailable"


CSV_FIELDNAMES = [
    "measure_number",
    "measure_index",
    "start_offset",
    "end_offset",
    "duration_quarters",
    "time_signature",
    "key_signature",
    "is_first",
    "is_last",
    "is_pickup",
    "meter_change",
    "key_change",
    "context_start",
    "context_end",
    "context_truncated_before",
    "context_truncated_after",
    "composite_raw",
    "composite_normalized",
    "finger_dexterity_raw",
    "finger_dexterity_normalized",
    "hand_movement_position_raw",
    "hand_movement_position_normalized",
    "layers_coordination_raw",
    "layers_coordination_normalized",
    "rhythm_timing_raw",
    "rhythm_timing_normalized",
    "expression_sound_control_raw",
    "expression_sound_control_normalized",
    "notation_reading_raw",
    "notation_reading_normalized",
    "attack_count_primary",
    "sustained_carried_in_count",
    "context_notes_excluded",
    "primary_note_ids",
    "primary_note_offsets",
    "sustained_note_ids",
    "top_contributors",
    "feature_contributors",
    "boundary_transitions",
    "boundary_departure_ids",
    "boundary_arrival_ids",
    "linked_object_occurrence_ids",
    "linked_object_count",
    "linked_passage_ids",
    "linked_unit_ids",
    "link_note",
    "two_measure_windows",
    "two_measure_composite_mean",
    "two_measure_disagreement",
    "edge_notes",
]


def row_to_csv_dict(row: dict[str, Any]) -> dict[str, str]:
    if row.get("unavailable"):
        base = {k: ("unavailable" if k != "measure_number" else row.get("measure_number", "")) for k in CSV_FIELDNAMES}
        base["link_note"] = str(row.get("reason", "unavailable"))
        base["edge_notes"] = str(row.get("reason", "unavailable"))
        return base
    dims_raw = row.get("dims_raw", {}) or {}
    dims_norm = row.get("dims_normalized", {}) or {}
    transitions = row.get("boundary_transitions", []) or []
    dep_ids = sorted({d for t in transitions for d in (t.get("departure_note_ids", []) or [])})
    arr_ids = sorted({a for t in transitions for a in (t.get("arrival_note_ids", []) or [])})
    linked_objects = row.get("linked_objects")
    edge_bits = []
    if row.get("is_first"):
        edge_bits.append("score-start: no incoming transition; context truncated before")
    if row.get("is_last"):
        edge_bits.append("score-end: context truncated after")
    if row.get("is_pickup"):
        edge_bits.append("pickup measure: short duration; denominators use actual duration")
    if row.get("meter_change"):
        edge_bits.append("meter change vs previous measure; context radius stays quarter-based")
    if row.get("key_change"):
        edge_bits.append("key change vs previous measure")
    if row.get("context_truncated_before") and not row.get("is_first"):
        edge_bits.append("context clipped at score start")
    sustained = row.get("sustained_note_ids", []) or []
    if sustained:
        edge_bits.append(f"{len(sustained)} sustained/carried-in note(s) listed, not counted as attacks")
    outside = [t for t in transitions if not t.get("within_context")]
    if outside:
        edge_bits.append(f"{len(outside)} arrival(s) beyond 2-beat context treated as phrase restart")
    return {
        "measure_number": str(row.get("measure_number", "")),
        "measure_index": str(row.get("measure_index", "")),
        "start_offset": str(row.get("start_offset", "")),
        "end_offset": str(row.get("end_offset", "")),
        "duration_quarters": str(row.get("duration_quarters", "")),
        "time_signature": str(row.get("time_signature", "")),
        "key_signature": str(row.get("key_signature", "")),
        "is_first": str(row.get("is_first", "")),
        "is_last": str(row.get("is_last", "")),
        "is_pickup": str(row.get("is_pickup", "")),
        "meter_change": str(row.get("meter_change", "")),
        "key_change": str(row.get("key_change", "")),
        "context_start": str(row.get("context_start", "")),
        "context_end": str(row.get("context_end", "")),
        "context_truncated_before": str(row.get("context_truncated_before", "")),
        "context_truncated_after": str(row.get("context_truncated_after", "")),
        "composite_raw": _fmt_float(row.get("composite_raw")),
        "composite_normalized": _fmt_float(row.get("composite_normalized")),
        "finger_dexterity_raw": _fmt_float(dims_raw.get("finger_dexterity")),
        "finger_dexterity_normalized": _fmt_float(dims_norm.get("finger_dexterity")),
        "hand_movement_position_raw": _fmt_float(dims_raw.get("hand_movement_position")),
        "hand_movement_position_normalized": _fmt_float(dims_norm.get("hand_movement_position")),
        "layers_coordination_raw": _fmt_float(dims_raw.get("layers_coordination")),
        "layers_coordination_normalized": _fmt_float(dims_norm.get("layers_coordination")),
        "rhythm_timing_raw": _fmt_float(dims_raw.get("rhythm_timing")),
        "rhythm_timing_normalized": _fmt_float(dims_norm.get("rhythm_timing")),
        "expression_sound_control_raw": _fmt_float(dims_raw.get("expression_sound_control")),
        "expression_sound_control_normalized": _fmt_float(dims_norm.get("expression_sound_control")),
        "notation_reading_raw": _fmt_float(dims_raw.get("notation_reading")),
        "notation_reading_normalized": _fmt_float(dims_norm.get("notation_reading")),
        "attack_count_primary": str(row.get("attack_count_primary", "")),
        "sustained_carried_in_count": str(row.get("sustained_carried_in_count", "")),
        "context_notes_excluded": str(row.get("context_notes_excluded", "")),
        "primary_note_ids": _join_ids(row.get("primary_note_ids")),
        "primary_note_offsets": _join_ids(row.get("primary_note_offsets")),
        "sustained_note_ids": _join_ids(row.get("sustained_note_ids")) or "none",
        "top_contributors": " | ".join(row.get("top_contributors", []) or []) or "unavailable",
        "feature_contributors": _feature_detail_summary(row.get("feature_contributors", {}) or {}),
        "boundary_transitions": _transition_summary(transitions),
        "boundary_departure_ids": ";".join(dep_ids) if dep_ids else "none",
        "boundary_arrival_ids": ";".join(arr_ids) if arr_ids else "none",
        "linked_object_occurrence_ids": _join_ids(linked_objects) if not isinstance(linked_objects, str) else linked_objects,
        "linked_object_count": (
            str(len(linked_objects)) if isinstance(linked_objects, list) else "unavailable"
        ),
        "linked_passage_ids": _join_ids(row.get("linked_passages")),
        "linked_unit_ids": _join_ids(row.get("linked_units")),
        "link_note": str(row.get("link_reason", "") or "overlap links for inspection only; not scored"),
        "two_measure_windows": ";".join(row.get("two_measure_windows", []) or []) or "unavailable",
        "two_measure_composite_mean": _fmt_float(row.get("two_measure_composite_mean")),
        "two_measure_disagreement": (
            str(bool(row.get("two_measure_disagreement")))
            if row.get("two_measure_disagreement") is not None else "unavailable"
        ),
        "edge_notes": " ; ".join(edge_bits) if edge_bits else "none",
    }


def write_audit_csv(audit: dict[str, Any], path: str | Path) -> Path:
    import csv

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDNAMES)
        writer.writeheader()
        for row in audit.get("rows", []):
            writer.writerow(row_to_csv_dict(row))
    return out
