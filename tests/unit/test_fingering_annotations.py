"""F2 tests for revision-bound fingering annotation store."""

from gradus.learner_context.fingering_store import FingeringStore, FingeringAnnotationStore, StaleRevisionError, UnknownNoteError

VALID_NOTES = {"n1", "n2", "n3"}


def _store():
    return FingeringStore(":memory:")


def test_create_and_list_basic():
    s = _store()
    rec = s.create("u1", "rev1", "n1", hand="right", finger=1, piece_id="p1", valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    assert rec["_created"] is True
    assert rec["hand"] == "right"
    assert rec["finger"] == 1
    assert rec["state"] == "active"
    rows = s.list("u1", score_revision="rev1")
    assert len(rows) == 1
    assert rows[0]["id"] == rec["id"]


def test_learner_isolation():
    s = _store()
    s.create("alice", "rev1", "n1", hand="right", finger=1, valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    s.create("bob", "rev1", "n1", hand="left", finger=2, valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    assert len(s.list("alice", score_revision="rev1")) == 1
    assert len(s.list("bob", score_revision="rev1")) == 1
    assert s.list("alice", score_revision="rev1")[0]["hand"] == "right"
    assert s.list("bob", score_revision="rev1")[0]["hand"] == "left"


def test_note_level_identity_and_unknown_note():
    s = _store()
    try:
        s.create("u1", "rev1", "nope", hand="right", finger=1, valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
        raised = False
    except UnknownNoteError:
        raised = True
    assert raised


def test_idempotent_save():
    s = _store()
    r1 = s.create("u1", "rev1", "n1", hand="right", finger=1, idempotency_key="k1", valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    r2 = s.create("u1", "rev1", "n1", hand="right", finger=2, idempotency_key="k1", valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    assert r1["id"] == r2["id"]
    assert r2["_created"] is False


def test_update_and_alternates():
    s = _store()
    rec = s.create("u1", "rev1", "n1", hand="right", finger=1, valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    alt = s.create("u1", "rev1", "n1", hand="right", finger=2, state="proposed", valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    updated = s.update("u1", rec["id"], current_score_revision="rev1", alternates=[alt["id"]], user_note="try 2")
    assert alt["id"] in updated["alternates"]
    assert updated["user_note"] == "try 2"
    assert updated["annotation_revision"] == 2


def test_delete_and_undo():
    s = _store()
    rec = s.create("u1", "rev1", "n1", hand="right", finger=1, valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    s.delete("u1", rec["id"], current_score_revision="rev1")
    assert s.list("u1", score_revision="rev1") == []
    restored = s.undo("u1", rec["id"])
    assert restored is not None
    assert restored["deleted_at"] is None
    assert len(s.list("u1", score_revision="rev1")) == 1


def test_multiple_proposals_one_active():
    s = _store()
    a = s.create("u1", "rev1", "n1", hand="right", finger=1, state="active", valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    b = s.create("u1", "rev1", "n1", hand="right", finger=2, state="active", valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    rows = s.list("u1", score_revision="rev1", source_note_id="n1")
    active = [r for r in rows if r["state"] == "active"]
    assert len(active) == 1
    assert active[0]["id"] == b["id"]


def test_stale_revision_on_update():
    s = _store()
    rec = s.create("u1", "rev1", "n1", hand="right", finger=1, valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    try:
        s.update("u1", rec["id"], current_score_revision="rev2", finger=2)
        raised = False
    except StaleRevisionError:
        raised = True
    assert raised


def test_stale_revision_on_delete():
    s = _store()
    rec = s.create("u1", "rev1", "n1", hand="right", finger=1, valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    try:
        s.delete("u1", rec["id"], current_score_revision="rev2")
        raised = False
    except StaleRevisionError:
        raised = True
    assert raised


def test_no_cross_revision_leakage():
    s = _store()
    s.create("u1", "rev1", "n1", hand="right", finger=1, valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    s.create("u1", "rev2", "n1", hand="right", finger=2, valid_source_note_ids=VALID_NOTES, current_score_revision="rev2")
    r1 = s.list("u1", score_revision="rev1")
    r2 = s.list("u1", score_revision="rev2")
    assert len(r1) == 1 and r1[0]["finger"] == 1
    assert len(r2) == 1 and r2[0]["finger"] == 2


def test_accept_proposal():
    s = _store()
    rec = s.create("u1", "rev1", "n1", hand="right", finger=2, origin="model", state="proposed", valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    accepted = s.accept_proposal("u1", rec["id"], current_score_revision="rev1")
    assert accepted["state"] == "accepted"


def test_hand_provenance_preserved():
    s = _store()
    rec = s.create("u1", "rev1", "n1", hand="right", finger=1, hand_provenance="staff_default", valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    assert rec["hand_provenance"] == "staff_default"


def test_alias_store_name():
    s = FingeringAnnotationStore(":memory:")
    rec = s.create("u1", "rev1", "n1", hand="right", finger=1, valid_source_note_ids=VALID_NOTES, current_score_revision="rev1")
    assert rec["_created"] is True
