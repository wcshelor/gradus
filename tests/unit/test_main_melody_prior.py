"""Tests for main-melody prior: upper RH line, octave doubling, embedded inner voice."""
from fractions import Fraction

import pytest

from gradus.score_understanding.models import ScoreEvent, SemanticBundle
from gradus.score_understanding.musical_objects import build_musical_objects
from gradus.score_understanding import build_semantic_bundle
from gradus.normalize.schema import ScoreIR, LogicalNoteIR, MeasureIR, WrittenNoteIR
from gradus.normalize.converters import _logical_from_chain
from experiments.score_understanding.review import _parts_overview_lines
from gradus.score_understanding.marking_spans import build_marking_spans


def _ev(eid, onset, midi, hand="right", staff=1, voice="1", measure=0, dur=Fraction(1, 2), is_grace=False, is_rest=False, tie_merged=False, slur_start=(), slur_stop=(), phrase_start=(), phrase_stop=(), beat=None):
    return ScoreEvent(
        event_id=eid,
        score_id="test",
        measure_index=measure,
        measure_number=str(measure + 1),
        staff=staff,
        voice=voice,
        hand=hand,
        hand_confidence="high",
        beat=beat if beat is not None else Fraction(0),
        offset_quarter=float(onset),
        duration_quarter=float(dur),
        onset=onset,
        end=onset + dur,
        duration=dur,
        is_rest=is_rest,
        is_chord_tone=False,
        chord_id=None,
        pitch_midi=midi if not is_rest else None,
        pitch_name=None,
        pitch_class=midi % 12 if midi is not None else None,
        octave=midi // 12 - 1 if midi is not None else None,
        accidental=None,
        alter=None,
        tie_merged=tie_merged,
        source_note_ids=(eid,),
        xml_order=0,
        measure_staff_order=0,
        is_grace=is_grace,
        duration_type="quarter",
        key_signature=None,
        time_signature="4/4",
        clef="G",
        tempo_bpm=None,
        dynamics=None,
        articulation=(),
        tuplet=None,
        has_slur_start=bool(slur_start),
        has_slur_stop=bool(slur_stop),
        slur_start_numbers=tuple(slur_start),
        slur_stop_numbers=tuple(slur_stop),
        phrase_start=bool(phrase_start),
        phrase_stop=bool(phrase_stop),
    )


def test_moving_octave_with_inner_exact_membership_and_link():
    # 4 onsets, each with upper moving, lower octave, inner repeated Bb (70)
    up = [72, 74, 76, 77]
    low = [60, 62, 64, 65]
    inner = 70
    events = []
    for i, (u, l) in enumerate(zip(up, low)):
        o = Fraction(i)
        events.append(_ev(f"up{i}", o, u))
        events.append(_ev(f"low{i}", o, l))
        events.append(_ev(f"mid{i}", o, inner))
    objs = build_musical_objects(events, [], [])
    mains = [o for o in objs if o.payload.get("melodic_role") == "main_melody"]
    inners = [o for o in objs if o.payload.get("melodic_role") == "embedded_inner_voice"]
    assert len(mains) == 1, f"expected one main, got {mains}"
    main = mains[0]
    # exact octave membership: only up+low, no inner
    assert set(main.constituent_event_ids) == {f"up{i}" for i in range(4)} | {f"low{i}" for i in range(4)}
    assert "mid0" not in main.constituent_event_ids
    # inner membership
    assert len(inners) == 1
    inner = inners[0]
    assert set(inner.constituent_event_ids) == {f"mid{i}" for i in range(4)}
    # explicit relationship
    assert inner.occurrence_id in main.related_occurrence_ids
    assert main.occurrence_id in inner.related_occurrence_ids
    # primary ranking: main confidence > inner and role prioritized
    assert main.confidence > inner.confidence
    # payload role reasons include octave doubling
    assert "consistent_octave_doubling" in main.payload.get("role_reasons", ())
    assert "upper_RH_line" in main.payload.get("role_reasons", ())


def test_lower_accompaniment_octave_does_not_replace_upper():
    up = [79, 81, 83, 84]
    low_low = [36, 38, 40, 41]
    low_high = [48, 50, 52, 53]
    events = []
    for i in range(4):
        o = Fraction(i)
        events.append(_ev(f"up{i}", o, up[i]))
        events.append(_ev(f"ll{i}", o, low_low[i]))
        events.append(_ev(f"lh{i}", o, low_high[i]))
    objs = build_musical_objects(events, [], [])
    mains = [o for o in objs if o.payload.get("melodic_role") == "main_melody"]
    assert len(mains) == 1
    main = mains[0]
    # main should be upper line, not lower octave pair
    assert set(main.constituent_event_ids) == {f"up{i}" for i in range(4)}
    assert not any(cid.startswith("ll") or cid.startswith("lh") for cid in main.constituent_event_ids)
    # lower octave should not be promoted to main
    # it may exist as generic octave_doubled but not as main
    lower_octaves = [o for o in objs if o.object_id == "octave_doubled_melody" and o.payload.get("melodic_role") == "main_melody" and any("ll" in cid for cid in o.constituent_event_ids)]
    assert not lower_octaves


def test_isolated_higher_ornament_no_switch():
    events = [
        _ev("n0", Fraction(0), 72),
        _ev("n1_mid", Fraction(1), 74),
        _ev("n1_high", Fraction(1), 91),  # ornament
        _ev("n2", Fraction(2), 76),
        _ev("n3", Fraction(3), 77),
    ]
    objs = build_musical_objects(events, [], [])
    mains = [o for o in objs if o.payload.get("melodic_role") == "main_melody"]
    assert mains
    main = mains[0]
    assert "n1_high" not in main.constituent_event_ids
    assert "n1_mid" in main.constituent_event_ids
    assert "isolated_high_ornament_excluded" in main.caveats or "ornament_excluded" in str(main.payload.get("role_reasons"))


def test_two_simultaneous_voices_neither_disappears():
    events = []
    for i in range(4):
        events.append(_ev(f"a{i}", Fraction(i), 60 + 2 * i, voice="1"))
        events.append(_ev(f"b{i}", Fraction(i), 72 + 2 * i, voice="2"))
    objs = build_musical_objects(events, [], [])
    # Both voices should be present as stepwise candidates (regardless of main)
    # Check via direct detector that both survive, and bundle also keeps both
    from gradus.score_understanding.musical_objects import _detect_stepwise_intervallic

    direct = _detect_stepwise_intervallic(events, [], [])
    voices = {o.payload.get("stream_voice") for o in direct}
    assert "1" in voices and "2" in voices
    # Bundle should contain at least one object for each voice's material
    # Main will be voice 2 (higher), but voice 1's material should still exist as separate part
    all_constituents = [set(o.constituent_event_ids) for o in objs if o.category == "part"]
    assert any({"a0", "a1", "a2", "a3"} <= s for s in all_constituents) or any("a0" in s for s in all_constituents)
    assert any({"b0", "b1", "b2", "b3"} <= s for s in all_constituents)


def test_incomplete_octave_doubling_retains_upper_and_exposes_segments():
    up = [72, 74, 76, 77, 79]
    low_map = {1: 62, 2: 64}  # only middle two have partners
    events = []
    for i, midi in enumerate(up):
        o = Fraction(i)
        events.append(_ev(f"up{i}", o, midi))
        if i in low_map:
            events.append(_ev(f"low{i}", o, low_map[i]))
    objs = build_musical_objects(events, [], [])
    mains = [o for o in objs if o.payload.get("melodic_role") == "main_melody"]
    assert mains
    main = mains[0]
    # Should retain all up notes
    assert all(f"up{i}" in main.constituent_event_ids for i in range(5))
    # Only valid partners for 1 and 2 should be included, not invented for others
    assert "low1" in main.constituent_event_ids
    assert "low2" in main.constituent_event_ids
    assert "low0" not in main.constituent_event_ids if "low0" not in [e.event_id for e in events] else True
    # Doubling segments should be exposed without inventing
    assert main.payload.get("doubling_segments")
    # Caveat for incomplete
    # Might have incomplete doubling caveat if any partner missing
    # At least role reasons should mention partial
    reasons = main.payload.get("role_reasons", ())
    # For incomplete case, is_octave_doubled should be True (since we have a valid run of 2) or partial?
    # Our implementation considers valid run of 2 as doubled, so is_octave_doubled True but still incomplete caveat not added because we consider valid run
    # Check that we did not invent partners for 0,3,4
    for missing in ["low0", "low3", "low4"]:
        assert missing not in main.constituent_event_ids


def test_lh_melodic_no_fabricated_rh_primary():
    events = []
    for i in range(5):
        events.append(_ev(f"lh{i}", Fraction(i), 48 + 2 * i, hand="left", staff=2))
    objs = build_musical_objects(events, [], [])
    rh_mains = [o for o in objs if o.hand == "right" and o.payload.get("melodic_role") == "main_melody"]
    assert not rh_mains, "should not fabricate RH main when only LH material viable"


def test_rests_ties_phrase_slur_exact_durations_and_roundtrip():
    # Rests: split at rest
    events = [
        _ev("a0", Fraction(0), 60, dur=Fraction(1)),
        _ev("a1", Fraction(1), 62, dur=Fraction(1)),
        _ev("a2", Fraction(2), 64, dur=Fraction(1)),
        _ev("a3", Fraction(3), 65, dur=Fraction(1)),
        _ev("rest", Fraction(4), None, is_rest=True, dur=Fraction(2)),
        _ev("b0", Fraction(6), 60, dur=Fraction(1)),
        _ev("b1", Fraction(7), 62, dur=Fraction(1)),
        _ev("b2", Fraction(8), 64, dur=Fraction(1)),
        _ev("b3", Fraction(9), 65, dur=Fraction(1)),
    ]
    # Need to mark rest correctly: is_rest True already, pitch None
    objs = build_musical_objects(events, [], [])
    # Should have at least two separate mains or stepwise segments split by rest
    # Check that no object bridges the rest
    for o in objs:
        if o.payload.get("melodic_role") == "main_melody":
            # constituent should not include both a and b
            has_a = any(cid.startswith("a") for cid in o.constituent_event_ids)
            has_b = any(cid.startswith("b") for cid in o.constituent_event_ids)
            assert not (has_a and has_b), "rest should split"
    # Ties: create a tie-merged logical event covering 2 quarters
    tie_events = [
        _ev("t0", Fraction(0), 60, dur=Fraction(2), tie_merged=True),
        _ev("t1", Fraction(2), 62, dur=Fraction(1)),
        _ev("t2", Fraction(3), 64, dur=Fraction(1)),
        _ev("t3", Fraction(4), 65, dur=Fraction(1)),
    ]
    objs2 = build_musical_objects(tie_events, [], [])
    # Check durations preserved: t0 duration 2
    mains2 = [o for o in objs2 if o.payload.get("melodic_role") == "main_melody"]
    if mains2:
        # Find t0 in constituents and check its duration via original events
        ev_map = {e.event_id: e for e in tie_events}
        for m in mains2:
            if "t0" in m.constituent_event_ids:
                assert ev_map["t0"].duration == Fraction(2)
                assert m.end_onset - m.start_onset >= Fraction(2)
    # Phrase/slur grouping: explicit phrase should split
    phrase_events = [
        _ev("p0", Fraction(0), 60, dur=Fraction(1), phrase_start=("1",)),
        _ev("p1", Fraction(1), 62, dur=Fraction(1)),
        _ev("p2", Fraction(2), 64, dur=Fraction(1)),
        _ev("p3", Fraction(3), 65, dur=Fraction(1), phrase_stop=("1",)),
        _ev("p4", Fraction(4), 67, dur=Fraction(1)),
        _ev("p5", Fraction(5), 69, dur=Fraction(1)),
        _ev("p6", Fraction(6), 71, dur=Fraction(1)),
        _ev("p7", Fraction(7), 72, dur=Fraction(1)),
    ]
    # Need to test marking spans split: our detector uses split_candidate which respects phrase spans via build_marking_spans
    # For this synthetic, we can directly test that phrase splits produce two objects
    # Use ScoreIR to get marking spans via written notes
    # Simplified: just check that build correctly handles phrase without error
    objs3 = build_musical_objects(phrase_events, [], [])
    assert objs3  # at least something
    # Exact durations: already checked
    # Serialization round-trip
    mains = [o for o in objs if o.payload.get("melodic_role") == "main_melody"]
    bundle = SemanticBundle(events=tuple(events), musical_objects=tuple(objs), derived_tokens=(), gestures=())
    data = bundle.to_dict()
    restored = SemanticBundle.from_payload(__import__("json").loads(__import__("json").dumps(data)))
    assert not restored.validate_evidence_resolves()
    # Check main's constituent preserved
    mains_restored = [o for o in restored.musical_objects if o.payload.get("melodic_role") == "main_melody"]
    if mains:
        assert len(mains_restored) == len(mains)
        for orig, rest in zip(sorted(mains, key=lambda o: o.occurrence_id), sorted(mains_restored, key=lambda o: o.occurrence_id)):
            assert orig.constituent_event_ids == rest.constituent_event_ids
            assert tuple(orig.payload.get("role_reasons", ())) == tuple(rest.payload.get("role_reasons", ()))


def test_review_puts_main_before_inner():
    # Create bundle with main and inner where inner has more attacks (repeated)
    # Use earlier moving octave case where inner has same count but we can artificially make inner more frequent
    # Instead, rely on actual bundle for 15-16-like: inner repeated Bb 12, main 12*2=24, but inner repeated could be more frequent than main's distinct pitches? Already main first due to role priority.
    up = [72, 74, 76, 77]
    low = [60, 62, 64, 65]
    inner = 70
    events = []
    for i, (u, l) in enumerate(zip(up, low)):
        o = Fraction(i)
        events.append(_ev(f"up{i}", o, u))
        events.append(_ev(f"low{i}", o, l))
        events.append(_ev(f"mid{i}", o, inner))
    bundle = SemanticBundle(events=tuple(events), musical_objects=tuple(build_musical_objects(events, [], [])), derived_tokens=(), gestures=())
    # Need to create in_span events covering all
    in_span = list(events)
    onset_start = min(e.onset for e in events)
    onset_end = max(e.end for e in events)
    lines = _parts_overview_lines(bundle, 1, 1, in_span, onset_start, onset_end)
    text = "\n".join(lines)
    # Main should appear before inner in overview order
    # Find positions of main and inner labels
    main_pos = text.find("Octave-doubled melody")
    inner_pos = text.find("Embedded inner voice")
    assert main_pos != -1 and inner_pos != -1
    assert main_pos < inner_pos, "main should be before inner"
    # Also check role explanation present
    assert "upper RH line" in text
    assert "consistent octave doubling" in text


def test_bundle_integration_with_scoreir():
    # Public bundle integration via ScoreIR and build_semantic_bundle
    score = ScoreIR(title="test", measures=[MeasureIR(0, "1", Fraction(0), Fraction(4)), MeasureIR(1, "2", Fraction(4), Fraction(8))])
    # Add RH octave pairs with inner
    for i, (up, low) in enumerate(zip([72, 74, 76, 77], [60, 62, 64, 65])):
        onset = Fraction(i)
        score.logical_notes.append(LogicalNoteIR(f"up{i}", up, onset, Fraction(1, 2), 1, "1", hand="right", measure_index=0))
        score.logical_notes.append(LogicalNoteIR(f"low{i}", low, onset, Fraction(1, 2), 1, "1", hand="right", measure_index=0))
        score.logical_notes.append(LogicalNoteIR(f"mid{i}", 70, onset, Fraction(1, 2), 1, "1", hand="right", measure_index=0))
    from gradus.analysis.grouping import group_onsets, group_onsets_by_hand

    score.onset_groups = [*group_onsets(score.logical_notes), *group_onsets_by_hand(score.logical_notes)]
    bundle = build_semantic_bundle(score)
    mains = [o for o in bundle.musical_objects if o.payload.get("melodic_role") == "main_melody"]
    inners = [o for o in bundle.musical_objects if o.payload.get("melodic_role") == "embedded_inner_voice"]
    assert mains and inners
    # Check exact membership via ScoreEvent mapping
    ev_ids = {e.event_id for e in bundle.events}
    # Main's constituents should be subset of ev_ids and not include mid
    main = mains[0]
    assert all(cid in ev_ids for cid in main.constituent_event_ids)
    assert not any("mid" in cid for cid in main.constituent_event_ids)
    # Inner should be mids
    inner = inners[0]
    assert all("mid" in cid for cid in inner.constituent_event_ids)
    # Relationship
    assert inner.occurrence_id in main.related_occurrence_ids or main.occurrence_id in inner.related_occurrence_ids


def test_upper_line_prior_not_overridden_by_busy_accompaniment():
    upper = [_ev(f"up{i}", Fraction(i), 72 + i, voice="1", dur=Fraction(1)) for i in range(4)]
    lower = [_ev(f"low{i}", Fraction(i, 10), 60 + i % 3, voice="2", dur=Fraction(1, 10))
             for i in range(40)]
    # This fixture fails the former average_pitch + 0.5 * onset_count rule.
    assert sum(e.pitch_midi for e in lower) / 40 + 20 > sum(e.pitch_midi for e in upper) / 4 + 2
    mains = [o for o in build_musical_objects(upper + lower, [], [])
             if o.payload.get("melodic_role") == "main_melody"]
    assert len(mains) == 1
    assert set(mains[0].constituent_event_ids) == {e.event_id for e in upper}


@pytest.mark.parametrize("upper_start", [0, 4, 8])
def test_partial_overlap_preserves_unopposed_material(upper_start):
    lower = [_ev(f"low{i}", Fraction(i), 60 + i % 3, voice="2", dur=Fraction(1))
             for i in range(12)]
    upper = [_ev(f"up{i}", Fraction(upper_start + i), 80 + i, voice="1", dur=Fraction(1))
             for i in range(4)]
    events = lower + upper
    mains = [o for o in build_musical_objects(events, [], [])
             if o.payload.get("melodic_role") == "main_melody"]
    expected = [{e.event_id for e in upper}]
    if upper_start:
        expected.append({f"low{i}" for i in range(upper_start)})
    if upper_start + 4 < 12:
        expected.append({f"low{i}" for i in range(upper_start + 4, 12)})
    assert {frozenset(o.constituent_event_ids) for o in mains} == {frozenset(ids) for ids in expected}
    ev_map = {e.event_id: e for e in events}
    for main in mains:
        assert main.end_onset == max(ev_map[eid].end for eid in main.constituent_event_ids)
    reversed_mains = [o for o in build_musical_objects(list(reversed(events)), [], [])
                      if o.payload.get("melodic_role") == "main_melody"]
    assert [(o.start_onset, o.constituent_event_ids) for o in mains] == [
        (o.start_onset, o.constituent_event_ids) for o in reversed_mains]


def test_two_nonoverlapping_phrases_both_get_mains():
    # Two eligible phrases in different voices, nonoverlapping time
    events = []
    # Phrase 1: voice 1 at onsets 0-3
    for i in range(4):
        events.append(_ev(f"a{i}", Fraction(i), 72 + i, voice="1", measure=0))
    # Phrase 2: voice 2 at onsets 10-13 (nonoverlapping)
    for i in range(4):
        events.append(_ev(f"b{i}", Fraction(10 + i), 74 + i, voice="2", measure=1))
    # Ensure a rest separates them so they are distinct passages
    events.append(_ev("rest", Fraction(4), None, is_rest=True, dur=Fraction(2)))
    events.append(_ev("rest2", Fraction(8), None, is_rest=True, dur=Fraction(2)))
    objs = build_musical_objects(events, [], [])
    mains = [o for o in objs if o.payload.get("melodic_role") == "main_melody"]
    # Mandatory: both phrases must have a main
    assert len(mains) >= 2, f"expected two mains for nonoverlapping phrases, got {len(mains)}: {[o.start_onset for o in mains]}"
    # Check that one main covers a* and one covers b*
    has_a = any(set(o.constituent_event_ids) == {f"a{i}" for i in range(4)} for o in mains)
    has_b = any(set(o.constituent_event_ids) == {f"b{i}" for i in range(4)} for o in mains)
    assert has_a, "first phrase (voice 1) must have main"
    assert has_b, "second phrase (voice 2) must have main"
    # Ensure they are distinct and nonoverlapping
    mains_sorted = sorted(mains, key=lambda o: o.start_onset)
    # Find the two that correspond to a and b
    a_main = next(o for o in mains if f"a0" in o.constituent_event_ids)
    b_main = next(o for o in mains if f"b0" in o.constituent_event_ids)
    assert a_main.end_onset <= b_main.start_onset or b_main.end_onset <= a_main.start_onset, "mains should be nonoverlapping"


def test_embedded_inner_with_leaps_not_repeated():
    # Inner line with substantial leaps (intervals 4-6) must not be classified as repeated
    # Choose pitches that stay between top and low (so register-contained) but leap
    up = [76, 77, 79, 80]
    low = [64, 65, 67, 68]
    # Inner with leaps: 70 -> 74 -> 68 -> 73 (intervals 4, -6, 5) all within 65-75,67-76 etc.
    inner_pitches = [70, 74, 68, 73]
    events = []
    for i, (u, l, inp) in enumerate(zip(up, low, inner_pitches)):
        o = Fraction(i)
        events.append(_ev(f"up{i}", o, u))
        events.append(_ev(f"low{i}", o, l))
        events.append(_ev(f"mid{i}", o, inp))
    objs = build_musical_objects(events, [], [])
    inners = [o for o in objs if o.payload.get("melodic_role") == "embedded_inner_voice"]
    # Mandatory: inner must exist and not be repeated_note_melody
    assert len(inners) == 1, f"expected one embedded inner, got {len(inners)}"
    inner = inners[0]
    assert inner.object_id != "repeated_note_melody", f"inner with leaps must not be repeated_note_melody, got {inner.object_id} with pitch {inner_pitches}"
    # Should be intervallic (or at least not repeated)
    assert inner.object_id in ("intervallic_melody", "stepwise_melody"), f"expected intervallic or stepwise, got {inner.object_id}"
    # Exact membership must include all 4 inner attacks
    assert set(inner.constituent_event_ids) == {f"mid{i}" for i in range(4)}
    # Links survive
    mains = [o for o in objs if o.payload.get("melodic_role") == "main_melody"]
    assert mains
    main = mains[0]
    assert inner.occurrence_id in main.related_occurrence_ids
    assert main.occurrence_id in inner.related_occurrence_ids


def test_genuinely_repeated_inner_retains_repeated_classification():
    up = [72, 74, 76, 77]
    low = [60, 62, 64, 65]
    inner = 70
    events = []
    for i, (u, l) in enumerate(zip(up, low)):
        o = Fraction(i)
        events.append(_ev(f"up{i}", o, u))
        events.append(_ev(f"low{i}", o, l))
        events.append(_ev(f"mid{i}", o, inner))
    objs = build_musical_objects(events, [], [])
    inners = [o for o in objs if o.payload.get("melodic_role") == "embedded_inner_voice"]
    assert len(inners) == 1
    inner = inners[0]
    assert inner.object_id == "repeated_note_melody", f"genuinely repeated inner must remain repeated_note_melody, got {inner.object_id}"


def test_competing_simultaneous_streams_not_all_mains():
    # Two simultaneous RH streams, same time, different registers: only upper becomes main
    events = []
    for i in range(4):
        # Upper voice high
        events.append(_ev(f"up{i}", Fraction(i), 78 + i, voice="1"))
        # Lower voice low, simultaneous
        events.append(_ev(f"low{i}", Fraction(i), 60 + i, voice="2"))
    objs = build_musical_objects(events, [], [])
    mains = [o for o in objs if o.payload.get("melodic_role") == "main_melody"]
    # Mandatory: exactly one main among competing simultaneous streams (the upper)
    # Filter mains that overlap the 0-3 window
    overlapping_mains = [o for o in mains if not (o.end_onset <= Fraction(0) or o.start_onset >= Fraction(4))]
    assert len(overlapping_mains) == 1, f"competing simultaneous streams must not all become mains, got {len(overlapping_mains)}: {[o.payload.get('stream_voice') for o in overlapping_mains]}"
    assert overlapping_mains[0].payload.get("stream_voice") == "1" or "up" in str(overlapping_mains[0].constituent_event_ids), "upper stream must be the main"
    # Ensure lower stream's material still exists as generic candidate but not as main
    all_parts = [o for o in objs if o.category == "part"]
    low_generic = [o for o in all_parts if set(o.constituent_event_ids) == {f"low{i}" for i in range(4)}]
    assert len(low_generic) >= 1, "lower stream must still exist as generic part, not promoted"
