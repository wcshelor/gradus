"""F6 tests for fingering practice/teacher integration."""

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.score_understanding import build_semantic_bundle
from gradus.fingering.analysis import analyze_fingering
from gradus.fingering.subdivisions import detect_transition_anchors, generate_fingering_subunits
from gradus.fingering.integration import build_fingering_practice_context, build_fingering_exercise_steps

SCORE = "tests/fixtures/fingering_simple_scale.musicxml"


def _setup():
    score = build_score_ir(load_musicxml_document(SCORE))
    bundle = build_semantic_bundle(score)
    anns = [
        {"source_note_id": "n1", "hand": "right", "finger": 3, "hand_provenance": "learner", "state": "active", "annotation_revision": 1, "deleted_at": None},
        {"source_note_id": "n2", "hand": "right", "finger": 1, "hand_provenance": "learner", "state": "active", "annotation_revision": 1, "deleted_at": None},
    ]
    analysis = analyze_fingering(score, "rev1", anns, bundle=bundle)
    anchors = detect_transition_anchors(bundle, analysis)
    subunits = generate_fingering_subunits(bundle, anchors, lead_in=1, landing=1)
    return bundle, analysis, subunits


def test_context_only_accepted():
    bundle, analysis, subunits = _setup()
    ctx = build_fingering_practice_context(parent_occurrence_id=None, subunits=subunits, analysis=analysis, accepted_assignments=[{"state": "proposed"}], score_revision="rev1")
    assert ctx["accepted_assignments"] == []
    ctx2 = build_fingering_practice_context(parent_occurrence_id=None, subunits=subunits, analysis=analysis, accepted_assignments=[{"state": "accepted", "finger": 1}], score_revision="rev1")
    assert len(ctx2["accepted_assignments"]) == 1


def test_context_excludes_stale_and_detector_candidates():
    bundle, analysis, subunits = _setup()
    analysis.candidates.append(type("Candidate", (), {"to_dict": lambda self: {"event_ids": []}})())
    ctx = build_fingering_practice_context(
        parent_occurrence_id=None,
        subunits=subunits,
        analysis=analysis,
        accepted_assignments=[
            {"state": "accepted", "score_revision": "old", "finger": 3},
            {"state": "accepted", "score_revision": "rev1", "finger": 2},
        ],
        score_revision="rev1",
        current_score_revision="rev1",
    )
    assert [a["finger"] for a in ctx["accepted_assignments"]] == [2]
    assert "candidates" not in ctx["fingering_analysis"]
    selected = {event_id for unit in subunits for event_id in (*unit.primary_event_ids, *unit.context_event_ids)}
    assert all(
        {transition["from_event_id"], transition["to_event_id"]} & selected
        for transition in ctx["fingering_analysis"]["transitions"]
    )
    assert "finger_use" not in ctx["fingering_analysis"]


def test_exercise_steps_include_transition_and_source_run():
    bundle, analysis, subunits = _setup()
    steps = build_fingering_exercise_steps(subunits, score_revision="rev1")
    transformations = [s["transformation"] for s in steps]
    assert "fingering_transition" in transformations
    assert "source_passage" in transformations
    assert all("event_ids" in step for step in steps)
    assert all(step["event_ids"] for step in steps if step["transformation"] != "source_passage")


def test_teacher_language_conditional():
    bundle, analysis, subunits = _setup()
    ctx = build_fingering_practice_context(parent_occurrence_id=None, subunits=subunits, analysis=analysis, accepted_assignments=[], score_revision="rev1")
    assert ctx["teacher_language"]["conditional"] is True
