from fractions import Fraction

from gradus.learner_context.difficulty_store import DifficultyStore
from gradus.assistant.kind_parser import normalize_kind_phrase, contains_difficulty_intent, extract_kind_candidate
from gradus.assistant.contracts import AssistantRequest
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.providers.fake import FakeProvider
from gradus.assistant.score_registry import ScoreRegistry
from experiments.assistant.fixtures import fixture_clean_two_measures, fixture_repeated_label, fixture_empty
from gradus.assistant.tool_registry import ToolContext, ToolDispatcher


def test_spot_level_flag_success():
    store = DifficultyStore(":memory:")
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    # Need resolved selection
    from gradus.assistant.selection_resolver import resolve_selection
    from gradus.assistant.contracts import SelectionRequest
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11","12")))
    assert not isinstance(sel, str)
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={sel.selection_handle: sel}, difficulty_store=store, difficulty_authorized=True, request_id="req_flag")
    disp = ToolDispatcher(ctx)
    res = disp.validate_and_execute("flag_difficulty", {"selection_handle": sel.selection_handle, "verbatim_text": "mark as difficult"})
    assert res["status"] == "committed"
    anns = disp.validate_and_execute("read_difficulties", {})
    assert len(anns["annotations"]) == 1
    # retry with same request id => duplicate
    ctx2 = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={sel.selection_handle: sel}, difficulty_store=store, difficulty_authorized=True, request_id="req_flag")
    disp2 = ToolDispatcher(ctx2)
    res2 = disp2.validate_and_execute("flag_difficulty", {"selection_handle": sel.selection_handle, "verbatim_text": "mark as difficult"})
    anns2 = disp2.validate_and_execute("read_difficulties", {})
    assert len(anns2["annotations"]) == 1


def test_ambiguous_measure_not_flagged():
    score = fixture_repeated_label()
    reg = ScoreRegistry()
    rev = reg.register(score)
    from gradus.assistant.selection_resolver import resolve_selection, Ambiguity
    from gradus.assistant.contracts import SelectionRequest
    res = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measure 5", measure_labels=("5",)))
    assert isinstance(res, Ambiguity)
    # No flag should be attempted without resolved handle


def test_cross_user_not_leak():
    store = DifficultyStore(":memory:")
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    from gradus.assistant.selection_resolver import resolve_selection
    from gradus.assistant.contracts import SelectionRequest
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11","12")))
    ctx = ToolContext(user_id="alice", score=score, score_revision=rev.revision, registry=reg, resolved_selections={sel.selection_handle: sel}, difficulty_store=store, difficulty_authorized=True)
    disp = ToolDispatcher(ctx)
    disp.validate_and_execute("flag_difficulty", {"selection_handle": sel.selection_handle, "verbatim_text": "hard spot", "idempotency_key": "k_alice"})
    # bob reads
    ctx2 = ToolContext(user_id="bob", score=score, score_revision=rev.revision, registry=reg, resolved_selections={sel.selection_handle: sel}, difficulty_store=store, difficulty_authorized=True)
    disp2 = ToolDispatcher(ctx2)
    anns = disp2.validate_and_execute("read_difficulties", {})
    assert anns["annotations"] == []
    # bob cannot delete alice's
    alice_anns = store.read("alice")
    del_res = disp2.validate_and_execute("delete_difficulty", {"annotation_id": alice_anns[0]["id"]})
    assert del_res["code"] == "unknown_annotation"


def test_stale_occurrence_blocked():
    store = DifficultyStore(":memory:")
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    from gradus.assistant.selection_resolver import resolve_selection
    from gradus.assistant.contracts import SelectionRequest
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11","12")))
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={sel.selection_handle: sel}, difficulty_store=store, difficulty_authorized=True)
    disp = ToolDispatcher(ctx)
    res = disp.validate_and_execute("flag_difficulty", {"selection_handle": sel.selection_handle, "verbatim_text": "flag as leap", "normalized_kind": "leap_to_chord", "target_occurrence_id": "nonexistent_occ", "idempotency_key": "k_bad"})
    assert res["code"] == "unknown_occurrence"


def test_kind_parser_and_unknown():
    k, caveat = normalize_kind_phrase("hand shift")
    assert k == "hand_shift" and caveat is None
    k2, caveat2 = normalize_kind_phrase("hand_shift")
    assert k2 == "hand_shift"
    k3, caveat3 = normalize_kind_phrase("unicorn technique")
    assert k3 is None and "unknown" in caveat3
    # deprecated physical blocked
    k4, caveat4 = normalize_kind_phrase("thumb under")
    assert k4 is None and "blocked" in caveat4


def test_component_level_flag_with_valid_occurrence():
    store = DifficultyStore(":memory:")
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    from gradus.assistant.selection_resolver import resolve_selection
    from gradus.assistant.contracts import SelectionRequest
    from gradus.assistant.analysis_adapter import build_analysis_view
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11","12")))
    view = build_analysis_view(score, sel, reg)
    # pick a real occurrence
    if not view.objects:
        # Use generic still can flag with occurrence None
        occ = None
    else:
        occ = view.objects[0].occurrence_id
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={sel.selection_handle: sel}, difficulty_store=store, difficulty_authorized=True)
    disp = ToolDispatcher(ctx)
    args = {"selection_handle": sel.selection_handle, "verbatim_text": "flag the leap as leap_to_chord", "normalized_kind": "leap_to_chord", "idempotency_key": "k_comp"}
    if occ:
        args["target_occurrence_id"] = occ
    res = disp.validate_and_execute("flag_difficulty", args)
    # leap_to_chord is allowed
    assert res["status"] == "committed"
    assert res["annotation"]["normalized_kind"] == "leap_to_chord"


def test_orchestrator_end_to_end_mark_and_flag_kind():
    # Use FakeProvider with difficulty intents
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    diff_store = DifficultyStore(":memory:")
    orch = Orchestrator(FakeProvider(), reg, difficulty_store=diff_store)
    # Need to pass both learner_store? Orchestrator difficulty_store alone is B1 milestone, but we need selection + flag
    # Fake provider will do resolve -> inspect -> flag; use an allowed kind leap
    req = AssistantRequest(request_id="r1", session_id="s1", text="Mark measures 11-12 as difficult, it's a leap to chord", score_revision=rev.revision)
    resp = orch.handle(req, score)
    assert any(r.kind == "flag_difficulty" for r in resp.mutation_receipts) or any("flagged" in r.detail for r in resp.mutation_receipts)
    # Check stored
    anns = diff_store.read("synthetic_user")
    assert len(anns) >= 1
    assert anns[0]["normalized_kind"] == "leap_to_chord"


def test_casual_hard_not_auto_flagged():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    diff_store = DifficultyStore(":memory:")
    orch = Orchestrator(FakeProvider(), reg, difficulty_store=diff_store)
    req = AssistantRequest(request_id="r2", session_id="s1", text="This passage is hard, not much to say", score_revision=rev.revision)
    resp = orch.handle(req, score)
    # Casual without explicit mark/flag should not flag
    assert not any(r.kind == "flag_difficulty" for r in resp.mutation_receipts)
    assert len(diff_store.read("synthetic_user")) == 0


def test_unknown_kind_qualified():
    store = DifficultyStore(":memory:")
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    from gradus.assistant.selection_resolver import resolve_selection
    from gradus.assistant.contracts import SelectionRequest
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11","12")))
    ctx = ToolContext(user_id="u1", score=score, score_revision=rev.revision, registry=reg, resolved_selections={sel.selection_handle: sel}, difficulty_store=store, difficulty_authorized=True)
    disp = ToolDispatcher(ctx)
    # Try unknown kind -> should error unknown_kind
    res = disp.validate_and_execute("flag_difficulty", {"selection_handle": sel.selection_handle, "verbatim_text": "flag as unicorn", "normalized_kind": "unicorn_kind", "idempotency_key": "k_unknown"})
    assert res["code"] == "unknown_kind"
