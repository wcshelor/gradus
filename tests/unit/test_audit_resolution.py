"""Concrete score evidence for the formerly open shared-voice/grouping findings."""
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import json
import xml.etree.ElementTree as ET

import pytest

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.score_understanding import build_semantic_bundle
from gradus.score_understanding.models import SemanticBundle
from gradus.score_understanding.event_table import build_event_table
from gradus.temporal.selection import select_region
from gradus.temporal.windows import MeasureWindowSpec, build_measure_regions
from gradus.output.object_notation import build_notation_source, build_object_excerpt
from gradus.output.notation_renderer import VerovioRenderer, render_excerpt, verovio_available
from gradus.output.shared_notation import prepare_engraving, note_positions, color_shared_heads
from experiments.score_understanding.presentation import build_review_groups, presentation_notation_bundle
from test_object_notation import _bundle_with_object
from test_context_notation import SOURCE


@pytest.fixture(scope='module')
def source():
    doc = load_musicxml_document(Path(__file__).resolve().parents[2]/'data/scores/reference/debussy_clair-de-lune.musicxml')
    score = build_score_ir(doc)
    return doc, score, build_measure_regions(score, MeasureWindowSpec(2, 2))


def window(source, index):
    _, score, regions = source
    return build_semantic_bundle(select_region(score, regions[index]))


def source_ids(bundle, ids):
    return {sid for e in bundle.events if e.event_id in ids for sid in e.source_note_ids}


def test_long_source_slur_parent_survives_clipped_window_and_payload_roundtrip(source):
    b = window(source, 1)
    group = next(p for p in b.musical_passages if p.grouping_basis == 'source_slur')
    assert group.grouping_evidence['source_start_id'] == 'n27'
    assert group.grouping_evidence['source_stop_id'] == 'n48'
    assert group.grouping_evidence['clipped']
    assert 'n27' not in source_ids(b, group.primary_event_ids)
    assert all(e.measure_number in ('3', '4') for e in b.events)
    assert any(u.kind == 'source_slur' and u.primary_event_ids == group.primary_event_ids for u in b.practice_units)
    restored = SemanticBundle.from_payload(json.loads(json.dumps(b.to_dict())))
    assert next(p for p in restored.musical_passages if p.passage_id == group.passage_id) == group
    full = build_semantic_bundle(source[1])
    assert any(p.passage_id == group.passage_id and not p.grouping_evidence['clipped'] for p in full.musical_passages)


def test_complete_beams_include_hidden_departures_and_preserve_local_cells(source):
    for index, hidden in ((17, 'n929'), (23, 'n1263')):
        b = window(source, index)
        parent = next(p for p in b.musical_passages if p.grouping_basis == 'source_beam'
                      and hidden in source_ids(b, p.primary_event_ids))
        assert len(parent.primary_event_ids) == 6
        assert any(u.primary_event_ids == parent.primary_event_ids for u in b.practice_units)
        assert not b.validate_evidence_resolves()
        if index == 23:
            child = next(o for o in b.musical_objects if set(source_ids(b, o.constituent_event_ids)) == {f'n{i}' for i in range(1264, 1269)})
            assert child.occurrence_id in parent.source_occurrence_ids
            assert hidden not in source_ids(b, child.constituent_event_ids)


def test_source_beams_form_three_figure_series_in_37_38(source):
    b = window(source, 18)
    groups = build_review_groups(b.musical_objects, b.events, b.musical_passages)
    series = [g for g in groups if g.group_id.startswith('beam-series:')]
    assert any(len(g.child_occurrence_ids) == 3 and g.hand == 'left' for g in series)
    known = {g.group_id: g for g in groups}
    for group in series:
        assert set(group.primary_event_ids) == {eid for child in group.child_occurrence_ids for eid in known[child].primary_event_ids}
    export = presentation_notation_bundle(b, groups)
    assert len(export.musical_objects) == len(b.musical_objects)+len(groups)
    assert not any(o.occurrence_id.startswith('source:') for o in b.musical_objects)


def test_bass_role_is_separate_from_shape_and_pedal_function_is_not_overclaimed(source):
    b = window(source, 16)
    bass = next(o for o in b.musical_objects if 'n874' in source_ids(b, o.constituent_event_ids) and o.object_id == 'melodic_line')
    assert bass.payload['role'] == 'bassline'
    assert bass.payload['shape'] == 'mixed'
    assert bass.payload['bass_support_ratio'] >= .8
    assert not any(o.object_id == 'pedal_point_accompaniment' for o in b.musical_objects)
    held = [o for o in b.musical_objects if o.object_id == 'sustained_tone']
    assert len(held) == 2
    assert all(o.payload['pedal_function'] == 'unverified' for o in held)


@pytest.mark.parametrize('selected,proxy', [('n950','n956'), ('n952','n960'), ('n954','n964'), ('n847','n852'), ('n1263','n1260'), ('n929','n947')])
def test_actual_shared_voice_heads_are_visible_red_without_membership_changes(source, tmp_path, selected, proxy):
    available, _, error = verovio_available()
    if not available:
        pytest.skip(error)
    doc, score, _ = source
    events = build_event_table(score)
    event = next(e for e in events if selected in e.source_note_ids)
    bundle, oid = _bundle_with_object(score, events, 'melodic_line', (event.event_id,))
    excerpt = build_object_excerpt(build_notation_source(doc, score), bundle, oid)
    before = excerpt.musicxml
    rendered = render_excerpt(excerpt, renderer=VerovioRenderer(), output_dir=tmp_path/selected)
    assert rendered.status == 'success', rendered.diagnostics
    root = ET.fromstring(rendered.svg)
    ids = {e.get('id'): e for e in root.iter() if e.get('id')}
    assert selected in root.get('data-gradus-visible-selected-heads', '').split()
    assert proxy in root.get('data-gradus-visual-proxy-heads', '').split()
    for identity in (selected, proxy):
        heads = [e for e in ids[identity].iter() if 'notehead' in e.get('class', '').split()]
        assert heads and all(e.get('fill') == '#D32F2F' for e in heads)
    assert excerpt.musicxml == before
    assert bundle.musical_objects[0].constituent_event_ids == (event.event_id,)
    assert set(excerpt.manifest['resolved_written_ids']) == set(event.source_note_ids)


def test_unrelated_hidden_note_stays_hidden_and_missing_glyph_fails():
    xml = SOURCE.replace('<note id="u2">', '<note id="u2" print-object="no">')
    rendered, _, revealed = prepare_engraving(xml, {'u2'})
    root = ET.fromstring(rendered)
    assert root.find('.//note[@id="u2"]').get('print-object') == 'no'
    assert not revealed
    with pytest.raises(ValueError, match='no visible notehead'):
        color_shared_heads('<svg xmlns="http://www.w3.org/2000/svg"/>', {'u2'}, {'u2'}, {'u2': {'u2'}})


def test_bass_role_uses_relative_function_not_hand_or_absolute_pitch():
    from test_chord_landing_octave_fix import _ev
    from gradus.score_understanding.semantic_policy import assign_bass_roles
    from test_practice_structure import bundle_with_run
    template = bundle_with_run().musical_objects[0]
    events = [_ev(f'b{i}', Fraction(i), 72+i, hand='right', staff=1, voice='bass', dur=Fraction(1)) for i in range(4)]
    events += [_ev(f't{i}', Fraction(i), 90-i, hand='left', staff=2, voice='upper', dur=Fraction(1, 2)) for i in range(4)]
    obj = replace(template, object_id='melodic_line', hand='right',
        constituent_event_ids=tuple(f'b{i}' for i in range(4)), payload={'melodic_role':'unresolved','shape':'mixed'})
    assert assign_bass_roles([obj], events)[0].payload['role'] == 'bassline'
    alone = events[:4]
    assert assign_bass_roles([obj], alone)[0].payload['melodic_role'] == 'unresolved'
