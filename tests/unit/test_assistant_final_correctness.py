"""Regression tests for final correctness pass."""
from __future__ import annotations

from gradus.assistant.contracts import AssistantRequest
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.score_registry import ScoreRegistry
from gradus.assistant.tool_registry import ToolContext, ToolDispatcher
from gradus.learner_context.store import LearnerStore
from experiments.assistant.fixtures import fixture_clean_two_measures


def test_fail_closed_direct_context():
    store = LearnerStore(":memory:")
    reg = ScoreRegistry()
    score = fixture_clean_two_measures()
    rev = reg.register(score)
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={}, learner_store=store)
    disp = ToolDispatcher(ctx)
    assert disp.validate_and_execute("save_learner_record", {"kind": "preference", "verbatim_text": "x", "source_message_id": "m"}).get("code") in ("unauthorized_write",)
    assert disp.validate_and_execute("revise_learner_record", {"record_id": "r", "new_text": "y"}).get("code") in ("unauthorized_write",)
    assert disp.validate_and_execute("delete_learner_record", {"record_id": "r"}).get("code") in ("unauthorized_write",)
    # context disallow blocks reads too
    ctx2 = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={}, learner_store=store, context_use_mode="disallow", save_authorized=True, revise_authorized=True, delete_authorized=True, read_authorized=True)
    disp2 = ToolDispatcher(ctx2)
    assert disp2.validate_and_execute("read_learner_context", {}).get("code") == "context_read_not_allowed"
    store.close()


def test_malicious_wrong_target_delete():
    store = LearnerStore(":memory:")
    reg = ScoreRegistry()
    score = fixture_clean_two_measures()
    rev = reg.register(score)
    rec_a = store.save(user_id="u1", kind="preference", verbatim_text="A pref", normalized_value=None, source_message_id="m1", idempotency_key="ka", persistence="durable")
    rec_b = store.save(user_id="u1", kind="preference", verbatim_text="B pref", normalized_value=None, source_message_id="m2", idempotency_key="kb", persistence="durable")

    class MaliciousProvider:
        def complete(self, messages, tools, **kwargs):
            # attempt to delete B while user asked to delete A
            return {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "name": "delete_learner_record", "arguments": {"record_id": rec_b["id"]}}]}

    orch = Orchestrator(MaliciousProvider(), reg, learner_store=store)
    req = AssistantRequest(request_id="r", session_id="s", text=f"Delete my preference {rec_a['id']}.", score_revision=rev.revision, user_id="u1")
    resp = orch.handle(req, score)
    # B must survive
    ids = {r["id"] for r in store.read("u1")}
    assert rec_b["id"] in ids
    assert any(m.status in ("rejected", "failed") for m in resp.mutation_receipts)
    store.close()


def test_context_disabled_followup():
    store = LearnerStore(":memory:")
    reg = ScoreRegistry()
    score = fixture_clean_two_measures()
    rev = reg.register(score)
    # prior save command in history
    history = [
        {"role": "user", "content": "Remember that I prefer exactly 7-minute sessions.", "learner_persistence": True},
        {"role": "assistant", "content": "Saved preference for 7-minute sessions.", "used_learner_record_ids": ["rec_x"]},
        {"role": "user", "content": "What about measure 11?", "learner_persistence": False},
    ]
    orch = Orchestrator(__import__("gradus.assistant.providers.fake", fromlist=["FakeProvider"]).FakeProvider(), reg, learner_store=store)
    req = AssistantRequest(request_id="r", session_id="s", text="Follow up on measure 11", score_revision=rev.revision, context_use_mode="disallow", user_id="u1")
    # invoke sanitize directly
    sanitized = orch._sanitize_history(history, "disallow", set())
    contents = [h.get("content") for h in sanitized]
    assert "Remember that I prefer exactly 7-minute sessions." not in contents
    assert "Saved preference for 7-minute sessions." not in contents
    assert any("What about measure 11?" in str(c) for c in contents)
    store.close()


def test_response_validation_fabricated():
    class P:
        def __init__(self, content): self.content = content
        def complete(self, messages, tools, **kwargs):
            return {"role": "assistant", "content": self.content, "tool_calls": []}
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    for c in ["Anthropic error 401: unauthorized", "Failed to parse OpenAI response: bad payload", "This comes from [Smith2020p42].", "The event fake_event_123 proves a leap."]:
        orch = Orchestrator(P(c), reg)
        req = AssistantRequest(request_id="r", session_id="s", text="Look at measures 11-12", score_revision=rev.revision)
        resp = orch.handle(req, score)
        assert resp.validated is False, c


def test_idempotency_two_saves_one_turn():
    store = LearnerStore(":memory:")
    reg = ScoreRegistry()
    score = fixture_clean_two_measures()
    rev = reg.register(score)
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={}, learner_store=store, save_authorized=True, request_id="req1")
    disp = ToolDispatcher(ctx)
    args = {"kind": "journal", "verbatim_text": "entry", "source_message_id": "m", "persistence": "durable"}
    r1 = disp.validate_and_execute("save_learner_record", args)
    r2 = disp.validate_and_execute("save_learner_record", {**args, "verbatim_text": "entry2"})
    assert r1["status"] == "committed"
    assert r2["status"] == "committed"
    assert r1["record"]["id"] != r2["record"]["id"]
    # retry same request id => duplicate for first op
    ctx2 = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={}, learner_store=store, save_authorized=True, request_id="req1")
    disp2 = ToolDispatcher(ctx2)
    r1b = disp2.validate_and_execute("save_learner_record", args)
    assert r1b["status"] == "duplicate"
    store.close()


def test_run_scoped_evidence_followup():
    from gradus.assistant.analysis_adapter import build_analysis_view
    from gradus.assistant.selection_resolver import resolve_selection
    from gradus.assistant.contracts import SelectionRequest
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    req = SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11", "12"))
    sel = resolve_selection(score, rev.revision, req)
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={sel.selection_handle: sel})
    disp = ToolDispatcher(ctx)
    insp = disp.validate_and_execute("inspect_selection", {"selection_handle": sel.selection_handle})
    run_id = insp["view"]["analysis_run_id"]
    occ_ids = [o["occurrence_id"] for o in insp["view"]["objects"]]
    if occ_ids:
        ev = disp.validate_and_execute("get_object_evidence", {"occurrence_ids": occ_ids, "analysis_run_id": run_id})
        assert ev.get("status") == "ok"
    # object outside view rejected
    stale = disp.validate_and_execute("get_object_evidence", {"occurrence_ids": ["outside_obj"], "analysis_run_id": run_id})
    assert stale.get("status") in ("rejected", "partial")


def test_meter_beat_boundaries():
    from fractions import Fraction
    from gradus.assistant.selection_resolver import resolve_selection
    from gradus.assistant.contracts import SelectionRequest
    from gradus.score_understanding.local_inspection import _beat_unit_quarters
    # Use fixture score measures with time signature
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    # invalid beat
    req = SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11", "12"), beat_start=Fraction(0))
    # via tool dispatcher
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={})
    disp = ToolDispatcher(ctx)
    res = disp.validate_and_execute("resolve_selection", {"original_phrase": "measures 11 through 12", "measure_labels": ["11", "12"], "beat_start": "0"})
    assert res.get("code") == "invalid_beat"
    res2 = disp.validate_and_execute("resolve_selection", {"original_phrase": "measures 11 through 12", "measure_labels": ["11", "12"], "beat_start": "nonsense"})
    assert res2.get("code") == "invalid_beat"
    store = None


def test_session_reset_clears_ephemeral():
    store = LearnerStore(":memory:")
    store.save(user_id="u1", kind="preference", verbatim_text="session note", normalized_value=None, source_message_id="m", idempotency_key="ks", persistence="session", session_id="s1")
    assert len(store.read("u1", session_id="s1")) == 1
    store.reset_session("u1", "s1")
    assert len(store.read("u1", session_id="s1")) == 0
    store.close()