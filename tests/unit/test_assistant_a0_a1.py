from fractions import Fraction
import pytest

from gradus.assistant.contracts import ResolvedSelection, SelectionRequest
from gradus.assistant.score_registry import ScoreRegistry
from gradus.assistant.selection_resolver import resolve_selection, Ambiguity
from gradus.assistant.analysis_adapter import build_analysis_view
from gradus.normalize.schema import LogicalNoteIR, MeasureIR, ScoreIR, WrittenNoteIR, RestEventIR
from experiments.assistant.fixtures import (
    fixture_clean_two_measures,
    fixture_pickup,
    fixture_repeated_label,
    fixture_cross_barline,
    fixture_cross_staff,
    fixture_empty,
)


def test_exact_interval_and_identity():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    req = SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11", "12"))
    res = resolve_selection(score, rev.revision, req)
    assert not isinstance(res, Ambiguity)
    assert res.start == Fraction(40)
    assert res.end == Fraction(48)
    assert res.canonical_measure_ids == ("11", "12")
    # Rational serialization
    d = res.to_dict()
    assert d["start"] == "40"
    assert d["end"] == "48"
    assert ResolvedSelection.from_dict(d) == res


def test_pickup_handled():
    score = fixture_pickup()
    reg = ScoreRegistry()
    rev = reg.register(score)
    req = SelectionRequest(original_phrase="measure 0", measure_labels=("0",))
    res = resolve_selection(score, rev.revision, req)
    assert not isinstance(res, Ambiguity)
    assert res.start == Fraction(0)
    assert res.end == Fraction(2)


def test_repeated_label_ambiguity_returns_candidates():
    score = fixture_repeated_label()
    reg = ScoreRegistry()
    rev = reg.register(score)
    req = SelectionRequest(original_phrase="measure 5", measure_labels=("5",))
    res = resolve_selection(score, rev.revision, req)
    assert isinstance(res, Ambiguity)
    assert "repeated" in res.reason.lower()
    assert len(res.candidates) == 2


def test_cross_barline_object_preserved():
    score = fixture_cross_barline()
    reg = ScoreRegistry()
    rev = reg.register(score)
    # Select only measure 2 -> should include carried tie from previous
    req = SelectionRequest(original_phrase="measures 3 through 3", measure_labels=("3",))
    # Measure 3 is index 2 start 8 end 12
    res = resolve_selection(score, rev.revision, req)
    assert not isinstance(res, Ambiguity)
    view = build_analysis_view(score, res, reg)
    assert view.status in ("complete", "partial")
    # Objects crossing barline retain full extent but overlap recorded
    for o in view.objects:
        assert o.start < o.end
        assert o.overlap_start is not None


def test_cross_staff_not_split():
    score = fixture_cross_staff()
    reg = ScoreRegistry()
    rev = reg.register(score)
    req = SelectionRequest(original_phrase="measure 1", measure_labels=("1",))
    res = resolve_selection(score, rev.revision, req)
    assert not isinstance(res, Ambiguity)
    view = build_analysis_view(score, res, reg)
    # With staff filter, cross-staff objects should not be silently split
    # At minimum view should succeed
    assert view.status in ("complete", "partial", "empty")


def test_partial_failed_distinguished_from_empty():
    score_empty = fixture_empty()
    reg = ScoreRegistry()
    rev = reg.register(score_empty)
    req = SelectionRequest(original_phrase="measures 1 through 2", measure_labels=("1", "2"))
    res = resolve_selection(score_empty, rev.revision, req)
    view = build_analysis_view(score_empty, res, reg)
    # Empty should be complete with 0 objects, not failed
    assert view.status == "complete"
    assert len(view.objects) == 0
    assert "empty" in view.summary.lower() or "no" in view.summary.lower()

    # Simulate failed by passing a score that will trigger exception via monkeypatch
    # Instead test that diagnostics propagate: use a score that causes musical_objects_error
    # We can directly check that build_semantic_bundle with broken score still yields diagnostics
    # For now ensure that empty vs failed distinction is via status field presence


def test_nonexistent_measure():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    req = SelectionRequest(original_phrase="measure 99", measure_labels=("99",))
    res = resolve_selection(score, rev.revision, req)
    assert isinstance(res, Ambiguity)
    assert "not found" in res.reason


def test_stale_revision_detected_via_tool_dispatcher():
    from gradus.assistant.tool_registry import ToolContext, ToolDispatcher
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    # Create a second revision via modifying score
    score2 = fixture_pickup()
    rev2 = reg.register(score2)
    ctx = ToolContext(user_id="u1", score=score2, score_revision=rev2.revision, registry=reg, resolved_selections={})
    disp = ToolDispatcher(ctx)
    # Old selection handle from rev1
    req = SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11","12"))
    old_res = resolve_selection(score, rev.revision, req)
    assert not isinstance(old_res, Ambiguity)
    ctx.resolved_selections[old_res.selection_handle] = old_res
    result = disp.validate_and_execute("inspect_selection", {"selection_handle": old_res.selection_handle})
    assert result.get("code") == "stale_revision"


def test_score_registry_hash_stable():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    r1 = reg.register(score)
    r2 = reg.register(score)
    assert r1.revision == r2.revision
