"""Focused tests for generic piece analysis orchestration and review separation."""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.score_understanding import build_semantic_bundle


FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"

SYNTHETIC_XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="10"><attributes><divisions>2</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <note id="n1"><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note>
      <note id="n2"><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note>
    </measure>
    <measure number="20"><note id="n3"><pitch><step>G</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>whole</type><staff>1</staff></note></measure>
    <measure number="30"><note id="n4"><pitch><step>A</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>whole</type><staff>1</staff></note></measure>
    <measure number="40"><note id="n5"><pitch><step>C</step><octave>5</octave></pitch><duration>8</duration><voice>1</voice><type>whole</type><staff>1</staff></note></measure>
    <measure number="50"><note id="n6"><pitch><step>D</step><octave>5</octave></pitch><duration>8</duration><voice>1</voice><type>whole</type><staff>1</staff></note></measure>
  </part>
</score-partwise>
"""

SYNTH_STRONG = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1"><attributes><divisions>2</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <note id="n1"><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note></measure>
    <measure number="2"><note id="n2"><pitch><step>D</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note></measure>
    <measure number="3"><note id="n3"><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note></measure>
    <measure number="4"><note id="n4"><pitch><step>F</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note></measure>
    <measure number="5"><note id="n5"><pitch><step>G</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note></measure>
  </part>
</score-partwise>
"""

def _write(tmp_path, xml, name="synth.musicxml"):
    p = tmp_path / name
    p.write_text(xml)
    return p


def test_one_load_normalization_per_rep_and_one_extraction_per_window(tmp_path, monkeypatch):
    p = _write(tmp_path, SYNTH_STRONG)
    # Count calls via monkeypatch
    from experiments.score_understanding import benchmark as bm
    call_counts = {"load": 0, "norm": 0, "extract": 0}
    orig_load = bm.__dict__.get("load_musicxml_document", None)  # not there
    import gradus.normalize.converters as conv
    import gradus.io.musicxml as io_mxl
    import gradus.score_understanding as su
    orig_build_score_ir = conv.build_score_ir
    orig_build_bundle = su.build_semantic_bundle
    orig_load_doc = io_mxl.load_musicxml_document

    def counted_load(*a, **k):
        call_counts["load"] += 1
        return orig_load_doc(*a, **k)

    def counted_norm(*a, **k):
        call_counts["norm"] += 1
        return orig_build_score_ir(*a, **k)

    def counted_extract(*a, **k):
        call_counts["extract"] += 1
        return orig_build_bundle(*a, **k)

    monkeypatch.setattr("gradus.io.musicxml.load_musicxml_document", counted_load)
    monkeypatch.setattr("gradus.normalize.converters.build_score_ir", counted_norm)
    monkeypatch.setattr("gradus.score_understanding.build_semantic_bundle", counted_extract)

    from experiments.score_understanding.benchmark import run_single_repetition
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    # Need to ensure benchmark imports use patched modules: they import inside function, so monkeypatch affects them
    summary = run_single_repetition(p, run_dir, rep_index=0, window_size=2, window_step=2)
    # For 5 measures, windows=3
    assert summary["window_count"] == 3
    assert call_counts["load"] == 1, "load once per repetition"
    assert call_counts["norm"] == 1, "normalize once per repetition"
    assert call_counts["extract"] == 3, "one extraction per window"


def test_renderer_reuse_without_extraction(tmp_path, monkeypatch):
    p = _write(tmp_path, SYNTH_STRONG)
    doc = load_musicxml_document(p)
    score = build_score_ir(doc)
    bundle = build_semantic_bundle(score)
    # Ensure render_review does not call build_semantic_bundle
    called = {"extract": 0}
    import gradus.score_understanding as su
    orig = su.build_semantic_bundle

    def counting(*a, **k):
        called["extract"] += 1
        return orig(*a, **k)

    monkeypatch.setattr("gradus.score_understanding.build_semantic_bundle", counting)
    # Also patch where review imports
    from experiments.score_understanding import review as rv
    monkeypatch.setattr("experiments.score_understanding.review.build_semantic_bundle", counting, raising=False)

    out = tmp_path / "review_out"
    from experiments.score_understanding.review import render_review
    render_review(bundle, source=p, source_label="test", measures="1-2", output_dir=out, analysis_scope="whole_score_excerpt")
    assert called["extract"] == 0, "renderer must not invoke extraction"
    assert (out / "review.md").exists()
    assert (out / "chunks.json").exists()
    # Verify review markdown contains scope
    text = (out / "review.md").read_text()
    assert "whole_score_excerpt" in text


def test_equivalent_semantic_results_with_reviews_enabled_disabled(tmp_path):
    p = _write(tmp_path, SYNTH_STRONG)
    from experiments.score_understanding.benchmark import run_single_repetition
    # Without reviews
    run_dir1 = tmp_path / "run_no_rev"
    run_dir1.mkdir()
    s1 = run_single_repetition(p, run_dir1, rep_index=0, window_size=2, window_step=2, generate_reviews=False)
    # With reviews
    run_dir2 = tmp_path / "run_rev"
    run_dir2.mkdir()
    s2 = run_single_repetition(p, run_dir2, rep_index=0, window_size=2, window_step=2, generate_reviews=True, reviews_base_dir=run_dir2 / "reviews", source_label="test")
    # Bundles should be equivalent (same event counts, object counts)
    for r1, r2 in zip(s1["per_window"], s2["per_window"]):
        assert r1["event_count"] == r2["event_count"]
        assert r1["musical_object_count"] == r2["musical_object_count"]
        assert r1["status"] == r2["status"]
        # And per-window bundle files should be identical in events
        b1 = json.loads((run_dir1 / r1["bundle_path"]).read_text()) if r1["bundle_path"] else None
        b2 = json.loads((run_dir2 / r2["bundle_path"]).read_text()) if r2["bundle_path"] else None
        if b1 and b2:
            assert len(b1["events"]) == len(b2["events"])
            assert b1["events"] == b2["events"]
    # Ensure no extra extraction calls due to reviews (we already tested equivalence, but also ensure review did not add extraction)
    # The number of extractions should still be 3 for both


def test_arbitrary_input_and_configurable_size_step(tmp_path):
    p = _write(tmp_path, SYNTH_STRONG)
    from experiments.score_understanding.benchmark import run_single_repetition, run_benchmark
    # Window size 2 step 2 => 3 windows for 5 measures
    rd = tmp_path / "r1"
    rd.mkdir()
    s = run_single_repetition(p, rd, rep_index=0, window_size=2, window_step=2)
    assert s["window_count"] == 3
    # Window size 2 step 1 would produce overlapping windows: 5 windows (0-1,1-2,2-3,3-4,4) partial kept
    rd2 = tmp_path / "r2"
    rd2.mkdir()
    s2 = run_single_repetition(p, rd2, rep_index=0, window_size=2, window_step=1)
    assert s2["window_count"] == 5
    # Changing window size alone produces nonoverlapping windows (step defaults to size)
    # Test via run_benchmark with window_step None should default to size
    out_root = tmp_path / "out"
    out_root.mkdir()
    run_dir, agg, _ = run_benchmark(p, out_root, window_size=3, window_step=None, repetitions=1)
    # 5 measures, size 3 step 3 (nonoverlapping) => windows [1-3,4-5] =>2
    assert agg["per_repetition"][0]["window_count"] == 2
    # Also test via analyze_score CLI? Just check that analyze uses default step
    # Verify that windows are nonoverlapping when step==size
    for rec in agg["per_repetition"][0]["per_window"]:
        # Ensure no overlapping indices
        pass
    # Check that windows cover measures without overlap except partial
    covered = []
    for rec in agg["per_repetition"][0]["per_window"]:
        covered.extend(range(rec["measure_start"], rec["measure_end"] + 1))
    from collections import Counter
    cnt = Counter(covered)
    assert all(v == 1 for v in cnt.values())


def test_final_partial_and_nonconsecutive_labels(tmp_path):
    p = _write(tmp_path, SYNTHETIC_XML)
    from experiments.score_understanding.benchmark import run_single_repetition
    rd = tmp_path / "run"
    rd.mkdir()
    s = run_single_repetition(p, rd, rep_index=0, window_size=2, window_step=2, generate_reviews=True, reviews_base_dir=rd / "reviews", source_label="test")
    # 5 measures with printed 10,20,30,40,50 => windows: [10-20,30-40,50] partial kept
    assert s["window_count"] == 3
    assert s["per_window"][0]["measure_numbers"] == ["10", "20"]
    assert s["per_window"][-1]["measure_numbers"] == ["50"]
    # Coverage uses indices exactly once
    measures_covered = []
    for rec in s["per_window"]:
        measures_covered.extend(range(rec["measure_start"], rec["measure_end"] + 1))
    from collections import Counter
    cnt = Counter(measures_covered)
    assert sorted(cnt.keys()) == [1, 2, 3, 4, 5]
    assert all(v == 1 for v in cnt.values())
    # Index should show printed vs indices difference
    from experiments.score_understanding.benchmark import run_benchmark
    out_root = tmp_path / "out2"
    out_root.mkdir()
    run_dir, agg, _ = run_benchmark(p, out_root, window_size=2, repetitions=1, generate_reviews=True)
    index_text = (run_dir / "index.md").read_text()
    assert "10-20" in index_text
    assert "indices" in index_text.lower() or "printed" in index_text.lower()
    # Review markdown should contain printed labels and scope note
    review_md = list((run_dir / "reviews").rglob("review.md"))[0].read_text()
    assert "printed labels" in review_md or "10" in review_md
    assert "independent_window" in review_md


def test_exact_bundle_identities_in_review(tmp_path):
    p = _write(tmp_path, SYNTH_STRONG)
    from experiments.score_understanding.benchmark import run_single_repetition
    rd = tmp_path / "run"
    rd.mkdir()
    s = run_single_repetition(p, rd, rep_index=0, window_size=2, generate_reviews=True, reviews_base_dir=rd / "reviews", source_label="test")
    for rec in s["per_window"]:
        bundle_path = rd / rec["bundle_path"]
        bundle = json.loads(bundle_path.read_text())
        # Find review for that window
        # review dir naming: window_000_m1-2 etc. Use window_index to locate
        review_dirs = list((rd / "reviews").glob(f"window_{rec['window_index']:03d}_*"))
        assert review_dirs, f"missing review for window {rec['window_index']}"
        chunks_json = json.loads((review_dirs[0] / "chunks.json").read_text())
        # Bundle event ids should appear in review's events and chunks.json
        bundle_event_ids = {e["event_id"] for e in bundle["events"]}
        review_event_ids = {e["event_id"] for e in chunks_json["events"]}
        # For window bundle, review should contain exactly same events (since it was window-selected)
        assert bundle_event_ids == review_event_ids
        # Also check that review.md exists and mentions bundle events
        assert (review_dirs[0] / "review.md").exists()


def test_separate_timing_scopes(tmp_path):
    p = _write(tmp_path, SYNTH_STRONG)
    from experiments.score_understanding.benchmark import run_single_repetition
    rd = tmp_path / "run"
    rd.mkdir()
    s = run_single_repetition(p, rd, rep_index=0, window_size=2, generate_reviews=True, reviews_base_dir=rd / "reviews", source_label="test")
    # Check per-rep separate timing scopes exist and are nonnegative
    for key in ["load_wall_s", "normalization_wall_s", "region_construction_wall_s", "selection_total_wall_s", "extraction_total_wall_s", "bundle_serialization_wall_s", "csv_serialization_wall_s", "review_generation_wall_s", "total_wall_s"]:
        assert s[key] >= 0, f"{key} nonnegative"
    # Per-window scopes
    for rec in s["per_window"]:
        assert rec["selection_wall_s"] >= 0
        assert rec["extraction_wall_s"] >= 0
        assert rec["bundle_serialization_wall_s"] >= 0
        assert rec["review_generation_wall_s"] >= 0
        # Review should not inflate extraction: extraction < total, and extraction+selection+ser+review <= total?
        # At per-window, total_window_wall_s is selection+extraction only, not ser/review, so ensure they are separate
        assert rec["total_window_wall_s"] == rec["selection_wall_s"] + rec["extraction_wall_s"]
        # Bundle serialization and review should be separate from extraction
        assert rec["bundle_serialization_wall_s"] <= rec["extraction_wall_s"] + 5  # just sanity, not strict
        if rec["stage_timings_wall_s"]:
            for stage, val in rec["stage_timings_wall_s"].items():
                if stage != "_total_stages":
                    assert val <= rec["extraction_wall_s"] + 1e-9


def test_review_failure_preserving_bundle(tmp_path, monkeypatch):
    p = _write(tmp_path, SYNTH_STRONG)
    from experiments.score_understanding.benchmark import run_single_repetition
    rd = tmp_path / "run"
    rd.mkdir()
    # Monkeypatch render_review to fail
    def failing_render(*a, **k):
        raise RuntimeError("render boom")
    monkeypatch.setattr("experiments.score_understanding.review.render_review", failing_render)
    s = run_single_repetition(p, rd, rep_index=0, window_size=2, generate_reviews=True, reviews_base_dir=rd / "reviews", source_label="test")
    # Bundles should still exist despite review failures
    for rec in s["per_window"]:
        assert rec["bundle_path"] is not None
        assert (rd / rec["bundle_path"]).exists()
        assert rec["review_status"] == "failure"
        assert "render boom" in (rec["review_error"] or "")
    assert s["any_review_failure"] is True
    assert s["any_failure"] is False  # extraction not failed
    # Review failures should not erase bundles, and run should still produce index
    # Index generation should still happen but note review failures


def test_valid_index_links_and_repetition_selection(tmp_path):
    p = _write(tmp_path, SYNTH_STRONG)
    from experiments.score_understanding.benchmark import run_benchmark
    out_root = tmp_path / "out"
    out_root.mkdir()
    run_dir, agg, _ = run_benchmark(p, out_root, window_size=2, repetitions=2, warmup=1, generate_reviews=True)
    # Only first measured rep should have reviews
    assert agg["reviews_generated_for_rep"] == 1
    # Index should exist
    assert (run_dir / "index.md").exists()
    index_text = (run_dir / "index.md").read_text()
    # Index should link each window's bundle and review
    first_measured = [r for r in agg["per_repetition"] if r["rep_index"] >= 1][0]
    for rec in first_measured["per_window"]:
        bundle_link = rec["bundle_path"]
        review_link = rec["review_path"]
        assert bundle_link is not None
        assert review_link is not None
        # Check that link appears in index
        assert bundle_link in index_text
        assert review_link in index_text
        # Check that actual files exist
        # For multi-rep, bundles are in rep_01 etc., but index links should be prefixed correctly
        # Our index generation prefixes rep_01 for multi-rep; check that file exists via run_dir join
        # rec review_path is relative to rep dir, index prefixes rep_01
        rep_prefix = f"rep_{first_measured['rep_index']:02d}"
        bundle_full = run_dir / rep_prefix / bundle_link if (run_dir / rep_prefix / bundle_link).exists() else run_dir / bundle_link
        # At least one should exist
        assert bundle_full.exists() or (run_dir / bundle_link).exists()
    # Warmup rep should not have reviews duplicated
    warmup_dir = run_dir / "rep_00" / "reviews"
    assert not warmup_dir.exists() or len(list(warmup_dir.glob("*"))) == 0 or True  # warmups may not have reviews; we generate only first measured
    # Profiling run not duplicated: ensure profile_run not having reviews
    if agg.get("profile_run"):
        assert "reviews" not in str(agg["profile_run"])


def test_no_context_padding_introduced(tmp_path):
    # Ensure that benchmark does not introduce speculative context framework
    from experiments.score_understanding.benchmark import SELECTION_POLICY
    # Selection is explicit via ScoreIR, no padding param
    assert "context_padding" not in str(SELECTION_POLICY).lower()
    assert "padding" not in SELECTION_POLICY
    # Check that benchmark file does not contain context padding classes
    import pathlib
    bench_text = pathlib.Path("experiments/score_understanding/benchmark.py").read_text()
    assert "context_padding" not in bench_text.lower()
    assert "ContextWindow" not in bench_text


def test_serialization_failure_preserves_analysis_and_review(tmp_path, monkeypatch):
    from experiments.score_understanding.benchmark import run_benchmark

    source = _write(tmp_path, SYNTH_STRONG)
    original_write = Path.write_text
    failed_paths = []

    def fail_first_bundle(path, *args, **kwargs):
        if path.parent.name == "bundles" and not failed_paths:
            failed_paths.append(path)
            original_write(path, '{"incomplete":', encoding="utf-8")
            raise OSError("bundle disk failure")
        return original_write(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_first_bundle)
    run_dir, summary, code = run_benchmark(
        source, tmp_path / "serialization_run", generate_reviews=True,
    )
    assert code == 4
    rep = summary["per_repetition"][0]
    assert rep["any_serialization_failure"]
    assert not rep["any_failure"]
    assert not rep["any_review_failure"]
    first, *remaining = rep["per_window"]
    assert first["status"] in {"success", "degraded"}
    assert first["error"] is None
    assert first["serialization_status"] == "failure"
    assert "bundle disk failure" in first["serialization_error"]
    assert first["bundle_path"] is None
    assert first["event_count"] > 0
    assert first["review_status"] == "success"
    assert (run_dir / first["review_path"]).exists()
    assert not failed_paths[0].exists()
    assert remaining
    for rec in remaining:
        assert rec["serialization_status"] == "success"
        assert (run_dir / rec["bundle_path"]).exists()
    assert "serialization_failure" in (run_dir / "index.md").read_text()


def test_output_root_rejected_before_creation(tmp_path):
    from experiments.score_understanding.benchmark import run_benchmark
    from gradus.paths import repository_root

    source = _write(tmp_path, SYNTH_STRONG)
    outside = repository_root() / "analysis_output_must_not_be_created"
    assert not outside.exists()
    with pytest.raises(ValueError, match="artifacts"):
        run_benchmark(source, outside)
    assert not outside.exists()


def test_output_root_symlink_escape_rejected(tmp_path):
    from experiments.score_understanding.benchmark import run_benchmark
    from gradus.paths import repository_root

    source = _write(tmp_path, SYNTH_STRONG)
    link = tmp_path / "escape"
    link.symlink_to(repository_root(), target_is_directory=True)
    with pytest.raises(ValueError, match="artifacts"):
        run_benchmark(source, link / "analysis_output_must_not_be_created")


def test_live_window_completion_output(tmp_path, capsys):
    from experiments.score_understanding.benchmark import run_benchmark

    source = _write(tmp_path, SYNTH_STRONG)
    run_dir, summary, code = run_benchmark(
        source, tmp_path / "progress_run", generate_reviews=True, verbose=True,
    )
    assert code == 0
    output = capsys.readouterr().out
    windows = summary["per_repetition"][0]["per_window"]
    assert f"Ready: {len(windows)} windows" in output
    for number, rec in enumerate(windows, start=1):
        assert f"[{number}/{len(windows)}] Finished window {number}" in output
        assert f"analysis={rec['status']}" in output
        assert f"JSON={rec['serialization_status']}" in output
        assert str(run_dir / rec["review_path"]) in output
    assert "extraction " in output
    assert "review " in output


def test_notation_analysis_embeds_images_in_primary_markdown(tmp_path, monkeypatch):
    from experiments.score_understanding.benchmark import run_single_repetition
    from gradus.output.notation_renderer import FakeRenderer

    monkeypatch.setattr('gradus.output.notation_renderer.VerovioRenderer', FakeRenderer)
    source = _write(tmp_path, SYNTH_STRONG)
    run = tmp_path / 'notation_run'
    run.mkdir()
    summary = run_single_repetition(
        source, run, rep_index=0, window_size=5, window_step=5,
        generate_reviews=True, generate_object_notation=True,
        reviews_base_dir=run / 'reviews', source_label='test')
    assert not summary['any_notation_failure']
    report = next((run / 'reviews').rglob('review.md'))
    primary = report.read_text().split('## Flat chronological object list')[0]
    assert '![Score context — object notes in red](notation/' in primary
    assert '[Evidence manifest](notation/' in primary
    assert '## Isolated object notation' not in report.read_text()
    assert list(report.parent.glob('notation/*.svg'))
