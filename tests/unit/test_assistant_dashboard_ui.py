"""Focused checks for the simplified non-LLM demo UI.

These are deliberately source-level checks: the stdlib server serves one HTML
string with inline JavaScript, so the assertions pin the user-visible controls
and the single selection pathway without needing a browser.
"""
from __future__ import annotations

import re

from gradus.app.assistant_server import HTML_PAGE


def _script() -> str:
    return HTML_PAGE.split("<script>", 1)[1].split("</script>", 1)[0]


def _js_function(name: str) -> str:
    script = _script()
    match = re.search(rf"(?:async\s+)?function {name}\(", script)
    assert match, name
    tail = script[match.start():]
    next_function = re.search(r"\n(?:async\s+)?function ", tail[1:])
    return tail[: next_function.start() + 1] if next_function else tail


def test_piece_library_does_not_render_raw_measure_numbers():
    assert "measure_labels" not in HTML_PAGE
    metadata = _js_function("showPieceMetadata")
    assert "p.title" in metadata and "p.composer" in metadata
    assert "p.measure_count" in metadata


def test_removed_dashboard_controls_and_headings():
    for removed in (
        "Notation &amp; Practice Objects",
        "Clear selection",
        "Load reviewed example",
        "Passage selection",
        "hotspotDetail",
        "Hotspot '+(hs.rank",
        "dimensions: ",
    ):
        assert removed not in HTML_PAGE, removed
    # Review fixture support stays on the backend even though the button is gone.
    from gradus.app import assistant_server

    assert assistant_server.REVIEWED_PRACTICE_BUBBLES
    assert assistant_server.REVIEW_SCORE_RELATIVE_PATH.suffix == ".png"


def test_manual_controls_sit_directly_below_graph_and_legend():
    legend = HTML_PAGE.index('id="graphLegend"')
    start = HTML_PAGE.index('id="startMeasure"')
    end = HTML_PAGE.index('id="endMeasure"')
    notation = HTML_PAGE.index('id="notationSection"')
    assert legend < start < end < notation
    assert HTML_PAGE.count('id="startMeasure"') == 1
    assert HTML_PAGE.count('id="endMeasure"') == 1
    assert HTML_PAGE.count('id="passageError"') == 1


def test_hotspot_and_manual_entry_share_one_selection_path():
    script = _script()
    hotspot = _js_function("hotspotClick")
    assert "selectPassage(" in hotspot
    assert "fetch(" not in hotspot
    assert script.count("/api/passage/select") == 1
    assert 'onclick="selectPassage()"' in HTML_PAGE
    manual = _js_function("selectPassage")
    assert "startMeasure" in manual and "endMeasure" in manual
    assert "/api/passage/select" in manual


def test_selection_renders_notation_and_preserves_auto_scroll():
    manual = _js_function("selectPassage")
    assert "renderPassageNotation(" in manual
    assert "focusNotation" in manual
    assert "scrollIntoView(" in manual
    hotspot = _js_function("hotspotClick")
    assert "focusNotation:true" in hotspot


def test_analysis_progress_ui_is_visible_immediately():
    assert "Analyzing piece..." not in HTML_PAGE
    assert 'id="analysisProgress"' in HTML_PAGE
    assert 'id="analysisProgressBar"' in HTML_PAGE
    assert 'id="analysisStageLabel"' in HTML_PAGE
    assert "/api/analysis/stream" in HTML_PAGE
    analyze = _js_function("analyzePiece")
    assert "showAnalysisProgress()" in analyze
    assert "failAnalysisProgress(" in analyze
