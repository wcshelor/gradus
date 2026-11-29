from fractions import Fraction
from pathlib import Path

from gradus.analysis.reference_metrics import compute_reference_metrics
from gradus.normalize.schema import ScoreIR, WrittenNoteIR, LogicalNoteIR, MeasureIR


def _measure(index: int, number: str, start: int) -> MeasureIR:
    return MeasureIR(measure_index=index, measure_number=number, start=Fraction(start), end=Fraction(start + 4))


def test_empty_tuplet_set_vs_tuplet_is_not_polyrhythm():
    measures = [_measure(1, "0", 0), _measure(2, "1", 4)]
    notes = [
        WrittenNoteIR(note_id="r", pitch_midi=60, onset=Fraction(4), duration=Fraction(1), staff=1, voice="1", hand="right", measure_index=2, duration_type="quarter", tuplet_actual=3, tuplet_normal=2),
        WrittenNoteIR(note_id="l", pitch_midi=48, onset=Fraction(4), duration=Fraction(1), staff=2, voice="2", hand="left", measure_index=2, duration_type="quarter"),
    ]
    logical = [LogicalNoteIR(note_id=n.note_id, pitch_midi=n.pitch_midi, onset=n.onset, duration=n.duration, staff=n.staff, voice=n.voice, hand=n.hand, measure_index=n.measure_index) for n in notes]
    score = ScoreIR(source_path=Path("x"), measures=measures, written_notes=notes, logical_notes=logical)
    metrics = compute_reference_metrics(score)
    assert 2 in metrics.asymmetric_tuplet_measures
    assert 2 not in metrics.polyrhythm_measures


def test_competing_tuplets_in_both_hands_is_polyrhythm():
    measures = [_measure(1, "0", 0), _measure(2, "1", 4)]
    notes = [
        WrittenNoteIR(note_id="r", pitch_midi=60, onset=Fraction(4), duration=Fraction(1), staff=1, voice="1", hand="right", measure_index=2, duration_type="quarter", tuplet_actual=3, tuplet_normal=2),
        WrittenNoteIR(note_id="l", pitch_midi=48, onset=Fraction(4), duration=Fraction(1), staff=2, voice="2", hand="left", measure_index=2, duration_type="quarter", tuplet_actual=2, tuplet_normal=3),
    ]
    logical = [LogicalNoteIR(note_id=n.note_id, pitch_midi=n.pitch_midi, onset=n.onset, duration=n.duration, staff=n.staff, voice=n.voice, hand=n.hand, measure_index=n.measure_index) for n in notes]
    score = ScoreIR(source_path=Path("x"), measures=measures, written_notes=notes, logical_notes=logical)
    metrics = compute_reference_metrics(score)
    assert 2 in metrics.polyrhythm_measures


def test_matching_tuplets_in_both_hands_is_not_polyrhythm():
    measures = [_measure(1, "0", 0), _measure(2, "1", 4)]
    notes = [
        WrittenNoteIR(note_id="r", pitch_midi=60, onset=Fraction(4), duration=Fraction(1), staff=1, voice="1", hand="right", measure_index=2, duration_type="quarter", tuplet_actual=3, tuplet_normal=2),
        WrittenNoteIR(note_id="l", pitch_midi=48, onset=Fraction(4), duration=Fraction(1), staff=2, voice="2", hand="left", measure_index=2, duration_type="quarter", tuplet_actual=3, tuplet_normal=2),
    ]
    logical = [LogicalNoteIR(note_id=n.note_id, pitch_midi=n.pitch_midi, onset=n.onset, duration=n.duration, staff=n.staff, voice=n.voice, hand=n.hand, measure_index=n.measure_index) for n in notes]
    score = ScoreIR(source_path=Path("x"), measures=measures, written_notes=notes, logical_notes=logical)
    metrics = compute_reference_metrics(score)
    assert 2 not in metrics.polyrhythm_measures