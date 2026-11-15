"""Cross-example musical contracts: encoding, role, grouping and calibration."""
from dataclasses import replace
from fractions import Fraction
import json

from test_main_melody_prior import _ev
from gradus.score_understanding.models import SemanticBundle
from gradus.score_understanding.musical_objects import build_musical_objects, _detect_stride_pedal_tremolo
from gradus.score_understanding.derived_tokens import derive_all
from gradus.score_understanding.gestures import build_gestures


def analyze(events):
    tokens = derive_all(events)
    gestures = build_gestures(events, tokens)
    objects = build_musical_objects(events, tokens, gestures)
    bundle = SemanticBundle(events=tuple(events), derived_tokens=tuple(tokens), gestures=tuple(gestures), musical_objects=tuple(objects))
    assert not bundle.validate_evidence_resolves()
    known = {o.occurrence_id for o in objects}
    assert all(set(o.related_occurrence_ids) <= known for o in objects)
    return bundle


def mains(bundle):
    return [o for o in bundle.musical_objects if o.payload.get('melodic_role') == 'main_melody']


def test_mixed_contour_never_defaults_to_stepwise_and_roundtrips():
    events = [_ev(str(i), Fraction(i), p) for i, p in enumerate([60, 62, 69, 64])]
    bundle = analyze(events)
    main = mains(bundle)[0]
    assert main.object_id == 'melodic_line'
    assert main.payload['shape'] == 'mixed_stepwise_intervallic'
    assert 'stepwise' not in main.label.lower()
    restored = SemanticBundle.from_payload(json.loads(json.dumps(bundle.to_dict())))
    assert mains(restored)[0].constituent_event_ids == main.constituent_event_ids
    assert len([o for o in bundle.musical_objects if set(o.constituent_event_ids) == set(main.constituent_event_ids) and o.object_id in {'stepwise_melody', 'intervallic_melody', 'melodic_line'}]) == 1


def test_octave_partner_not_replaced_by_changing_inner_rank():
    events = []
    top = [78, 80, 84, 82, 78]
    for i, pitch in enumerate(top):
        events.extend([_ev(f't{i}', Fraction(i), pitch), _ev(f'b{i}', Fraction(i), pitch-12)])
        if i in (1, 3):
            events.append(_ev(f'inner{i}', Fraction(i), pitch-5))
    bundle = analyze(events)
    main = mains(bundle)[0]
    assert set(main.constituent_event_ids) == {f'{part}{i}' for part in ('t', 'b') for i in range(5)}
    for token in bundle.derived_tokens:
        if token.kind == 'melodic_interval' and token.payload['candidate_lane'] == 0:
            assert not any(eid.startswith('inner') for eid in token.evidence_event_ids)
    # No generic line may jump between the inner tone and lower octave partner.
    for obj in bundle.musical_objects:
        if obj.payload.get('detection_heuristic') == 'stream_candidate':
            assert not (any(i.startswith('inner') for i in obj.constituent_event_ids)
                        and any(i.startswith('b') for i in obj.constituent_event_ids))


def test_primary_membership_invariant_to_alternating_xml_voice_assignment():
    stable, changed = [], []
    for i, pitch in enumerate([72, 74, 76, 77, 79, 81, 83, 84]):
        stable.append(_ev(f'top{i}', Fraction(i), pitch, dur=Fraction(1)))
        changed.append(_ev(f'top{i}', Fraction(i), pitch, voice=str(1+i%2), dur=Fraction(1)))
        stable.append(_ev(f'support{i}', Fraction(i), 48, dur=Fraction(1)))
        changed.append(_ev(f'support{i}', Fraction(i), 48, dur=Fraction(1)))
    expected = {f'top{i}' for i in range(8)}
    assert any(set(o.constituent_event_ids) == expected for o in mains(analyze(stable)))
    before = [e.to_dict() for e in changed]
    result = analyze(changed)
    assert any(set(o.constituent_event_ids) == expected for o in mains(result))
    assert [e.to_dict() for e in changed] == before
    assert any(o.payload.get('continuity_basis') == 'cross_voice_upper_line' for o in mains(result))


def test_two_independent_voices_survive_as_role_candidates():
    events = [_ev(f'a{i}', Fraction(i), 60+2*i, voice='1') for i in range(4)]
    events += [_ev(f'b{i}', Fraction(i), 79-i, voice='2') for i in range(4)]
    result = analyze(events)
    assert any(set(o.constituent_event_ids) == {f'a{i}' for i in range(4)} for o in result.musical_objects)
    assert any(set(o.constituent_event_ids) == {f'b{i}' for i in range(4)} for o in result.musical_objects)
    unresolved = [o for o in result.musical_objects if o.payload.get('detection_heuristic') == 'stream_candidate' and o.object_id in {'melodic_line', 'stepwise_melody', 'intervallic_melody'}]
    assert all(o.payload['melodic_role'] == 'unresolved' and 'line' in o.label.lower() for o in unresolved)


def marked_figure():
    return [_ev(f'arp{i}', Fraction(i, 4), pitch, hand='left', staff=2, voice='5', dur=Fraction(1, 4),
                slur_start=('1',) if i == 0 else (), slur_stop=('1',) if i == 5 else ())
            for i, pitch in enumerate([48, 50, 53, 57, 60, 62])]


def test_marked_arpeggio_group_keeps_boundary_seconds_and_local_cell():
    result = analyze(marked_figure())
    parents = [o for o in result.musical_objects if o.payload.get('structural_scope') == 'marked_group']
    assert len(parents) == 1
    assert set(parents[0].constituent_event_ids) == {f'arp{i}' for i in range(6)}
    cells = [o for o in result.musical_objects if o.payload.get('structural_scope') == 'local_cell' and o.object_id in {'broken_chord_accompaniment', 'arpeggiated_accompaniment'}]
    assert cells
    assert all(parents[0].occurrence_id in o.related_occurrence_ids for o in cells)
    assert all(set(o.constituent_event_ids) < set(parents[0].constituent_event_ids) for o in cells)


def test_mark_scope_does_not_absorb_another_voice_or_merge_all_polyphony():
    events = marked_figure()
    unrelated = [_ev(f'other{i}', Fraction(i, 4), 36+i, hand='left', staff=2, voice='6', dur=Fraction(1, 4)) for i in range(6)]
    parent = next(o for o in analyze(events+unrelated).musical_objects if o.payload.get('structural_scope') == 'marked_group')
    assert set(parent.constituent_event_ids) == {f'arp{i}' for i in range(6)}
    # The same arc on genuinely polyphonic material is not proof that all its
    # notes are one accompaniment line.
    same_voice = [replace(e, voice='5') for e in unrelated]
    assert not any(o.payload.get('structural_scope') == 'marked_group' for o in analyze(events+same_voice).musical_objects)


def test_incomplete_mark_does_not_claim_full_group_coverage():
    events = marked_figure()[:-1]
    assert not any(o.payload.get('structural_scope') == 'marked_group' for o in analyze(events).musical_objects)


def test_chord_arrival_one_identity_with_optional_approach():
    events = [_ev('dep', Fraction(0), 48, hand='left', staff=2, dur=Fraction(1))]
    events += [_ev(f'c{i}', Fraction(1), p, hand='left', staff=2, dur=Fraction(1)) for i, p in enumerate([60, 64, 67])]
    result = analyze(events)
    assert not any(o.object_id == 'leap_to_chord' for o in result.musical_objects)
    arrivals = [o for o in result.musical_objects if o.object_id == 'chord_landing']
    assert len(arrivals) == 1
    assert set(arrivals[0].constituent_event_ids) == {'c0', 'c1', 'c2'}
    assert arrivals[0].context_event_ids == ('dep',)
    assert arrivals[0].payload['approach']['is_leap'] is True
    assert arrivals[0].start_onset == 1
    unknown = next(o for o in analyze(events[1:]).musical_objects if o.object_id == 'chord_landing')
    assert unknown.payload['approach']['is_leap'] is None
    assert unknown.payload['departure_unresolved']


def test_common_chord_tone_and_changes_outside_span_are_not_pedals():
    events = []
    for i, pitches in enumerate([[60, 64, 67], [60, 65, 69], [60, 64, 67]]):
        events += [_ev(f'{i}:{p}', Fraction(i), p, dur=Fraction(1)) for p in pitches]
        events.append(_ev(f'lh{i}', Fraction(i), 36+i, hand='left', staff=2, dur=Fraction(1)))
    assert not any(o.object_id == 'pedal_point_accompaniment' for o in analyze(events).musical_objects)
    sustained = [_ev('hold', Fraction(0), 84, dur=Fraction(3))]
    external = [_ev(f'outside{i}', Fraction(5+i), 40+i, hand='left', staff=2) for i in range(4)]
    assert not _detect_stride_pedal_tremolo(sustained+external, [], [])


def test_distinct_high_sustained_tone_keeps_evidence_without_pedal_claim():
    hold = _ev('hold', Fraction(0), 84, voice='2', dur=Fraction(4))
    support = [_ev(f's{i}', Fraction(i), 48+2*i, hand='left', staff=2, dur=Fraction(1)) for i in range(4)]
    candidates = [o for o in _detect_stride_pedal_tremolo([hold]+support, [], []) if o.object_id == 'sustained_tone']
    assert len(candidates) == 1
    assert candidates[0].constituent_event_ids == ('hold',)
    assert set(candidates[0].context_event_ids) == {f's{i}' for i in range(4)}


def test_same_hand_harmonization_relation_references_identified_music():
    events = []
    for i, top in enumerate([72, 74, 76, 77]):
        events.append(_ev(f't{i}', Fraction(i), top))
        events.extend([_ev(f's{i}:{p}', Fraction(i), p) for p in (55, 59)])
    result = analyze(events)
    relation = next(o for o in result.musical_objects if o.payload.get('relation') == 'same_hand_harmonization')
    known = {o.occurrence_id: o for o in result.musical_objects}
    assert known[relation.payload['melody_occurrence_id']].payload['melodic_role'] == 'main_melody'
    support = known[relation.payload['support_occurrence_id']]
    assert set(support.constituent_event_ids) == {f's{i}:{p}' for i in range(4) for p in (55, 59)}
    assert support.category == 'texture'


def test_repeated_stationary_contour_is_not_a_transposed_sequence():
    stationary = [_ev(str(i), Fraction(i), pitch, hand='left', staff=2) for i, pitch in enumerate([48, 52, 55, 48, 52, 55, 48])]
    assert not any(o.object_id == 'sequence' for o in analyze(stationary).musical_objects)
    transposed = [_ev(str(i), Fraction(i), pitch, hand='left', staff=2) for i, pitch in enumerate([48, 52, 55, 50, 54, 57, 52, 56, 59])]
    assert any(o.object_id == 'sequence' and o.payload['transposition_semitones'] for o in analyze(transposed).musical_objects)


def test_independent_offbeat_line_not_relabelled_as_chordal_support():
    upper = [_ev(f'u{i}', Fraction(i), 72+i, dur=Fraction(1)) for i in range(4)]
    lower = [_ev(f'l{i}', Fraction(i, 2), 55+i, voice='2', dur=Fraction(1, 2)) for i in range(8)]
    result = analyze(upper+lower)
    assert not any(o.payload.get('relation') == 'same_hand_harmonization' for o in result.musical_objects)
    assert any(any(eid.startswith('l') for eid in o.constituent_event_ids) for o in result.musical_objects)


def test_reviewed_windows_fresh_pipeline_preserves_evidence_and_grouping():
    from pathlib import Path
    from gradus.io.musicxml import load_musicxml_document
    from gradus.normalize.converters import build_score_ir
    from gradus.score_understanding import build_semantic_bundle
    from gradus.temporal.windows import MeasureWindowSpec, build_measure_regions
    from gradus.temporal.selection import select_region
    score = build_score_ir(load_musicxml_document(Path(__file__).resolve().parents[2] / 'data/scores/reference/debussy_clair-de-lune.musicxml'))
    regions = build_measure_regions(score, MeasureWindowSpec(size=2, step=2))
    for index in (9, 17, 28, 31):
        selected = select_region(score, regions[index], logical_mode='starts_within', written_mode='starts_within')
        bundle = build_semantic_bundle(selected)
        assert not bundle.validate_evidence_resolves()
        assert not any(o.object_id == 'leap_to_chord' for o in bundle.musical_objects)
        if index == 9:
            copies = [copy for obj in mains(bundle)
                      for copy in obj.payload.get('cross_hand_doubling', [])]
            assert len(copies) == 2
            source_ids = {sid for copy in copies for event in bundle.events
                          if event.event_id in copy['copy_event_ids']
                          for sid in event.source_note_ids}
            assert {f'n{i}' for i in range(417, 422)} <= source_ids
            for obj in bundle.musical_objects:
                if obj.object_id == 'repeated_chord_accompaniment':
                    pitches = [e.pitch_midi for e in bundle.events
                               if e.event_id in obj.constituent_event_ids]
                    assert len({p % 12 for p in pitches}) >= 2
        if index == 28:
            parents = [o for o in bundle.musical_objects if o.payload.get('structural_scope') == 'marked_group']
            source_sets = [{sid for e in bundle.events if e.event_id in parent.constituent_event_ids for sid in e.source_note_ids} for parent in parents]
            assert {f'n{i}' for i in range(1507, 1513)} in source_sets
            assert {f'n{i}' for i in range(1529, 1535)} in source_sets
        if index == 31:
            assert all(o.object_id == 'melodic_line' for o in mains(bundle))
            assert not any(o.object_id == 'pedal_point_accompaniment' and o.hand == 'right' for o in bundle.musical_objects)


def test_early_voice_bridge_is_not_lost_when_a_later_group_changes_register():
    events = [_ev(f'early{i}', Fraction(i), 72+i, voice=str(1+i%2), dur=Fraction(1)) for i in range(6)]
    events += [_ev(f'later{i}', Fraction(10+i), 90+i, voice='3', dur=Fraction(1)) for i in range(4)]
    result = analyze(events)
    assert any(set(o.constituent_event_ids) == {f'early{i}' for i in range(6)} for o in mains(result))
    assert any(set(o.constituent_event_ids) == {f'later{i}' for i in range(4)} for o in mains(result))


def test_cross_hand_octave_copy_keeps_membership_separate_and_roundtrips():
    events = []
    for i, pitch in enumerate([78, 80, 84, 82, 78]):
        events.extend([_ev(f't{i}', Fraction(i), pitch),
                       _ev(f'b{i}', Fraction(i), pitch-12),
                       _ev(f'l{i}', Fraction(i), pitch-24, hand='left', staff=2)])
    before = [e.to_dict() for e in events]
    result = analyze(events)
    main = next(o for o in mains(result) if o.payload.get('cross_hand_doubling'))
    assert set(main.constituent_event_ids) == {f'{p}{i}' for p in ('t', 'b') for i in range(5)}
    assert set(main.context_event_ids) == {f'l{i}' for i in range(5)}
    copy = main.payload['cross_hand_doubling'][0]
    assert copy['interval_semitones'] == -24
    assert set(copy['copy_event_ids']) == set(main.context_event_ids)
    restored = SemanticBundle.from_payload(json.loads(json.dumps(result.to_dict())))
    assert next(o for o in mains(restored) if o.payload.get('cross_hand_doubling')).context_event_ids == main.context_event_ids
    assert [e.to_dict() for e in events] == before
    for altered in (
        [e for e in events if e.event_id != 'l2'],
        [replace(e, duration=Fraction(1, 4), end=e.onset+Fraction(1, 4)) if e.event_id == 'l2' else e for e in events],
        events + [_ev('offbeat', Fraction(1, 2), 36, hand='left', staff=2)],
    ):
        assert not any(o.payload.get('cross_hand_doubling') for o in mains(analyze(altered)))
