"""F1 tests for MusicXML/MXL source fingering preservation."""

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.assistant.score_registry import ScoreRegistry

FIXTURE = "tests/fixtures"


def _marks(name, ext):
    score = build_score_ir(load_musicxml_document(f"{FIXTURE}/{name}{ext}"))
    return score, [(n.note_id, [(f.value_text, f.parsed_finger, f.alternate, f.substitution) for f in n.source_fingerings]) for n in score.written_notes]


def test_musicxml_and_mxl_produce_identical_fingering_facts():
    for name in ["fingering_simple_scale", "fingering_tie_substitution", "fingering_chord_individual", "fingering_cross_staff", "fingering_alternate", "fingering_malformed"]:
        _, a = _marks(name, ".musicxml")
        _, b = _marks(name, ".mxl")
        assert a == b


def test_multiple_alternate_and_substitution_marks_survive():
    _, marks = _marks("fingering_alternate", ".musicxml")
    assert marks == [("n1", [("3", 3, False, False), ("4", 4, True, False)])]
    _, marks = _marks("fingering_tie_substitution", ".musicxml")
    assert marks == [("n1", [("1", 1, False, False)]), ("n2", [("2", 2, False, True)])]


def test_tied_notes_retain_per_written_note_marks():
    score = build_score_ir(load_musicxml_document(f"{FIXTURE}/fingering_tie_substitution.musicxml"))
    assert [n.note_id for n in score.written_notes] == ["n1", "n2"]
    assert score.logical_notes[0].source_note_ids == ("n1", "n2")
    assert score.written_notes[0].source_fingerings[0].value_text == "1"
    assert score.written_notes[1].source_fingerings[0].value_text == "2"
    assert score.written_notes[1].source_fingerings[0].substitution is True


def test_malformed_values_create_diagnostics_without_dropping():
    score = build_score_ir(load_musicxml_document(f"{FIXTURE}/fingering_malformed.musicxml"))
    assert len(score.written_notes) == 4
    for note in score.written_notes:
        assert len(note.source_fingerings) == 1
        assert note.source_fingerings[0].parsed_finger is None
        assert note.source_fingerings[0].diagnostic == "uninterpretable_fingering"
    assert [d.code for d in score.diagnostics].count("uninterpretable_fingering") == 4


def test_existing_score_without_fingerings_is_unchanged():
    score = build_score_ir(load_musicxml_document("tests/fixtures/minimal_piano.musicxml"))
    for note in score.written_notes:
        assert note.source_fingerings == ()


def test_revision_hash_changes_when_fingering_changes():
    import copy
    from gradus.normalize.schema import SourceFingeringIR
    base = build_score_ir(load_musicxml_document(f"{FIXTURE}/fingering_simple_scale.musicxml"))
    r1 = ScoreRegistry().register(base).revision
    changed = copy.deepcopy(base)
    changed.written_notes[0].source_fingerings = (SourceFingeringIR(value_text="9", diagnostic="uninterpretable_fingering"),)
    r2 = ScoreRegistry().register(changed).revision
    assert r1 != r2


def test_namespaced_musicxml_parses_fingerings():
    import pathlib, tempfile
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1" xmlns="http://www.musicxml.org/ns/musicxml">
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>1</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <staves>2</staves>
        <clef number="1"><sign>G</sign><line>2</line></clef>
        <clef number="2"><sign>F</sign><line>4</line></clef>
      </attributes>
      <note>
        <pitch><step>C</step><octave>4</octave></pitch>
        <duration>1</duration><type>quarter</type>
        <staff>1</staff>
        <notations>
          <technical>
            <fingering alternate="yes" placement="above">3</fingering>
          </technical>
        </notations>
      </note>
    </measure>
  </part>
</score-partwise>
"""
    p = pathlib.Path(tempfile.mkdtemp(dir="artifacts/_scratch")) / "namespaced.musicxml"
    p.write_text(xml, encoding="utf-8")
    score = build_score_ir(load_musicxml_document(p))
    assert score.written_notes[0].source_fingerings[0].value_text == "3"
    assert score.written_notes[0].source_fingerings[0].alternate is True
    assert score.written_notes[0].source_fingerings[0].placement == "above"


def test_verbatim_text_preserved_for_unusual_values():
    score = build_score_ir(load_musicxml_document(f"{FIXTURE}/fingering_malformed.musicxml"))
    texts = [n.source_fingerings[0].value_text for n in score.written_notes]
    assert texts == ["x", "T", "1-2", "0"]
