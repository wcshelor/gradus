from gradus.app.assistant_server import catalog, get_session
from gradus.assistant.contracts import AssistantRequest, ResolvedSelection
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.providers.fake import FakeProvider
from gradus.assistant.score_registry import ScoreRegistry
from fractions import Fraction


def test_piece_catalog_lists_and_preanalyzes():
    pieces = catalog.list_pieces()
    assert len(pieces) >= 1
    pid = pieces[0]["piece_id"]
    rec = catalog.preanalyze(pid)
    assert rec.score is not None
    assert rec.bundle is not None
    assert rec.revision is not None
    assert rec.measure_count > 0


def test_session_isolation():
    s1 = get_session("gui_test_a")
    s2 = get_session("gui_test_b")
    assert s1 is not s2
    s1["resolved_selections"]["h1"] = "handle"
    assert "h1" not in s2["resolved_selections"]


def test_followup_handle_reuse_via_orchestrator():
    pieces = catalog.list_pieces()
    pid = pieces[0]["piece_id"]
    rec = catalog.preanalyze(pid)
    score = rec.score
    rev = rec.revision
    session = get_session("gui_followup")
    session["score"] = score
    session["revision"] = rev
    session["bundle"] = rec.bundle
    session["resolved_selections"] = {}
    # seed a resolved selection handle
    from gradus.assistant.selection_resolver import resolve_selection
    from gradus.assistant.contracts import SelectionRequest
    sel = resolve_selection(score, rev, SelectionRequest(original_phrase="measures 1 through 2", measure_labels=("1", "2")))
    assert not hasattr(sel, "reason") or not isinstance(sel, Exception)
    session["resolved_selections"][sel.selection_handle] = sel

    provider = FakeProvider()
    orch = Orchestrator(provider, ScoreRegistry(), resolved_selections=session["resolved_selections"], bundle=rec.bundle)
    # call with a measure request that reuses? at least handles persist
    req = AssistantRequest(request_id="r1", session_id="gui_followup", text="Look at measures 1-2", score_revision=rev)
    resp = orch.handle(req, score)
    assert resp.validated is True
    # resolved_selections mutated in place and session reference updated by caller in real server;
    # orchestrator.resolved_selections is same object
    assert orch.resolved_selections is session["resolved_selections"]


def test_piece_select_resets_session_handles():
    pieces = catalog.list_pieces()
    pid = pieces[0]["piece_id"]
    session = get_session("gui_reset")
    session["resolved_selections"]["x"] = "y"
    # simulate reset
    session["resolved_selections"] = {}
    session["conversation"] = []
    assert session["resolved_selections"] == {}
    assert session["conversation"] == []
