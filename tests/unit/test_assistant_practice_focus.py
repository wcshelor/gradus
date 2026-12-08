"""Focused-view layout and return-position checks (gradus-ad2.6/ad2.7).

The score UI is one HTML string with inline JavaScript. These tests execute the
real layout arithmetic in Node and pin the browser wiring that consumes it, so
selection fitting and cross-piece scroll restoration do not regress without a
live browser.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from gradus.app.assistant_server import HTML_PAGE

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRATCH = REPO_ROOT / "artifacts" / "_scratch" / "pytest" / "practice_focus"


def _script() -> str:
    return HTML_PAGE.split("<script>", 1)[1].split("</script>", 1)[0]


def _js_function(name: str) -> str:
    script = _script()
    match = re.search(rf"(?:async\s+)?function {name}\(", script)
    assert match, name
    tail = script[match.start():]
    next_function = re.search(r"\n(?:async\s+)?function ", tail[1:])
    return tail[: next_function.start() + 1] if next_function else tail


def _run_helpers(payload: dict) -> dict:
    """Execute the real layout/restore helpers in Node with synthetic input."""
    script = _script()
    start = script.index("function practiceCardLayout(")
    end = script.index("function practiceFocusTransition(")
    harness = (
        script[start:end]
        + "\nconst viewport = {};\nconst input = "
        + json.dumps(payload)
        + ";\nconst out = {"
        + "layout: practiceCardLayout(input.measures, input.options),"
        + "single: practiceCardLayout(input.measures, input.single),"
        + "narrow: practiceCardLayout(input.measures, input.narrow),"
        + "restore: practiceRestorePosition(input.saved, input.piece, viewport),"
        + "wrongPiece: practiceRestorePosition(input.saved, 'other-piece', viewport),"
        + "missing: practiceRestorePosition(null, input.piece, viewport)"
        + "};\nconsole.log(JSON.stringify(out));\n"
    )
    SCRATCH.mkdir(parents=True, exist_ok=True)
    path = SCRATCH / f"practice_focus_{uuid.uuid4().hex[:8]}.js"
    path.write_text(harness, encoding="utf-8")
    try:
        proc = subprocess.run(["node", str(path)], capture_output=True, text=True, check=False)
    finally:
        path.unlink(missing_ok=True)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def layout_result() -> dict:
    return _run_helpers({
        "measures": [
            {"aspect": 1.196}, {"aspect": 1.621},
            {"aspect": 1.500}, {"aspect": 1.400},
        ],
        "options": {
            "start": 0, "end": 1, "availableWidth": 756,
            "maxHeight": 476, "minHeight": 150, "contextScale": 0.62,
        },
        "single": {
            "start": 0, "end": 0, "availableWidth": 756,
            "maxHeight": 476, "minHeight": 150, "contextScale": 0.62,
        },
        "narrow": {
            "start": 0, "end": 1, "availableWidth": 400,
            "maxHeight": 476, "minHeight": 100, "contextScale": 0.62,
        },
        "saved": {"piece": "piece-a", "left": 137, "top": 22},
        "piece": "piece-a",
    })


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available for JS checks")
def test_selected_measures_share_a_height_and_fit_together(layout_result):
    layout = layout_result["layout"]
    selected = [card for card in layout["cards"] if card["selected"]]
    context = [card for card in layout["cards"] if not card["selected"]]
    assert len(selected) == 2
    heights = {round(card["height"], 6) for card in selected}
    assert len(heights) == 1
    assert sum(card["width"] for card in selected) <= 756 + 1e-6
    assert all(card["height"] < selected[0]["height"] for card in context)
    assert all(card["width"] > 0 for card in layout["cards"])


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available for JS checks")
def test_single_and_narrow_selections_stay_bounded(layout_result):
    single = layout_result["single"]
    assert single["cards"][0]["height"] <= 476 + 1e-6
    narrow = layout_result["narrow"]
    selected = [card for card in narrow["cards"] if card["selected"]]
    assert len(selected) == 2
    assert selected[0]["height"] == selected[1]["height"]
    assert selected[0]["height"] >= 100 - 1e-6
    assert sum(card["width"] for card in selected) <= 400 + 1e-6


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available for JS checks")
def test_return_position_is_scoped_to_the_current_piece(layout_result):
    assert layout_result["restore"] == {"left": 137, "top": 22}
    assert layout_result["wrongPiece"] is None
    assert layout_result["missing"] is None


def test_focused_view_uses_fit_layout_and_centres_selection():
    render = _js_function("renderPracticeFocus")
    assert "practiceCardLayout(views" in render
    assert "requestAnimationFrame(focusPracticeSelection)" in render
    assert "strip.style.justifyContent='flex-start'" in render
    assert "strip.style.justifyContent='center'" in render
    select = _js_function("selectMeasure")
    assert "practiceFocusTransition(hit)" in select


def test_open_close_round_trip_preserves_score_offsets_and_piece():
    transition = _js_function("practiceFocusTransition")
    assert "SCORE_RETURN_POSITION={left:viewport.scrollLeft,top:viewport.scrollTop,piece:SCORE_PAGE_PIECE_ID}" in transition
    close = _js_function("closePracticeFocus")
    assert "practiceRestorePosition(SCORE_RETURN_POSITION,SCORE_PAGE_PIECE_ID" in close
    assert "viewport.scrollLeft=restorePosition.left" in close
    assert "viewport.scrollTop=restorePosition.top" in close
    # Closing restores the existing engraving; it never rebuilds or annotates it.
    assert "scorePdfHost" not in close
    assert "innerHTML" not in close


def test_resize_relayouts_the_focused_view():
    script = _script()
    assert "if(PRACTICE_RANGE) renderPracticeFocus();" in script
