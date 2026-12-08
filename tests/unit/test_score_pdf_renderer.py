"""Deterministic MXL/MusicXML -> PDF rendering and measure geometry checks."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from gradus.normalize.schema import MeasureIR
from gradus.output.score_pdf import (
    GEOMETRY_SCHEMA,
    SCHEMA_VERSION,
    canonical_measure_id,
    render_score_pdf,
)
from gradus.paths import repository_root

REPO_ROOT = repository_root()
MXL_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "real_mxl_basic_grand_staff.mxl"
REFERENCE_SCORE = (
    REPO_ROOT / "data" / "scores" / "reference" / "debussy_clair-de-lune.musicxml"
)

SIMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
 <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
 <part id="P1">
  <measure number="1"><attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
   <note id="n1"><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><staff>1</staff></note>
  </measure>
  <measure number="2">
   <note id="n2"><pitch><step>D</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><staff>1</staff></note>
  </measure>
 </part>
</score-partwise>
"""


@pytest.fixture()
def output_dir():
    root = REPO_ROOT / "artifacts" / "_scratch" / "pytest" / "score_pdf"
    path = root / uuid.uuid4().hex[:10]
    path.mkdir(parents=True, exist_ok=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _require_render_stack():
    pytest.importorskip("verovio")
    for tool in ("rsvg-convert", "pdfunite"):
        if shutil.which(tool) is None:
            pytest.skip(f"required renderer tool missing: {tool}")


def _assert_geometry_consistency(geometry: dict) -> None:
    assert geometry["schema"] == GEOMETRY_SCHEMA
    assert geometry["pages"]
    page_numbers = {page["page"] for page in geometry["pages"]}
    systems_by_page: dict[int, set[int]] = {}
    for page in geometry["pages"]:
        systems_by_page[page["page"]] = set(page["systems"])
    assert geometry["measures"]
    assert set(geometry["by_label"])
    for record in geometry["measures"]:
        assert record["placements"], record["canonical_measure_id"]
        assert record["measure_number"] in geometry["by_label"]
        assert record["canonical_measure_id"] in geometry["by_label"][record["measure_number"]]
        for placement in record["placements"]:
            assert placement["page"] in page_numbers
            assert placement["system"] in systems_by_page[placement["page"]]
            bounds = placement["bounds_svg"]
            assert bounds["width"] > 0 and bounds["height"] > 0
            staves = placement["staves"]
            assert len(staves) == 2
            assert bounds["y"] <= min(staff["top"] for staff in staves)
            assert bounds["y"] + bounds["height"] >= max(
                staff["bottom"] for staff in staves
            )
            page = next(p for p in geometry["pages"] if p["page"] == placement["page"])
            for key, limit in (("x", "svg_width"), ("y", "svg_height")):
                assert 0 <= bounds[key] <= page[limit]
                assert 0 <= placement["bounds_normalized"][key] <= 1
            assert placement["bounds_normalized"]["width"] <= 1
            assert placement["bounds_normalized"]["height"] <= 1
            for key, value in bounds.items():
                expected = value * page["units_to_points"]
                assert placement["bounds_pdf_points"][key] == pytest.approx(
                    expected, abs=0.01
                )


def test_mxl_input_produces_pdf_and_full_geometry(output_dir):
    _require_render_stack()
    before = MXL_FIXTURE.read_bytes()
    result = render_score_pdf(MXL_FIXTURE, out_dir=output_dir)
    assert result.status == "success", result.diagnostics
    assert result.pdf_path is not None and result.pdf_path.is_file()
    assert result.pdf_path.read_bytes().startswith(b"%PDF-")
    assert result.pdf_path.stat().st_size > 1000
    assert result.identity is not None
    assert result.identity.source_sha256 == hashlib.sha256(before).hexdigest()
    assert MXL_FIXTURE.read_bytes() == before, "source score was modified"

    manifest = json.loads(result.manifest_path.read_text())
    assert manifest["schema"] == SCHEMA_VERSION
    assert manifest["source"]["compressed"] is True
    assert manifest["source"]["rootfile"]
    assert manifest["source"]["sha256"] == result.identity.source_sha256
    assert manifest["score_revision"] == result.identity.score_revision

    geometry = result.geometry
    assert geometry is not None
    assert geometry["identity"] == result.identity.as_dict()
    assert geometry["pdf_file"] == result.pdf_path.name
    assert geometry["page_count"] == len(geometry["pages"])
    assert [m["measure_number"] for m in geometry["measures"]] == ["1", "2"]
    _assert_geometry_consistency(geometry)


def test_real_reference_score_geometry_covers_all_measures(output_dir):
    _require_render_stack()
    if not REFERENCE_SCORE.is_file():
        pytest.skip("reference score not available")
    result = render_score_pdf(REFERENCE_SCORE, out_dir=output_dir)
    assert result.status == "success", result.diagnostics
    assert result.geometry is not None
    geometry = result.geometry
    assert [m["measure_number"] for m in geometry["measures"]] == [
        str(n) for n in range(1, 73)
    ]
    assert geometry["page_count"] == 6
    assert len(geometry["systems"]) == 29
    assert geometry["by_label"]["26"] == ["26"]
    assert all(len(m["placements"]) == 1 for m in geometry["measures"])
    _assert_geometry_consistency(geometry)
    if shutil.which("pdfinfo"):
        info = subprocess.run(
            ["pdfinfo", str(result.pdf_path)], capture_output=True, text=True, check=True
        ).stdout
        assert f"Pages:           {geometry['page_count']}" in info


def test_repeated_render_stable_identity_and_cache(output_dir):
    _require_render_stack()
    first = render_score_pdf(MXL_FIXTURE, out_dir=output_dir)
    assert first.status == "success", first.diagnostics
    second = render_score_pdf(MXL_FIXTURE, out_dir=output_dir)
    assert second.status == "cache_hit"
    assert second.identity == first.identity
    assert second.pdf_path == first.pdf_path
    assert second.geometry == first.geometry
    forced = render_score_pdf(MXL_FIXTURE, out_dir=output_dir, force=True)
    assert forced.status == "success"
    assert forced.identity == first.identity
    assert forced.pdf_path == first.pdf_path
    assert forced.geometry == first.geometry


def test_source_revision_change_never_reuses_stale_pdf(output_dir):
    _require_render_stack()
    source = output_dir / "revision.musicxml"
    source.write_text(SIMPLE_XML, encoding="utf-8")
    first = render_score_pdf(source, out_dir=output_dir)
    assert first.status == "success", first.diagnostics
    assert first.pdf_path is not None

    changed = SIMPLE_XML.replace("<step>D</step>", "<step>E</step>")
    source.write_text(changed, encoding="utf-8")
    second = render_score_pdf(source, out_dir=output_dir)
    assert second.status == "success", second.diagnostics
    assert second.identity is not None and first.identity is not None
    assert second.identity.source_sha256 != first.identity.source_sha256
    assert second.identity.key != first.identity.key
    assert second.pdf_path != first.pdf_path
    assert second.geometry != first.geometry

    source.write_text("<score-partwise><broken>", encoding="utf-8")
    failed = render_score_pdf(source, out_dir=output_dir)
    assert failed.status == "render_failed"
    assert failed.pdf_path is None
    assert failed.geometry_path is None
    assert failed.diagnostics


def test_repeated_measure_labels_get_distinct_canonical_ids(output_dir):
    _require_render_stack()
    source = output_dir / "repeated_labels.musicxml"
    repeated = SIMPLE_XML.replace('number="2"', 'number="1"')
    source.write_text(repeated, encoding="utf-8")
    result = render_score_pdf(source, out_dir=output_dir)
    assert result.status == "success", result.diagnostics
    assert result.geometry is not None
    ids = [m["canonical_measure_id"] for m in result.geometry["measures"]]
    assert ids == ["1#1", "1#2"]
    assert result.geometry["by_label"]["1"] == ids
    assert all(m["placements"] for m in result.geometry["measures"])


def test_corrupt_cache_is_rejected_and_rebuilt(output_dir):
    _require_render_stack()
    result = render_score_pdf(MXL_FIXTURE, out_dir=output_dir)
    assert result.status == "success", result.diagnostics
    assert result.manifest_path is not None
    manifest = json.loads(result.manifest_path.read_text())
    manifest["identity"]["source_sha256"] = "0" * 64
    result.manifest_path.write_text(json.dumps(manifest))
    rebuilt = render_score_pdf(MXL_FIXTURE, out_dir=output_dir)
    assert rebuilt.status == "success", rebuilt.diagnostics
    assert any("identity mismatch" in d for d in rebuilt.diagnostics)
    assert rebuilt.pdf_path == result.pdf_path
    assert rebuilt.identity == result.identity


def test_invalid_output_path_and_canonical_ids(output_dir):
    invalid = render_score_pdf(MXL_FIXTURE, out_dir=Path("/tmp/gradus-score-pdf-outside"))
    assert invalid.status == "invalid_path"
    assert invalid.pdf_path is None

    def measure(index: int, number: str) -> MeasureIR:
        return MeasureIR(measure_index=index, measure_number=number, start=index, end=index + 1)

    unique = measure(1, "12")
    assert canonical_measure_id(unique, {"12": 1}) == "12"
    first = measure(1, "12")
    second = measure(4, "12")
    assert canonical_measure_id(first, {"12": 2}) == "12#1"
    assert canonical_measure_id(second, {"12": 2}) == "12#4"


def test_cli_renders_and_exposes_machine_readable_summary(output_dir):
    _require_render_stack()
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "render_score_pdf.py"),
            "--source",
            str(MXL_FIXTURE),
            "--output-dir",
            str(output_dir),
            "--json",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["status"] in {"success", "cache_hit"}
    assert summary["page_count"] == 1
    assert summary["measure_count"] == 2
    assert Path(summary["pdf"]).is_file()
    assert Path(summary["geometry"]).is_file()
