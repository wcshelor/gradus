"""Focused synthetic cases for corrected semantic extraction."""
from dataclasses import replace
from fractions import Fraction

import pytest

from gradus.score_understanding.models import ScoreEvent, SemanticBundle, MusicalObject
from gradus.score_understanding.streams import build_streams, ordered_events_for_stream
from gradus.normalize.schema import ScoreIR, WrittenNoteIR, MeasureIR
from gradus.score_understanding import build_semantic_bundle


def _ev(eid, onset, midi, hand="right", staff=1, voice="1", measure=0, dur=Fraction(1,2), pitch_name=None, has_slur_start=False, has_slur_stop=False, slur_start_nums=(), slur_stop_nums=(), is_rest=False, beat=None):
    return ScoreEvent(
        event_id=eid,
        score_id="test",
        measure_index=measure,
        measure_number=str(measure+1),
        staff=staff,
        voice=voice,
        hand=hand,
        hand_confidence="high",
        beat=beat if beat is not None else Fraction(0),
        offset_quarter=float(onset),
        duration_quarter=float(dur),
        onset=onset,
        end=onset+dur if not is_rest else onset+dur,
        duration=dur,
        is_rest=is_rest,
        is_chord_tone=False,
        chord_id=None,
        pitch_midi=midi if not is_rest else None,
        pitch_name=pitch_name or (f"C{midi%12}" if midi else None),
        pitch_class=midi%12 if midi else None,
        octave=midi//12 - 1 if midi is not None else None,
        accidental=None,
        alter=None,
        tie_merged=False,
        source_note_ids=(eid,),
        xml_order=0,
        measure_staff_order=0,
        is_grace=False,
        duration_type="quarter",
        key_signature=None,
        time_signature="4/4",
        clef="G",
        tempo_bpm=None,
        dynamics=None,
        articulation=(),
        tuplet=None,
        has_slur_start=has_slur_start,
        has_slur_stop=has_slur_stop,
        slur_start_numbers=tuple(slur_start_nums),
        slur_stop_numbers=tuple(slur_stop_nums),
        phrase_start=False,
        phrase_stop=False,
    )


from gradus.score_understanding.musical_objects import (
    _detect_scalar_runs, _detect_stepwise_intervallic, build_musical_objects,
)
from gradus.score_understanding.marking_spans import build_marking_spans

DETECTORS = (_detect_scalar_runs, _detect_stepwise_intervallic)


def _line(prefix="n", times=range(4), base=60, **kwargs):
    return [_ev(f"{prefix}{i}", Fraction(t), base + 2*i, beat=Fraction(t), **kwargs)
            for i, t in enumerate(times)]


@pytest.mark.parametrize("detector", DETECTORS)
def test_two_simultaneous_voices_keep_exact_membership(detector):
    events = _line("a", voice="1") + _line("b", base=72, voice="2")
    objects = detector(events, [], [])
    assert {o.constituent_event_ids for o in objects} == {
        tuple(f"a{i}" for i in range(4)), tuple(f"b{i}" for i in range(4))}
    built = build_musical_objects(events, [], [])
    actual = [o for o in built if o.object_id == objects[0].object_id]
    assert {o.payload["stream_voice"] for o in actual} == {"1", "2"}


@pytest.mark.parametrize("detector", DETECTORS)
def test_lower_octaves_do_not_replace_higher_line(detector):
    events = _line("bass", base=36) + _line("oct", base=48) + _line("top", base=65)
    objects = detector(events, [], [])
    top = next(o for o in objects if "top0" in o.constituent_event_ids)
    assert top.constituent_event_ids == tuple(f"top{i}" for i in range(4))
    assert "bass0" in top.context_event_ids
    assert top.payload["role"] == "unresolved"
    assert top.separation_ambiguity
    # Other interpretations remain addressable rather than disappearing.
    assert any("bass0" in o.constituent_event_ids for o in objects)


@pytest.mark.parametrize("detector", DETECTORS)
def test_rest_in_seed_cannot_be_bridged(detector):
    events = _line(times=(0, 1, 4, 5), dur=Fraction(1))
    events.append(_ev("rest", Fraction(2), None, is_rest=True, dur=Fraction(2)))
    assert detector(events, [], []) == []


@pytest.mark.parametrize("detector", DETECTORS)
def test_rests_split_only_their_stream_and_preserve_later_occurrences(detector):
    events = _line("a", range(4), dur=Fraction(1))
    events += _line("b", range(6, 10), dur=Fraction(1))
    events += [_ev("rest", Fraction(4), None, is_rest=True, dur=Fraction(2))]
    objects = detector(events, [], [])
    assert {o.constituent_event_ids for o in objects} == {
        tuple(f"a{i}" for i in range(4)), tuple(f"b{i}" for i in range(4))}
    assert all(o.measure_numbers == ("1",) for o in objects)
    assert any(o.boundary_reason == "stream_rest" for o in objects)
    other_voice_rest = replace(events[-1], voice="2")
    continuous = _line(times=range(8), dur=Fraction(1)) + [other_voice_rest]
    assert any(len(o.constituent_event_ids) == 8 for o in detector(continuous, [], []))


@pytest.mark.parametrize("detector", DETECTORS)
def test_exact_extent_and_pure_octave_doublings(detector):
    events = _line("lo", dur=Fraction(2)) + _line("hi", base=72, dur=Fraction(2))
    objects = detector(events, [], [])
    assert len(objects) == 1
    obj = objects[0]
    assert len(obj.constituent_event_ids) == 8
    assert obj.start_onset == 0 and obj.end_onset == 5


@pytest.mark.parametrize("detector", DETECTORS)
def test_more_than_six_later_occurrences_survive(detector):
    events = []
    for k in range(10):
        events += _line(f"run{k}_", range(k*6, k*6+4), dur=Fraction(1))
        events.append(_ev(f"rest{k}", Fraction(k*6+4), None, is_rest=True, dur=Fraction(2)))
    objects = detector(events, [], [])
    assert len(objects) == 10
    assert objects[-1].constituent_event_ids == tuple(f"run9_{i}" for i in range(4))


def test_short_slur_keeps_line_long_slur_groups_only_its_voice():
    events = _line(times=range(8))
    short = list(events)
    short[1] = replace(short[1], slur_start_numbers=("1",))
    short[2] = replace(short[2], slur_stop_numbers=("1",))
    assert len(_detect_stepwise_intervallic(short, [], [])) == 1
    long = list(events)
    long[0] = replace(long[0], slur_start_numbers=("1",))
    long[3] = replace(long[3], slur_stop_numbers=("1",))
    long += _line("other", range(8), base=36, voice="2")
    objects = _detect_stepwise_intervallic(long, [], [])
    v1 = [o for o in objects if o.payload["stream_voice"] == "1"]
    v2 = [o for o in objects if o.payload["stream_voice"] == "2"]
    assert [len(o.constituent_event_ids) for o in v1] == [4, 4]
    assert len(v2) == 1 and len(v2[0].constituent_event_ids) == 8
    assert v1[0].payload["marking_spans"][0]["stop"] == "3"


def test_pair_nested_spans_continue_and_diagnose_unmatched():
    events = _line(times=range(7))
    events[0] = replace(events[0], slur_start_numbers=("1",))
    events[1] = replace(events[1], slur_start_numbers=("2",))
    events[2] = replace(events[2], slur_start_numbers=("1",), slur_stop_numbers=("1",), slur_continuation=True)
    events[3] = replace(events[3], slur_stop_numbers=("2",))
    events[4] = replace(events[4], slur_stop_numbers=("1",))
    events[5] = replace(events[5], slur_start_numbers=("3",))
    events[6] = replace(events[6], slur_stop_numbers=("4",))
    spans, diagnostics = build_marking_spans(events)
    assert {(s.number, s.start, s.stop) for s in spans} == {("1", 0, 4), ("2", 1, 3)}
    assert any("unmatched_start" in d and "n5" in d for d in diagnostics)
    assert any("unmatched_or_ambiguous_stop" in d and "n6" in d for d in diagnostics)
    duplicate = [replace(events[0], slur_start_numbers=("9",)),
                 replace(events[1], slur_start_numbers=("9",)),
                 replace(events[3], slur_start_numbers=(), slur_stop_numbers=("9",))]
    paired, diagnostics = build_marking_spans(duplicate)
    assert not paired and any("ambiguous_start" in d for d in diagnostics)


def test_written_tie_endpoint_is_not_relocated_and_bundle_reports_diagnostics():
    from gradus.normalize.converters import _logical_from_chain
    written = [
        WrittenNoteIR("w0", 60, Fraction(0), Fraction(1), 1, "1", tie_start=True),
        WrittenNoteIR("w1", 60, Fraction(1), Fraction(1), 1, "1", tie_start=True, tie_stop=True, slur_start_numbers=("1",)),
        WrittenNoteIR("w2", 60, Fraction(2), Fraction(1), 1, "1", tie_stop=True),
        WrittenNoteIR("w3", 62, Fraction(3), Fraction(1), 1, "1", slur_stop_numbers=("1",)),
        WrittenNoteIR("w4", 64, Fraction(4), Fraction(1), 1, "1", slur_start_numbers=("8",)),
    ]
    logical = [_logical_from_chain(written[:3]), _logical_from_chain([written[3]]), _logical_from_chain([written[4]])]
    score = ScoreIR(title="test", measures=[MeasureIR(0,"1",Fraction(0),Fraction(6))], written_notes=written, logical_notes=logical)
    bundle = build_semantic_bundle(score)
    spans, diagnostics = build_marking_spans(bundle.events, score)
    assert len(spans) == 1
    span = spans[0]
    assert span.start == 1 and span.stop == 3
    assert span.start_source_id == "w1"
    mapped = next(e for e in bundle.events if "w1" in e.source_note_ids)
    assert mapped.onset == 0 and mapped.duration == 3
    assert span.start_event_ids == (mapped.event_id,)
    assert diagnostics and all(d in bundle.diagnostics for d in diagnostics)
    assert len(bundle.events) == 3  # no attack manufactured at the marking start


def test_component_anatomy_uses_membership_and_roundtrip_preserves_it():
    import json
    from gradus.score_understanding.object_components import _events_for_object, _build_scalar_family
    events = _line("top", base=60) + _line("low", base=12)
    objects = _detect_scalar_runs(events, [], [])
    obj = next(o for o in objects if "top0" in o.constituent_event_ids)
    bundle = SemanticBundle(events=tuple(events), musical_objects=(obj,), derived_tokens=(), gestures=())
    restored = SemanticBundle.from_payload(json.loads(json.dumps(bundle.to_dict())))
    assert not restored.validate_evidence_resolves()
    members = _events_for_object(restored, restored.musical_objects[0])
    assert {e.event_id for e in members} == set(obj.constituent_event_ids)
    components = _build_scalar_family(obj, members, restored)
    span_components = [c for c in components if c.component_type == "span_semitones"]
    assert span_components
    assert all(set(c.evidence_event_ids) <= set(obj.constituent_event_ids) for c in components)


def test_note_names_and_doublings_are_rendered_from_members():
    from experiments.score_understanding.review import _parts_overview_lines
    events = [replace(e, pitch_name=("C4", "D4", "E4", "F#4")[i])
              for i, e in enumerate(_line())]
    objects = _detect_stepwise_intervallic(events, [], [])
    bundle = SemanticBundle(events=tuple(events), musical_objects=tuple(objects), derived_tokens=(), gestures=())
    text = "\n".join(_parts_overview_lines(bundle, 1, 1, events, Fraction(0), Fraction(4)))
    assert "C4 → D4 → E4 → F♯4" in text
    assert "role_unresolved" in text


def test_no_inferred_fingering_objects():
    events = _line(times=range(12))
    assert not any(o.object_id in ("thumb_under_scale_passage", "repeated_finger_substitution_candidate")
                   for o in build_musical_objects(events, [], []))


@pytest.mark.parametrize("detector", DETECTORS)
def test_cross_barline_and_contour_reversal(detector):
    events = _line()
    events = [replace(e, measure_index=i//2, measure_number=str(i//2+1)) for i,e in enumerate(events)]
    assert len(detector(events, [], [])) == 1
    assert detector(events, [], [])[0].measure_numbers == ("1", "2")
    turning = [replace(e, pitch_midi=p) for e,p in zip(_line(times=range(5)), (60,62,64,62,60))]
    if detector is _detect_stepwise_intervallic:
        assert len(detector(turning, [], [])) == 1


def test_duplicate_endpoint_mapping_is_diagnosed_not_used():
    events = _line()
    events[0] = replace(events[0], source_note_ids=("same",))
    events[1] = replace(events[1], source_note_ids=("same",))
    written = [WrittenNoteIR("same",60,Fraction(0),Fraction(1),1,"1",slur_start_numbers=("1",)),
               WrittenNoteIR("last",66,Fraction(3),Fraction(1),1,"1",slur_stop_numbers=("1",))]
    events[-1] = replace(events[-1], source_note_ids=("last",))
    score = ScoreIR(title="test", written_notes=written)
    spans, diagnostics = build_marking_spans(events, score)
    assert spans == ()
    assert any("unresolved_endpoint" in d for d in diagnostics)


def test_explicit_phrase_boundary_uses_paired_span():
    events = _line(times=range(8))
    events[0] = replace(events[0], phrase_start_numbers=("1",))
    events[3] = replace(events[3], phrase_stop_numbers=("1",))
    parts = _detect_stepwise_intervallic(events, [], [])
    assert [len(o.constituent_event_ids) for o in parts] == [4,4]
    assert parts[0].boundary_reason == "phrase_group_end"


def test_review_displays_end_of_duration_not_last_attack():
    from experiments.score_understanding.review import _parts_overview_lines
    events = _line(dur=Fraction(2))
    objects = _detect_stepwise_intervallic(events, [], [])
    anchor = replace(events[0], event_id="next_measure", onset=Fraction(4), end=Fraction(6),
                     measure_number="2", measure_index=1, beat=Fraction(0))
    bundle = SemanticBundle(events=tuple(events)+(anchor,), musical_objects=tuple(objects), derived_tokens=(), gestures=())
    text = "\n".join(_parts_overview_lines(bundle,1,2,events,Fraction(0),Fraction(6)))
    assert "m.1 beat 1 → m.2 beat 2" in text
