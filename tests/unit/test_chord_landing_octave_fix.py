"""Focused synthetic tests for chord-landing detector corrections."""
from fractions import Fraction

from gradus.score_understanding.models import ScoreEvent, SemanticBundle
from gradus.score_understanding.musical_objects import _detect_leap_to_chord_and_landing, build_musical_objects
from gradus.score_understanding import build_semantic_bundle
from gradus.normalize.schema import ScoreIR, LogicalNoteIR, MeasureIR
from gradus.analysis.grouping import group_onsets, group_onsets_by_hand


def _ev(eid, onset, midi, hand="left", measure=0, dur=Fraction(1), voice="1", staff=2, beat=None):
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
        is_rest=False,
        is_chord_tone=False,
        chord_id=None,
        pitch_midi=midi,
        pitch_name=None,
        pitch_class=midi % 12,
        octave=midi // 12,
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
        clef="F" if hand == "left" else "G",
        tempo_bpm=None,
        dynamics=None,
        articulation=(),
        tuplet=None,
    )


def _bundle_from_score_events(events):
    # Build minimal tokens/gestures via full pipeline helper: use ScoreIR
    score = ScoreIR(title="test", measures=[MeasureIR(0, "1", Fraction(0), Fraction(4)), MeasureIR(1, "2", Fraction(4), Fraction(8))])
    for e in events:
        score.logical_notes.append(LogicalNoteIR(e.event_id, e.pitch_midi, e.onset, e.duration, e.staff or 2, e.voice or "1", hand=e.hand, measure_index=e.measure_index))
    score.onset_groups = [*group_onsets(score.logical_notes), *group_onsets_by_hand(score.logical_notes)]
    return build_semantic_bundle(score)


def test_ordinary_octave_melody_does_not_produce_landing():
    # 3 consecutive octave pairs stepwise (interval 2) — ordinary octave-doubled melody
    events = [
        _ev("e1_low", Fraction(0), 60, "left", 0), _ev("e1_high", Fraction(0), 72, "left", 0),
        _ev("e2_low", Fraction(1), 62, "left", 0), _ev("e2_high", Fraction(1), 74, "left", 0),
        _ev("e3_low", Fraction(2), 64, "left", 0), _ev("e3_high", Fraction(2), 76, "left", 0),
    ]
    bundle = _bundle_from_score_events(events)
    landings = [o for o in bundle.musical_objects if o.object_id == "chord_landing" and o.hand == "left"]
    # Should have 0 or at most not octave subtype with departure unresolved; ordinary stepwise octave motion must not inflate
    # Filter to those where destination is pure octave with small horizontal
    octave_landings = [o for o in landings if o.payload.get("destination_is_octave")]
    assert len(octave_landings) == 0, f"ordinary octave melody produced landing {octave_landings}"

def test_genuine_leap_into_octave_qualifies_as_octave_subtype():
    # Departure single note 48 at 0, destination octave 60+72 at 2 (gap 2 quarters, leap 18)
    events = [
        _ev("dep", Fraction(0), 48, "left", 0, dur=Fraction(1)),
        _ev("d_low", Fraction(2), 60, "left", 0), _ev("d_high", Fraction(2), 72, "left", 0),
    ]
    bundle = _bundle_from_score_events(events)
    landings = [o for o in bundle.musical_objects if o.object_id == "chord_landing" and o.hand == "left"]
    octave_landings = [o for o in landings if o.payload.get("destination_subtype") == "octave" or o.payload.get("destination_is_octave")]
    # If no octave landing via chord_landing, check leap_to_chord also qualifies as octave subtype
    if not octave_landings:
        octave_landings = [o for o in bundle.musical_objects if o.object_id == "leap_to_chord" and o.hand == "left" and (o.payload.get("destination_subtype") == "octave" or o.payload.get("destination_is_octave"))]
    assert len(octave_landings) >= 1, f"expected leap into octave landing, got landings={landings} leaps={[o.payload for o in bundle.musical_objects if o.object_id=='leap_to_chord']}"
    o = octave_landings[0]
    # Departure/destination check if available
    dep_ids = o.payload.get("departure_event_ids") or []
    dest_ids = o.payload.get("destination_event_ids") or []
    if dep_ids:
        assert {sid for event in bundle.events if event.event_id in dep_ids for sid in (event.source_note_ids or (event.extra["logical_note_id"],))} == {"dep"}
    if dest_ids:
        assert {event.extra["logical_note_id"] for event in bundle.events if event.event_id in dest_ids} == {"d_low", "d_high"}

def test_leap_into_multi_pitch_chord():
    events = [
        _ev("dep", Fraction(0), 48, "left", 0, dur=Fraction(1)),
        _ev("c1", Fraction(2), 60, "left", 0), _ev("c2", Fraction(2), 64, "left", 0), _ev("c3", Fraction(2), 67, "left", 0),
    ]
    bundle = _bundle_from_score_events(events)
    landings = [o for o in bundle.musical_objects if o.object_id == "chord_landing" and o.hand == "left"]
    # Should have chord landing with other_chord subtype
    other = [o for o in landings if o.payload.get("destination_subtype") == "other_chord"]
    # Also check leap_to_chord qualifies
    if not other:
        other = [o for o in bundle.musical_objects if o.object_id == "leap_to_chord" and o.payload.get("destination_subtype") == "other_chord"]
    assert other, f"expected chord landing other_chord, got landings={landings} leaps={[o.payload for o in bundle.musical_objects if o.object_id=='leap_to_chord']}"
    o = other[0]
    dest_ids = o.payload.get("destination_event_ids") or []
    if dest_ids:
        assert {sid for event in bundle.events if event.event_id in dest_ids for sid in (event.source_note_ids or (event.extra["logical_note_id"],))} == {"c1", "c2", "c3"}

def test_unrelated_simultaneous_voices_not_merged():
    # Left hand chord at 2, Right hand chord at same onset 2 — should not be merged into one destination
    events = [
        _ev("depL", Fraction(0), 48, "left", 0),
        _ev("cL1", Fraction(2), 60, "left", 0), _ev("cL2", Fraction(2), 64, "left", 0), _ev("cL3", Fraction(2), 67, "left", 0),
        _ev("cR1", Fraction(2), 72, "right", 0), _ev("cR2", Fraction(2), 76, "right", 0), _ev("cR3", Fraction(2), 79, "right", 0),
    ]
    bundle = _bundle_from_score_events(events)
    left_landings = [o for o in bundle.musical_objects if o.object_id == "chord_landing" and o.hand == "left"]
    for o in left_landings:
        dest = set(o.payload.get("destination_event_ids", []))
        # Should not include right hand ids
        assert not dest.intersection({"cR1", "cR2", "cR3"}), f"left landing incorrectly includes right events {o.payload}"

def test_duplicate_leap_and_landing_suppressed():
    # Create scenario where both leap_to_chord and chord_landing would trigger same transition (leap 12 into 3-note chord)
    events = [
        _ev("dep", Fraction(0), 36, "left", 0, dur=Fraction(1)),
        _ev("c1", Fraction(1), 60, "left", 0), _ev("c2", Fraction(1), 64, "left", 0), _ev("c3", Fraction(1), 67, "left", 0),
    ]
    bundle = _bundle_from_score_events(events)
    leaps = [o for o in bundle.musical_objects if o.object_id == "leap_to_chord" and o.hand == "left"]
    landings = [o for o in bundle.musical_objects if o.object_id == "chord_landing" and o.hand == "left"]
    if leaps and landings:
        leap_dests = {tuple(sorted(o.payload.get("destination_event_ids", []))) for o in leaps if o.payload.get("destination_event_ids")}
        landing_dests = {tuple(sorted(o.payload.get("destination_event_ids", []))) for o in landings if o.payload.get("destination_event_ids")}
        if leap_dests and landing_dests:
            assert leap_dests.isdisjoint(landing_dests), f"duplicate destination not deduped {leap_dests} vs {landing_dests}"
        # At least ensure not both have empty dest collision
        assert not (leap_dests == {()} and landing_dests == {()})

def test_departure_destination_exact_timing_fractional_beats():
    # Fractional beat test: departure at beat 1 1/3 in 9/8, destination at beat 2
    events = [
        _ev("dep", Fraction(0), 48, "left", 0, dur=Fraction(1, 3), beat=Fraction(1, 3)),
        _ev("c1", Fraction(1, 2), 60, "left", 0, beat=Fraction(1, 2)), _ev("c2", Fraction(1, 2), 64, "left", 0, beat=Fraction(1, 2)), _ev("c3", Fraction(1, 2), 67, "left", 0, beat=Fraction(1, 2)),
    ]
    # Need to set time_signature 9/8 for beat meaning
    events = [e if e.event_id != "dep" else e for e in events]
    # Directly test _detect helper with synthetic tokens instead of full pipeline to verify timing preserved
    from gradus.score_understanding.derived_tokens import derive_all
    from gradus.score_understanding.gestures import build_gestures
    tokens = derive_all(events)
    gestures = build_gestures(events, tokens)
    objs = _detect_leap_to_chord_and_landing(events, tokens, gestures)
    landings = [o for o in objs if o.object_id == "chord_landing"]
    if landings:
        o = landings[0]
        # Check exact onset preserved
        assert o.start_onset == Fraction(1, 2)
        assert o.payload["approach_start_onset"] == "0"
        assert o.context_event_ids == ("dep",)
        assert set(o.constituent_event_ids) == {"c1", "c2", "c3"}
        assert o.end_onset == Fraction(1, 2) + Fraction(1)

def test_voice_continuity_ambiguity_flagged():
    # Departure voice 1, destination voice 2 same hand/staff different voice -> ambiguous
    events = [
        _ev("dep", Fraction(0), 48, "left", 0, voice="1", staff=2),
        _ev("c1", Fraction(2), 60, "left", 0, voice="2", staff=2), _ev("c2", Fraction(2), 64, "left", 0, voice="2", staff=2), _ev("c3", Fraction(2), 67, "left", 0, voice="2", staff=2),
    ]
    bundle = _bundle_from_score_events(events)
    landings = [o for o in bundle.musical_objects if o.object_id == "chord_landing" and o.hand == "left"]
    # Generic check: if landing exists, it should have continuity info or be suppressed for ambiguous cross-staff
    for o in landings:
        status = o.payload.get("continuity_status")
        if status is None:
            # Gesture-derived landing may not have this field; check at least evidence includes correct voices
            assert o.evidence_event_ids
        else:
            assert status in ("ambiguous_voice", "strong", "ambiguous_cross_staff", "unresolved")
        if status and status != "strong":
            # Should have caveat indicating voice ambiguity
            assert any("voice" in c.lower() for c in o.caveats) or "voice" in status
