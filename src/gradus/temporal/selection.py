"""Non-mutating attack selection for descriptive temporal analysis.

Default remains attack (starts-within) selection for backward compatibility
with existing difficulty metrics. New callers can request explicit modes
(active-during / carried-in) without mutating source events.
"""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction

from gradus.analysis.grouping import group_onsets, group_onsets_by_hand
from gradus.normalize.schema import ScoreIR
from gradus.temporal.windows import ScoreRegion


def select_region(
    score: ScoreIR,
    region: ScoreRegion,
    *,
    logical_mode: str = "starts_within",
    written_mode: str = "starts_within",
) -> ScoreIR:
    """Select notes in [start, end), retaining original written durations.

    ``logical_mode`` and ``written_mode`` are ``"starts_within"`` (default),
    ``"active_during"``, or ``"carried_in"``. Default attack selection is
    preserved for existing difficulty calculations.

    Measure contexts are clipped for rate denominators. This is an analysis view,
    not an exportable excerpt. Sustains entering the region are not new attacks
    under the default mode.

    Written-note retrieval uses its own temporal rule over the written note's
    onset/duration, not solely the logical attack, so a tie continuation whose
    logical attack occurred earlier can still be included when requested via
    ``written_mode="active_during"``.
    """
    start, end = region.start_offset, region.end_offset
    if start is None or end is None or start >= end:
        raise ValueError("Selection requires a non-empty exact score interval.")
    # Validate Fractions and half-open [start, end)
    if not isinstance(start, Fraction) or not isinstance(end, Fraction):
        # ScoreRegion may hold Fractions; coerce check via evidence helper
        from gradus.evidence.selection import validate_interval

        validate_interval(start, end)  # will raise with appropriate message
    hand = region.hand

    # Reuse evidence selection helpers for consistent semantics (Fraction-exact,
    # grace/zero-duration policy, independent hand/staff/voice filtering).
    from gradus.evidence.selection import (
        select_logical_notes,
        select_written_notes,
    )

    # Map hand filter: ScoreRegion.hand may be None (both) or left/right
    hand_filter = hand if hand in {"left", "right"} else None

    # Logical selection
    logical_views = select_logical_notes(
        score.logical_notes,
        start,
        end,
        mode=logical_mode,  # type: ignore[arg-type]
        hand=hand_filter,
    )
    logical = [v.note for v in logical_views]

    # Written selection — independent temporal rule over written onset/duration
    written_views = select_written_notes(
        score.written_notes,
        start,
        end,
        mode=written_mode,  # type: ignore[arg-type]
        hand=hand_filter,
    )
    written = [v.note for v in written_views]

    # Rests: preserve existing attack-selection behavior for default,
    # but align with logical_mode when explicitly requested.
    # Rests are notated gaps; active semantics same as notes.
    from gradus.evidence.selection import validate_interval as _validate

    _validate(start, end)
    # Filter rests by same mode as logical unless written_mode differs?
    # For backward compat, default rests follow logical_mode.
    rests: list = []
    for r in score.rests:
        if hand_filter is not None and r.hand != hand_filter:
            continue
        onset = r.onset
        duration = r.duration
        is_zero = duration == 0
        if logical_mode == "starts_within":
            if not (start <= onset < end):
                continue
        elif logical_mode == "active_during":
            if is_zero:
                if not (start <= onset < end):
                    continue
            else:
                if not (onset < end and (onset + duration) > start):
                    continue
        elif logical_mode == "carried_in":
            if is_zero:
                continue
            if not (onset < start and (onset + duration) > start):
                continue
        else:
            raise ValueError(f"Unknown logical_mode {logical_mode!r}")
        rests.append(r)

    measures = [replace(m, start=max(start, m.start), end=min(end, m.end))
                for m in score.measures if m.start < end and m.end > start]
    indices = {m.measure_index for m in measures}
    return ScoreIR(
        source_path=score.source_path, title=score.title, composer=score.composer,
        measures=measures,
        written_notes=written,
        logical_notes=logical, rests=rests,
        directions=[
            d
            for d in score.directions
            if d.measure_index in indices
            or (
                d.kind == "wedge"
                and d.end is not None
                and d.start < end
                and d.end > start
            )
        ],
        clefs=[c for c in score.clefs if c.measure_index in indices],
        onset_groups=[*group_onsets(logical), *group_onsets_by_hand(logical)],
        diagnostics=list(score.diagnostics),
        selected_part_id=score.selected_part_id,
        selected_part_name=score.selected_part_name,
        grouping_written_notes=list(score.grouping_written_notes or score.written_notes),
    )


def select_region_views(
    score: ScoreIR,
    region: ScoreRegion,
    *,
    logical_mode: str = "active_during",
    written_mode: str = "active_during",
):
    """Return enriched selection views (non-mutating) for a region.

    Unlike :func:`select_region` which returns a clipped :class:`ScoreIR`,
    this helper returns the evidence-index views preserving original durations
    and exposing ``overlap`` intervals and ``is_carried_in`` / ``is_attack``
    flags. Useful for inspection without losing full durations.
    """
    start, end = region.start_offset, region.end_offset
    if start is None or end is None or start >= end:
        raise ValueError("Selection requires a non-empty exact score interval.")
    hand_filter = region.hand if region.hand in {"left", "right"} else None
    from gradus.evidence.selection import select_logical_notes, select_written_notes

    logical_views = select_logical_notes(
        score.logical_notes, start, end, mode=logical_mode, hand=hand_filter  # type: ignore[arg-type]
    )
    written_views = select_written_notes(
        score.written_notes, start, end, mode=written_mode, hand=hand_filter  # type: ignore[arg-type]
    )
    return {"logical": logical_views, "written": written_views}
