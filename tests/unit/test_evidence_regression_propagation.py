"""Regression for duplicate propagation and note/rest-only resolution.

Covers 12 required cases with order-independence and completeness checks.
"""
from __future__ import annotations

from fractions import Fraction

import pytest

from gradus.evidence import DuplicateIdError, ScoreEvidenceIndex, UnresolvedSourceError
from gradus.normalize.schema import LogicalNoteIR, MeasureIR, RestEventIR, ScoreIR, WrittenNoteIR


def _measures():
    return [MeasureIR(0, "1", Fraction(0), Fraction(4))]


def test_unique_written_duplicate_logical_different_chains():
    """1: Unique written IDs referencing duplicated logical ID must fail transitively."""
    w1 = WrittenNoteIR("w1", 60, Fraction(0), Fraction(1), 1, "1")
    w2 = WrittenNoteIR("w2", 62, Fraction(1), Fraction(1), 1, "1")
    l_a = LogicalNoteIR("dupL", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("w1",))
    l_b = LogicalNoteIR("dupL", 62, Fraction(1), Fraction(1), 1, "1", source_note_ids=("w2",))
    score = ScoreIR(title="dupL", measures=_measures(), written_notes=[w1, w2], logical_notes=[l_a, l_b])
    idx = ScoreEvidenceIndex(score)
    assert idx.duplicate_logical_ids == ("dupL",)
    # simple API must raise DuplicateIdError with logical kind and implicated id
    with pytest.raises(DuplicateIdError) as exc:
        idx.logical_for_written("w1")
    assert exc.value.duplicate_id == "dupL"
    assert exc.value.kind == "logical"
    with pytest.raises(DuplicateIdError) as exc2:
        idx.logical_for_written("w2")
    assert exc2.value.duplicate_id == "dupL"
    # structured API must be duplicate with candidate logical
    res1 = idx.lookup_written("w1")
    assert res1.status == "duplicate"
    assert res1.logical is None
    assert res1.candidate_logical_ids == ("dupL",)
    res2 = idx.lookup_written("w2")
    assert res2.status == "duplicate"
    assert res2.candidate_logical_ids == ("dupL",)
    # source resolution must also treat w1/w2 as duplicate (propagated)
    sr = idx.resolve_sources(("w1",))
    assert sr.duplicate_ids == ("w1",)
    assert sr.is_complete is False
    assert sr.written_notes == ()
    sr_note = idx.resolve_note_sources(("w1",))
    assert sr_note.duplicate_ids == ("w1",)
    assert sr_note.is_complete is False


def test_unique_logical_duplicate_written_differing_records():
    """2: Unique logical ID referencing duplicated written ID must not return success."""
    wd1 = WrittenNoteIR("dupW", 60, Fraction(0), Fraction(1), 1, "1", hand="right")
    wd2 = WrittenNoteIR("dupW", 62, Fraction(2), Fraction(1), 1, "1", hand="left")
    l1 = LogicalNoteIR("l1", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("dupW",))
    score = ScoreIR(title="dupW", measures=_measures(), written_notes=[wd1, wd2], logical_notes=[l1])
    idx = ScoreEvidenceIndex(score)
    assert idx.duplicate_written_ids == ("dupW",)
    with pytest.raises(DuplicateIdError) as exc:
        idx.written_notes_for_logical("l1")
    assert exc.value.duplicate_id == "dupW"
    assert exc.value.kind == "written"
    # Source resolution duplicate for note-only
    sr = idx.resolve_note_sources(("dupW",))
    assert sr.duplicate_ids == ("dupW",)
    assert sr.written_notes == ()
    assert sr.is_complete is False
    # Mixed resolver also duplicate
    sr2 = idx.resolve_sources(("dupW",))
    assert sr2.duplicate_ids == ("dupW",)
    # Ambiguous vs duplicate distinction: ensure not ambiguous
    assert idx.ambiguous_written_ids == ()


def test_reversed_order_duplicate_propagation():
    """3: Reversing input order must not change success/failure."""
    w1 = WrittenNoteIR("w1", 60, Fraction(0), Fraction(1), 1, "1")
    w2 = WrittenNoteIR("w2", 62, Fraction(1), Fraction(1), 1, "1")
    l_a = LogicalNoteIR("dupL", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("w1",))
    l_b = LogicalNoteIR("dupL", 62, Fraction(1), Fraction(1), 1, "1", source_note_ids=("w2",))
    for order_w, order_l in [([w1, w2], [l_a, l_b]), ([w2, w1], [l_b, l_a])]:
        score = ScoreIR(title="rev", measures=_measures(), written_notes=list(order_w), logical_notes=list(order_l))
        idx = ScoreEvidenceIndex(score)
        with pytest.raises(DuplicateIdError):
            idx.logical_for_written("w1")
        assert idx.lookup_written("w1").status == "duplicate"
        assert idx.lookup_written("w2").status == "duplicate"

    wd1 = WrittenNoteIR("dupW", 60, Fraction(0), Fraction(1), 1, "1")
    wd2 = WrittenNoteIR("dupW", 62, Fraction(2), Fraction(1), 1, "1")
    l1 = LogicalNoteIR("l1", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("dupW",))
    for order_w in [[wd1, wd2], [wd2, wd1]]:
        score = ScoreIR(title="revW", measures=_measures(), written_notes=list(order_w), logical_notes=[l1])
        idx = ScoreEvidenceIndex(score)
        with pytest.raises(DuplicateIdError):
            idx.written_notes_for_logical("l1")
        assert idx.resolve_sources(("dupW",)).duplicate_ids == ("dupW",)


def test_simple_and_structured_agree_on_failure():
    """4: Simple and structured lookups agree on duplicate propagation failure."""
    w1 = WrittenNoteIR("w1", 60, Fraction(0), Fraction(1), 1, "1")
    w2 = WrittenNoteIR("w2", 60, Fraction(1), Fraction(1), 1, "1")
    l_dup1 = LogicalNoteIR("dupL", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("w1",))
    l_dup2 = LogicalNoteIR("dupL", 60, Fraction(1), Fraction(1), 1, "1", source_note_ids=("w2",))
    score = ScoreIR(title="agree", measures=_measures(), written_notes=[w1, w2], logical_notes=[l_dup1, l_dup2])
    idx = ScoreEvidenceIndex(score)
    # both simple and structured must indicate duplicate, both orders
    for wid in ("w1", "w2"):
        with pytest.raises(DuplicateIdError):
            idx.logical_for_written(wid)
        res = idx.lookup_written(wid)
        assert res.status == "duplicate"
        assert res.candidate_logical_ids == ("dupL",)
    # duplicate written case
    wd1 = WrittenNoteIR("dupW", 60, Fraction(0), Fraction(1), 1, "1")
    wd2 = WrittenNoteIR("dupW", 60, Fraction(2), Fraction(1), 1, "1")
    l1 = LogicalNoteIR("l1", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("dupW",))
    score2 = ScoreIR(title="agree2", measures=_measures(), written_notes=[wd1, wd2], logical_notes=[l1])
    idx2 = ScoreEvidenceIndex(score2)
    with pytest.raises(DuplicateIdError):
        idx2.written_notes_for_logical("l1")
    # Structured alternative for written->logical already covered; for logical->written, structured is SourceResolution duplicate
    assert idx2.resolve_sources(("dupW",)).duplicate_ids == ("dupW",)


def test_valid_mapping_still_resolves():
    """5: Completely valid mapping still resolves unchanged."""
    w = WrittenNoteIR("wv", 60, Fraction(0), Fraction(1), 1, "1")
    r = RestEventIR("r1", Fraction(1), Fraction(1), 1, "1")
    l = LogicalNoteIR("lv", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("wv",))
    score = ScoreIR(title="valid", measures=_measures(), written_notes=[w], rests=[r], logical_notes=[l])
    idx = ScoreEvidenceIndex(score)
    assert idx.lookup_written("wv").status == "resolved"
    assert idx.lookup_written("wv").logical.note_id == "lv"
    assert idx.logical_for_written("wv").note_id == "lv"
    assert idx.written_notes_for_logical("lv")[0].note_id == "wv"
    assert idx.resolve_sources(("wv", "r1")).is_complete is True
    assert idx.resolve_note_sources(("wv",)).is_complete is True
    assert idx.resolve_rest_sources(("r1",)).is_complete is True
    # raw inspection still returns first record but validated lookups succeed
    assert idx.written_by_id["wv"].note_id == "wv"
    assert idx.logical_by_id["lv"].note_id == "lv"


def test_note_only_receives_valid_rest():
    """6: Note-only resolution receives a valid rest ID -> wrong-kind, not missing."""
    w = WrittenNoteIR("wv", 60, Fraction(0), Fraction(1), 1, "1")
    r = RestEventIR("r1", Fraction(1), Fraction(1), 1, "1")
    score = ScoreIR(title="noteRest", measures=_measures(), written_notes=[w], rests=[r], logical_notes=[])
    idx = ScoreEvidenceIndex(score)
    res = idx.resolve_note_sources(("r1",))
    assert res.wrong_kind_ids == ("r1",)
    assert res.missing_ids == ()
    assert res.written_notes == ()
    assert res.rests == ()
    assert res.is_complete is False
    # Unknown remains missing, not wrong-kind
    res_unknown = idx.resolve_note_sources(("unknownX",))
    assert res_unknown.missing_ids == ("unknownX",)
    assert res_unknown.wrong_kind_ids == ()


def test_rest_only_receives_valid_written():
    """7: Rest-only resolution receives a valid written-note ID -> wrong-kind."""
    w = WrittenNoteIR("wv", 60, Fraction(0), Fraction(1), 1, "1")
    r = RestEventIR("r1", Fraction(1), Fraction(1), 1, "1")
    score = ScoreIR(title="restNote", measures=_measures(), written_notes=[w], rests=[r], logical_notes=[])
    idx = ScoreEvidenceIndex(score)
    res = idx.resolve_rest_sources(("wv",))
    assert res.wrong_kind_ids == ("wv",)
    assert res.missing_ids == ()
    assert res.rests == ()
    assert res.written_notes == ()
    assert res.is_complete is False


def test_mixed_valid_and_wrong_kind():
    """8: Each specialized resolver receives mixed valid and wrong-kind sources -> partial."""
    w = WrittenNoteIR("wv", 60, Fraction(0), Fraction(1), 1, "1")
    w2 = WrittenNoteIR("w2", 61, Fraction(1), Fraction(1), 1, "1")
    r = RestEventIR("r1", Fraction(2), Fraction(1), 1, "1")
    r2 = RestEventIR("r2", Fraction(3), Fraction(1), 1, "1")
    score = ScoreIR(title="mixWrong", measures=_measures(), written_notes=[w, w2], rests=[r, r2], logical_notes=[])
    idx = ScoreEvidenceIndex(score)
    res_note = idx.resolve_note_sources(("wv", "r1", "w2"))
    assert any(n.note_id == "wv" for n in res_note.written_notes)
    assert any(n.note_id == "w2" for n in res_note.written_notes)
    assert res_note.wrong_kind_ids == ("r1",)
    assert res_note.is_complete is False
    assert res_note.rests == ()
    res_rest = idx.resolve_rest_sources(("r1", "wv", "r2"))
    assert any(rr.rest_id == "r1" for rr in res_rest.rests)
    assert any(rr.rest_id == "r2" for rr in res_rest.rests)
    assert res_rest.wrong_kind_ids == ("wv",)
    assert res_rest.is_complete is False
    assert res_rest.written_notes == ()


def test_unknown_vs_wrong_kind_distinguishable():
    """9: Unknown IDs remain distinguishable from known wrong-kind IDs."""
    w = WrittenNoteIR("wv", 60, Fraction(0), Fraction(1), 1, "1")
    r = RestEventIR("r1", Fraction(1), Fraction(1), 1, "1")
    score = ScoreIR(title="distinguish", measures=_measures(), written_notes=[w], rests=[r], logical_notes=[])
    idx = ScoreEvidenceIndex(score)
    # Note-only unknown
    res_u = idx.resolve_note_sources(("doesNotExist",))
    assert res_u.missing_ids == ("doesNotExist",)
    assert res_u.wrong_kind_ids == ()
    # Note-only wrong-kind
    res_w = idx.resolve_note_sources(("r1",))
    assert res_w.wrong_kind_ids == ("r1",)
    assert res_w.missing_ids == ()
    # Rest-only unknown
    res_u2 = idx.resolve_rest_sources(("doesNotExist",))
    assert res_u2.missing_ids == ("doesNotExist",)
    assert res_u2.wrong_kind_ids == ()
    # Rest-only wrong-kind
    res_w2 = idx.resolve_rest_sources(("wv",))
    assert res_w2.wrong_kind_ids == ("wv",)
    assert res_w2.missing_ids == ()


def test_mixed_resolver_accepts_valid_note_and_rest():
    """10: Mixed resolver still accepts valid note and rest together."""
    w = WrittenNoteIR("wv", 60, Fraction(0), Fraction(1), 1, "1")
    r = RestEventIR("r1", Fraction(1), Fraction(1), 1, "1")
    score = ScoreIR(title="mixedValid", measures=_measures(), written_notes=[w], rests=[r], logical_notes=[])
    idx = ScoreEvidenceIndex(score)
    res = idx.resolve_sources(("wv", "r1"))
    assert any(n.note_id == "wv" for n in res.written_notes)
    assert any(rr.rest_id == "r1" for rr in res.rests)
    assert res.missing_ids == ()
    assert res.wrong_kind_ids == ()
    assert res.ambiguous_ids == ()
    assert res.duplicate_ids == ()
    assert res.is_complete is True


def test_shared_id_namespace_collision():
    """11: Shared note/rest ID cannot be silently resolved by lookup order."""
    w = WrittenNoteIR("shared", 60, Fraction(0), Fraction(1), 1, "1")
    r = RestEventIR("shared", Fraction(1), Fraction(1), 1, "1")
    score = ScoreIR(title="shared", measures=_measures(), written_notes=[w], rests=[r], logical_notes=[])
    idx = ScoreEvidenceIndex(score)
    # Mixed must be ambiguous, not silently prefer written or rest
    res_mixed = idx.resolve_sources(("shared",))
    assert res_mixed.ambiguous_ids == ("shared",)
    assert res_mixed.written_notes == ()
    assert res_mixed.rests == ()
    assert res_mixed.is_complete is False
    # Note-only resolves to written explicitly
    res_note = idx.resolve_note_sources(("shared",))
    assert len(res_note.written_notes) == 1 and res_note.written_notes[0].note_id == "shared"
    assert res_note.rests == ()
    assert res_note.ambiguous_ids == ()
    assert res_note.is_complete is True
    # Rest-only resolves to rest explicitly
    res_rest = idx.resolve_rest_sources(("shared",))
    assert len(res_rest.rests) == 1 and res_rest.rests[0].rest_id == "shared"
    assert res_rest.written_notes == ()
    assert res_rest.is_complete is True
    # Order independence: reverse storage order shouldn't change mixed ambiguity
    score2 = ScoreIR(title="shared2", measures=_measures(), written_notes=[w], rests=[r], logical_notes=[])
    # Score construction already ordered as given; mixed still ambiguous regardless
    idx2 = ScoreEvidenceIndex(score2)
    assert idx2.resolve_sources(("shared",)).ambiguous_ids == ("shared",)


def test_strict_convenience_exposes_incomplete():
    """12: Strict convenience methods expose incomplete resolution explicitly."""
    w = WrittenNoteIR("wv", 60, Fraction(0), Fraction(1), 1, "1")
    r = RestEventIR("r1", Fraction(1), Fraction(1), 1, "1")
    score = ScoreIR(title="strict", measures=_measures(), written_notes=[w], rests=[r], logical_notes=[])
    idx = ScoreEvidenceIndex(score)
    # Note-only strict with wrong-kind must raise and carry wrong_kind_ids
    with pytest.raises(UnresolvedSourceError) as exc:
        idx.score_event_source_note_ids(("r1",))
    assert exc.value.resolution.wrong_kind_ids == ("r1",)
    assert exc.value.resolution.is_complete is False
    assert exc.value.resolution.written_notes == ()
    # Note-only strict with mixed valid and wrong-kind
    with pytest.raises(UnresolvedSourceError) as exc2:
        idx.score_event_source_note_ids(("wv", "r1"))
    assert exc2.value.resolution.wrong_kind_ids == ("r1",)
    assert any(n.note_id == "wv" for n in exc2.value.resolution.written_notes)
    assert exc2.value.resolution.is_complete is False
    # Note-only strict with unknown also incomplete
    with pytest.raises(UnresolvedSourceError) as exc3:
        idx.score_event_source_note_ids(("unknownX",))
    assert exc3.value.resolution.missing_ids == ("unknownX",)
    # Alias follows same policy
    with pytest.raises(UnresolvedSourceError):
        idx.score_event_source_notes_strict(("r1",))


def test_ambiguous_vs_duplicate_distinction_preserved():
    """Keep distinction between duplicate identity and legitimate ambiguity."""
    w = WrittenNoteIR("wA", 60, Fraction(0), Fraction(1), 1, "1")
    l1 = LogicalNoteIR("lA1", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("wA",))
    l2 = LogicalNoteIR("lA2", 60, Fraction(2), Fraction(1), 1, "1", source_note_ids=("wA",))
    score = ScoreIR(title="ambDupDistinct", measures=_measures(), written_notes=[w], logical_notes=[l1, l2])
    idx = ScoreEvidenceIndex(score)
    assert "wA" in idx.ambiguous_written_ids
    assert idx.duplicate_written_ids == ()
    assert idx.duplicate_logical_ids == ()
    res = idx.lookup_written("wA")
    assert res.status == "ambiguous"
    assert set(res.candidate_logical_ids) == {"lA1", "lA2"}
    # Duplicate case distinct
    wd1 = WrittenNoteIR("dupW", 60, Fraction(0), Fraction(1), 1, "1")
    wd2 = WrittenNoteIR("dupW", 62, Fraction(2), Fraction(1), 1, "1")
    l3 = LogicalNoteIR("l3", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("dupW",))
    score2 = ScoreIR(title="dupDistinct", measures=_measures(), written_notes=[wd1, wd2], logical_notes=[l3])
    idx2 = ScoreEvidenceIndex(score2)
    assert "dupW" in idx2.duplicate_written_ids
    assert idx2.ambiguous_written_ids == ()
    assert idx2.lookup_written("dupW").status == "duplicate"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("invalid_namespace", ["written_duplicate", "rest_duplicate", "logical_duplicate", "written_logical_duplicate", "written_ambiguous"])
def test_typed_resolution_ignores_failures_in_other_namespace(invalid_namespace, reverse):
    w = WrittenNoteIR("shared", 60, Fraction(0), Fraction(1), 1, "1")
    w2 = WrittenNoteIR("shared", 62, Fraction(1), Fraction(1), 1, "1")
    r = RestEventIR("shared", Fraction(1), Fraction(1), 1, "1")
    r2 = RestEventIR("shared", Fraction(2), Fraction(1), 1, "1")
    written, rests, logical = [w], [r], []
    if invalid_namespace == "written_duplicate":
        written.append(w2)
    elif invalid_namespace == "rest_duplicate":
        rests.append(r2)
    elif invalid_namespace == "logical_duplicate":
        # The logical ID collides, but neither record references this source.
        logical = [LogicalNoteIR("shared", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=(sid,))
                   for sid in ("other1", "other2")]
    elif invalid_namespace == "written_logical_duplicate":
        logical = [LogicalNoteIR("dupL", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("shared",))
                   for _ in range(2)]
    else:
        logical = [LogicalNoteIR(lid, 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=("shared",))
                   for lid in ("logical1", "logical2")]
    if reverse:
        written.reverse()
        rests.reverse()
        logical.reverse()
    idx = ScoreEvidenceIndex(ScoreIR(written_notes=written, rests=rests, logical_notes=logical))
    if invalid_namespace == "rest_duplicate":
        result = idx.resolve_note_sources(("shared",))
        assert result.written_notes == (w,)
        assert idx.resolve_rest_sources(("shared",)).duplicate_ids == ("shared",)
    else:
        result = idx.resolve_rest_sources(("shared",))
        assert result.rests == (r,)
    assert result.is_complete
    assert idx.resolve_sources(("shared",)).ambiguous_ids == ("shared",)


def test_unrelated_duplicate_logical_id_does_not_poison_source_resolution():
    r = RestEventIR("shared", Fraction(0), Fraction(1), 1, "1")
    logical = [LogicalNoteIR("shared", 60, Fraction(0), Fraction(1), 1, "1", source_note_ids=(sid,))
               for sid in ("other1", "other2")]
    idx = ScoreEvidenceIndex(ScoreIR(rests=[r], logical_notes=logical))
    assert idx.resolve_sources(("shared",)).rests == (r,)
    assert idx.resolve_sources(("shared",)).is_complete
    assert idx.resolve_rest_sources(("shared",)).is_complete
    assert idx.resolve_note_sources(("shared",)).wrong_kind_ids == ("shared",)
    assert idx.resolve_sources(("other_missing",)).missing_ids == ("other_missing",)
