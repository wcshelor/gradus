from gradus.pedagogy.hotspot_grouping import group_hotspot_intervals


def _hs(start, end, hid=None):
    return {"hotspot_id": hid or f"hs-{start}-{end}", "measure_start": start, "measure_end": end, "measure_numbers": [str(n) for n in range(start, end+1)], "score_value": 0.5}


def test_isolated_hotspots_remain_separate():
    hs = [_hs(1,1), _hs(5,5), _hs(10,10)]
    out = group_hotspot_intervals(hs, max_gap_measures=1, max_span_measures=6)
    assert len(out) == 3
    assert all(g.get("grouped") is False for g in out)


def test_close_hotspots_merge():
    hs = [_hs(1,2), _hs(3,4)]
    out = group_hotspot_intervals(hs, max_gap_measures=1, max_span_measures=6)
    assert len(out) == 1
    assert out[0]["measure_start"] == 1
    assert out[0]["measure_end"] == 4
    assert out[0]["grouped"] is True
    assert len(out[0]["constituent_hotspot_ids"]) == 2


def test_separated_hotspots_remain_separate():
    hs = [_hs(1,1), _hs(4,4)]
    out = group_hotspot_intervals(hs, max_gap_measures=1, max_span_measures=6)
    assert len(out) == 2


def test_long_chain_stops_at_max_span():
    # Chain of adjacent single-measure hotspots; max span 4 should split.
    hs = [_hs(i, i) for i in range(1, 9)]
    out = group_hotspot_intervals(hs, max_gap_measures=1, max_span_measures=4)
    # First group spans 1-4, then 5-8 (or similar), never >4
    assert all((g["measure_end"] - g["measure_start"] + 1) <= 4 for g in out)
    assert len(out) >= 2


def test_no_merge_across_large_gap():
    hs = [_hs(1,1), _hs(10,10)]
    out = group_hotspot_intervals(hs, max_gap_measures=1, max_span_measures=20)
    assert len(out) == 2
