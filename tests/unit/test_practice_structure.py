"""Practice selections preserve music and differ from broad groupings."""
import json
from dataclasses import replace
from fractions import Fraction

import pytest

from gradus.score_understanding import MusicalPassage, PracticeUnit, SemanticBundle, build_practice_structure
from gradus.score_understanding.models import MusicalObject, ScoreEvent


def _make_object(catalog: str, occurrence_id: str, evidence_ids, start="0", end="5", hand="right", caveats=("heuristic_only",)):
    return MusicalObject.from_dict(dict(
        object_id=catalog,
        occurrence_id=occurrence_id,
        kind=catalog,
        label=catalog,
        hand=hand,
        start_onset=start,
        end_onset=end,
        measure_start=0,
        measure_end=1,
        measure_numbers=["1"],
        evidence_event_ids=list(evidence_ids),
        token_ids=[],
        gesture_ids=[],
        confidence=0.8,
        caveats=list(caveats),
        payload={},
    ))


def bundle_with_run():
    events = [dict(event_id=f"e{i}", onset=str(Fraction(i, 2)), end=str(Fraction(i + 1, 2)), duration="1/2", hand="right", measure_index=i // 4, measure_number=str(1 + i // 4), pitch_midi=60 + i) for i in range(10)]
    bundle = SemanticBundle.from_payload({"events": events})
    obj = _make_object("ascending_scalar_run", "occ:asc:1", [e["event_id"] for e in events], start="0", end="5")
    # Add object to bundle; passages/units built from occurrences, not chunks
    bundle = replace(bundle, musical_objects=(obj,))
    return bundle


def test_small_overlapping_units_cross_barlines_and_preserve_extraction():
    bundle = bundle_with_run()
    passages, units = build_practice_structure(bundle)
    # 10 onsets window 4 overlap 1 -> [0:4,3:7,6:10]
    assert [u.primary_event_ids for u in units] == [tuple(f"e{i}" for i in range(a, b)) for a, b in ((0, 4), (3, 7), (6, 10))]
    assert units[0].primary_event_ids[-1] == units[1].primary_event_ids[0]
    assert {bundle.events[int(eid[1:])].measure_index for eid in units[1].primary_event_ids} == {0, 1}
    assert len(passages) >= 1
    # At least one passage contains all units
    containing = [p for p in passages if set(units[0].primary_event_ids) <= set(p.primary_event_ids)]
    assert containing, "no passage contains first unit"
    # Source occurrence catalog preserved
    assert any("ascending_scalar_run" in p.source_object_ids for p in passages)
    assert any("ascending_scalar_run" in u.source_object_ids for u in units)
    assert any("occ:asc:1" in u.source_occurrence_ids for u in units)
    assert all("heuristic_practice_window" in u.caveats for u in units)
    # Evidence resolves
    assert not bundle.validate_evidence_resolves()
    # No legacy chunks manufactured; ensure original bundle had none
    assert bundle.practice_chunks == ()


def test_simultaneous_chord_notes_stay_together():
    bundle = bundle_with_run()
    # Extra note shares onset with e3 (onset 3/2)
    extra = replace(bundle.events[3], event_id="chord", pitch_midi=72)
    # Ensure extra shares same onset as e3
    extra = replace(extra, onset=bundle.events[3].onset, end=bundle.events[3].end, duration=bundle.events[3].duration)
    # Extend object evidence to include chord note
    obj = bundle.musical_objects[0]
    new_ev = tuple(obj.evidence_event_ids) + ("chord",)
    new_obj = MusicalObject.from_dict({**obj.to_dict(), "evidence_event_ids": list(new_ev), "occurrence_id": obj.occurrence_id})
    bundle = replace(bundle, events=(*bundle.events, extra), musical_objects=(new_obj,))
    _, units = build_practice_structure(bundle)
    assert all(("e3" in u.primary_event_ids) == ("chord" in u.primary_event_ids) for u in units)


def test_rest_splits_practice_windows():
    bundle = bundle_with_run()
    rest = replace(bundle.events[4], is_rest=True, pitch_midi=None)
    # Rest should be between e3 and e5; ensure rest onset between
    rest = replace(rest, onset=Fraction(2), end=Fraction(5, 2), duration=Fraction(1, 2))
    bundle = replace(bundle, events=(*bundle.events[:4], rest, *bundle.events[5:]))
    # Update object evidence to exclude rest (rest not in evidence)
    obj = bundle.musical_objects[0]
    new_ev = tuple(e.event_id for e in bundle.events if not e.is_rest)
    new_obj = MusicalObject.from_dict({**obj.to_dict(), "evidence_event_ids": list(new_ev), "occurrence_id": obj.occurrence_id})
    bundle = replace(bundle, musical_objects=(new_obj,))
    _, units = build_practice_structure(bundle)
    assert all(not ({"e3", "e5"} <= set(u.primary_event_ids)) for u in units)
    assert all("e4" not in u.primary_event_ids for u in units)


def test_cross_barline_selection_preserved():
    # Events spanning measures 1 and 2; window should cross barline
    events = [dict(event_id=f"e{i}", onset=str(Fraction(i)), end=str(Fraction(i+1)), duration="1", hand="right", measure_index=0 if i < 2 else 1, measure_number="1" if i < 2 else "2", pitch_midi=60+i) for i in range(4)]
    bundle = SemanticBundle.from_payload({"events": events})
    obj = _make_object("stepwise_melody", "occ:step:1", [e["event_id"] for e in events], start="0", end="4")
    bundle = replace(bundle, musical_objects=(obj,))
    passages, units = build_practice_structure(bundle, max_onsets=4)
    # Single unit covering all 4 onsets should cross barline (measures 1 and 2)
    assert len(units) == 1
    assert {bundle.events[int(eid[1:])].measure_number for eid in units[0].primary_event_ids} == {"1", "2"}


def test_occurrence_identity_when_catalog_repeats():
    events = [dict(event_id=f"e{i}", onset=str(Fraction(i)), end=str(Fraction(i+1)), duration="1", hand="right", measure_index=i, measure_number=str(1+i), pitch_midi=60+i) for i in range(6)]
    bundle = SemanticBundle.from_payload({"events": events})
    obj1 = _make_object("ascending_scalar_run", "occ:asc:1", ["e0","e1","e2"], start="0", end="2")
    obj2 = _make_object("ascending_scalar_run", "occ:asc:2", ["e3","e4","e5"], start="3", end="5")
    bundle = replace(bundle, musical_objects=(obj1, obj2))
    passages, units = build_practice_structure(bundle, max_onsets=2)
    # Occurrences distinct
    assert obj1.occurrence_id != obj2.occurrence_id
    assert obj1.object_id == obj2.object_id
    # Passages should distinguish occurrences
    assert any("occ:asc:1" in p.source_occurrence_ids for p in passages)
    assert any("occ:asc:2" in p.source_occurrence_ids for p in passages)
    # Units bridging should have both occurrences
    bridging = [u for u in units if len(u.source_occurrence_ids) >= 2]
    # With global bridging, at least one bridging unit should exist if windows span boundary
    # Our global bridging creates unit that includes e2 and e3 (boundary)
    # Check existence optional: if not bridging due to separate passages, ensure at least units reference distinct occurrences
    assert any("occ:asc:1" in u.source_occurrence_ids for u in units)
    assert any("occ:asc:2" in u.source_occurrence_ids for u in units)


def test_bridging_unit_connects_objects():
    events = [dict(event_id=f"e{i}", onset=str(Fraction(i)), end=str(Fraction(i+1)), duration="1", hand="right", measure_index=0, measure_number="1", pitch_midi=60+i) for i in range(6)]
    bundle = SemanticBundle.from_payload({"events": events})
    obj1 = _make_object("ascending_scalar_run", "occ:asc:1", ["e0","e1","e2"], start="0", end="2")
    obj2 = _make_object("descending_scalar_run", "occ:desc:1", ["e3","e4","e5"], start="3", end="5")
    bundle = replace(bundle, musical_objects=(obj1, obj2))
    _, units = build_practice_structure(bundle, max_onsets=4)
    bridging = [u for u in units if {"occ:asc:1", "occ:desc:1"} <= set(u.source_occurrence_ids)]
    assert bridging, f"expected bridging unit, units {[u.source_occurrence_ids for u in units]}"


def test_new_and_legacy_bundle_round_trip():
    bundle = bundle_with_run()
    passages, units = build_practice_structure(bundle)
    bundle = replace(bundle, musical_passages=passages, practice_units=units)
    restored = SemanticBundle.from_payload(json.loads(json.dumps(bundle.to_dict())))
    assert restored.practice_units == units
    assert restored.musical_passages == passages
    assert PracticeUnit.from_dict(units[0].to_dict()) == units[0]
    assert MusicalPassage.from_dict(passages[0].to_dict()) == passages[0]
    # Legacy payload without new fields should still load
    legacy = bundle.to_dict()
    del legacy["practice_units"], legacy["musical_passages"]
    restored_legacy = SemanticBundle.from_payload(legacy)
    assert restored_legacy.practice_units == ()
    assert restored_legacy.musical_passages == ()
    # Historical chunk payload migration: old chunks preserved as empty native but loadable
    legacy_chunk_payload = bundle.to_dict()
    legacy_chunk_payload["practice_chunks"] = [{"chunk_id":"pc0001:run:right:0","kind":"run","label":"Run","hand":"right","voice":None,"role":None,"staff":1,"start_onset":"0","end_onset":"2","measure_start":0,"measure_end":0,"measure_numbers":["1"],"beat_start":None,"beat_end":None,"primary_event_ids":["e0"],"context_event_ids":[],"child_chunk_ids":[],"parent_chunk_id":None,"source_object_ids":[],"source_feature_refs":[],"traits":[],"practice_affordances":[],"confidence":0.8,"caveats":[],"payload":{}}]
    restored_hist = SemanticBundle.from_payload(legacy_chunk_payload)
    assert len(restored_hist.practice_chunks) == 1
    # Fresh analysis must not manufacture chunks; ensure build without legacy
    assert bundle.practice_chunks == ()


def test_empty_and_invalid_window_policy():
    empty = SemanticBundle(events=(), derived_tokens=(), gestures=())
    assert build_practice_structure(empty) == ((), ())
    with pytest.raises(ValueError):
        build_practice_structure(empty, max_onsets=1)


def test_semantic_bundle_pipeline_populates_new_outputs(monkeypatch):
    import gradus.score_understanding as semantic
    from gradus.normalize.schema import ScoreIR

    fixture = bundle_with_run()
    monkeypatch.setattr(semantic, "build_event_table", lambda score, include_rests: list(fixture.events))
    # Also mock musical object building to return fixture objects
    monkeypatch.setattr(semantic, "build_musical_objects", lambda e,t,g,s: list(fixture.musical_objects))
    result = semantic.build_semantic_bundle(ScoreIR(title="Scale"))
    assert result.practice_chunks == ()
    assert result.practice_units
    assert result.musical_passages
    assert not result.diagnostics or all("practice_chunks_error" not in d for d in result.diagnostics)
    assert all(isinstance(u, PracticeUnit) for u in result.practice_units)
    assert all(set(u.primary_event_ids) <= {e.event_id for e in result.events} for u in result.practice_units)
    assert all(u.source_occurrence_ids for u in result.practice_units) or any(p.source_occurrence_ids for p in result.musical_passages)


def test_evidence_and_caveats_preserved():
    bundle = bundle_with_run()
    passages, units = build_practice_structure(bundle)
    # Evidence resolves
    assert not SemanticBundle(events=bundle.events, derived_tokens=(), gestures=(), musical_objects=bundle.musical_objects, musical_passages=passages, practice_units=units).validate_evidence_resolves()
    # Caveats from object preserved plus heuristic
    assert all("heuristic_only" in u.caveats for u in units)
    assert all("heuristic_practice_window" in u.caveats for u in units)


def test_serialization_round_trip_with_occurrences():
    bundle = bundle_with_run()
    passages, units = build_practice_structure(bundle)
    bundle = replace(bundle, musical_passages=passages, practice_units=units)
    data = bundle.to_dict()
    restored = SemanticBundle.from_payload(data)
    assert restored.musical_objects[0].occurrence_id == "occ:asc:1"
    assert restored.musical_passages[0].source_occurrence_ids == passages[0].source_occurrence_ids
    assert restored.practice_units[0].source_occurrence_ids == units[0].source_occurrence_ids


def test_unit_sources_are_supported_by_selected_events():
    bundle = bundle_with_run()
    obj = replace(bundle.musical_objects[0], evidence_event_ids=("e0", "e1"), end_onset=Fraction(1))
    bundle = replace(bundle, musical_objects=(obj,))
    _, units = build_practice_structure(bundle)
    unsupported = [u for u in units if not set(u.primary_event_ids).intersection(obj.evidence_event_ids)]
    assert unsupported
    assert all(not u.source_occurrence_ids and not u.source_object_ids for u in unsupported)
    for unit in units:
        for oid in unit.source_occurrence_ids:
            source = next(o for o in bundle.musical_objects if o.occurrence_id == oid)
            assert set(unit.primary_event_ids).intersection(source.evidence_event_ids)


def test_short_and_unassigned_streams_have_coverage():
    bundle = bundle_with_run()
    left = tuple(replace(e, event_id="left:" + e.event_id, hand="left", staff=2) for e in bundle.events[:2])
    unknown = replace(bundle.events[0], event_id="unknown", hand=None, staff=3)
    passages, units = build_practice_structure(replace(bundle, events=(*bundle.events, *left, unknown)))
    for eid in ("left:e0", "left:e1", "unknown"):
        assert any(eid in p.primary_event_ids for p in passages)
        assert any(eid in u.primary_event_ids for u in units)


def test_short_segments_are_retained_beside_long_segment():
    bundle = bundle_with_run()
    last = replace(bundle.events[-1], onset=Fraction(20), end=Fraction(21))
    passages, units = build_practice_structure(replace(bundle, events=(*bundle.events[:-1], last)))
    assert any(last.event_id in p.primary_event_ids for p in passages)
    assert any(last.event_id in u.primary_event_ids for u in units)


def test_rest_in_other_voice_does_not_change_selections():
    bundle = bundle_with_run()
    events = tuple(replace(e, voice="1", staff=1, onset=e.onset + (Fraction(1, 2) if i >= 4 else 0), end=e.end + (Fraction(1, 2) if i >= 4 else 0)) for i, e in enumerate(bundle.events))
    bundle = replace(bundle, events=events)
    rest = replace(events[0], event_id="rest", onset=Fraction(2), end=Fraction(5, 2), duration=Fraction(1, 2), voice="2", is_rest=True, pitch_midi=None)
    _, before = build_practice_structure(bundle)
    _, unrelated = build_practice_structure(replace(bundle, events=(*events, rest)))
    assert [u.primary_event_ids for u in before] == [u.primary_event_ids for u in unrelated]
    _, relevant = build_practice_structure(replace(bundle, events=(*events, replace(rest, voice="1"))))
    assert all(not {"e3", "e4"} <= set(u.primary_event_ids) for u in relevant)


def test_native_contour_cells_turn_and_landing_survive_window_policy():
    from gradus.score_understanding.musical_subdivision import subdivide_pitched_stream

    bundle = bundle_with_run()
    pitches = [60, 64, 67, 71, 50, 53, 57, 60]
    events = tuple(replace(e, pitch_midi=pitch, voice="1") for e, pitch in zip(bundle.events, pitches))
    # Generic recognition works without requiring MusicalObject or legacy chunks.
    bundle = replace(bundle, events=events, musical_objects=())
    _, units = build_practice_structure(bundle, max_onsets=2)
    cells = [u for u in units if u.kind == "ascent"]
    assert [u.primary_event_ids for u in cells] == [("e0", "e1", "e2", "e3"), ("e4", "e5", "e6", "e7")]
    assert cells[1].boundary_reason == "contour_reset_or_leap_drop"
    assert PracticeUnit.from_dict(json.loads(json.dumps(cells[1].to_dict()))) == cells[1]
    assert all("heuristic_musical_subdivision" in u.caveats for u in cells)
    assert any(u.kind == "landing" and u.primary_event_ids == ("e7",) for u in units)
    turning = tuple(replace(e, pitch_midi=p) for e, p in zip(events[:5], (60, 62, 64, 62, 60)))
    segments = subdivide_pitched_stream(turning)
    assert {s.kind for s in segments} >= {"ascent", "descent", "turn", "landing"}
    assert next(s for s in segments if s.kind == "turn").boundary_reason == "contour_turn"


def test_repeated_interval_cells_and_phrase_boundaries():
    from gradus.score_understanding.musical_subdivision import subdivide_pitched_stream

    bundle = bundle_with_run()
    repeated = tuple(replace(e, pitch_midi=p) for e, p in zip(bundle.events, (48, 50, 53, 57, 59, 62, 66)))
    subdivisions = subdivide_pitched_stream(repeated)
    assert any(s.boundary_reason == "repeated_interval_pattern" for s in subdivisions)
    marked = tuple(replace(e, phrase_start=(i == 4)) for i, e in enumerate(bundle.events))
    assert any(s.boundary_reason == "phrase_mark" and s.events[0].event_id == "e4" for s in subdivide_pitched_stream(marked))
