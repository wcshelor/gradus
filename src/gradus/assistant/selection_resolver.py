"""Natural-language measure selection resolver.

Handles:
- written measure labels are strings, not assumed contiguous integers
- inclusive measure labels: "11 through 12" -> half-open interval
- pickups, repeated labels, alternative endings, different editions
- "the next two bars" relative to current selection
- ambiguity -> candidates, not guessing
- exact Fraction timing, half-open [start,end)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

from gradus.assistant.contracts import ResolvedSelection, SelectionRequest
from gradus.normalize.schema import MeasureIR, ScoreIR
try:
    from gradus.score_understanding.local_inspection import _beat_unit_quarters
except Exception:
    def _beat_unit_quarters(ts):
        return None


@dataclass(frozen=True, slots=True)
class Ambiguity:
    reason: str
    candidates: tuple[ResolvedSelection, ...]


# Helpers to extract measure label range from text when SelectionRequest not
# already populated. This covers fallback parsing inside adapter.
_LABEL = r"\d+[A-Za-z]?(?:\.\d+)?"
_RANGE_SEPARATOR = r"(?:through|thru|to|until|up\s+to|[-\u2010-\u2015])"
_MEASURE_RANGE_RE = re.compile(
    rf"\b(?:measures?|mm?\.?|bars?)\s*(?:from\s+)?({_LABEL})\s*{_RANGE_SEPARATOR}\s*({_LABEL})\b",
    re.IGNORECASE,
)
# A bare numeric range is accepted when the user has not marked a different
# numeric unit (for example beats); callers still validate labels against score.
_BARE_RANGE_RE = re.compile(rf"\b({_LABEL})\s*{_RANGE_SEPARATOR}\s*({_LABEL})\b", re.IGNORECASE)
_SINGLE_MEASURE_RE = re.compile(rf"\b(?:measure|bar|m)\.?\s*({_LABEL})\b", re.IGNORECASE)


def parse_measure_labels_from_text(text: str) -> tuple[str, ...] | None:
    """Extract inclusive measure endpoints from common natural phrasing."""
    m = _MEASURE_RANGE_RE.search(text)
    if m:
        return (m.group(1).strip(), m.group(2).strip())
    # A range without an explicit unit is useful in requests like “15 to 20”.
    # Avoid misreading beat ranges or years as measure selections.
    if not re.search(r"\b(?:beat|beats|page|pages)\b", text, re.IGNORECASE):
        m = _BARE_RANGE_RE.search(text)
        if m:
            return (m.group(1).strip(), m.group(2).strip())
    m = _SINGLE_MEASURE_RE.search(text)
    if m:
        label = m.group(1).strip()
        return (label, label)
    return None


def _index_by_number(measures: list[MeasureIR]) -> dict[str, list[MeasureIR]]:
    out: dict[str, list[MeasureIR]] = {}
    for meas in measures:
        out.setdefault(meas.measure_number, []).append(meas)
    return out


def resolve_selection(
    score: ScoreIR,
    score_revision: str,
    request: SelectionRequest,
    current_selection: ResolvedSelection | None = None,
) -> ResolvedSelection | Ambiguity:
    """Resolve natural-language location against score.

    Returns ResolvedSelection or Ambiguity with candidates.
    """
    measures = score.measures
    if not measures:
        return Ambiguity(reason="score has no measures", candidates=())

    by_number = _index_by_number(measures)

    # Determine target labels
    labels = request.measure_labels
    if not labels and request.original_phrase:
        parsed = parse_measure_labels_from_text(request.original_phrase)
        if parsed is not None:
            labels = parsed

    # Handle relative "next N bars" against current selection (actual measure order)
    if (not labels) and current_selection is not None and ("next" in (request.original_phrase or "").lower() or request.relative_to):
        rel = (request.original_phrase or "").lower()
        nxt_m = re.search(r"next\s+(\d+|two|three|four|one)\b", rel)
        raw = nxt_m.group(1) if nxt_m else "2"
        word_map = {"one": 1, "two": 2, "three": 3, "four": 4}
        try:
            n = int(raw)
        except ValueError:
            n = word_map.get(raw, 2)
        if n < 1:
            return Ambiguity(reason="relative count must be >= 1", candidates=())
        # Determine base end index in actual measure list
        base_end_idx = None
        handle = current_selection.selection_handle or ""
        m = re.search(r"sel_(\d+)_(\d+)", handle)
        if m:
            base_end_idx = int(m.group(2))
        else:
            for i, meas in enumerate(measures):
                if meas.end <= current_selection.end:
                    base_end_idx = i
        if base_end_idx is None:
            base_end_idx = -1
        start_idx = base_end_idx + 1
        end_idx = start_idx + n - 1
        if start_idx >= len(measures):
            return Ambiguity(reason="no following measures available", candidates=())
        if end_idx >= len(measures):
            return Ambiguity(reason="not enough following measures", candidates=())
        selected = measures[start_idx : end_idx + 1]
        # Build filters
        filters: dict[str, object] = {}
        if request.staff is not None:
            filters["staff"] = request.staff
        if request.voice is not None:
            filters["voice"] = request.voice
        # Beat limits
        start_off = min(m.start for m in selected)
        end_off = max(m.end for m in selected)
        assumptions: list[str] = ["relative_selection"]
        # Apply beat limits using meter of first/last
        if request.beat_start is not None or request.beat_end is not None:
            first_measure = selected[0]
            last_measure = selected[-1]
            md_first = first_measure.end - first_measure.start
            md_last = last_measure.end - last_measure.start
            if request.beat_start is not None:
                bn = request.beat_start
                if bn < 1:
                    return Ambiguity(reason="beat_start must be >= 1", candidates=())
                info = _beat_unit_quarters(first_measure.time_signature)
                unit = info[0] if info else Fraction(1)
                beats_per = info[1] if info else None
                if beats_per is not None and bn > beats_per:
                    return Ambiguity(reason=f"beat_start {bn} out of range for meter {first_measure.time_signature} (max {beats_per})", candidates=())
                offset = (bn - 1) * unit
                if offset > md_first:
                    return Ambiguity(reason="beat_start out of measure range", candidates=())
                start_off = first_measure.start + offset
                assumptions.append(f"beat_start={request.beat_start}")
            if request.beat_end is not None:
                bn = request.beat_end
                if bn < 1:
                    return Ambiguity(reason="beat_end must be >= 1", candidates=())
                info = _beat_unit_quarters(last_measure.time_signature)
                unit = info[0] if info else Fraction(1)
                beats_per = info[1] if info else None
                if beats_per is not None and bn > beats_per:
                    return Ambiguity(reason=f"beat_end {bn} out of range for meter {last_measure.time_signature} (max {beats_per})", candidates=())
                end_boundary = bn * unit
                if end_boundary > md_last:
                    return Ambiguity(reason="beat_end out of measure range", candidates=())
                end_off = last_measure.start + end_boundary
                assumptions.append(f"beat_end={request.beat_end}")
            if start_off >= end_off:
                return Ambiguity(reason="beat limits produce empty interval", candidates=())
        if request.portion in ("first_half", "second_half"):
            _mid = (start_off + end_off) / 2
            if request.portion == "first_half":
                end_off = _mid
            else:
                start_off = _mid
            if start_off >= end_off:
                return Ambiguity(reason="portion produces empty interval", candidates=())
        canonical = tuple(m.measure_number for m in selected)
        handle = f"sel_{start_idx}_{end_idx}"
        if filters:
            handle += f"_{hash(frozenset(filters.items())) & 0xFFFF:04x}"
        if request.beat_start is not None:
            filters["beat_start"] = str(request.beat_start)
        if request.beat_end is not None:
            filters["beat_end"] = str(request.beat_end)
        if request.portion is not None:
            filters["portion"] = request.portion
            assumptions.append(f"portion={request.portion}")
        return ResolvedSelection(
            score_revision=score_revision,
            canonical_measure_ids=canonical,
            start=start_off,
            end=end_off,
            filters=filters,
            display_labels=tuple(m.measure_number for m in selected),
            resolution_assumptions=tuple(assumptions),
            selection_handle=handle,
        )

    if not labels:
        return Ambiguity(reason="no measure reference found", candidates=())

    # Normalize inclusive range
    start_label = str(labels[0]).strip()
    if len(labels) == 1:
        end_label = start_label
    else:
        end_label = str(labels[1]).strip()

    # Check existence
    start_candidates = by_number.get(start_label, [])
    end_candidates = by_number.get(end_label, [])

    if not start_candidates:
        return Ambiguity(reason=f"measure {start_label!r} not found", candidates=())
    if not end_candidates:
        return Ambiguity(reason=f"measure {end_label!r} not found", candidates=())

    # Repeated labels -> ambiguity: return candidates per occurrence
    if len(start_candidates) > 1 or len(end_candidates) > 1:
        cands: list[ResolvedSelection] = []
        # For single-label request (start==end), only per-occurrence candidates, not cross-span
        if start_label == end_label and len(start_candidates) > 1:
            for sc in start_candidates:
                cands.append(ResolvedSelection(
                    score_revision=score_revision,
                    canonical_measure_ids=(sc.measure_number,),
                    start=sc.start,
                    end=sc.end,
                    filters={"staff": request.staff, "voice": request.voice} if request.staff or request.voice else {},
                    display_labels=(start_label,),
                    resolution_assumptions=("repeated_label_candidate", f"start_occurrence_index={sc.measure_index}", f"end_occurrence_index={sc.measure_index}"),
                    selection_handle=f"sel_{sc.measure_index}_{sc.measure_index}",
                ))
        else:
            for sc in start_candidates:
                for ec in end_candidates:
                    # ensure ordering
                    if sc.start >= ec.end:
                        continue
                    start_off = min(sc.start, ec.start)
                    end_off = max(sc.end, ec.end)
                    cands.append(ResolvedSelection(
                        score_revision=score_revision,
                        canonical_measure_ids=(sc.measure_number, ec.measure_number) if sc.measure_number != ec.measure_number else (sc.measure_number,),
                        start=start_off,
                        end=end_off,
                        filters={"staff": request.staff, "voice": request.voice} if request.staff or request.voice else {},
                        display_labels=(start_label, end_label) if start_label != end_label else (start_label,),
                        resolution_assumptions=("repeated_label_candidate", f"start_occurrence_index={sc.measure_index}", f"end_occurrence_index={ec.measure_index}"),
                        selection_handle=f"sel_{sc.measure_index}_{ec.measure_index}",
                    ))
        if len(cands) > 1:
            return Ambiguity(reason=f"repeated label {start_label!r} or {end_label!r} has multiple occurrences", candidates=tuple(cands))
        if cands:
            return cands[0]
        return Ambiguity(reason="no ordered candidate for repeated labels", candidates=())

    # Single occurrence each — check ordering and edition gaps (pickup etc.)
    # Find indices
    try:
        start_idx = next(i for i, m in enumerate(measures) if m.measure_number == start_label)
        end_idx = next(i for i, m in enumerate(measures) if m.measure_number == end_label)
    except StopIteration:
        return Ambiguity(reason="measure label lookup failed", candidates=())

    if start_idx > end_idx:
        return Ambiguity(reason=f"start measure {start_label!r} after end measure {end_label!r}", candidates=())

    # Handle non-contiguous integer labels: e.g., pickup 0 then 1 — ensure interval covers all intervening
    # Also handle alphanumeric labels that aren't integer parsable — just use index span.
    selected = measures[start_idx : end_idx + 1]
    start_off = min(m.start for m in selected)
    end_off = max(m.end for m in selected)
    canonical = tuple(m.measure_number for m in selected)

    # Filters
    filters: dict[str, object] = {}
    if request.staff is not None:
        filters["staff"] = request.staff
    if request.voice is not None:
        filters["voice"] = request.voice
    if request.beat_start is not None:
        filters["beat_start"] = str(request.beat_start)
    if request.beat_end is not None:
        filters["beat_end"] = str(request.beat_end)

    assumptions: list[str] = []
    # Detect pickup: first measure with start not 0 or duration not equal others
    if selected[0].measure_number == "0" or (selected[0].measure_number.lower().startswith("pickup")):
        assumptions.append("pickup_measure_included")
    # Alternative endings: labels like "1." etc would be distinct; handled via string identity
    if len(canonical) != len(set(canonical)):
        assumptions.append("duplicate_measure_numbers_in_span")

    # Beat limits narrow interval if provided.
    # Beat numbering is meter-aware: beat unit = _beat_unit_quarters(time_signature)
    # (compound meters use dotted-quarter beats). Beat 1 is measure.start. Beat
    # number b maps to (b-1)*unit offset for start, and b*unit for exclusive end.
    # Fraction-exact. Out-of-range or malformed limits are rejected (not clamped).
    if request.beat_start is not None or request.beat_end is not None:
        first_measure = selected[0]
        last_measure = selected[-1]
        measure_duration_first = first_measure.end - first_measure.start
        measure_duration_last = last_measure.end - last_measure.start
        if request.beat_start is not None:
            bn = request.beat_start
            if bn < 1:
                return Ambiguity(reason="beat_start must be >= 1", candidates=())
            info = _beat_unit_quarters(first_measure.time_signature)
            unit = info[0] if info else Fraction(1)
            beats_per = info[1] if info else None
            if beats_per is not None and bn > beats_per:
                return Ambiguity(reason=f"beat_start {bn} out of range for meter {first_measure.time_signature} (max {beats_per})", candidates=())
            offset = (bn - 1) * unit
            if offset > measure_duration_first:
                return Ambiguity(reason="beat_start out of measure range", candidates=())
            start_off = first_measure.start + offset
            assumptions.append(f"beat_start={request.beat_start}")
            assumptions.append(f"beat_unit={unit}")
        if request.beat_end is not None:
            bn = request.beat_end
            if bn < 1:
                return Ambiguity(reason="beat_end must be >= 1", candidates=())
            info = _beat_unit_quarters(last_measure.time_signature)
            unit = info[0] if info else Fraction(1)
            beats_per = info[1] if info else None
            if beats_per is not None and bn > beats_per:
                return Ambiguity(reason=f"beat_end {bn} out of range for meter {last_measure.time_signature} (max {beats_per})", candidates=())
            end_boundary = bn * unit
            if end_boundary > measure_duration_last:
                return Ambiguity(reason="beat_end out of measure range", candidates=())
            end_off = last_measure.start + end_boundary
            assumptions.append(f"beat_end={request.beat_end}")
            assumptions.append(f"beat_unit={unit}")
        if start_off >= end_off:
            return Ambiguity(reason="beat limits produce empty interval", candidates=())

    if request.portion in ("first_half", "second_half"):
        _mid = (start_off + end_off) / 2
        if request.portion == "first_half":
            end_off = _mid
        else:
            start_off = _mid
        if start_off >= end_off:
            return Ambiguity(reason="portion produces empty interval", candidates=())
        assumptions.append(f"portion={request.portion}")
        filters = dict(filters)
        filters["portion"] = request.portion

    handle = f"sel_{start_idx}_{end_idx}"
    if filters:
        handle += f"_{hash(frozenset(filters.items())) & 0xFFFF:04x}"

    return ResolvedSelection(
        score_revision=score_revision,
        canonical_measure_ids=canonical,
        start=start_off,
        end=end_off,
        filters=filters,
        display_labels=(start_label, end_label) if start_label != end_label else (start_label,),
        resolution_assumptions=tuple(assumptions),
        selection_handle=handle,
    )
