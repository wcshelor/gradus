"""Focused checks for score-aligned measure targets (gradus-ad2.4).

The browser JS consumes the ad2.1 geometry contract directly. Geometry boxes
are exercised in Node with a minimal fixture so an off-by-page or repeated-
label mistake fails without needing a live PDF viewer. Selection behaviour is
checked against the existing canonical selection path rather than a duplicate.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from gradus.app.assistant_server import HTML_PAGE

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRATCH = REPO_ROOT / "artifacts" / "_scratch" / "pytest" / "measure_targets"


def _script() -> str:
    return HTML_PAGE.split("<script>", 1)[1].split("</script>", 1)[0]


def _js_function(name: str) -> str:
    script = _script()
    match = re.search(rf"(?:async\s+)?function {name}\(", script)
    assert match, name
    tail = script[match.start():]
    next_function = re.search(r"\n(?:async\s+)?function ", tail[1:])
    return tail[: next_function.start() + 1] if next_function else tail


# Two pages, a repeated printed label, and a measure split across both pages.
GEOMETRY = {
    "schema": "gradus.measure_geometry.v1",
    "pages": [
        {"page": 1, "pdf_width_pt": 595, "pdf_height_pt": 842},
        {"page": 2, "pdf_width_pt": 595, "pdf_height_pt": 842},
    ],
    "by_label": {"1": ["1"], "2": ["2", "2#2"], "3": ["3"]},
    "measures": [
        {
            "canonical_measure_id": "1", "measure_number": "1", "measure_index": 0,
            "placements": [{"page": 1, "bounds_normalized": {"x": 0.05, "y": 0.10, "width": 0.20, "height": 0.15}}],
        },
        {
            "canonical_measure_id": "2", "measure_number": "2", "measure_index": 1,
            "placements": [{"page": 1, "bounds_normalized": {"x": 0.30, "y": 0.10, "width": 0.20, "height": 0.15}}],
        },
        {
            "canonical_measure_id": "2#2", "measure_number": "2", "measure_index": 2,
            "placements": [{"page": 2, "bounds_normalized": {"x": 0.50, "y": 0.20, "width": 0.20, "height": 0.15}}],
        },
        {
            "canonical_measure_id": "3", "measure_number": "3", "measure_index": 3,
            "placements": [
                {"page": 1, "bounds_normalized": {"x": 0.60, "y": 0.10, "width": 0.30, "height": 0.15}},
                {"page": 2, "bounds_normalized": {"x": 0.05, "y": 0.40, "width": 0.30, "height": 0.15}},
            ],
        },
    ],
}


def _run_hit_boxes(width: float) -> dict:
    """Execute the real browser box math in Node and return its JSON output.

    The score is laid out as horizontal pages, so ``width`` is the rendered
    page width; each page keeps its PDF aspect ratio and the layouts are placed
    side by side. The slice stops before ``measureBoundsForPractice`` because
    that is the first function in this block that reads browser globals.
    """
    script = _script()
    start = script.index("function scorePageHeights(")
    end = script.index("function measureBoundsForPractice(")
    harness = (
        script[start:end]
        + "\nconst geometry = "
        + json.dumps(GEOMETRY)
        + f";\nconst width = {width};\n"
        + "const pageHeight = width * 842 / 595;\n"
        + "const pageLayout = scorePageLayout(geometry.pages, pageHeight, 0, 0);\n"
        + "console.log(JSON.stringify({heights: scorePageHeights(geometry.pages, width), "
        + "layout: pageLayout, "
        + "boxes: scoreHitBoxesHorizontal(geometry.measures, pageLayout.placements)}));\n"
    )
    SCRATCH.mkdir(parents=True, exist_ok=True)
    path = SCRATCH / f"hit_boxes_{uuid.uuid4().hex[:8]}.js"
    path.write_text(harness, encoding="utf-8")
    try:
        proc = subprocess.run(["node", str(path)], capture_output=True, text=True, check=False)
    finally:
        path.unlink(missing_ok=True)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available for JS checks")
def test_measure_boxes_stay_on_their_geometry_page():
    width = 600.0
    result = _run_hit_boxes(width)
    heights = result["heights"]
    assert len(heights) == 2
    assert heights[0] == pytest.approx(width * 842 / 595)
    placements = {p["page"]: p for p in result["layout"]["placements"]}
    assert placements[1]["left"] == pytest.approx(0.0)
    assert placements[2]["left"] == pytest.approx(width)
    boxes = result["boxes"]
    # One target per placement, including both slices of the split measure.
    assert len(boxes) == 5
    assert [b["canonical"] for b in boxes].count("3") == 2
    for box in boxes:
        page = placements[box["page"]]
        assert box["left"] >= page["left"] - 1e-6
        assert box["left"] + box["width"] <= page["left"] + page["width"] + 1e-6
        assert box["top"] >= page["top"] - 1e-6
        assert box["top"] + box["height"] <= page["top"] + page["height"] + 1e-6
    # Page-2 coordinates are offset by exactly the first page's rendered width.
    later = next(b for b in boxes if b["canonical"] == "2#2")
    assert later["left"] == pytest.approx(width + 0.50 * width)
    split = [b for b in boxes if b["canonical"] == "3"]
    assert {b["page"] for b in split} == {1, 2}
    assert all(b["canonical"] == "3" for b in split)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available for JS checks")
def test_measure_boxes_scale_with_viewport_width():
    small = _run_hit_boxes(600.0)
    large = _run_hit_boxes(1200.0)
    assert len(small["boxes"]) == len(large["boxes"])
    for a, b in zip(small["boxes"], large["boxes"]):
        assert b["left"] == pytest.approx(2 * a["left"])
        assert b["width"] == pytest.approx(2 * a["width"])
        assert b["top"] == pytest.approx(2 * a["top"])
        assert b["height"] == pytest.approx(2 * a["height"])


def test_hit_targets_follow_canonical_identity_and_one_selection_path():
    render = _js_function("renderMeasureHits")
    assert "scoreHitBoxesHorizontal(MEASURE_GEOMETRY.measures,pageLayouts)" in render
    assert "hit.dataset.measure=box.canonical" in render
    assert "hit.dataset.label=box.label" in render
    assert "hit.dataset.page=String(box.page)" in render
    assert "selectMeasure(hit)" in render
    select = _js_function("selectMeasure")
    assert "setMeasureInteractionReady()" in select
    assert "const canonical=String(hit.dataset.measure||'');" in select
    assert "selectPassage(label, label, {expectCanonical: canonical})" in select
    passage = _js_function("selectPassage")
    assert "expectCanonical" in passage
    assert "canonical_measure_ids" in passage


def test_flagged_hotspots_are_a_restrained_cue_not_a_gate():
    adopt = _js_function("adoptHotspots")
    assert "byLabel[label]" in adopt
    assert "FLAGGED_MEASURES.add" in adopt
    assert "applyFlagCues()" in adopt
    assert "is-ready" not in adopt  # cue never changes the readiness gate
    css = HTML_PAGE.split("<style>", 1)[1].split("</style>", 1)[0]
    assert ".measure-layer.is-ready .measure-hit.is-flagged" in css
    assert "pointer-events:none" in css  # progress overlay and score page images
    assert ".score-page img" in css


def test_layout_recomputes_on_resize_and_geometry_arrival():
    script = _script()
    assert "window.addEventListener('resize'" in script
    assert "LAYOUT_RESIZE_TIMER" in script
    assert "layoutScoreOverlay();" in script
    layout = _js_function("layoutScoreOverlay")
    assert "scorePageLayout(" in layout
    assert "layer.style.height=layout.height+'px'" in layout
    adopt = _js_function("adoptMeasureGeometry")
    assert "pages: (geometry && geometry.pages) || []" in adopt
    assert "by_label: (geometry && geometry.by_label) || {}" in adopt
