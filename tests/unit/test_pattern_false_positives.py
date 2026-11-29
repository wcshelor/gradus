"""Musical pattern evidence must describe distinct attacks and coherent streams."""
from dataclasses import replace
from fractions import Fraction

from test_chord_landing_octave_fix import _ev
from gradus.score_understanding.derived_tokens import derive_all
from gradus.score_understanding.musical_objects import (
    _detect_chromatic_line, _detect_repeated_chord_accompaniment,
    _detect_stride_pedal_tremolo, _detect_broken_arpeggiated,
)
from gradus.score_understanding.gestures import build_gestures


def notes(pitches):
    return [_ev(str(i), Fraction(i), p) for i, p in enumerate(pitches)]


def test_intervallic_melody_does_not_become_broken_chord_without_harmony():
    # Three successive skips satisfy the old interval-only fallback and
    # gesture rule, but these four distinct pitch classes outline no triad or
    # seventh chord in the supported local vocabulary.
    from gradus.score_understanding.musical_objects import build_musical_objects
    for pitches in ([60, 64, 69, 74], [60, 64, 68, 71]):
        events = [replace(e, hand='right', staff=1) for e in notes(pitches)]
        tokens = derive_all(events)
        gestures = build_gestures(events, tokens)
        objects = build_musical_objects(events, tokens, gestures)
        assert not any(g.kind == 'arpeggio' for g in gestures)
        assert not any(o.object_id in {'broken_chord_accompaniment', 'arpeggiated_accompaniment'}
                       for o in objects)
        assert any(o.object_id == 'intervallic_melody' for o in objects)


def test_local_chord_tones_keep_exact_broken_chord_evidence():
    events = notes([60, 64, 67, 72])
    tokens = derive_all(events)
    gestures = build_gestures(events, tokens)
    objects = _detect_broken_arpeggiated(events, tokens, gestures)
    assert len([g for g in gestures if g.kind == 'arpeggio']) == 1
    broken = next(o for o in objects if o.object_id == 'broken_chord_accompaniment')
    assert broken.constituent_event_ids == ('0', '1', '2', '3')
    assert (broken.start_onset, broken.end_onset) == (Fraction(0), Fraction(3))
    assert broken.payload['chord_member_pitch_classes'] == (0, 4, 7)
    assert broken.payload['harmonic_evidence'] == 'exact_local_triad_or_seventh_collection'
    assert 'heuristic_only_no_harmony' not in broken.caveats


def test_chromatic_requires_semitones_not_key_signature_alterations():
    events = [replace(e, alter=-1) for e in notes([61, 63, 65])]
    assert not _detect_chromatic_line(events, [], [])
    assert _detect_chromatic_line(notes([60, 61, 62]), [], [])
    assert _detect_chromatic_line(notes([62, 61, 60]), [], [])


def test_chromatic_does_not_stitch_voices_or_choose_chord_representatives():
    events = notes([60, 61, 62])
    assert not _detect_chromatic_line([events[0], replace(events[1], voice='2'), events[2]], [], [])
    assert not _detect_chromatic_line(events + [replace(events[1], event_id='chord', pitch_midi=70)], [], [])


def test_one_chord_attack_is_not_repetition_but_two_attacks_are():
    first = [_ev(str(p), Fraction(0), p) for p in [48, 52, 55]]
    assert not _detect_repeated_chord_accompaniment(first, derive_all(first), [])
    both = first + [replace(e, event_id=e.event_id+'b', onset=Fraction(1), end=Fraction(2)) for e in first]
    result = _detect_repeated_chord_accompaniment(both, derive_all(both), [])
    assert len(result) == 1
    assert result[0].payload['occurrences'] == 2
    assert 'accompaniment_role_unresolved' in result[0].caveats


def test_octave_bass_motion_is_not_stride_but_bass_chord_cycles_are():
    events = notes([39, 51, 63])
    assert not any(o.object_id == 'left_hand_stride_like_motion' for o in _detect_stride_pedal_tremolo(events, derive_all(events), []))
    events = []
    for i, pitches in enumerate([[36], [52, 55, 60], [36], [52, 55, 60]]):
        events.extend(_ev(f'{i}:{p}', Fraction(i), p) for p in pitches)
    assert any(o.object_id == 'left_hand_stride_like_motion' for o in _detect_stride_pedal_tremolo(events, derive_all(events), []))


def test_repeated_octaves_excluded_but_dyads_and_doubled_chords_survive():
    for pitches, expected in [([48, 60], False), ([48, 60, 72], False),
                              ([48, 55], True), ([48, 52, 60], True)]:
        events = [_ev(f'{i}:{p}', Fraction(i), p)
                  for i in range(3) for p in pitches]
        objects = _detect_repeated_chord_accompaniment(events, derive_all(events), [])
        assert bool(objects) == expected


def test_rearticulation_is_not_arrival_but_return_after_bass_is():
    from gradus.score_understanding.musical_objects import _detect_leap_to_chord_and_landing
    events = [_ev(f'{i}:{p}', Fraction(i), p)
              for i in range(2) for p in (48, 52, 55)]
    def arrivals(items):
        return _detect_leap_to_chord_and_landing(items, derive_all(items), [])
    assert not any(o.start_onset == 1 for o in arrivals(events))
    events.append(_ev('bass', Fraction(2), 36))
    events.extend(_ev(f'return:{p}', Fraction(3), p) for p in (48, 52, 55))
    returned = [o for o in arrivals(events) if o.start_onset == 3]
    assert returned
    assert set(returned[0].constituent_event_ids) == {f'return:{p}' for p in (48, 52, 55)}
    assert returned[0].context_event_ids == ('bass',)


def test_rearticulation_check_ignores_other_voices_and_preserves_changed_voicing():
    from gradus.score_understanding.musical_objects import _detect_leap_to_chord_and_landing
    events = [_ev(f'{i}:{p}', Fraction(i), p)
              for i in range(2) for p in (48, 52, 55)]
    events.append(_ev('other', Fraction(1, 2), 36, voice='2', dur=Fraction(1, 2)))
    objects = _detect_leap_to_chord_and_landing(events, derive_all(events), [])
    assert not any(o.start_onset == 1 and set(o.constituent_event_ids) == {'1:48', '1:52', '1:55'} for o in objects)
    changed = [replace(e, pitch_midi=60) if e.event_id == '1:48' else e for e in events]
    assert any(o.start_onset == 1 for o in _detect_leap_to_chord_and_landing(changed, derive_all(changed), []))
