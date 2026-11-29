"""F5 tests for fingering-informed practice subdivisions."""

import pytest

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.score_understanding import build_semantic_bundle
from gradus.fingering.analysis import analyze_fingering
from gradus.fingering.subdivisions import TransitionAnchor, detect_transition_anchors, generate_fingering_subunits, group_anchors, manual_adjust_unit

SCORE = "tests/fixtures/fingering_simple_scale.musicxml"


def _data():
    score = build_score_ir(load_musicxml_document(SCORE))
    bundle = build_semantic_bundle(score)
    anns = [
        {"source_note_id": "n1", "hand": "right", "finger": 3, "hand_provenance": "learner", "state": "active", "annotation_revision": 1, "deleted_at": None},
        {"source_note_id": "n2", "hand": "right", "finger": 1, "hand_provenance": "learner", "state": "active", "annotation_revision": 1, "deleted_at": None},
    ]
    analysis = analyze_fingering(score, "rev1", anns, bundle=bundle)
    anchors = detect_transition_anchors(bundle, analysis)
    return bundle, anchors


def test_anchors_detected():
    bundle, anchors = _data()
    assert len(anchors) >= 1
    assert anchors[0].parent_occurrence_id is not None


def test_subunits_generated_with_overlap_and_parent():
    bundle, anchors = _data()
    units = generate_fingering_subunits(bundle, anchors, lead_in=1, landing=1)
    assert len(units) >= 1
    for u in units:
        assert u.primary_event_ids
        assert u.source_occurrence_ids
        assert u.boundary_reason


def test_dense_anchors_grouped():
    bundle, anchors = _data()
    # duplicate anchors to simulate dense
    units = generate_fingering_subunits(bundle, anchors + anchors, lead_in=1, landing=1)
    # should not create unlimited units
    assert len(units) <= len(anchors) + 1


def test_grouping_uses_event_distance_and_size_bound():
    def anchor(name, event):
        return TransitionAnchor(name, name, "reposition_candidate", "parent", (event,), (), .5, name)
    groups = group_anchors(
        [anchor("late", "e5"), anchor("near1", "e1"), anchor("near2", "e2"), anchor("far", "e12")],
        event_order=[f"e{i}" for i in range(13)], max_gap_events=1, max_group_size=2,
    )
    assert [[a.anchor_id for a in group] for group in groups] == [["near1", "near2"], ["late"], ["far"]]


def test_manual_adjust():
    bundle, anchors = _data()
    units = generate_fingering_subunits(bundle, anchors, lead_in=1, landing=1)
    u = units[0]
    new_ids = list(u.primary_event_ids)[:2]
    adjusted = manual_adjust_unit(u, tuple(new_ids), bundle)
    assert adjusted.unit_id.endswith(":manual")
    assert adjusted.primary_event_ids == tuple(new_ids)


def test_subunit_is_bounded_to_parent_constituents():
    bundle, anchors = _data()
    unit = generate_fingering_subunits(bundle, anchors, lead_in=2, landing=2)[0]
    parent = next(obj for obj in bundle.musical_objects if obj.occurrence_id == unit.source_occurrence_ids[0])
    assert set(unit.primary_event_ids) <= set(parent.constituent_event_ids)
    assert unit.source_object_ids == (parent.object_id,)


def test_manual_adjust_rejects_unknown_and_out_of_parent_events():
    bundle, anchors = _data()
    unit = generate_fingering_subunits(bundle, anchors, lead_in=1, landing=1)[0]
    with pytest.raises(ValueError, match="unknown event IDs"):
        manual_adjust_unit(unit, ("not-an-event",), bundle)
    parent = next(obj for obj in bundle.musical_objects if obj.occurrence_id == unit.source_occurrence_ids[0])
    outside = next(e.event_id for e in bundle.events if e.event_id not in set(parent.constituent_event_ids))
    with pytest.raises(ValueError, match="within parent constituents"):
        manual_adjust_unit(unit, (outside,), bundle)
