"""Sustained passagework is tied to successive attacks in one hand."""

from fractions import Fraction
from pathlib import Path

from gradus.features.passagework import FEATURE_ID, detect_runs, extract
from gradus.normalize.schema import LogicalNoteIR, MeasureIR, ScoreIR


def score_with(pitches, *, duration=Fraction(1, 4), step=Fraction(1, 4), chord=False):
    notes = []
    for i, pitch in enumerate(pitches):
        onset = i * step
        notes.append(LogicalNoteIR(f"n{i}", pitch, onset, duration, 2, "1", "left", measure_index=1))
        if chord:
            notes.append(LogicalNoteIR(f"c{i}", pitch + 4, onset, duration, 2, "1", "left", measure_index=1))
    return ScoreIR(measures=[MeasureIR(1, "1", Fraction(0), Fraction(4))], logical_notes=notes)


def test_continuous_short_notes_score_and_travel_bonus():
    narrow = score_with([60, 62] * 8)
    wide = score_with([60, 64, 67, 72, 76, 79, 76, 72, 67, 64, 60, 64, 67, 72, 76, 79])
    nrun = detect_runs(narrow, "left")[0]
    wrun = detect_runs(wide, "left")[0]
    assert wrun.score > nrun.score > 0
    assert wrun.pitch_range == 19
    assert wrun.note_ids == tuple(f"n{i}" for i in range(16))
    assert extract(wide)[0].feature_id == FEATURE_ID


def test_block_chords_and_isolated_leaps_do_not_look_like_passagework():
    assert not detect_runs(score_with([48, 60, 48, 60, 48, 60, 48, 60], chord=True), "left")
    assert not detect_runs(score_with([48, 72, 48, 72], step=Fraction(1)), "left")


def test_same_pitch_multi_voice_attack_does_not_break_passagework():
    score = score_with([60, 62, 64, 65, 67, 69, 71, 72])
    duplicate = LogicalNoteIR(
        "shared-voice",
        65,
        Fraction(3, 4),
        Fraction(1, 2),
        2,
        "2",
        "left",
        measure_index=1,
    )
    score.logical_notes.append(duplicate)

    runs = detect_runs(score, "left")

    assert len(runs) == 1
    assert len(runs[0].note_ids) == 8
    assert set(runs[0].evidence_note_ids) == {
        *(f"n{i}" for i in range(8)),
        "shared-voice",
    }


def test_clair_de_lune_dexterity_plateau_has_left_hand_evidence():
    from gradus.io.musicxml import load_musicxml_document
    from gradus.normalize.converters import build_score_ir
    from gradus.assistant.dashboard_analysis import _compute_difficulty_payload

    path = Path(__file__).resolve().parents[2] / "data/scores/reference/debussy_clair-de-lune.musicxml"
    score = build_score_ir(load_musicxml_document(path))
    payload, diagnostics = _compute_difficulty_payload(score)
    assert not diagnostics
    graph = payload["front_graph_taxonomy"]["graph_series"]["finger_dexterity"]
    values = {int(region["measure_numbers"][0]): v for region, v in zip(graph["regions"], graph["normalized_values"])}
    assert values[27] > values[24] + 0.4
    # One-measure ownership preserves the sustained 27-33 passage while no
    # longer borrowing activity from a neighboring measure to fill local dips.
    assert min(values[m] for m in range(27, 34)) > 0.65
    feature = payload["front_graph_taxonomy"]["graph_series"]["finger_dexterity"]["contributing_feature_ids"]
    assert FEATURE_ID in feature
    assert all(len(region["measure_numbers"]) == 1 for region in graph["regions"])
    idx = next(i for i, r in enumerate(graph["regions"]) if r["measure_numbers"] == ["27"])
    evidence = payload["front_graph_taxonomy"]["passagework_evidence_per_window"][idx]
    assert any(run["hand"] == "left" and len(run["note_ids"]) >= 10 for run in evidence)


def test_clair_de_lune_measure_30_has_no_false_passagework_dip():
    from gradus.io.musicxml import load_musicxml_document
    from gradus.normalize.converters import build_score_ir
    from gradus.assistant.dashboard_analysis import _compute_difficulty_payload

    path = Path(__file__).resolve().parents[2] / "data/scores/reference/debussy_clair-de-lune.musicxml"
    score = build_score_ir(load_musicxml_document(path))
    payload, diagnostics = _compute_difficulty_payload(score)
    assert not diagnostics
    graph = payload["front_graph_taxonomy"]["graph_series"]["finger_dexterity"]
    values = {
        int(region["measure_numbers"][0]): value
        for region, value in zip(graph["regions"], graph["normalized_values"])
    }

    assert values[30] >= min(values[29], values[31]) - 0.03
    idx = next(i for i, region in enumerate(graph["regions"]) if region["measure_numbers"] == ["30"])
    evidence = payload["front_graph_taxonomy"]["passagework_evidence_per_window"][idx]
    run = max((item for item in evidence if item["hand"] == "left"), key=lambda item: item["score"])
    assert len(run["note_ids"]) == 18
    assert len(run["evidence_note_ids"]) == 19

    movement = payload["front_graph_taxonomy"]["graph_series"]["hand_movement_position"]
    movement_values = {
        int(region["measure_numbers"][0]): value
        for region, value in zip(movement["regions"], movement["normalized_values"])
    }
    assert movement_values[33] > movement_values[30]
