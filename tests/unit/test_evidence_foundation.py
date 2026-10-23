"""Foundational evidence: written vs logical, span selection."""
from __future__ import annotations

from copy import deepcopy
from fractions import Fraction

import pytest

from gradus.evidence import ScoreEvidenceIndex, validate_interval
from gradus.evidence.selection import (
    intervals_overlap,
    overlap_interval,
    select_events_generic,
    select_logical_notes,
    select_written_notes,
)
from gradus.normalize.schema import LogicalNoteIR, MeasureIR, ScoreIR, WrittenNoteIR
from gradus.temporal.selection import select_region
from gradus.temporal.windows import ScoreRegion


def _measures():
    return [
        MeasureIR(1, "1", Fraction(0), Fraction(4)),
        MeasureIR(2, "2", Fraction(4), Fraction(8)),
        MeasureIR(3, "3", Fraction(8), Fraction(12)),
    ]


def _score_with_tie():
    """Tie across barline 1->2 and longer chain across 2->3."""
    score = ScoreIR(title="tie", measures=_measures())
    # Tie across one barline: C4
    w1 = WrittenNoteIR("w1", 60, Fraction(2), Fraction(2), 1, "1", hand="right", tie_start=True, measure_index=1)
    w2 = WrittenNoteIR("w2", 60, Fraction(4), Fraction(2), 1, "1", hand="right", tie_stop=True, measure_index=2)
    # Longer chain: E4 across 2 measures (3 notes)
    w3 = WrittenNoteIR("w3", 64, Fraction(6), Fraction(2), 1, "1", hand="right", tie_start=True, measure_index=2)
    w4 = WrittenNoteIR("w4", 64, Fraction(8), Fraction(2), 1, "1", hand="right", tie_start=True, tie_stop=True, measure_index=3)
    w5 = WrittenNoteIR("w5", 64, Fraction(10), Fraction(2), 1, "1", hand="right", tie_stop=True, measure_index=3)
    # Untied reattack at same pitch as w1 chain, later
    w6 = WrittenNoteIR("w6", 60, Fraction(10), Fraction(1), 1, "1", hand="right", measure_index=3)
    score.written_notes = [w1, w2, w3, w4, w5, w6]
    # Logical: collapsed
    l1 = LogicalNoteIR("l1", 60, Fraction(2), Fraction(4), 1, "1", hand="right", measure_index=1, source_note_ids=("w1", "w2"))
    l2 = LogicalNoteIR("l2", 64, Fraction(6), Fraction(6), 1, "1", hand="right", measure_index=2, source_note_ids=("w3", "w4", "w5"))
    l3 = LogicalNoteIR("l3", 60, Fraction(10), Fraction(1), 1, "1", hand="right", measure_index=3, source_note_ids=("w6",))
    score.logical_notes = [l1, l2, l3]
    return score, (w1, w2, w3, w4, w5, w6), (l1, l2, l3)


def test_tie_chain_maps_to_one_logical_and_all_written():
    score, _, (l1, l2, l3) = _score_with_tie()
    idx = ScoreEvidenceIndex(score)
    assert idx.written_notes_for_logical("l1") == tuple(n for n in score.written_notes if n.note_id in ("w1", "w2"))
    assert idx.written_notes_for_logical("l2") == tuple(n for n in score.written_notes if n.note_id in ("w3", "w4", "w5"))
    # Both directions
    assert idx.logical_for_written("w1").note_id == "l1"
    assert idx.logical_for_written("w2").note_id == "l1"
    assert idx.logical_for_written("w4").note_id == "l2"
    assert idx.logical_for_written("w6").note_id == "l3"
    # Source preservation
    assert l1.duration == Fraction(4)
    assert l2.duration == Fraction(6)
    # No duplicate mapping
    assert idx.validate() == []


def test_longer_tie_chain_and_untied_reattack():
    score, _, (l1, l2, l3) = _score_with_tie()
    # l2 is 3-token chain
    assert l2.source_note_ids == ("w3", "w4", "w5")
    # Untied reattack at same pitch as l1 but separate logical
    assert l3.pitch_midi == 60
    assert l3.onset == Fraction(10)
    assert l3.note_id != l1.note_id
    # Lookup distinguishes
    idx = ScoreEvidenceIndex(score)
    assert idx.logical_for_written("w1") != idx.logical_for_written("w6")


def test_selecting_continuation_measure_no_new_attack_but_active_and_carried():
    score, _, (l1, l2, _) = _score_with_tie()
    span_start, span_end = Fraction(4), Fraction(8)  # measure 2
    # Attack selection yields no new attack for l1 (onset 2)
    starts = select_logical_notes(score.logical_notes, span_start, span_end, mode="starts_within")
    assert all(v.note.note_id != "l1" for v in starts)
    assert any(v.note.note_id == "l2" for v in starts)  # l2 starts at 6 within span
    # Active during includes l1 (continuation) and l2
    active = select_logical_notes(score.logical_notes, span_start, span_end, mode="active_during")
    assert any(v.note.note_id == "l1" for v in active)
    assert any(v.note.note_id == "l2" for v in active)
    # Carried_in includes l1 but not l2 (l2 starts within)
    carried = select_logical_notes(score.logical_notes, span_start, span_end, mode="carried_in")
    assert any(v.note.note_id == "l1" for v in carried)
    assert all(v.note.note_id != "l2" for v in carried)
    # Overlap metadata distinct from source duration
    l1_view = next(v for v in active if v.note.note_id == "l1")
    assert l1_view.note.duration == Fraction(4)  # original duration preserved
    assert l1_view.overlap == (Fraction(4), Fraction(6))  # clipped interval, not replacing duration
    assert l1_view.is_carried_in is True
    assert l1_view.is_attack is False


def test_written_retrieval_includes_continuation():
    score, _, _ = _score_with_tie()
    span_start, span_end = Fraction(4), Fraction(8)
    # Logical attack for l1 not in span, but written continuation w2 is
    w_active = select_written_notes(score.written_notes, span_start, span_end, mode="active_during")
    assert any(v.note.note_id == "w2" for v in w_active)
    w_starts = select_written_notes(score.written_notes, span_start, span_end, mode="starts_within")
    assert any(v.note.note_id == "w2" for v in w_starts)
    # Written active also includes w3 (starts at 6)
    assert any(v.note.note_id == "w3" for v in w_active)
    # Written carried_in should include ties that started before span but continue through written duration
    # w1 onset 2 duration 2 ends at 4 => ends exactly at start => not active, not carried (half-open)
    w_carried = select_written_notes(score.written_notes, span_start, span_end, mode="carried_in")
    assert all(v.note.note_id != "w1" for v in w_carried)


def test_exact_boundary_half_open():
    score = ScoreIR(title="bounds", measures=_measures())
    # Event ends exactly at span start, starts exactly at span end, starts at start, ends at end
    n1 = LogicalNoteIR("n1", 60, Fraction(0), Fraction(4), 1, "1", hand="right", source_note_ids=("n1",))  # 0-4
    n2 = LogicalNoteIR("n2", 60, Fraction(8), Fraction(2), 1, "1", hand="right", source_note_ids=("n2",))  # 8-10
    n3 = LogicalNoteIR("n3", 60, Fraction(4), Fraction(2), 1, "1", hand="right", source_note_ids=("n3",))  # starts at start
    n4 = LogicalNoteIR("n4", 60, Fraction(2), Fraction(4), 1, "1", hand="right", source_note_ids=("n4",))  # 2-6 overlaps start
    score.logical_notes = [n1, n2, n3, n4]
    span_start, span_end = Fraction(4), Fraction(8)
    # n1 ends exactly at start => not active, not carried
    assert not any(v.note.note_id == "n1" for v in select_logical_notes(score.logical_notes, span_start, span_end, mode="active_during"))
    assert not any(v.note.note_id == "n1" for v in select_logical_notes(score.logical_notes, span_start, span_end, mode="carried_in"))
    # n2 starts exactly at end => not active, not starts_within
    assert not any(v.note.note_id == "n2" for v in select_logical_notes(score.logical_notes, span_start, span_end, mode="active_during"))
    assert not any(v.note.note_id == "n2" for v in select_logical_notes(score.logical_notes, span_start, span_end, mode="starts_within"))
    # n3 starts at start => starts_within true, active true, not carried
    starts = select_logical_notes(score.logical_notes, span_start, span_end, mode="starts_within")
    assert any(v.note.note_id == "n3" for v in starts)
    active = select_logical_notes(score.logical_notes, span_start, span_end, mode="active_during")
    assert any(v.note.note_id == "n3" for v in active)
    carried = select_logical_notes(score.logical_notes, span_start, span_end, mode="carried_in")
    assert all(v.note.note_id != "n3" for v in carried)
    # n4 starts before span and ends after start => carried_in true, active true
    assert any(v.note.note_id == "n4" for v in active)
    assert any(v.note.note_id == "n4" for v in carried)


def test_note_beginning_within_ending_after():
    score = ScoreIR(title="within", measures=_measures())
    n = LogicalNoteIR("n", 60, Fraction(5), Fraction(5), 1, "1", hand="right", source_note_ids=("n",))  # 5-10
    score.logical_notes = [n]
    span_start, span_end = Fraction(4), Fraction(8)
    starts = select_logical_notes(score.logical_notes, span_start, span_end, mode="starts_within")
    active = select_logical_notes(score.logical_notes, span_start, span_end, mode="active_during")
    carried = select_logical_notes(score.logical_notes, span_start, span_end, mode="carried_in")
    assert any(v.note.note_id == "n" for v in starts)
    assert any(v.note.note_id == "n" for v in active)
    assert all(v.note.note_id != "n" for v in carried)
    v = next(x for x in active if x.note.note_id == "n")
    assert v.overlap == (Fraction(5), Fraction(8))
    assert v.note.duration == Fraction(5)  # not clipped


def test_simultaneous_notes_different_durations():
    score = ScoreIR(title="sim", measures=_measures())
    # Two notes same onset 5 but durations 1 and 4
    a = LogicalNoteIR("a", 60, Fraction(5), Fraction(1), 1, "1", hand="right", source_note_ids=("a",))
    b = LogicalNoteIR("b", 64, Fraction(5), Fraction(4), 1, "1", hand="right", source_note_ids=("b",))
    score.logical_notes = [a, b]
    span = (Fraction(6), Fraction(8))
    active = select_logical_notes(score.logical_notes, *span, mode="active_during")
    # a ends at 6 => ending exactly at span start => not active (half-open)
    assert not any(v.note.note_id == "a" for v in active)
    assert any(v.note.note_id == "b" for v in active)
    starts = select_logical_notes(score.logical_notes, *span, mode="starts_within")
    assert starts == []  # neither starts within 6-8
    # Span 4-6 includes both starts
    starts2 = select_logical_notes(score.logical_notes, Fraction(4), Fraction(6), mode="starts_within")
    assert {v.note.note_id for v in starts2} == {"a", "b"}


def test_independent_voice_staff_hand_filtering():
    score = ScoreIR(title="filter", measures=_measures())
    # Same onset, different attributes
    n_right = LogicalNoteIR("r", 60, Fraction(5), Fraction(1), 1, "1", hand="right", source_note_ids=("r",))
    n_left = LogicalNoteIR("l", 36, Fraction(5), Fraction(1), 2, "2", hand="left", source_note_ids=("l",))
    n_unknown = LogicalNoteIR("u", 60, Fraction(5), Fraction(1), 1, "1", hand=None, source_note_ids=("u",))
    n_voice2 = LogicalNoteIR("v2", 67, Fraction(5), Fraction(1), 1, "2", hand="right", source_note_ids=("v2",))
    score.logical_notes = [n_right, n_left, n_unknown, n_voice2]
    span = (Fraction(4), Fraction(6))
    # Hand filter independent
    right_only = select_logical_notes(score.logical_notes, *span, mode="starts_within", hand="right")
    assert {v.note.note_id for v in right_only} == {"r", "v2"}
    # Missing hand not silently treated as right
    assert "u" not in {v.note.note_id for v in right_only}
    # Staff filter independent of hand
    staff1 = select_logical_notes(score.logical_notes, *span, mode="starts_within", staff=1)
    assert {v.note.note_id for v in staff1} == {"r", "u", "v2"}
    staff2 = select_logical_notes(score.logical_notes, *span, mode="starts_within", staff=2)
    assert {v.note.note_id for v in staff2} == {"l"}
    # Voice filter independent
    v1 = select_logical_notes(score.logical_notes, *span, mode="starts_within", voice="1")
    assert {v.note.note_id for v in v1} == {"r", "u"}
    v2 = select_logical_notes(score.logical_notes, *span, mode="starts_within", voice="2")
    assert {v.note.note_id for v in v2} == {"l", "v2"}
    # Combined hand+staff
    combo = select_logical_notes(score.logical_notes, *span, mode="starts_within", hand="right", staff=1, voice="2")
    assert {v.note.note_id for v in combo} == {"v2"}


def test_zero_duration_grace_policy():
    score = ScoreIR(title="grace", measures=_measures())
    grace = LogicalNoteIR("g", 60, Fraction(5), Fraction(0), 1, "1", hand="right", source_note_ids=("g",))
    grace_w = WrittenNoteIR("gw", 60, Fraction(5), Fraction(0), 1, "1", hand="right", is_grace=True)
    normal = LogicalNoteIR("n", 64, Fraction(3), Fraction(4), 1, "1", hand="right", source_note_ids=("n",))  # 3-7 carried
    score.logical_notes = [grace, normal]
    score.written_notes = [grace_w]
    span = (Fraction(4), Fraction(6))
    # Zero-duration inside span: included in starts_within and active, flagged, never carried
    starts = select_logical_notes(score.logical_notes, *span, mode="starts_within")
    assert any(v.note.note_id == "g" and v.is_zero_duration for v in starts)
    active = select_logical_notes(score.logical_notes, *span, mode="active_during")
    assert any(v.note.note_id == "g" and v.is_zero_duration for v in active)
    carried = select_logical_notes(score.logical_notes, *span, mode="carried_in")
    assert all(v.note.note_id != "g" for v in carried)
    # Zero-duration onset at span start => included; at span end => not included (half-open)
    grace_edge = LogicalNoteIR("ge", 60, Fraction(6), Fraction(0), 1, "1", hand="right", source_note_ids=("ge",))
    score2 = ScoreIR(title="edge", measures=_measures())
    score2.logical_notes = [grace_edge]
    assert any(v.note.note_id == "ge" for v in select_logical_notes(score2.logical_notes, Fraction(4), Fraction(6), mode="starts_within")) is False
    # onset 4 is start => included
    grace_start = LogicalNoteIR("gs", 60, Fraction(4), Fraction(0), 1, "1", hand="right", source_note_ids=("gs",))
    score3 = ScoreIR(title="edge2", measures=_measures())
    score3.logical_notes = [grace_start]
    assert any(v.note.note_id == "gs" for v in select_logical_notes(score3.logical_notes, Fraction(4), Fraction(6), mode="starts_within"))
    # Written zero-duration as well
    w_active = select_written_notes(score.written_notes, *span, mode="active_during")
    assert any(v.note.note_id == "gw" and v.is_zero_duration for v in w_active)
    # Overlap for zero-duration is point
    g_view = next(v for v in active if v.note.note_id == "g")
    assert g_view.overlap == (Fraction(5), Fraction(5))


def test_empty_invalid_and_unresolved():
    # Empty results
    score = ScoreIR(title="empty", measures=_measures())
    n = LogicalNoteIR("n", 60, Fraction(1), Fraction(1), 1, "1", hand="right", source_note_ids=("n",))
    score.logical_notes = [n]
    assert select_logical_notes(score.logical_notes, Fraction(10), Fraction(12), mode="starts_within") == []
    assert select_logical_notes(score.logical_notes, Fraction(10), Fraction(12), mode="active_during") == []
    # Invalid spans
    with pytest.raises(ValueError):
        select_logical_notes(score.logical_notes, Fraction(5), Fraction(5), mode="starts_within")
    with pytest.raises(ValueError):
        select_logical_notes(score.logical_notes, Fraction(6), Fraction(5), mode="starts_within")
    with pytest.raises(ValueError):
        validate_interval(Fraction(5), Fraction(5))
    with pytest.raises(ValueError):
        intervals_overlap(Fraction(0), Fraction(2), Fraction(2), Fraction(2))
    # Unresolved source references
    score2 = ScoreIR(title="unresolved", measures=_measures())
    w = WrittenNoteIR("w", 60, Fraction(0), Fraction(1), 1, "1", hand="right")
    l = LogicalNoteIR("l", 60, Fraction(0), Fraction(1), 1, "1", hand="right", source_note_ids=("missing_id", "w"))
    score2.written_notes = [w]
    score2.logical_notes = [l]
    idx = ScoreEvidenceIndex(score2)
    assert "missing_id" in idx.unresolved_source_ids
    assert any("unknown written" in msg.lower() for msg in idx.validate())
    # written->logical still resolves for w, unresolved not mapped
    assert idx.logical_for_written("w").note_id == "l"
    assert idx.logical_for_written("missing_id") is None
    # Overlap helper still works
    assert intervals_overlap(Fraction(0), Fraction(2), Fraction(1), Fraction(3)) is True
    assert intervals_overlap(Fraction(0), Fraction(1), Fraction(1), Fraction(2)) is False
    assert overlap_interval(Fraction(0), Fraction(2), Fraction(1), Fraction(3)) == (Fraction(1), Fraction(2))
    assert overlap_interval(Fraction(0), Fraction(1), Fraction(1), Fraction(2)) is None


def test_source_immutability_and_attack_preservation():
    score, _, _ = _score_with_tie()
    original = deepcopy(score)
    span_start, span_end = Fraction(4), Fraction(8)
    # Logical selection does not mutate
    views = select_logical_notes(score.logical_notes, span_start, span_end, mode="active_during")
    assert score == original
    for v in views:
        assert v.note.duration == next(n.duration for n in original.logical_notes if n.note_id == v.note.note_id)
        assert v.overlap is None or (v.overlap[0] >= span_start and v.overlap[1] <= span_end)
    # select_region default retains attack behavior
    region = ScoreRegion(score_id=None, window_index=0, measure_start=2, measure_end=2, start_offset=span_start, end_offset=span_end, hand=None)
    selected = select_region(score, region)
    # Default logical_mode starts_within => l1 not included
    assert all(n.note_id != "l1" for n in selected.logical_notes)
    # Active mode includes l1
    selected_active = select_region(score, region, logical_mode="active_during")
    assert any(n.note_id == "l1" for n in selected_active.logical_notes)
    # Verify select_region never mutates source
    assert score.logical_notes == original.logical_notes
    # Explicit active written includes continuation
    selected_w_active = select_region(score, region, logical_mode="starts_within", written_mode="active_during")
    assert any(n.note_id == "w2" for n in selected_w_active.written_notes)


def test_cross_barline_objects_retain_identity():
    from gradus.score_understanding.models import MusicalObject

    score = ScoreIR(title="obj", measures=_measures())
    # Events across barline: 2-6 (e1 overlaps span)
    e1 = LogicalNoteIR("e1", 60, Fraction(2), Fraction(3), 1, "1", hand="right", source_note_ids=("e1",))
    e2 = LogicalNoteIR("e2", 62, Fraction(4), Fraction(2), 1, "1", hand="right", source_note_ids=("e2",))
    score.logical_notes = [e1, e2]
    obj = MusicalObject(
        object_id="ascending_scalar_run",
        occurrence_id="occ:asc:1",
        kind="ascending_scalar_run",
        label="Asc run",
        hand="right",
        start_onset=Fraction(2),
        end_onset=Fraction(6),
        measure_start=1,
        measure_end=2,
        measure_numbers=("1", "2"),
        evidence_event_ids=("e1", "e2"),
        token_ids=(),
        gesture_ids=(),
        confidence=0.9,
        payload={},
    )
    span_start, span_end = Fraction(4), Fraction(6)
    # Object crosses span boundary but retains full identity
    assert intervals_overlap(obj.start_onset, obj.end_onset, span_start, span_end)
    assert overlap_interval(obj.start_onset, obj.end_onset, span_start, span_end) == (Fraction(4), Fraction(6))
    # Selecting span should not clip object; reference is full
    assert obj.evidence_event_ids == ("e1", "e2")
    assert obj.start_onset == Fraction(2)
    # Generic selection helper works for objects via select_events_generic if they have onset/end
    # Use ScoreEvent-like view
    from gradus.score_understanding.event_table import build_event_table

    events = build_event_table(score, include_rests=False)
    # events have onset 2 and 4
    active_events = select_events_generic(events, span_start, span_end, mode="active_during")
    assert any(v.event.event_id.endswith(":e1") for v in active_events)  # carried
    assert any(v.event.event_id.endswith(":e2") for v in active_events)  # attack


def test_difficulty_attack_selection_unchanged():
    # Replicate difficulty_overview synthetic to ensure region_evidence still attack-based
    from gradus.analysis.grouping import group_onsets, group_onsets_by_hand
    from gradus.normalize.schema import ScoreIR, MeasureIR, WrittenNoteIR, LogicalNoteIR
    from gradus.pipeline import ExtractionResult
    from gradus.difficulty_analysis.overview import DifficultyOverviewProfile, OverviewOptions
    from gradus.features import extract_all
    from gradus.temporal.windows import BeatWindowSpec, build_beat_regions

    score = ScoreIR(title="synthetic", measures=[MeasureIR(i, str(i + 1), Fraction(i * 4), Fraction((i + 1) * 4)) for i in range(2)])
    for i in range(2):
        for j in range(2):
            onset = Fraction(i * 4 + j)
            nid = f"r{i}:{j}"
            score.written_notes.append(WrittenNoteIR(nid, 60, onset, Fraction(1), 1, "1", hand="right", measure_index=i))
            score.logical_notes.append(LogicalNoteIR("logical:" + nid, 60, onset, Fraction(1), 1, "1", hand="right", measure_index=i, source_note_ids=(nid,)))
    score.onset_groups = [*group_onsets(score.logical_notes), *group_onsets_by_hand(score.logical_notes)]
    # Attack selection via select_region should match helper starts_within
    regions = build_beat_regions(score, BeatWindowSpec(size=Fraction(4), step=Fraction(4), hand="right"))
    region = regions[0]
    sel = select_region(score, region)
    assert len(sel.logical_notes) == 2
    # Direct helper same count
    direct = select_logical_notes(score.logical_notes, region.start_offset, region.end_offset, mode="starts_within", hand="right")
    assert len(direct) == 2


# ----------------------------------------------------------------------
# Regression: evidence foundation correctness (issues 1-4)
# ----------------------------------------------------------------------

def test_regression_written_continuation_starts_within_not_attack():
    """1: Tied continuation selected via written starts_within, not logical attack."""
    score, _, (l1, _, _) = _score_with_tie()
    span_start, span_end = Fraction(4), Fraction(8)
    w_starts = select_written_notes(score.written_notes, span_start, span_end, mode="starts_within")
    # w2 is tied continuation (tie_stop) whose written onset 4 lies in span
    w2_views = [v for v in w_starts if v.note.note_id == "w2"]
    assert w2_views, "continuation w2 must be returned by starts_within"
    w2 = w2_views[0]
    # New API: written view exposes starts_within, not logical attack
    assert w2.starts_within is True
    assert w2.is_active is True
    # Must not be presented as logical attack; logical attack is via index mapping
    idx = ScoreEvidenceIndex(score)
    # w2 maps to logical l1 whose attack is at 2, earlier than span
    assert idx.lookup_written("w2").status == "resolved"
    assert idx.lookup_written("w2").logical.note_id == "l1"
    assert l1.onset == Fraction(2)
    # Generic helper still distinguishes: written starts_within is not is_attack alias confusion
    # Ensure is_attack alias still returns starts_within but is deprecated
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        assert w2.is_attack == w2.starts_within


def test_regression_logical_carried_retains_attack_time():
    """2: Logical event is carried_in and retains original attack time."""
    score, _, (l1, _, _) = _score_with_tie()
    span_start, span_end = Fraction(4), Fraction(8)
    active = select_logical_notes(score.logical_notes, span_start, span_end, mode="active_during")
    l1_view = next(v for v in active if v.note.note_id == "l1")
    assert l1_view.is_carried_in is True
    assert l1_view.is_attack is False
    assert l1_view.note.onset == Fraction(2)
    assert l1_view.note.duration == Fraction(4)
    assert l1_view.overlap == (Fraction(4), Fraction(6))


def test_regression_untied_reattack_distinct_attack():
    """3: Untied reattack at same pitch remains distinct attack."""
    score, _, (l1, _, l3) = _score_with_tie()
    assert l1.pitch_midi == l3.pitch_midi == 60
    assert l1.onset == Fraction(2) and l3.onset == Fraction(10)
    span = (Fraction(8), Fraction(12))
    starts = select_logical_notes(score.logical_notes, *span, mode="starts_within")
    assert any(v.note.note_id == "l3" for v in starts)
    assert all(v.note.note_id != "l1" for v in starts)
    idx = ScoreEvidenceIndex(score)
    # Distinct mappings
    assert idx.lookup_written("w1").logical.note_id == "l1"
    assert idx.lookup_written("w6").logical.note_id == "l3"
    assert idx.lookup_written("w1").logical.note_id != idx.lookup_written("w6").logical.note_id


def test_regression_ambiguous_not_first_candidate():
    """4: Ambiguous mappings cannot return whichever candidate appeared first."""
    from gradus.evidence import AmbiguousMappingError

    w = WrittenNoteIR("wA", 60, Fraction(0), Fraction(1), 1, "1")
    l1 = LogicalNoteIR("lA1", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("wA",))
    l2 = LogicalNoteIR("lA2", 60, Fraction(2), Fraction(1), 1, "1", source_note_ids=("wA",))
    for order in [(l1, l2), (l2, l1)]:
        score = ScoreIR(title="amb", measures=_measures())
        score.written_notes = [w]
        score.logical_notes = list(order)
        idx = ScoreEvidenceIndex(score)
        # Both orders must diagnose same ambiguity and raise, not return first
        assert "wA" in idx.ambiguous_written_ids
        assert any(d.code == "ambiguous_written_to_logical" for d in idx.diagnostics)
        with pytest.raises(AmbiguousMappingError) as exc:
            idx.logical_for_written("wA")
        cands = set(exc.value.candidate_logical_ids)
        assert cands == {"lA1", "lA2"}
        # Structured API also reports ambiguous with candidates
        res = idx.lookup_written("wA")
        assert res.status == "ambiguous"
        assert set(res.candidate_logical_ids) == {"lA1", "lA2"}
        # Inherited behavior: should not return a logical
        assert res.logical is None


def test_regression_duplicate_ids_no_inconsistent_success():
    """5: Duplicate written/logical IDs cannot produce inconsistent successful lookups."""
    from gradus.evidence import DuplicateIdError

    w1 = WrittenNoteIR("dupW", 60, Fraction(0), Fraction(1), 1, "1")
    w2 = WrittenNoteIR("dupW", 62, Fraction(2), Fraction(1), 1, "1")  # duplicate id diff pitch
    l1 = LogicalNoteIR("dupL", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("dupW",))
    l2 = LogicalNoteIR("dupL", 62, Fraction(2), Fraction(1), 1, "1", source_note_ids=("dupW",))
    score = ScoreIR(title="dup", measures=_measures())
    score.written_notes = [w1, w2]
    score.logical_notes = [l1, l2]
    idx = ScoreEvidenceIndex(score)
    assert "dupW" in idx.duplicate_written_ids
    assert "dupL" in idx.duplicate_logical_ids
    # Both forward and reverse must be explicit errors, not silent first-wins
    with pytest.raises(DuplicateIdError):
        idx.logical_for_written("dupW")
    with pytest.raises(DuplicateIdError):
        idx.written_notes_for_logical("dupL")
    # Structured lookup reports duplicate
    assert idx.lookup_written("dupW").status == "duplicate"
    # Ensure maps didn't silently disagree (both retain first, but lookup fails)
    # Diagnostics preserve candidate identities
    assert any(d.code == "duplicate_written_id" for d in idx.diagnostics)
    assert any(d.code == "duplicate_logical_id" for d in idx.diagnostics)


def test_regression_unmapped_written_diagnosed():
    """6: Unmapped written notes are diagnosed."""
    w1 = WrittenNoteIR("wU1", 60, Fraction(0), Fraction(1), 1, "1")
    w2 = WrittenNoteIR("wU2", 60, Fraction(2), Fraction(1), 1, "1")  # orphan
    score = ScoreIR(title="unmap", measures=_measures())
    score.written_notes = [w1, w2]
    score.logical_notes = [LogicalNoteIR("lU1", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("wU1",))]
    idx = ScoreEvidenceIndex(score)
    assert "wU2" in idx.unmapped_written_ids
    assert any(d.code == "unmapped_written_note" and d.written_id == "wU2" for d in idx.diagnostics)
    # lookup distinguishes unmapped vs missing
    assert idx.lookup_written("wU2").status == "unmapped"
    assert idx.lookup_written("noSuch").status == "missing"
    assert idx.logical_for_written("wU2") is None


def test_regression_mixed_valid_missing_partial_resolution():
    """7: Mixed valid and missing source IDs expose partial resolution explicitly."""
    from gradus.evidence import UnresolvedSourceError

    w = WrittenNoteIR("wM1", 60, Fraction(0), Fraction(1), 1, "1")
    score = ScoreIR(title="mix", measures=_measures())
    score.written_notes = [w]
    score.logical_notes = [LogicalNoteIR("lM1", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("wM1",))]
    idx = ScoreEvidenceIndex(score)
    # Structured path returns both resolved and missing directly
    res = idx.resolve_sources(("wM1", "missingX"))
    assert len(res.written_notes) == 1 and res.written_notes[0].note_id == "wM1"
    assert res.missing_ids == ("missingX",)
    assert res.is_complete is False
    # Strict note-only convenience raises with resolution attached
    with pytest.raises(UnresolvedSourceError) as exc:
        idx.score_event_source_note_ids(("wM1", "missingX"))
    assert exc.value.resolution.missing_ids == ("missingX",)
    assert exc.value.resolution.written_notes[0].note_id == "wM1"
    # Need not inspect unrelated diagnostics to discover incomplete
    assert not exc.value.resolution.is_complete


def test_regression_valid_rest_resolution_path():
    """8: Valid rest references follow documented resolution path."""
    from gradus.normalize.schema import RestEventIR

    w = WrittenNoteIR("wR", 60, Fraction(0), Fraction(1), 1, "1")
    r = RestEventIR("r1", Fraction(1), Fraction(1), 1, "1")
    score = ScoreIR(title="rest", measures=_measures())
    score.written_notes = [w]
    score.rests = [r]
    score.logical_notes = [LogicalNoteIR("lR", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("wR",))]
    idx = ScoreEvidenceIndex(score)
    # Both note and rest resolve together without misclassifying rest as broken note link
    res = idx.resolve_sources(("wR", "r1"))
    assert any(n.note_id == "wR" for n in res.written_notes)
    assert any(r.rest_id == "r1" for r in res.rests)
    assert res.missing_ids == ()
    assert res.is_complete is True
    # Note-only path documents boundary: rest ids are not notes, so strict raises with wrong-kind provenance
    from gradus.evidence import UnresolvedSourceError

    with pytest.raises(UnresolvedSourceError) as exc:
        idx.score_event_source_note_ids(("r1",))
    assert exc.value.resolution.wrong_kind_ids == ("r1",)
    assert exc.value.resolution.missing_ids == ()
    assert exc.value.resolution.is_complete is False
    assert len(exc.value.resolution.rests) == 0
    # Dedicated rest path exists
    res2 = idx.resolve_rest_sources(("r1",))
    assert res2.rests[0].rest_id == "r1"


def test_regression_invalid_modes_raise_consistently():
    """9: Invalid modes raise consistently for populated, empty, and fully filtered inputs."""
    empty: list = []
    populated = [LogicalNoteIR("x", 60, Fraction(0), Fraction(1), 1, "1", hand="left")]
    generic_dummy = type("Dummy", (), {"onset": Fraction(0), "duration": Fraction(1)})()
    for mode in ["bad", "", "UNKNOWN", "Starts_Within"]:
        for fn, args in [
            (select_logical_notes, (populated, Fraction(0), Fraction(4))),
            (select_written_notes, ([WrittenNoteIR("w", 60, Fraction(0), Fraction(1), 1, "1")], Fraction(0), Fraction(4))),
            (select_events_generic, ([generic_dummy], Fraction(0), Fraction(4))),
        ]:
            with pytest.raises(ValueError):
                fn(*args, mode=mode)  # type: ignore[arg-type]
            # Empty input must still raise before processing
            if fn is select_events_generic:
                with pytest.raises(ValueError):
                    fn(empty, Fraction(0), Fraction(4), mode=mode)  # type: ignore[arg-type]
            else:
                with pytest.raises(ValueError):
                    fn(empty, Fraction(0), Fraction(4), mode=mode)  # type: ignore[arg-type]
            # Fully filtered (no event passes filter) must still raise
            with pytest.raises(ValueError):
                fn(args[0], Fraction(0), Fraction(4), mode=mode, hand="right")  # type: ignore[arg-type]
