"""F7 tests for optional recommendation baseline."""

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.fingering.recommendations import rule_based_proposals, compare_proposals

SCORE = "tests/fixtures/fingering_simple_scale.musicxml"


def test_disabled_returns_empty():
    score = build_score_ir(load_musicxml_document(SCORE))
    props = rule_based_proposals(score, score_revision="rev1", user_id="u1", disabled=True)
    assert props == []


def test_never_overwrites_learner_input():
    score = build_score_ir(load_musicxml_document(SCORE))
    existing = [{"source_note_id": "n1", "state": "active", "deleted_at": None}]
    props = rule_based_proposals(score, score_revision="rev1", user_id="u1", existing_annotations=existing)
    ids = {p["source_note_id"] for p in props}
    assert "n1" not in ids


def test_protection_is_scoped_to_user_piece_and_revision():
    score = build_score_ir(load_musicxml_document(SCORE))
    unrelated = [{"source_note_id": "n1", "user_id": "someone-else", "piece_id": "other", "score_revision": "old", "state": "active", "deleted_at": None}]
    props = rule_based_proposals(score, score_revision="rev1", user_id="u1", piece_id="piece1", existing_annotations=unrelated)
    assert "n1" in {p["source_note_id"] for p in props}


def test_proposals_are_proposed_origin_model():
    score = build_score_ir(load_musicxml_document(SCORE))
    props = rule_based_proposals(score, score_revision="rev1", user_id="u1")
    assert len(props) > 0
    for p in props:
        assert p["state"] == "proposed"
        assert p["origin"] == "model"


def test_compare_proposals():
    a = [{"source_note_id": "n1", "finger": 1}, {"source_note_id": "n2", "finger": 2}]
    b = [{"source_note_id": "n1", "finger": 1}, {"source_note_id": "n2", "finger": 3}]
    r = compare_proposals(a, b)
    assert r["agreement_count"] == 1
    assert r["total_notes"] == 2
    assert r["comparable_notes"] == 2


def test_comparison_tracks_abstentions_separately():
    result = compare_proposals(
        [{"source_note_id": "n1", "finger": 2}, {"source_note_id": "n2", "finger": None, "state": "abstain"}],
        [{"source_note_id": "n1", "finger": 3}, {"source_note_id": "n2", "finger": None, "state": "abstain"}],
    )
    assert result["agreement_count"] == 0
    assert result["both_abstain_count"] == 1
    assert result["comparable_notes"] == 1
