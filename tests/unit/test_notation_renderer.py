"""Tests for Verovio adapter and cache: lazy import, cache invalidation, path escaping, fake renderer."""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pytest

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.output.object_notation import build_notation_source, build_object_excerpt
from gradus.output.notation_renderer import FakeRenderer, VerovioRenderer, build_cache_key, render_excerpt, verovio_available
from gradus.score_understanding.models import MusicalObject, SemanticBundle
from gradus.score_understanding import build_semantic_bundle


def _write_tmp(xml: str, tmp_path: Path, name: str = "synth.musicxml") -> Path:
    p = tmp_path / name
    p.write_text(xml)
    return p


SIMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
 <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
 <part id="P1">
  <measure number="1"><attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
   <note id="n1"><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><staff>1</staff></note>
  </measure>
 </part>
</score-partwise>
"""


def _make_excerpt(tmp_path):
    p = _write_tmp(SIMPLE_XML, tmp_path)
    doc = load_musicxml_document(p)
    score = build_score_ir(doc)
    source = build_notation_source(doc, score)
    bundle = build_semantic_bundle(score)
    # If no objects, craft one
    if not bundle.musical_objects:
        from gradus.score_understanding.event_table import build_event_table
        events = build_event_table(score)
        evt = events[0]
        obj = MusicalObject(
            object_id="ascending_scalar_run",
            occurrence_id="test:render:1",
            kind="ascending_scalar_run",
            label="Asc",
            hand=evt.hand,
            start_onset=evt.onset,
            end_onset=evt.end,
            measure_start=evt.measure_index,
            measure_end=evt.measure_index,
            measure_numbers=(evt.measure_number,),
            evidence_event_ids=(evt.event_id,),
            token_ids=(),
            gesture_ids=(),
            confidence=0.9,
            payload={},
            caveats=(),
            category="part",
            constituent_event_ids=(evt.event_id,),
            context_event_ids=(),
            boundary_reason=None,
            separation_ambiguity=(),
            related_occurrence_ids=(),
        )
        bundle = SemanticBundle(events=tuple(events), derived_tokens=(), gestures=(), musical_objects=(obj,), score_id="test")
        oid = obj.occurrence_id
    else:
        oid = bundle.musical_objects[0].occurrence_id
    excerpt = build_object_excerpt(source, bundle, oid, options={"mode": "isolated"})
    return excerpt, source


def test_fake_renderer_cache_hit_and_invalidation(tmp_path):
    excerpt, source = _make_excerpt(tmp_path)
    assert excerpt.status == "success"
    # Use repo-local artifacts for outputs
    from gradus.paths import repository_root
    out = tmp_path / "cache"
    out.mkdir(parents=True, exist_ok=True)
    # First render with fake
    fake = FakeRenderer(version="fake-1.0")
    result1 = render_excerpt(excerpt, output_dir=out, renderer=fake)
    assert result1.status in ("success", "cache_hit")
    assert fake.calls == 1
    assert result1.svg_path and result1.svg_path.exists()
    # Second render same excerpt same options -> cache hit no engraving
    result2 = render_excerpt(excerpt, output_dir=out, renderer=fake)
    assert result2.cache_hit is True
    assert result2.status == "cache_hit"
    assert fake.calls == 1  # no additional call
    # Changing source hash invalidates cache
    fake2 = FakeRenderer(version="fake-1.0")
    # Modify manifest to simulate different source hash via different excerpt (different written ids)
    # Instead build different excerpt with same source but different occurrence (still same excerpt but options change)
    # Changing options should invalidate
    result3 = render_excerpt(excerpt, output_dir=out, renderer=fake2, options={"scale": 50})
    # Since options changed, cache key differs, should not be hit
    assert result3.cache_hit is False
    assert fake2.calls == 1
    # Ensure cache key not solely occurrence ID: create excerpt with same occurrence_id but different resolved ids would have different key
    # Our build_cache_key includes resolved ids, so same occurrence but different source would differ - we test via direct function
    key1 = build_cache_key(source_hash="abc", resolved_written_ids=["n1"], display_bounds={"min_measure_index":1,"max_measure_index":1}, builder_version="1.0", renderer_version="1.0", options={})
    key2 = build_cache_key(source_hash="abc", resolved_written_ids=["n2"], display_bounds={"min_measure_index":1,"max_measure_index":1}, builder_version="1.0", renderer_version="1.0", options={})
    assert key1 != key2
    # Same ids different source hash -> different key
    key3 = build_cache_key(source_hash="def", resolved_written_ids=["n1"], display_bounds={"min_measure_index":1,"max_measure_index":1}, builder_version="1.0", renderer_version="1.0", options={})
    assert key1 != key3


def test_render_failure_without_replacing_good_artifact(tmp_path):
    excerpt, _ = _make_excerpt(tmp_path)
    from gradus.paths import repository_root
    out = tmp_path / "cache"
    out.mkdir(parents=True, exist_ok=True)
    fake_good = FakeRenderer(version="fake-1.0", svg_template="<svg>good</svg>")
    res_good = render_excerpt(excerpt, output_dir=out, renderer=fake_good)
    assert res_good.status in ("success", "cache_hit")
    svg_path = res_good.svg_path
    assert svg_path and svg_path.exists()
    good_content = svg_path.read_text()
    # Now try failing renderer with force=True but same cache key - should not replace good artifact if we check logic
    # Our render_excerpt on failure does not overwrite cache file (it returns failure and does not write)
    fake_bad = FakeRenderer(version="fake-1.0", fail=True)
    # Use same output dir but force=False -> should be cache hit and not call failing renderer (since cache exists, it returns hit before calling)
    res_bad_cached = render_excerpt(excerpt, output_dir=out, renderer=fake_bad)
    assert res_bad_cached.cache_hit is True
    assert svg_path.read_text() == good_content
    # Now use different options to force different cache key and failing
    res_bad = render_excerpt(excerpt, output_dir=out, renderer=fake_bad, options={"scale": 99}, force=True)
    assert res_bad.status == "render_failed"
    # Ensure previous good artifact still exists
    assert svg_path.exists() and svg_path.read_text() == good_content


def test_verovio_lazy_import_and_real_svg_if_available(tmp_path):
    ok, ver, err = verovio_available()
    if not ok:
        pytest.skip(f"Verovio not installed: {err}")
    excerpt, _ = _make_excerpt(tmp_path)
    from gradus.paths import repository_root
    out = tmp_path / "cache"
    out.mkdir(parents=True, exist_ok=True)
    renderer = VerovioRenderer()
    result = render_excerpt(excerpt, output_dir=out, renderer=renderer)
    assert result.status in ("success", "cache_hit")
    assert result.svg and "<svg" in result.svg
    assert result.svg_path and result.svg_path.exists()
    assert result.renderer_version == ver
    # Check svg is not empty and contains note
    assert len(result.svg) > 500


def test_path_escaping_rejected(tmp_path):
    excerpt, _ = _make_excerpt(tmp_path)
    from gradus.paths import repository_root
    artifacts = repository_root() / "artifacts"
    # Try to escape via .. 
    escaping = artifacts / ".." / "outside_notation"
    result = render_excerpt(excerpt, output_dir=escaping, renderer=FakeRenderer())
    assert result.status == "invalid_path"
    # Also test with absolute outside
    result2 = render_excerpt(excerpt, output_dir=Path("/tmp/outside_artifacts"), renderer=FakeRenderer())
    assert result2.status == "invalid_path"


def test_missing_backend_gives_install_instruction(tmp_path):
    excerpt, _ = _make_excerpt(tmp_path)
    from gradus.paths import repository_root
    out = tmp_path / "cache"
    out.mkdir(parents=True, exist_ok=True)
    # Use a renderer that is None and ensure verovio missing path is handled
    # To simulate missing, we call render_excerpt with renderer=None and monkeypatch verovio_available to return False
    import gradus.output.notation_renderer as nr
    orig = nr.verovio_available
    try:
        nr.verovio_available = lambda: (False, None, "not installed")
        result = render_excerpt(excerpt, output_dir=out, renderer=None)
        assert result.status == "render_failed"
        assert "pip install gradus[notation]" in " ".join(result.diagnostics)
        assert "verovio" in " ".join(result.diagnostics).lower()
    finally:
        nr.verovio_available = orig


def test_cache_not_solely_occurrence_id(tmp_path):
    # Build two excerpts with same occurrence_id but different resolved ids (if source changed) should have different cache keys
    # Our build_cache_key already tested, but also ensure render_excerpt cache distinguishes
    excerpt1, _ = _make_excerpt(tmp_path)
    # Clone excerpt with same occurrence_id but modify manifest resolved ids
    import copy
    excerpt2 = copy.deepcopy(excerpt1)
    # Change resolved ids
    excerpt2.manifest["resolved_written_ids"] = ["n999"]
    excerpt2.manifest["cache_key"] = build_cache_key(source_hash=excerpt2.manifest["source_hash"], resolved_written_ids=["n999"], display_bounds=excerpt2.manifest["display_bounds"], builder_version=excerpt2.manifest["builder_version"], renderer_version="fake-1.0", options={})
    assert excerpt1.manifest["cache_key"] != excerpt2.manifest["cache_key"]
    from gradus.paths import repository_root
    out = tmp_path / "cache"
    out.mkdir(parents=True, exist_ok=True)
    fake = FakeRenderer(version="fake-1.0")
    r1 = render_excerpt(excerpt1, output_dir=out, renderer=fake)
    calls_after_r1 = fake.calls
    r2 = render_excerpt(excerpt2, output_dir=out, renderer=fake)
    # Should not be cache hit because key differs
    assert r2.cache_hit is False
    assert fake.calls == calls_after_r1 + 1


def test_white_paper_covers_svg_and_preserves_notation():
    import xml.etree.ElementTree as ET
    from gradus.output.notation_renderer import with_white_background

    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="10 20 300 150"><path id="note"/></svg>'
    result = with_white_background(svg)
    root = ET.fromstring(result)
    paper, note = list(root)
    assert paper.attrib == {'data-gradus-paper': 'white', 'x': '10', 'y': '20',
                            'width': '300', 'height': '150', 'fill': '#ffffff'}
    assert note.get('id') == 'note'
    assert with_white_background(result) == result


def test_cached_notation_cannot_display_an_old_detector_label(tmp_path):
    from gradus.output.notation_renderer import with_white_background
    svg = '<svg><text>Object mo:stepwise_melody:right:0:0001</text><path id="note"/></svg>'
    prepared = with_white_background(svg)
    assert 'stepwise_melody' not in prepared
    assert '<text>Isolated musical excerpt</text>' in prepared
    assert '<path id="note"/>' in prepared
