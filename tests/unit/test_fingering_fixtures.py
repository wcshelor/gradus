"""F0 synthetic fingering fixture checks.

These checks intentionally cover only contract-level invariants available before
F1: files load through the same MusicXML/MXL pathway, note identities are stable,
and tie collapse preserves per-written-note identity.
"""

from pathlib import Path

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
NAMES = [
    "fingering_simple_scale",
    "fingering_tie_substitution",
    "fingering_chord_individual",
    "fingering_cross_staff",
    "fingering_alternate",
    "fingering_malformed",
]


def _ids(name: str, ext: str) -> list[str]:
    score = build_score_ir(load_musicxml_document(FIXTURE_DIR / f"{name}{ext}"))
    return [note.note_id for note in score.written_notes]


def test_fingering_fixtures_load_and_have_stable_ids():
    for name in NAMES:
        xml_ids = _ids(name, ".musicxml")
        mxl_ids = _ids(name, ".mxl")
        assert xml_ids == mxl_ids, (name, xml_ids, mxl_ids)
        assert xml_ids, name


def test_simple_scale_has_five_written_notes():
    assert _ids("fingering_simple_scale", ".musicxml") == ["n1", "n2", "n3", "n4", "n5"]


def test_tie_substitution_preserves_written_note_chain():
    score = build_score_ir(load_musicxml_document(FIXTURE_DIR / "fingering_tie_substitution.musicxml"))
    assert [note.note_id for note in score.written_notes] == ["n1", "n2"]
    assert score.logical_notes[0].source_note_ids == ("n1", "n2")


def test_cross_staff_defaults_are_staff_based():
    score = build_score_ir(load_musicxml_document(FIXTURE_DIR / "fingering_cross_staff.musicxml"))
    by_id = {note.note_id: note for note in score.written_notes}
    assert by_id["n1"].hand == "right"
    assert by_id["n2"].hand == "right"
    assert by_id["n3"].hand == "left"
    assert by_id["n4"].hand == "left"


def test_malformed_fixture_keeps_all_written_notes():
    assert _ids("fingering_malformed", ".musicxml") == ["n1", "n2", "n3", "n4"]
