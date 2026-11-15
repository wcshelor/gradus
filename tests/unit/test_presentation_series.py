"""Review grouping preserves exact selections and refuses misleading merges."""
from dataclasses import replace
from fractions import Fraction
import json
import re

from test_chord_landing_octave_fix import _ev
from test_practice_structure import bundle_with_run
from gradus.score_understanding.models import SemanticBundle
from experiments.score_understanding.presentation import build_presentation_series, presentation_notation_bundle
from experiments.score_understanding.review import _presentation_markdown, _build_native_html, embed_object_notation_markdown, embed_object_notation_html


def example(count=3):
    template = bundle_with_run().musical_objects[0]
    events, objects = [], []
    for i in range(count):
        onset = Fraction(i)
        notes = [_ev(f'{i}:{j}', onset+Fraction(j, 4), 48+3*j+i,
                     dur=Fraction(1, 4)) for j in range(4)]
        events.extend(notes)
        ids = tuple(e.event_id for e in notes)
        objects.append(replace(template, object_id='arpeggiated_accompaniment',
            occurrence_id=f'figure:{i}', label='Arpeggiated figure', category='part',
            start_onset=onset, end_onset=onset+1, constituent_event_ids=ids,
            evidence_event_ids=ids, context_event_ids=(), hand='left',
            payload={}, token_ids=(), gesture_ids=(), related_occurrence_ids=(), separation_ambiguity=(), caveats=('review_me',) if i == 1 else ()))
    return objects, events


def test_three_figures_one_reversible_group_with_exact_union_and_children():
    objects, events = example()
    before = [o.to_dict() for o in objects]
    groups = build_presentation_series([*objects, objects[0]], events)
    assert len(groups) == 1
    group = groups[0]
    assert group.child_occurrence_ids == tuple(o.occurrence_id for o in objects)
    assert set(group.primary_event_ids) == {e.event_id for e in events}
    assert [o.to_dict() for o in objects] == before
    bundle = SemanticBundle(events=tuple(events), derived_tokens=(), gestures=(), musical_objects=tuple(objects))
    preview_bundle = presentation_notation_bundle(bundle, groups)
    assert len(bundle.musical_objects) == 3
    assert set(preview_bundle.musical_objects[-1].constituent_event_ids) == set(group.primary_event_ids)
    assert not preview_bundle.validate_evidence_resolves()
    assert build_presentation_series(list(reversed(objects)), list(reversed(events))) == groups
    assert json.loads(json.dumps(group.to_dict()))['child_occurrence_ids'] == list(group.child_occurrence_ids)


def test_total_span_bound_prevents_chain_merging():
    objects, events = example(12)
    groups = build_presentation_series(objects, events)
    assert len(groups) == 2
    assert all(g.end_onset-g.start_onset <= 8 for g in groups)


def test_simultaneous_streams_alternatives_and_distinct_rhythms_stay_individual():
    objects, events = example()
    changed = [replace(e, voice='2') if e.event_id.startswith('1:') else e for e in events]
    assert not build_presentation_series(objects, changed)
    overlapping = [replace(objects[0], occurrence_id='duplicate_claim'), objects[0]]
    assert not build_presentation_series(overlapping, events)
    alternatives = [replace(o, payload={'alternative_to_occurrence_ids': ['other']}) for o in objects]
    assert not build_presentation_series(alternatives, events)
    changed = [replace(e, duration=Fraction(1, 8)) if e.event_id == '1:1' else e for e in events]
    assert not build_presentation_series(objects, changed)


def test_rest_and_intervening_figure_break_series():
    objects, events = example(2)
    shifted = replace(objects[1], start_onset=Fraction(3, 2), end_onset=Fraction(5, 2))
    events = [replace(e, onset=e.onset+Fraction(1, 2), end=e.end+Fraction(1, 2))
              if e.event_id.startswith('1:') else e for e in events]
    assert build_presentation_series([objects[0], shifted], events)
    rest = replace(_ev('rest', Fraction(1), 48, dur=Fraction(1, 2)), is_rest=True, pitch_midi=None)
    assert not build_presentation_series([objects[0], shifted], [*events, rest])
    other = replace(objects[0], occurrence_id='interruption', object_id='melodic_line',
                    start_onset=Fraction(1), end_onset=Fraction(3, 2))
    assert not build_presentation_series([objects[0], other, shifted], events)


def test_markdown_and_html_expose_group_children_uncertainty_and_combined_preview():
    objects, events = example()
    lines, groups = _presentation_markdown(objects, events)
    group = groups[0]
    inventory = {'objects': [{'occurrence_id': group.group_id, 'svg': 'notation/group.svg', 'view_mode': 'context'}]}
    markdown = embed_object_notation_markdown('\n'.join(lines), inventory)
    assert '#### Components' in markdown and 'review_me' in markdown
    assert 'notation/group.svg' in markdown
    assert all(o.occurrence_id in markdown for o in objects)
    document = _build_native_html('Example', 1, 2, events, (), (), {}, {}, None, (), objects)
    document = embed_object_notation_html(document, inventory)
    records = json.loads(re.search(r'<script id="native-records" type="application/json">(.*?)</script>', document, re.S).group(1))
    assert set(records[group.group_id]['primary_event_ids']) == {e.event_id for e in events}
    assert records[group.group_id]['source_occurrence_ids'] == [o.occurrence_id for o in objects]
    assert 'notation/group.svg' in document and 'review_me' in document


def test_duplicate_membership_claims_do_not_count_as_repeated_figures():
    objects, events = example()
    duplicate = replace(objects[0], occurrence_id='alternate_detector')
    groups = build_presentation_series([*objects, duplicate], events)
    assert all('figure:0' not in g.child_occurrence_ids and 'alternate_detector' not in g.child_occurrence_ids for g in groups)
    assert all(len(g.child_occurrence_ids) == 2 for g in groups)


def test_largest_groups_precede_earlier_smaller_groups_and_show_children_below():
    from experiments.score_understanding.presentation import PresentationSeries
    from experiments.score_understanding.review import _presentation_order
    objects, events = example(3)
    early = PresentationSeries('small', 'Small', ('a', 'b'), (), (), Fraction(0), Fraction(2), 'left')
    later = PresentationSeries('large', 'Large', ('c', 'd', 'e'), (), (), Fraction(10), Fraction(13), 'left')
    assert _presentation_order([early, later], objects)[:2] == [later, early]
    lines, _ = _presentation_markdown(objects, events)
    text = '\n'.join(lines)
    assert text.index('### Group:') < text.index('#### Components') < text.index('##### Component 1:')
    assert '<summary>Individual figures and evidence</summary>' not in text
    document = _build_native_html('Example', 1, 2, events, (), (), {}, {}, None, (), objects)
    assert 'class="presentation-series"' in document
    assert document.index('<h3>Group:') < document.index('<h4>Components</h4>') < document.index('<h5>Component 1:')
