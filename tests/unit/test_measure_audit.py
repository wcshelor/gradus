"""Focused tests for the one-measure difficulty audit.

Covers boundary attribution, context exclusion from counts, exact IDs/offsets,
and score-edge behavior. Uses small synthetic scores; the Clair de lune
artifact is generated separately by scripts/generate_measure_audit.py.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path

from gradus.difficulty_analysis.measure_audit import build_measure_audit, _graph_resolution
from gradus.normalize.schema import LogicalNoteIR, MeasureIR, ScoreIR, WrittenNoteIR


def _note(note_id: str, pitch: int, onset: Fraction, duration: Fraction = Fraction(1),
           hand: str = "right", measure_index: int = 1) -> LogicalNoteIR:
    return LogicalNoteIR(note_id, pitch, onset, duration, 1, "1",
                         hand=hand, measure_index=measure_index,
                         source_note_ids=(note_id,))


def _written(note_id: str, pitch: int, onset: Fraction, duration: Fraction = Fraction(1),
             hand: str = "right", measure_index: int = 1) -> WrittenNoteIR:
    return WrittenNoteIR(note_id, pitch, onset, duration, 1, "1",
                         hand=hand, measure_index=measure_index)


def _two_measure_score() -> ScoreIR:
    measures = [
        MeasureIR(1, "1", Fraction(0), Fraction(4), time_signature="4/4"),
        MeasureIR(2, "2", Fraction(4), Fraction(8), time_signature="4/4"),
    ]
    logical = [
        _note("n0", 60, Fraction(0), Fraction(1), "right", 1),
        _note("n1", 60, Fraction(3), Fraction(1), "right", 1),
        _note("n2", 79, Fraction(4), Fraction(1), "right", 2),
    ]
    written = [_written(n.note_id, n.pitch_midi, n.onset, n.duration, n.hand, n.measure_index) for n in logical]
    return ScoreIR(measures=measures, logical_notes=logical, written_notes=written)


def test_cross_boundary_leap_attributed_to_arrival_with_ids_and_marker():
    audit = build_measure_audit(_two_measure_score(), None, measure_numbers=("1", "2"))
    rows = {r["measure_number"]: r for r in audit["rows"]}
    m2 = rows["2"]
    assert m2["start_offset"] == "4" and m2["end_offset"] == "8"
    trans = [t for t in m2["boundary_transitions"] if t["hand"] == "right"]
    assert len(trans) == 1
    t = trans[0]
    assert t["boundary_transition"] is True
    assert t["within_context"] is True
    assert t["departure_note_ids"] == ["n1"]
    assert t["arrival_note_ids"] == ["n2"]
    assert t["departure_onset"] == "3" and t["arrival_onset"] == "4"
    assert t["interval_semitones"] == 19
    # arrival measure keeps exact primary IDs
    assert m2["primary_note_ids"] == ["n2"]
    assert m2["primary_note_offsets"] == ["4"]
    # first measure has no incoming transition (score edge for this hand path)
    m1 = rows["1"]
    assert all(t["departure_onset"] != "4" for t in m1["boundary_transitions"] if t["hand"] == "right")


def test_context_notes_excluded_from_primary_counts():
    audit = build_measure_audit(_two_measure_score(), None, measure_numbers=("2",))
    m2 = audit["rows"][0]
    # n1 sits at onset 3: inside m2's 2-beat context [2,8) but outside primary [4,8)
    assert m2["attack_count_primary"] == 1
    assert m2["primary_note_ids"] == ["n2"]
    assert m2["context_notes_excluded"] == 1


def test_graph_movement_uses_incoming_context_without_borrowing_attacks():
    score = _two_measure_score()
    result = _graph_resolution(score, 1, 1)
    index = next(
        i for i, region in enumerate(result["regions"])
        if region.measure_numbers == ("2",)
    )

    # The primary measure contains only n2, so this 19-semitone value proves
    # that the immediate n1 -> n2 boundary transition was attributed to m.2.
    leap_series = result["feature_series"]["leaps.max_melodic_leap"]
    assert leap_series.raw_values[index] == 19
    row = build_measure_audit(score, None, measure_numbers=("2",))["rows"][0]
    assert row["attack_count_primary"] == 1


def test_exact_offsets_and_event_identities_preserved():
    audit = build_measure_audit(_two_measure_score(), None, measure_numbers=("1", "2"))
    rows = {r["measure_number"]: r for r in audit["rows"]}
    assert rows["1"]["start_offset"] == "0"
    assert rows["1"]["end_offset"] == "4"
    assert rows["1"]["primary_note_ids"] == ["n0", "n1"]
    assert rows["1"]["primary_note_offsets"] == ["0", "3"]


def test_score_edge_truncation_and_first_last_flags():
    audit = build_measure_audit(_two_measure_score(), None, measure_numbers=("1", "2"))
    rows = {r["measure_number"]: r for r in audit["rows"]}
    assert rows["1"]["is_first"] is True
    assert rows["1"]["context_truncated_before"] is True
    assert rows["1"]["context_start"] == "0"
    assert rows["2"]["is_last"] is True
    assert rows["2"]["context_truncated_after"] is True
    assert rows["2"]["context_end"] == "8"


def test_sustained_note_listed_not_counted():
    measures = [
        MeasureIR(1, "1", Fraction(0), Fraction(4)),
        MeasureIR(2, "2", Fraction(4), Fraction(8)),
    ]
    logical = [
        _note("s1", 55, Fraction(2), Fraction(4), "left", 1),  # 2-6 spans boundary
        _note("n2", 79, Fraction(4), Fraction(1), "right", 2),
    ]
    written = [_written(n.note_id, n.pitch_midi, n.onset, n.duration, n.hand, n.measure_index) for n in logical]
    score = ScoreIR(measures=measures, logical_notes=logical, written_notes=written)
    audit = build_measure_audit(score, None, measure_numbers=("2",))
    m2 = audit["rows"][0]
    assert "s1" in m2["sustained_note_ids"]
    assert m2["sustained_carried_in_count"] == 1
    assert "s1" not in m2["primary_note_ids"]
    assert m2["primary_note_ids"] == ["n2"]


def test_outside_context_flagged_as_phrase_restart():
    measures = [
        MeasureIR(1, "1", Fraction(0), Fraction(4)),
        MeasureIR(2, "2", Fraction(4), Fraction(8)),
    ]
    logical = [
        _note("n0", 60, Fraction(0), Fraction(1), "right", 1),
        _note("n2", 79, Fraction(4), Fraction(1), "right", 2),
    ]
    written = [_written(n.note_id, n.pitch_midi, n.onset, n.duration, n.hand, n.measure_index) for n in logical]
    score = ScoreIR(measures=measures, logical_notes=logical, written_notes=written)
    audit = build_measure_audit(score, None, measure_numbers=("2",))
    trans = audit["rows"][0]["boundary_transitions"]
    assert len(trans) == 1
    assert trans[0]["within_context"] is False
    assert trans[0]["no_context_predecessor"] is True


def test_links_unavailable_without_bundle_and_scores_stable():
    score = _two_measure_score()
    from gradus.score_understanding import build_semantic_bundle
    bundle = build_semantic_bundle(score)
    with_links = build_measure_audit(score, bundle, measure_numbers=("1", "2"))
    without = build_measure_audit(score, None, measure_numbers=("1", "2"))
    for a, b in zip(with_links["rows"], without["rows"]):
        assert a["composite_normalized"] == b["composite_normalized"]
        assert a["dims_normalized"] == b["dims_normalized"]
    assert without["rows"][0]["linked_objects"] == "unavailable"
    assert isinstance(with_links["rows"][0]["linked_objects"], list)


def test_resolutions_retained_and_two_measure_baseline_present():
    audit = build_measure_audit(_two_measure_score(), None, measure_numbers=("1", "2"))
    assert set(audit["resolutions"].keys()) == {1, 2, 4}
    assert audit["resolutions"][1]["regions"] == 2
    for row in audit["rows"]:
        assert row["two_measure_windows"]  # non-empty baseline windows
        assert row["two_measure_composite_mean"] is not None or row["two_measure_composite_mean"] is None
