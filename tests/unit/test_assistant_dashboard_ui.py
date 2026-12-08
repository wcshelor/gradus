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


def test_piece_library_does_not_render_measure_text():
    assert "measure_labels" not in HTML_PAGE
    metadata = _js_function("showPieceMetadata")
    assert "p.title" in metadata and "p.composer" in metadata
    assert "measure" not in metadata.lower()
    assert "p.measure_count" not in metadata
    # The dashboard's piece header is likewise title/composer only.
    analyze = _js_function("analyzePiece")
    assert "'<br>measures: '+data.measure_count" not in analyze
    assert "data.measure_count" not in analyze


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
    # One interactive selection path, plus the legacy preloader's batch fetch.
    assert script.count("/api/passage/select") == 2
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


def test_note_emphasis_css_and_handlers():
    script = _script()
    assert ".p-score-svg svg g.note.is-emboldened .notehead use" in HTML_PAGE
    assert ".p-score-svg svg g.flag.is-emboldened use" in HTML_PAGE
    hover = _js_function("setBubbleHover")
    assert "HOVERED_BUBBLE" in hover
    assert "updateNoteEmphasis()" in hover
    emphasis = _js_function("updateNoteEmphasis")
    assert "closest('g.chord')" in emphasis
    assert "--em-ink" in emphasis
    assert "darkenHex(b.color, .58)" in emphasis
    assert "is-emboldened" in emphasis
    tray = _js_function("renderBubbleTray")
    assert "updateNoteEmphasis();" in tray


def test_review_example_uses_inline_svg_with_png_fallback():
    load = _js_function("loadBubbles")
    assert "/api/review-score.svg" in load
    assert 'class="p-score-svg"' in load
    assert "/api/review-score" in load

    from gradus.app import assistant_server

    svg_path = assistant_server._REPO_ROOT / assistant_server.REVIEW_SCORE_SVG_RELATIVE_PATH
    assert svg_path.is_file()
    for bubble in assistant_server.REVIEWED_PRACTICE_BUBBLES:
        assert bubble["note_ids"]
        for focus in bubble["focuses"]:
            assert focus["note_ids"]


def test_idea_note_ids_maps_events_to_written_notes():
    from types import SimpleNamespace

    from gradus.app.assistant_server import _idea_note_ids

    events = [
        SimpleNamespace(event_id="e1", source_note_ids=("n1", "n2")),
        SimpleNamespace(event_id="e2", source_note_ids=("n3",)),
    ]
    ideas = [{
        "idea_id": "idea_1",
        "event_ids": ["e1", "e2", "missing"],
        "occurrence_ids": ["mo:1"],
    }]
    by_idea, by_occurrence = _idea_note_ids(ideas, events)
    assert by_idea["idea_1"] == ["n1", "n2", "n3"]
    assert by_occurrence["mo:1"] == ["n1", "n2", "n3"]


def test_analysis_progress_ui_is_visible_immediately():
    assert "Analyzing piece..." not in HTML_PAGE
    assert 'id="analysisProgress"' in HTML_PAGE
    assert 'id="analysisProgressBar"' in HTML_PAGE
    assert 'id="analysisStageLabel"' in HTML_PAGE
    assert "/api/analysis/stream" in HTML_PAGE
    analyze = _js_function("analyzePiece")
    assert "showAnalysisProgress()" in analyze
    assert "failAnalysisProgress(" in analyze


def test_score_corner_overlay_keeps_the_score_readable():
    viewport = HTML_PAGE.index('id="scoreViewport"')
    measure_layer = HTML_PAGE.index('id="measureLayer"')
    overlay = HTML_PAGE.index('id="analysisProgress"')
    assert viewport < measure_layer < overlay
    assert ".score-viewport{position:relative" in HTML_PAGE
    assert "overflow:auto" in HTML_PAGE
    css = HTML_PAGE.split("<style>", 1)[1].split("</style>", 1)[0]
    overlay_rule = css[css.index(".analysis-overlay{"):css.index(".analysis-overlay[hidden]")]
    assert "position:absolute" in overlay_rule
    assert "top:10px" in overlay_rule and "right:10px" in overlay_rule
    assert "width:190px" in overlay_rule
    assert "pointer-events:none" in overlay_rule
    assert "z-index:3" in overlay_rule
    assert ".measure-layer{position:absolute;inset:0;z-index:2;pointer-events:none}" in css
    assert ".measure-layer.is-ready .measure-hit{pointer-events:auto;cursor:pointer}" in css
    assert 'id="analysisPercent"' in HTML_PAGE
    assert 'id="analysisStageLabel"' in HTML_PAGE


def test_overlay_progress_transitions_use_real_events_and_all_statuses():
    load = _js_function("loadAnalysis")
    assert "/api/analysis/stream" in load
    assert "event.type === 'analysis_progress'" in load
    assert "updateAnalysisProgress(event.progress)" in load
    update = _js_function("updateAnalysisProgress")
    # Real, monotonic percentage and the current stage label from the contract.
    assert "Math.max(pct, Number(bar.value)||0)" in update
    assert "p.message || p.stage" in update
    assert "p.status === 'failed'" in update
    assert "p.status === 'cached'" in update
    assert "p.status === 'completed' && p.stage === 'complete'" in update
    complete = _js_function("completeAnalysisProgress")
    assert "is-complete" in complete and "'100%'" in complete
    failed = _js_function("failAnalysisProgress")
    assert "is-failed" in failed
    assert "analysisPercent" not in failed  # failure never advances the bar
    reset = _js_function("showAnalysisProgress")
    assert "bar.value = 0" in reset and "'0%'" in reset


def test_measure_interaction_gate_requires_analysis_and_geometry():
    script = _script()
    gate = _js_function("setMeasureInteractionReady")
    assert "ANALYSIS_READY && !!MEASURE_GEOMETRY" in gate
    assert "layer.classList.toggle('is-ready', ready)" in gate
    assert "aria-hidden" in gate
    # ad2.1 supplies geometry through ScorePdfInfo.geometry via the passing
    # endpoint; the client never fabricates bounds when it is unavailable.
    geometry = _js_function("adoptMeasureGeometry")
    assert "geometry.measures" in geometry
    assert "setMeasureInteractionReady()" in geometry
    assert "/api/score/geometry?piece_id=" in script
    assert "data.geometry || data.measure_geometry" in script
    load = _js_function("loadAnalysis")
    assert "ANALYSIS_READY = true" in load
    assert "setMeasureInteractionReady()" in load
    assert "data.measure_geometry" in load
    # Readiness changes in place; no reload is used to activate interaction.
    assert "location.reload" not in script
    assert "window.location.reload" not in script
    assert "window.location.href =" not in script


def test_measure_hits_consume_the_ad2_1_geometry_contract():
    # The detailed alignment and selection checks live in
    # test_assistant_measure_targets.py; keep the core contract guard here.
    boxes = _js_function("scoreHitBoxes")
    assert "measure.canonical_measure_id" in boxes
    assert "measure.placements" in boxes
    assert "placement.bounds_normalized" in boxes
    assert "scorePageHeights(" in boxes
    adopt = _js_function("adoptMeasureGeometry")
    assert "geometry.schema || geometry.schema_version" in adopt


def test_score_stays_open_while_analysis_runs_and_finishes():
    open_view = _js_function("openScoreView")
    assert "scoreView').style.display = ''" in open_view
    assert "showAnalysisProgress()" in open_view
    open_piece = _js_function("openPiece")
    assert "openScoreView(pid, data)" in open_piece
    assert "startAnalysisPolling()" in open_piece
    assert "dashboardView').style.display = ''" not in open_piece
    poll = _js_function("pollAnalysis")
    assert "updateAnalysisProgress(" in poll
    assert "loadAnalysis(currentPiece)" in poll
    load = _js_function("loadAnalysis")
    assert "completeAnalysisProgress()" not in load  # driven by real stream events
    assert "updateAnalysisProgress({progress:1, status:'completed'" in load
