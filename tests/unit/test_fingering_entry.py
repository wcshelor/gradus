"""F3 service-level tests for Enter fingering entry."""

from fractions import Fraction

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.learner_context.fingering_store import FingeringStore
from gradus.fingering.entry import build_fingering_slots

SCORE = "tests/fixtures/fingering_chord_individual.musicxml"


def _session():
    score = build_score_ir(load_musicxml_document(SCORE))
    store = FingeringStore(":memory:")
    return build_fingering_slots(score, "rev1", "u1", store=store, piece_id="p1"), store


def test_chord_tones_ordered_low_to_high():
    session, _ = _session()
    pitches = [s.pitch_midi for s in session.slots]
    assert pitches == sorted(pitches)


def test_set_finger_advances():
    session, _ = _session()
    first = session.slots[0].note_id
    res = session.set_finger(1)
    assert res["finger"] == 1
    assert session.active_slot().note_id != first


def test_skip_and_back():
    session, _ = _session()
    first = session.active_slot().note_id
    session.skip()
    assert session.active_slot().note_id != first
    assert session.back() is True
    assert session.active_slot().note_id == first


def test_select_note():
    session, _ = _session()
    target = session.slots[2].note_id
    assert session.select_note(target) is True
    assert session.active_slot().note_id == target


def test_undo_restores():
    session, _ = _session()
    session.set_finger(1)
    assert session.undo() is True


def test_clear():
    session, _ = _session()
    session.set_finger(1)
    session.clear()
    assert session.assignments == {}


def test_save_and_reload():
    session, store = _session()
    session.set_finger(1)
    session.set_finger(3)
    session.set_finger(5)
    saved = session.save(store)
    assert len(saved) == 3
    # reload into new session
    score = build_score_ir(load_musicxml_document(SCORE))
    session2 = build_fingering_slots(score, "rev1", "u1", store=store, piece_id="p1")
    assert len(session2.assignments) == 3
    assert session2.assignments[session.slots[0].note_id]["finger"] == 1


def test_stale_score_state_on_save():
    session, store = _session()
    session.set_finger(1)
    try:
        session.save(store, current_score_revision="rev2")
        raised = False
    except ValueError:
        raised = True
    assert raised
    assert session.stale is True


def test_imported_marks_present():
    session, _ = _session()
    # use alternate fixture
    score = build_score_ir(load_musicxml_document("tests/fixtures/fingering_alternate.musicxml"))
    store = FingeringStore(":memory:")
    s = build_fingering_slots(score, "rev1", "u1", store=store)
    assert s.slots[0].imported_marks[0]["value_text"] == "3"
    assert s.slots[0].imported_marks[1]["alternate"] is True


def test_finish_returns_assignments():
    session, _ = _session()
    session.set_finger(2)
    out = session.finish()
    assert isinstance(out, dict)
