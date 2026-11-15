"""Whole-measure context is the default; written engraving and highlights survive."""
from copy import deepcopy
import xml.etree.ElementTree as ET

import pytest

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.score_understanding.event_table import build_event_table
from gradus.output.object_notation import build_notation_source, build_object_excerpt
from gradus.output.context_notation import HIGHLIGHT_COLOR, validate_context_musicxml
from gradus.output.notation_renderer import FakeRenderer, render_excerpt
from test_object_notation import _bundle_with_object


SOURCE = '''<score-partwise version="4.0">
<part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
<part id="P1"><measure number="1"><attributes><divisions>2</divisions><key><fifths>-3</fifths></key><time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves><clef number="1"><sign>G</sign><line>2</line></clef><clef number="2"><sign>F</sign><line>4</line></clef></attributes>
<direction><direction-type><dynamics><p/></dynamics></direction-type><staff>1</staff></direction>
<note id="u1"><pitch><step>C</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type><stem>up</stem><staff>1</staff><beam number="1">begin</beam><notations><slur type="start" number="1"/></notations></note>
<note id="u2"><pitch><step>D</step><octave>5</octave></pitch><duration>1</duration><voice>1</voice><type>eighth</type><stem>up</stem><staff>1</staff><beam number="1">end</beam></note>
<note id="u3"><pitch><step>E</step><alter>-1</alter><octave>5</octave></pitch><duration>6</duration><voice>1</voice><type>half</type><dot/><stem>up</stem><staff>1</staff><notations><slur type="stop" number="1"/></notations></note>
<backup><duration>8</duration></backup>
<note id="l1"><pitch><step>C</step><octave>3</octave></pitch><duration>8</duration><voice>2</voice><type>whole</type><staff>2</staff></note></measure>
<measure number="2"><note id="u4"><pitch><step>F</step><octave>5</octave></pitch><duration>8</duration><voice>1</voice><type>whole</type><stem>down</stem><staff>1</staff></note>
<backup><duration>8</duration></backup><note id="l2"><pitch><step>F</step><octave>3</octave></pitch><duration>8</duration><voice>2</voice><type>whole</type><staff>2</staff></note></measure>
</part></score-partwise>'''


def case(tmp_path, chosen='u2', xml=SOURCE):
    path = tmp_path/'source.musicxml'
    path.write_text(xml)
    doc = load_musicxml_document(path)
    score = build_score_ir(doc)
    source = build_notation_source(doc, score)
    events = build_event_table(score)
    event = next(e for e in events if chosen in e.source_note_ids)
    bundle, oid = _bundle_with_object(score, events, 'melodic_line', (event.event_id,))
    return doc, source, bundle, oid


@pytest.mark.parametrize('namespaced', [False, True])
def test_default_context_keeps_both_hands_beams_stems_and_marks(tmp_path, namespaced):
    xml = SOURCE.replace('version="4.0"', 'version="4.0" xmlns="http://www.musicxml.org/ns/musicxml"', 1) if namespaced else SOURCE
    doc, source, bundle, oid = case(tmp_path, xml=xml)
    before = ET.tostring(doc.root)
    result = build_object_excerpt(source, bundle, oid)
    assert result.status == 'success', result.diagnostics
    assert result.manifest['view_mode'] == 'context'
    assert result.manifest['validation']['status'] == 'passed'
    assert result.manifest['resolved_written_ids'] == ['u2']
    assert set(result.manifest['rendered_written_ids']) == {'u1', 'u2', 'u3', 'l1'}
    root = ET.fromstring(result.musicxml)
    notes = {n.get('id'): n for n in root.findall('.//note')}
    assert {key for key, n in notes.items() if n.get('color') == HIGHLIGHT_COLOR} == {'u2'}
    assert notes['u1'].findtext('beam') == 'begin'
    assert notes['u2'].findtext('beam') == 'end'
    assert notes['u2'].findtext('stem') == 'up'
    assert notes['l1'].findtext('voice') == '2'
    assert root.find('.//dynamics/p') is not None
    assert root.find('.//slur[@type="start"]') is not None
    assert root.find('.//backup/duration').text == '8'
    assert ET.tostring(doc.root) == before


def test_cut_inherits_complete_clef_meter_key_and_divisions(tmp_path):
    _, source, bundle, oid = case(tmp_path, chosen='u4')
    result = build_object_excerpt(source, bundle, oid)
    assert result.status == 'success', result.diagnostics
    root = ET.fromstring(result.musicxml)
    assert [m.get('number') for m in root.findall('./part/measure')] == ['2']
    assert root.findtext('.//divisions') == '2'
    assert root.findtext('.//fifths') == '-3'
    assert root.findtext('.//time/beats') == '4'
    assert root.findtext('.//clef[@number="2"]/line') == '4'
    assert root.findtext('.//note[@id="u4"]/stem') == 'down'
    assert root.find('.//note[@id="l2"]') is not None


@pytest.mark.parametrize('mutation', ['beam', 'stem', 'color', 'context_note', 'direction'])
def test_context_gate_catches_notation_and_highlight_changes(tmp_path, mutation):
    _, source, bundle, oid = case(tmp_path)
    result = build_object_excerpt(source, bundle, oid)
    root = ET.fromstring(result.musicxml)
    if mutation in ('beam', 'stem'):
        root.find(f'.//note[@id="u2"]/{mutation}').text = 'begin' if mutation == 'beam' else 'down'
    elif mutation == 'direction':
        root.find('.//direction/direction-type/dynamics/p').tag = 'f'
    elif mutation == 'color':
        root.find('.//note[@id="l1"]').set('color', HIGHLIGHT_COLOR)
    else:
        root.find('./part/measure').remove(root.find('.//note[@id="l1"]'))
    audit = validate_context_musicxml(ET.tostring(root, encoding='unicode'), source, ['u2'], [1])
    assert audit['status'] == 'failed'
    assert audit['errors']


def test_isolated_mode_retained_and_cannot_share_context_cache(tmp_path):
    _, source, bundle, oid = case(tmp_path)
    context = build_object_excerpt(source, bundle, oid)
    isolated = build_object_excerpt(source, bundle, oid, options={'mode':'isolated'})
    assert isolated.status == 'success'
    assert len(ET.fromstring(isolated.musicxml).findall('.//pitch')) == 1
    renderer = FakeRenderer()
    first = render_excerpt(isolated, renderer=renderer, output_dir=tmp_path/'cache')
    second = render_excerpt(context, renderer=renderer, output_dir=tmp_path/'cache')
    assert first.cache_key != second.cache_key
    assert renderer.calls == 2


def test_explicit_source_notehead_color_does_not_mask_selection(tmp_path):
    xml = SOURCE.replace('<staff>1</staff><beam number="1">end</beam>', '<staff>1</staff><notehead color="#000000">diamond</notehead><beam number="1">end</beam>')
    _, source, bundle, oid = case(tmp_path, xml=xml)
    result = build_object_excerpt(source, bundle, oid)
    assert result.status == 'success', result.diagnostics
    head = ET.fromstring(result.musicxml).find('.//note[@id="u2"]/notehead')
    assert head.text == 'diamond'
    assert head.get('color') == HIGHLIGHT_COLOR


def test_real_context_svg_has_red_selection_and_surrounding_voices(tmp_path):
    from gradus.output.notation_renderer import VerovioRenderer, verovio_available
    available, _, error = verovio_available()
    if not available:
        pytest.skip(error)
    _, source, bundle, oid = case(tmp_path)
    result = build_object_excerpt(source, bundle, oid)
    rendered = render_excerpt(result, renderer=VerovioRenderer(), output_dir=tmp_path/'svg')
    assert rendered.status == 'success', rendered.diagnostics
    root = ET.fromstring(rendered.svg)
    ids = {element.get('id') for element in root.iter()}
    assert {'u1', 'u2', 'u3', 'l1'} <= ids
    assert HIGHLIGHT_COLOR.lower() in rendered.svg.lower()
    assert 'data-gradus-paper="white"' in rendered.svg


@pytest.mark.parametrize('mutation', ['sign', 'line', 'octave', 'staff', 'missing'])
def test_inherited_double_treble_clefs_are_preserved_and_mutations_fail(tmp_path, mutation):
    xml = SOURCE.replace('<sign>F</sign><line>4</line>',
                         '<sign>G</sign><line>2</line><clef-octave-change>-1</clef-octave-change>')
    _, source, bundle, oid = case(tmp_path, chosen='u4', xml=xml)
    result = build_object_excerpt(source, bundle, oid)
    assert result.status == 'success', result.diagnostics
    root = ET.fromstring(result.musicxml)
    block = root.find('./part/measure/attributes')
    clef = block.find('clef[@number="2"]')
    assert clef.findtext('sign') == 'G'
    assert clef.findtext('clef-octave-change') == '-1'
    if mutation == 'missing':
        block.remove(clef)
    elif mutation == 'staff':
        clef.set('number', '1')
    else:
        tag, value = {'sign': ('sign', 'F'), 'line': ('line', '4'),
                      'octave': ('clef-octave-change', '0')}[mutation]
        clef.find(tag).text = value
    audit = validate_context_musicxml(ET.tostring(root, encoding='unicode'), source, ['u4'], [2])
    assert audit['status'] == 'failed'
    assert any('inherited source clefs' in error for error in audit['errors'])


def test_mid_measure_clef_change_position_is_preserved_and_checked(tmp_path):
    declaration = '<attributes><clef number="1"><sign>F</sign><line>4</line></clef></attributes>'
    xml = SOURCE.replace('<note id="u2">', declaration + '<note id="u2">')
    _, source, bundle, oid = case(tmp_path, xml=xml)
    result = build_object_excerpt(source, bundle, oid)
    assert result.status == 'success'
    root = ET.fromstring(result.musicxml)
    measure = root.find('./part/measure')
    change = measure.findall('attributes')[1]
    measure.remove(change)
    measure.insert(1, change)  # Before u1 rather than between u1 and u2.
    audit = validate_context_musicxml(ET.tostring(root, encoding='unicode'), source, ['u2'], [1])
    assert audit['status'] == 'failed'


def test_real_svg_uses_two_treble_clefs_when_source_does(tmp_path):
    from gradus.output.notation_renderer import VerovioRenderer, verovio_available
    available, _, error = verovio_available()
    if not available:
        pytest.skip(error)
    xml = SOURCE.replace('<sign>F</sign><line>4</line>', '<sign>G</sign><line>2</line>')
    _, source, bundle, oid = case(tmp_path, chosen='u4', xml=xml)
    rendered = render_excerpt(build_object_excerpt(source, bundle, oid),
                              renderer=VerovioRenderer(), output_dir=tmp_path/'svg')
    assert rendered.status == 'success', rendered.diagnostics
    root = ET.fromstring(rendered.svg)
    clefs = [e for e in root.iter() if 'clef' in e.get('class', '').split()]
    glyphs = [use.get('{http://www.w3.org/1999/xlink}href', '')
              for clef in clefs for use in clef.iter() if use.tag.endswith('}use')]
    assert len(clefs) == 2
    assert len(glyphs) == 2
    assert all(glyph.startswith('#E050-') for glyph in glyphs)  # SMuFL gClef
