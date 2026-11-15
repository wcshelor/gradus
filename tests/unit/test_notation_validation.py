"""Musical contract tests and deliberate corruption of actual exported MusicXML."""
from dataclasses import replace
from fractions import Fraction
import xml.etree.ElementTree as ET

import pytest

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.output.object_notation import build_notation_source, build_object_excerpt
from gradus.output.notation_validation import read_part, validate_excerpt
from gradus.score_understanding.event_table import build_event_table
from test_object_notation import _bundle_with_object, SIMPLE_MELODY, TUPLET_DOTTED_GRACE_XML


POLYPHONY = '''<score-partwise version="4.0">
<part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
<part id="P1"><measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>
<note id="u1"><pitch><step>C</step><octave>3</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type><stem>up</stem><staff>2</staff></note>
<note id="u2"><pitch><step>D</step><octave>3</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type><stem>up</stem><staff>2</staff></note>
<note id="u3"><pitch><step>E</step><octave>3</octave></pitch><duration>2</duration><voice>1</voice><type>half</type><stem>up</stem><staff>2</staff></note>
<backup><duration>4</duration></backup>
<note id="l1"><pitch><step>C</step><octave>2</octave></pitch><duration>2</duration><voice>2</voice><type>half</type><stem>down</stem><staff>2</staff></note>
<note id="l2"><pitch><step>G</step><octave>2</octave></pitch><duration>2</duration><voice>2</voice><type>half</type><stem>down</stem><staff>2</staff></note>
</measure></part></score-partwise>'''

CROSS_STAFF_CHORD = '''<score-partwise version="4.0">
<part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
<part id="P1"><measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>
<note id="a"><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type><staff>1</staff></note>
<note id="b"><chord/><pitch><step>C</step><octave>3</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type><staff>2</staff></note>
</measure></part></score-partwise>'''


def case(tmp_path, xml=POLYPHONY, selected=None):
    path = tmp_path / 'case.musicxml'
    path.write_text(xml)
    doc = load_musicxml_document(path)
    score = build_score_ir(doc)
    source = build_notation_source(doc, score)
    events = build_event_table(score)
    ids = tuple(e.event_id for e in events if selected is None or set(e.source_note_ids) & set(selected))
    bundle, oid = _bundle_with_object(score, events, 'stepwise_melody', ids)
    return source, bundle, oid, build_object_excerpt(source, bundle, oid, options={"mode": "isolated"})


def test_polyphonic_bass_voice_onsets_and_stems_survive_removal(tmp_path):
    source, _, _, result = case(tmp_path, selected=['u2', 'u3', 'l1', 'l2'])
    assert result.status == 'success'
    assert result.manifest['validation']['source_to_normalized']['status'] == 'passed'
    actual = read_part(ET.fromstring(result.musicxml).find('part'))
    notes = {n.identity: n for n in actual.notes if not n.filler}
    assert notes['u2'].onset == 1
    assert notes['u3'].onset == 2
    assert notes['l1'].onset == 0
    assert notes['l2'].onset == 2
    assert notes['u2'].voice == '1' and notes['l1'].voice == '2'
    root = ET.fromstring(result.musicxml)
    assert root.find(".//note[@id='u2']/stem").text == 'up'
    assert root.find(".//note[@id='l1']/stem").text == 'down'
    assert actual.measures == source.source_audit.measures


@pytest.mark.parametrize('mutation,diagnostic', [
    ('duration', 'duration'), ('voice', 'voice'), ('staff', 'staff'),
    ('remove', 'membership'), ('backup', 'onset'), ('chord', 'chord'),
])
def test_output_audit_detects_deliberate_corruption(tmp_path, mutation, diagnostic):
    source, _, _, result = case(tmp_path, selected=['u2', 'u3', 'l1', 'l2'])
    assert result.status == 'success'
    root = ET.fromstring(result.musicxml)
    first = root.find(".//note[@id='u2']")
    if mutation in ('voice', 'staff'):
        first.find(mutation).text = '99'
    elif mutation == 'duration':
        first.find('duration').text = str(int(first.findtext('duration')) + 1)
    elif mutation == 'remove':
        root.find('./part/measure').remove(first)
    elif mutation == 'backup':
        backup = root.find('.//backup/duration')
        backup.text = str(int(backup.text) - 1)
    elif mutation == 'chord':
        root.find(".//note[@id='u3']").insert(0, ET.Element('chord'))
    audit = validate_excerpt(ET.tostring(root, encoding='unicode'), source.source_audit,
                             result.manifest['resolved_written_ids'], [1])
    assert audit['status'] == 'failed'
    assert diagnostic in ' '.join(audit['errors'])


def test_cross_staff_chord_and_removed_anchor_preserved(tmp_path):
    for selected in (['a', 'b'], ['b']):
        source, _, _, result = case(tmp_path, CROSS_STAFF_CHORD, selected)
        assert result.status == 'success', result.diagnostics
        root = ET.fromstring(result.musicxml)
        assert len(root.findall('.//chord')) == len(selected)-1
        assert root.find(".//note[@id='b']/staff").text == '2'


def test_cursor_uses_chord_anchor_duration_not_longest_tone(tmp_path):
    # Source cursor advances one quarter after the anchor, while another chord
    # member sustains two quarters. The following attack is still at offset one.
    xml = CROSS_STAFF_CHORD.replace('<duration>4</duration>', '<duration>1</duration>', 1)
    xml = xml.replace('</measure>', '<note id="c"><pitch><step>D</step><octave>4</octave></pitch><duration>3</duration><voice>1</voice><type>half</type><staff>1</staff></note></measure>')
    _, _, _, result = case(tmp_path, xml)
    assert result.status == 'success', result.diagnostics
    facts = read_part(ET.fromstring(result.musicxml).find('part'))
    assert next(n for n in facts.notes if n.identity == 'c').onset == 1


def test_failing_gate_cannot_advertise_success(tmp_path, monkeypatch):
    import gradus.output.object_notation as module
    source, bundle, oid, _ = case(tmp_path)
    original = module._build_isolated_musicxml
    def broken_builder(**kwargs):
        xml, diagnostics, mapping = original(**kwargs)
        root = ET.fromstring(xml)
        root.find(".//note[@id='u1']/voice").text = 'incorrect'
        return ET.tostring(root, encoding='unicode'), diagnostics, mapping
    monkeypatch.setattr(module, '_build_isolated_musicxml', broken_builder)
    result = build_object_excerpt(source, bundle, oid, options={"mode": "isolated"})
    assert result.status == 'invalid'
    assert result.manifest['validation']['status'] == 'failed'
    from gradus.output.notation_renderer import render_excerpt, FakeRenderer
    renderer = FakeRenderer()
    assert render_excerpt(result, renderer=renderer).status == 'unsupported'
    assert renderer.calls == 0


def test_raw_source_audit_catches_normalized_timing_error(tmp_path):
    from gradus.output.notation_validation import validate_normalized
    path = tmp_path / 'source.musicxml'
    path.write_text(SIMPLE_MELODY)
    doc = load_musicxml_document(path)
    score = build_score_ir(doc)
    raw = read_part(doc.root.find('part'))
    score.written_notes[0] = replace(score.written_notes[0], onset=Fraction(1, 3))
    report = validate_normalized(raw, score.written_notes, score.rests, score.measures)
    assert report['status'] == 'failed'
    assert 'normalized onset expected 0, actual 1/3' in ' '.join(report['errors'])


def test_grace_order_corruption_detected(tmp_path):
    xml = TUPLET_DOTTED_GRACE_XML.replace('<note id="n3">', '<note id="g2"><grace/><pitch><step>D</step><octave>4</octave></pitch><voice>1</voice><type>eighth</type><staff>1</staff></note><note id="n3">')
    source, _, _, result = case(tmp_path, xml)
    assert result.status == 'success'
    root = ET.fromstring(result.musicxml)
    measure = root.find('./part/measure')
    a, b = measure.find("note[@id='g1']"), measure.find("note[@id='g2']")
    pos = list(measure).index(a)
    measure.remove(b)
    measure.insert(pos, b)
    report = validate_excerpt(ET.tostring(root, encoding='unicode'), source.source_audit,
                              result.manifest['resolved_written_ids'], [1])
    assert report['status'] == 'failed'
    assert 'grace order' in ' '.join(report['errors'])


def test_missing_chord_member_is_not_hidden_by_manifest(tmp_path):
    source, _, _, result = case(tmp_path, CROSS_STAFF_CHORD)
    root = ET.fromstring(result.musicxml)
    root.find('./part/measure').remove(root.find(".//note[@id='b']"))
    # The builder's membership claims are untouched: inspect the actual XML.
    report = validate_excerpt(ET.tostring(root, encoding='unicode'), source.source_audit,
                              result.manifest['resolved_written_ids'], [1])
    assert report['status'] == 'failed'
    assert 'missing [\'b\']' in ' '.join(report['errors'])
    assert 'chord relationships' in ' '.join(report['errors'])


def test_same_voice_independent_overlap_is_rejected(tmp_path):
    # Two independent simultaneous attacks declared as the same voice must not
    # silently become a chord or get shifted to accommodate one another.
    xml = POLYPHONY.replace('<voice>2</voice>', '<voice>1</voice>')
    _, _, _, result = case(tmp_path, xml)
    assert result.status == 'unsupported'
    assert 'unsupported overlap' in ' '.join(result.diagnostics)


def test_changed_meter_is_detected_even_when_note_offsets_match(tmp_path):
    source, _, _, result = case(tmp_path)
    root = ET.fromstring(result.musicxml)
    root.find('.//time/beats').text = '3'
    report = validate_excerpt(ET.tostring(root, encoding='unicode'), source.source_audit,
                              result.manifest['resolved_written_ids'], [1])
    assert report['status'] == 'failed'
    assert 'meter expected' in ' '.join(report['errors'])
