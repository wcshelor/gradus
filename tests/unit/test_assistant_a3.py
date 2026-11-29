import tempfile
from pathlib import Path

from gradus.assistant.contracts import AssistantRequest
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.providers.fake import FakeProvider
from gradus.assistant.score_registry import ScoreRegistry
from gradus.assistant.tool_registry import ToolContext, ToolDispatcher
from gradus.learner_context.store import LearnerStore
from experiments.assistant.fixtures import fixture_clean_two_measures


def test_save_read_revise_delete_exclude():
    store = LearnerStore(":memory:")
    # Save
    rec = store.save(user_id="u1", kind="preference", verbatim_text="I like short explanations", normalized_value="short", source_message_id="m1", idempotency_key="k1", persistence="durable")
    assert rec["kind"] == "preference"
    # Read
    prefs = store.read("u1", scope="preferences")
    assert any(r["id"] == rec["id"] for r in prefs)
    # Revise
    updated = store.revise("u1", rec["id"], "I like very short explanations")
    assert updated["verbatim_text"] == "I like very short explanations"
    assert updated["revision"] == 2
    # Exclude (disable use)
    store.exclude("u1", rec["id"], False)
    prefs2 = store.read("u1", scope="preferences")
    assert not any(r["id"] == rec["id"] for r in prefs2)
    # Re-enable
    store.exclude("u1", rec["id"], True)
    # Delete
    store.delete("u1", rec["id"])
    prefs3 = store.read("u1", scope="preferences")
    assert not any(r["id"] == rec["id"] for r in prefs3)
    # Deleted not reused
    prefs_all = store.read("u1", scope="all")
    assert not any(r["id"] == rec["id"] for r in prefs_all)
    # Unknown revise fails
    try:
        store.revise("u1", "nonexistent", "text")
        assert False
    except KeyError:
        pass
    store.close()


def test_retries_deduplicated():
    store = LearnerStore(":memory:")
    reg = ScoreRegistry()
    score = fixture_clean_two_measures()
    rev = reg.register(score)
    args = {"kind":"preference","verbatim_text":"Remember I like short sessions","normalized_value":"short","source_message_id":"m1","persistence":"durable"}
    ctx1 = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={}, learner_store=store, save_authorized=True, revise_authorized=True, delete_authorized=True, request_id="req_dup")
    disp1 = ToolDispatcher(ctx1)
    r1 = disp1.validate_and_execute("save_learner_record", args)
    # Retry with same request id => duplicate
    ctx2 = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={}, learner_store=store, save_authorized=True, revise_authorized=True, delete_authorized=True, request_id="req_dup")
    disp2 = ToolDispatcher(ctx2)
    r2 = disp2.validate_and_execute("save_learner_record", args)
    assert r1["status"] == "committed"
    assert r2["status"] == "duplicate"
    # Only one record in store
    records = store.read("u1")
    assert len(records) == 1
    store.close()


def test_no_cross_user_reads():
    store = LearnerStore(":memory:")
    store.save(user_id="alice", kind="preference", verbatim_text="alice pref", normalized_value=None, source_message_id="m1", idempotency_key="k_alice", persistence="durable")
    store.save(user_id="bob", kind="preference", verbatim_text="bob pref", normalized_value=None, source_message_id="m2", idempotency_key="k_bob", persistence="durable")
    ctx_alice = ToolContext(user_id="alice", score=None, score_revision=None, registry=ScoreRegistry(), resolved_selections={}, learner_store=store, save_authorized=True, revise_authorized=True, delete_authorized=True)
    disp_alice = ToolDispatcher(ctx_alice)
    res = disp_alice.validate_and_execute("read_learner_context", {"scope":"preferences"})
    assert all(r["user_id"] == "alice" for r in res["records"])
    # Bob cannot revise alice's record
    alice_rec = store.read("alice")[0]
    ctx_bob = ToolContext(user_id="bob", score=None, score_revision=None, registry=ScoreRegistry(), resolved_selections={}, learner_store=store, save_authorized=True, revise_authorized=True, delete_authorized=True)
    disp_bob = ToolDispatcher(ctx_bob)
    result = disp_bob.validate_and_execute("revise_learner_record", {"record_id": alice_rec["id"], "new_text": "hacked"})
    assert result.get("code") == "unknown_record"
    store.close()


def test_persistence_across_restart_and_session_only():
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "test.db"
        store = LearnerStore(str(db))
        store.save(user_id="u1", kind="preference", verbatim_text="durable pref", normalized_value=None, source_message_id="m1", idempotency_key="k1", persistence="durable")
        store.save(user_id="u1", kind="report", verbatim_text="session note", normalized_value=None, source_message_id="m2", idempotency_key="k2", persistence="session", session_id="s1")
        store.close()
        # Reopen
        store2 = LearnerStore(str(db))
        prefs = store2.read("u1", scope="preferences")
        assert any(r["verbatim_text"] == "durable pref" for r in prefs)
        all_recs = store2.read("u1", scope="all")
        session_recs = [r for r in all_recs if r["persistence"] == "session"]
        assert len(session_recs) == 0
        assert any(r["verbatim_text"] == "durable pref" for r in all_recs)
        store2.close()


def test_explicit_save_receipt_vs_casual_remark():
    store = LearnerStore(":memory:")
    reg = ScoreRegistry()
    score = fixture_clean_two_measures()
    # Fake provider's save only triggers on "remember"/"prefer"
    provider = FakeProvider()
    orch = Orchestrator(provider, reg, learner_store=store)
    rev = reg.register(score)
    # Explicit save
    req = AssistantRequest(request_id="r1", session_id="s1", text="Remember that I prefer short practice sessions", score_revision=rev.revision)
    resp = orch.handle(req, score)
    assert len(resp.mutation_receipts) == 1
    assert resp.mutation_receipts[0].status in ("committed","duplicate")
    # Casual remark should not trigger save (our fake provider checks for prefer/remember; it would still trigger if phrase contains prefer)
    # Use a truly casual remark without those keywords
    req2 = AssistantRequest(request_id="r2", session_id="s1", text="I was tired yesterday, not much to say", score_revision=rev.revision)
    resp2 = orch.handle(req2, score)
    assert len(resp2.mutation_receipts) == 0
    store.close()


def test_deleted_context_not_reused():
    store = LearnerStore(":memory:")
    reg = ScoreRegistry()
    score = fixture_clean_two_measures()
    rev = reg.register(score)
    rec = store.save(user_id="u1", kind="preference", verbatim_text="short sessions", normalized_value=None, source_message_id="m1", idempotency_key="k_del", persistence="durable")
    # Delete via tool
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={}, learner_store=store, save_authorized=True, revise_authorized=True, delete_authorized=True)
    disp = ToolDispatcher(ctx)
    del_res = disp.validate_and_execute("delete_learner_record", {"record_id": rec["id"]})
    assert del_res["status"] == "deleted"
    # Subsequent read should not contain
    read_res = disp.validate_and_execute("read_learner_context", {"scope":"preferences"})
    assert not any(r["id"] == rec["id"] for r in read_res["records"])
    store.close()
