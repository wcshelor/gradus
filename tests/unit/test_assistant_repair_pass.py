"""Regression tests for targeted repair pass."""
from gradus.assistant.contracts import AssistantRequest
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.providers.fake import FakeProvider
from gradus.assistant.score_registry import ScoreRegistry
from gradus.assistant.tool_registry import ToolContext, ToolDispatcher
from gradus.learner_context.store import LearnerStore
from experiments.assistant.fixtures import fixture_clean_two_measures


def test_auth_casual_not_save():
    orch = Orchestrator(FakeProvider(), ScoreRegistry())
    auth = orch._mutation_authorization("I like short sessions. Explain measure 11.")
    assert auth["save"] is False


def test_auth_negated_not_save():
    orch = Orchestrator(FakeProvider(), ScoreRegistry())
    auth = orch._mutation_authorization("Do not save any preferences. Explain measure 11.")
    assert auth["save"] is False


def test_auth_delete_explicit():
    orch = Orchestrator(FakeProvider(), ScoreRegistry())
    auth = orch._mutation_authorization("Delete that note.")
    assert auth["delete"] is True


def test_auth_quoted_not_save():
    orch = Orchestrator(FakeProvider(), ScoreRegistry())
    auth = orch._mutation_authorization('He said "remember my preference" but do not save.')
    assert auth["save"] is False


def test_provider_error_unvalidated():
    class BadProvider:
        def complete(self, messages, tools, **kwargs):
            return {"role": "assistant", "content": "OpenAI-compatible API error 401: unauthorized.", "tool_calls": []}
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    orch = Orchestrator(BadProvider(), reg)
    req = AssistantRequest(request_id="r", session_id="s", text="Look at measures 11-12", score_revision=rev.revision)
    resp = orch.handle(req, score)
    assert resp.validated is False


def test_invented_occurrence_invalid():
    class P:
        def complete(self, messages, tools, **kwargs):
            return {"role": "assistant", "content": "A verified finding: invented_occurrence_999 is an Alberti bass.", "tool_calls": []}
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    orch = Orchestrator(P(), reg)
    req = AssistantRequest(request_id="r", session_id="s", text="Look at measures 11-12", score_revision=rev.revision)
    resp = orch.handle(req, score)
    assert resp.validated is False


def test_bad_source_citation_invalid():
    class P:
        def complete(self, messages, tools, **kwargs):
            return {"role": "assistant", "content": '{"explanation":"x","source_citations":["nonexistent-book-page-999"]}', "tool_calls": []}
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    orch = Orchestrator(P(), reg)
    req = AssistantRequest(request_id="r", session_id="s", text="Look at measures 11-12", score_revision=rev.revision)
    resp = orch.handle(req, score)
    assert resp.validated is False


def test_idempotency_new_after_delete():
    store = LearnerStore(":memory:")
    reg = ScoreRegistry()
    score = fixture_clean_two_measures()
    rev = reg.register(score)
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={}, learner_store=store, save_authorized=True, revise_authorized=True, delete_authorized=True)
    disp = ToolDispatcher(ctx)
    args = {"kind": "preference", "verbatim_text": "Remember I like short sessions", "normalized_value": "short", "source_message_id": "m1", "idempotency_key": "k1", "persistence": "durable"}
    r1 = disp.validate_and_execute("save_learner_record", args)
    assert r1["status"] == "committed"
    disp.validate_and_execute("delete_learner_record", {"record_id": r1["record"]["id"]})
    args2 = {"kind": "preference", "verbatim_text": "Remember I like short sessions", "normalized_value": "short", "source_message_id": "m2", "idempotency_key": "k2", "persistence": "durable"}
    r2 = disp.validate_and_execute("save_learner_record", args2)
    assert r2["status"] == "committed"
    assert r2["record"]["id"] != r1["record"]["id"]
    recs = store.read("u1")
    assert len(recs) == 1
    store.close()


def test_session_reset_clears_ephemeral():
    store = LearnerStore(":memory:")
    store.save(user_id="u1", kind="preference", verbatim_text="session note", normalized_value=None, source_message_id="m", idempotency_key="ks", persistence="session", session_id="s1")
    assert len(store.read("u1", session_id="s1")) == 1
    store.reset_session("u1", "s1")
    assert len(store.read("u1", session_id="s1")) == 0
    store.close()


def test_beat_invalid_rejected():
    from gradus.assistant.selection_resolver import resolve_selection, Ambiguity
    from gradus.assistant.contracts import SelectionRequest
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    req = SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11", "12"), beat_start=__import__("fractions").Fraction(0))  # 0 invalid
    # beat_start 0 should be rejected; use string path via tool dispatcher
    from gradus.assistant.tool_registry import ToolContext, ToolDispatcher
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={})
    disp = ToolDispatcher(ctx)
    res = disp.validate_and_execute("resolve_selection", {"original_phrase": "measures 11 through 12", "measure_labels": ["11", "12"], "beat_start": "nonsense"})
    assert res.get("code") == "invalid_beat"


def test_relative_to_schema_accepted():
    from gradus.assistant.tool_registry import TOOL_SCHEMAS
    assert "relative_to" in TOOL_SCHEMAS["resolve_selection"]["properties"]


def test_evidence_run_scoping():
    from gradus.assistant.analysis_adapter import build_analysis_view
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    from gradus.assistant.contracts import SelectionRequest
    from gradus.assistant.selection_resolver import resolve_selection
    req = SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11", "12"))
    sel = resolve_selection(score, rev.revision, req)
    from gradus.assistant.tool_registry import ToolContext, ToolDispatcher
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={})
    ctx.resolved_selections[sel.selection_handle] = sel
    disp = ToolDispatcher(ctx)
    insp = disp.validate_and_execute("inspect_selection", {"selection_handle": sel.selection_handle})
    run_id = insp["view"]["analysis_run_id"]
    occ_ids = [o["occurrence_id"] for o in insp["view"]["objects"]]
    if occ_ids:
        ev = disp.validate_and_execute("get_object_evidence", {"occurrence_ids": occ_ids, "analysis_run_id": run_id})
        assert ev.get("status") == "ok"
    # stale run id rejected
    stale = disp.validate_and_execute("get_object_evidence", {"occurrence_ids": occ_ids or ["x"], "analysis_run_id": "run_does_not_exist"})
    assert stale.get("status") in ("rejected", "partial")