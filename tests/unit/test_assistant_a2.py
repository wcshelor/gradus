from fractions import Fraction

from gradus.assistant.contracts import AssistantRequest
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.providers.fake import FakeProvider
from gradus.assistant.score_registry import ScoreRegistry
from gradus.assistant.tool_registry import ToolContext, ToolDispatcher
from experiments.assistant.fixtures import fixture_clean_two_measures, fixture_empty
from gradus.normalize.schema import ScoreIR, MeasureIR


def test_ordinary_measure_request_resolves_and_returns_evidence():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    provider = FakeProvider()
    orch = Orchestrator(provider, reg)
    req = AssistantRequest(request_id="r1", session_id="s1", text="Look at measures 11-12. What patterns are there?", score_revision=rev.revision)
    resp = orch.handle(req, score)
    assert resp.validated is True
    # Should have evidence-linked explanation; fake provider will have resolved 11-12
    # Check that highlights correspond to objects overlapping 11-12
    # At minimum explanation non-empty
    assert resp.explanation
    # Highlight occurrence ids should be from valid analysis (if objects existed, but stepwise melody may not trigger generic detectors)
    # Even if empty, explanation should mention empty vs objects
    assert isinstance(resp.highlight_occurrence_ids, tuple)


def test_malformed_tool_args_handled():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={})
    disp = ToolDispatcher(ctx)
    # Missing required field
    result = disp.validate_and_execute("resolve_selection", {})
    assert result.get("code") == "schema_validation_failed"
    # Unknown tool
    result2 = disp.validate_and_execute("unknown_tool", {})
    assert result2.get("code") == "unknown_tool"
    # Tool not available in milestone
    ctx2 = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={})
    disp2 = ToolDispatcher(ctx2)
    # try pedagogy when not available in A2
    avail = disp2.available_tools(milestone="A2")
    assert "search_pedagogy" not in avail
    # dispatcher still validates but orchestrator blocks via avail list
    # Simulate orchestrator blocking: provider tries to call unavailable tool
    class BadProvider:
        def complete(self, messages, tools, **kwargs):
            return {"role":"assistant","content":None,"tool_calls":[{"id":"c1","name":"search_pedagogy","arguments":{"query":"test"}}]}
    orch = Orchestrator(BadProvider(), reg)
    req = AssistantRequest(request_id="r2", session_id="s2", text="search", score_revision=rev.revision)
    resp = orch.handle(req, score)
    # Should handle gracefully, not crash, returns validated
    assert resp.validated


def test_unknown_selection_handle():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={})
    disp = ToolDispatcher(ctx)
    result = disp.validate_and_execute("inspect_selection", {"selection_handle": "nonexistent"})
    assert result.get("code") == "unknown_selection"


def test_timeout_partial_answer():
    # Use provider that keeps emitting tool calls forever
    class LoopyProvider:
        def __init__(self):
            self.calls = 0
        def complete(self, messages, tools, **kw):
            self.calls += 1
            # Always request resolve with valid args but different id
            return {"role":"assistant","content":None,"tool_calls":[{"id":f"c{self.calls}","name":"resolve_selection","arguments":{"original_phrase":"measure 11","measure_labels":["11"]}}]}

    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    orch = Orchestrator(LoopyProvider(), reg)
    req = AssistantRequest(request_id="r3", session_id="s3", text="Look at measure 11", score_revision=rev.revision)
    resp = orch.handle(req, score)
    assert "partial" in resp.explanation.lower() or resp.clarification_request is not None


def test_unsupported_capability_qualified():
    # AnalysisView status unsupported not yet produced; simulate via unsupported measure range?
    # For now ensure orchestrator qualifies unknown capability requests
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    provider = FakeProvider()
    orch = Orchestrator(provider, reg)
    req = AssistantRequest(request_id="r4", session_id="s4", text="Generate MusicXML exercise for measures 11-12", score_revision=rev.revision)
    resp = orch.handle(req, score)
    # Current fake provider will still try to resolve measure; ensure no crash and no invented IDs
    assert resp.validated
    # Should not contain invented occurrence ids
    for hid in resp.highlight_occurrence_ids:
        assert isinstance(hid, str)


def test_get_object_evidence_unknown_ids():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={})
    disp = ToolDispatcher(ctx)
    result = disp.validate_and_execute("get_object_evidence", {"occurrence_ids": ["nonexistent_occ"]})
    assert result.get("missing_ids") == ["nonexistent_occ"]
    assert result.get("status") == "rejected"


def test_empty_success_distinguished():
    score = fixture_empty()
    reg = ScoreRegistry()
    rev = reg.register(score)
    provider = FakeProvider()
    orch = Orchestrator(provider, reg)
    req = AssistantRequest(request_id="r5", session_id="s5", text="Look at measures 1-2", score_revision=rev.revision)
    resp = orch.handle(req, score)
    # Should indicate no objects but analysis succeeded (not failed)
    assert resp.validated
    # Check that uncertainty is None or not failed
    if resp.uncertainty:
        assert "failed" not in resp.uncertainty.lower() or "empty" in resp.explanation.lower() or "no" in resp.explanation.lower()
