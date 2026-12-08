"""Thin local web UI: chat + score/selection, uses headless orchestrator.

No secrets in browser — provider credentials never exposed.
Rendered claims use validated IDs only.
"""
from __future__ import annotations

import errno
import json
import mimetypes
import socket
import threading
import uuid
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, quote, urlparse

from gradus.assistant.contracts import AssistantRequest
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.piece_catalog import PieceCatalog
from gradus.assistant.analysis_progress import AnalysisProgressTracker
from gradus.assistant.analysis_runner import run_piece_analysis
from gradus.assistant.dashboard_analysis import build_dashboard_analysis, DashboardAnalysis
from gradus.assistant.score_pdf import ScorePdfError, resolve_score_pdf
from gradus.assistant.providers.factory import get_provider
from gradus.assistant.score_registry import ScoreRegistry
from gradus.learner_context.store import LearnerStore
from gradus.learner_context.difficulty_store import DifficultyStore
from gradus.knowledge.retriever import KnowledgeRetriever
from gradus.assistant.fixtures import fixture_clean_two_measures, fixture_empty, fixture_cross_barline


# Simple fixture registry for demo
FIXTURES = {
    "clean_11_12": fixture_clean_two_measures(),
    "empty": fixture_empty(),
    "cross_barline": fixture_cross_barline(),
}

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _analysis_error_message(exc: Exception) -> str:
    """Replace cryptic XML parser failures with an actionable demo message."""
    text = str(exc)
    if "expat" in text.lower() or "xml.parsers" in text:
        return (
            "Cannot parse MusicXML in this Python environment (broken expat). "
            "Restart the demo with the repository .venv interpreter."
        )
    return text


def _score_error_message(exc: Exception) -> str:
    """Turn a score-open failure into an actionable piece-library message."""
    return (
        f"Could not open this score ({_analysis_error_message(exc)}). "
        "Choose another piece or add a valid MusicXML/MXL file."
    )


# Analysis for the piece-library flow runs off the request thread so the PDF
# stays readable and scrollable while it works. State is keyed by
# (session, piece) so reopening a piece attaches to its existing run.
_BACKGROUND_ANALYSES_LOCK = threading.Lock()
_BACKGROUND_ANALYSES: dict[tuple[str, str], dict] = {}
# Score catalog caches are process-wide; keep background runs serialised.
_ANALYSIS_WORK_LOCK = threading.Lock()


def _analysis_key(session_id: str, piece_id: str) -> tuple[str, str]:
    return session_id, piece_id


def _record_analysis_event(state: dict, event) -> None:
    detail = event.to_dict()
    with _BACKGROUND_ANALYSES_LOCK:
        state["progress"] = max(
            float(state.get("progress") or 0.0), float(detail.get("progress") or 0.0)
        )
        if detail.get("stage"):
            state["stage"] = detail["stage"]
        if detail.get("message"):
            state["message"] = detail["message"]
        if detail.get("error"):
            state["error"] = detail["error"]
        if detail.get("status") == "failed":
            state["status"] = "failed"
        events = state.setdefault("events", [])
        events.append(detail)
        if len(events) > 30:
            del events[:-30]


def _run_background_analysis(key: tuple[str, str], session_id: str, piece_id: str) -> None:
    with _ANALYSIS_WORK_LOCK:
        with _BACKGROUND_ANALYSES_LOCK:
            state = _BACKGROUND_ANALYSES.get(key)
        if state is None:
            return
        tracker = AnalysisProgressTracker(
            run_id=str(state["run_id"]),
            on_emit=lambda event: _record_analysis_event(state, event),
        )
        try:
            result = run_piece_analysis(
                piece_id, catalog=catalog, tracker=tracker, complete=False
            )
            Handler._store_analysis_in_session(get_session(session_id), result)
            # Report 100% only once the dashboard payload has been stored.
            result.complete()
            with _BACKGROUND_ANALYSES_LOCK:
                state["status"] = "completed"
                state["progress"] = 1.0
                state["stage"] = "complete"
                state["message"] = "Analysis ready"
        except Exception as exc:
            with _BACKGROUND_ANALYSES_LOCK:
                state["status"] = "failed"
                state["error"] = _analysis_error_message(exc)
                state["message"] = f"Analysis failed: {state['error']}"


def _start_background_analysis(session_id: str, piece_id: str, revision: str | None) -> dict:
    """Start one analysis, or attach to an existing run for the same score."""
    key = _analysis_key(session_id, piece_id)
    with _BACKGROUND_ANALYSES_LOCK:
        existing = _BACKGROUND_ANALYSES.get(key)
        if (
            existing is not None
            and existing.get("revision") == revision
            and existing.get("status") in ("running", "completed")
        ):
            return dict(existing)
        state = {
            "piece_id": piece_id,
            "revision": revision,
            "run_id": f"analysis_{uuid.uuid4().hex}",
            "status": "running",
            "progress": 0.0,
            "stage": "loading_score",
            "message": "Starting analysis…",
            "error": None,
            "events": [],
        }
        _BACKGROUND_ANALYSES[key] = state
    worker = threading.Thread(
        target=_run_background_analysis,
        args=(key, session_id, piece_id),
        name=f"gradus-analysis-{piece_id}",
        daemon=True,
    )
    worker.start()
    return dict(state)


def _background_analysis_snapshot(session_id: str, piece_id: str) -> dict:
    with _BACKGROUND_ANALYSES_LOCK:
        return dict(_BACKGROUND_ANALYSES.get(_analysis_key(session_id, piece_id)) or {})


# Hand-authored Practice Object view for the reviewed OK00181 excerpt. This is
# owner reading from docs/assistant_demo_practice_object_review.md, not analysis
# output. Regions are approximate percentages of the existing review PNG.
REVIEW_SCORE_RELATIVE_PATH = Path(
    "artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/"
    "random_OK00181_i042-045.png"
)
# The same review excerpt was retained as Verovio SVG. Its note groups carry
# stable ids (n450-n478), so the hand-authored bubbles below can name the notes
# they highlight. This is owner reading, not automatic Practice Object data.
REVIEW_SCORE_SVG_RELATIVE_PATH = REVIEW_SCORE_RELATIVE_PATH.with_suffix(".svg")
REVIEWED_PRACTICE_BUBBLES = [
    {
        "id": "bass", "number": 1, "column": "left",
        "name": "Complete bass line", "kicker": "Left hand · mm. 42–45",
        "blurb": "One continuous line under the whole passage.",
        "detail": "The left-hand note in each bar carries the harmony. Treat the four bars as one shape from the first low note to the last.",
        "color": "#0f766e", "soft": "#e9f5f2",
        "region": {"left": 11.5, "top": 57, "width": 85.5, "height": 32},
        "anchor": {"left": 26, "top": 70},
        "focuses": [
            {"id": "bass-early", "label": "mm. 42–43", "region": {"left": 11.5, "top": 57, "width": 29.7, "height": 32},
             "note_ids": ["n457", "n458", "n465", "n466"]},
            {"id": "bass-late", "label": "mm. 44–45", "region": {"left": 41.3, "top": 57, "width": 55.7, "height": 32},
             "note_ids": ["n471", "n472", "n478"]},
        ],
        "note_ids": ["n457", "n458", "n465", "n466", "n471", "n472", "n478"],
        "occurrence_ids": [],
    },
    {
        "id": "melody", "number": 2, "column": "left",
        "name": "Right-hand melody", "kicker": "m. 42 · E–F–G–E–D",
        "blurb": "The opening five-note idea in the treble staff.",
        "detail": "Learn the first bar's melody as one rising-then-falling shape before putting the bass underneath it.",
        "color": "#c2740a", "soft": "#fdf1dd",
        "region": {"left": 12.4, "top": 12.5, "width": 28.8, "height": 30.5},
        "anchor": {"left": 24, "top": 26},
        "focuses": [],
        "note_ids": ["n450", "n451", "n452", "n453", "n454", "n455", "n456"],
        "occurrence_ids": [],
    },
    {
        "id": "sixteenths", "number": 3, "column": "right",
        "name": "Sixteenth-note section", "kicker": "Right hand · mm. 43–44",
        "blurb": "The faster middle passage of short note groups.",
        "detail": "Keep the small groups even and the notes clear. Practise the two middle bars as one connected section.",
        "color": "#6d4bd0", "soft": "#f0ebfb",
        "region": {"left": 41.3, "top": 12.5, "width": 36.8, "height": 30.5},
        "anchor": {"left": 59, "top": 26},
        "focuses": [
            {"id": "sixteenths-43", "label": "m. 43", "region": {"left": 41.3, "top": 12.5, "width": 19.8, "height": 30.5},
             "note_ids": ["n459", "n460", "n461", "n462", "n463", "n464"]},
            {"id": "sixteenths-44", "label": "m. 44", "region": {"left": 61.2, "top": 12.5, "width": 16.9, "height": 30.5},
             "note_ids": ["n467", "n468", "n469", "n470"]},
        ],
        "note_ids": ["n459", "n460", "n461", "n462", "n463", "n464", "n467", "n468", "n469", "n470"],
        "occurrence_ids": [],
    },
    {
        "id": "final", "number": 4, "column": "right",
        "name": "Final measure", "kicker": "Right hand · m. 45",
        "blurb": "The closing bar, after the sixteenth-note section.",
        "detail": "A short beamed figure settles onto a longer note — the local ending of the right-hand line.",
        "color": "#c03a63", "soft": "#fbeaf0",
        "region": {"left": 78.2, "top": 12.5, "width": 18.7, "height": 30.5},
        "anchor": {"left": 88, "top": 26},
        "focuses": [],
        "note_ids": ["n473", "n474", "n475", "n476", "n477"],
        "occurrence_ids": [],
    },
]


def _idea_note_ids(ideas, events):
    """Map practice ideas and their occurrences to the written note ids in the SVG.

    The passage renderer already uses ``event.source_note_ids`` to colour note
    groups. Reusing the same mapping keeps bubble emphasis tied to the notes
    actually engraved, rather than to approximate overlay geometry.
    """
    event_by_id = {getattr(e, "event_id", None): e for e in (events or [])}
    by_idea: dict[str, list[str]] = {}
    by_occurrence: dict[str, list[str]] = {}
    for idea in ideas or []:
        note_ids: list[str] = []
        for event_id in idea.get("event_ids") or ():
            event = event_by_id.get(event_id)
            if event is None:
                continue
            for written_id in getattr(event, "source_note_ids", ()) or ():
                written_id = str(written_id)
                if written_id not in note_ids:
                    note_ids.append(written_id)
        idea_id = str(idea.get("idea_id") or "")
        by_idea[idea_id] = note_ids
        for occurrence_id in idea.get("occurrence_ids") or ():
            by_occurrence[str(occurrence_id)] = note_ids
    return by_idea, by_occurrence


HTML_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Gradus Assistant</title>
<style>
body{font-family:system-ui;max-width:1100px;margin:20px auto;display:flex;gap:16px}
#left{flex:1;border:1px solid #ddd;padding:12px;max-height:90vh;overflow:auto}
#right{flex:2;border:1px solid #ddd;padding:12px;display:flex;flex-direction:column;max-height:90vh}
#chat{flex:1;overflow:auto;border:1px solid #eee;padding:8px;margin-bottom:8px;background:#fafafa}
.loading{background:#f3f3f3;color:#444;border:1px solid #ddd}
.loading:before{content:'';display:inline-block;width:10px;height:10px;border:2px solid #aaa;border-top-color:#333;border-radius:50%;margin-right:8px;animation:spin .8s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.analysis-progress{margin:8px 0;padding:8px;border:1px solid #ddd;border-radius:6px;background:#fafafa;font-size:0.9em}
.analysis-progress progress{width:100%;height:14px;margin:5px 0}
.analysis-progress.is-failed{border-color:#c00;color:#a00}
/* Score-centred view: the PDF stays scrollable and the progress overlay is a
   small read-only chip in its top-right corner, never over the reading area. */
.score-view{position:relative;display:flex;flex-direction:column;gap:8px;max-height:90vh}
.score-toolbar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;font-size:0.9em}
.score-viewport{position:relative;flex:1;min-height:0;height:calc(88vh - 60px);overflow-x:auto;overflow-y:hidden;border:1px solid #ddd;border-radius:8px;background:#fff;overscroll-behavior-x:contain}
.score-canvas{position:relative;width:max-content;height:100%;padding:0;box-sizing:border-box}
.score-pdf-host{height:100%;width:max-content;display:flex;flex-direction:row;align-items:flex-start;gap:0;color:#657084;background:#fff}
/* Render the page SVGs directly: browser PDF-plugin chrome and page margins
   caused clipping artifacts. Pages now form one horizontally scrollable strip. */
.score-page{position:relative;flex:none;overflow:hidden;background:#fff;box-sizing:border-box}
.score-page:not(:last-child){border-right:1px solid rgba(0,0,0,.24)}
.score-page img{display:block;width:100%;height:100%;object-fit:fill}
.measure-layer{position:absolute;inset:0;z-index:2;pointer-events:none}
.measure-hit{position:absolute;appearance:none;padding:0;margin:0;background:transparent;color:inherit;box-sizing:border-box;border:1px solid transparent;border-radius:2px}
.measure-layer.is-ready .measure-hit{pointer-events:auto;cursor:pointer}
.measure-layer.is-ready .measure-hit:hover{border-color:rgba(31,119,180,.75);background:rgba(31,119,180,.08)}
.measure-layer.is-ready .measure-hit.is-selected{border:2px solid rgba(31,119,180,.95);background:rgba(31,119,180,.14);box-shadow:0 0 0 2px rgba(255,255,255,.55)}
.measure-layer.is-ready .measure-hit.is-flagged{border-left:2px solid rgba(200,110,30,.85)}
.measure-hit.is-flagged::after{content:'';position:absolute;top:3px;right:3px;width:6px;height:6px;border-radius:50%;background:rgba(200,110,30,.85);box-shadow:0 0 0 2px rgba(255,255,255,.7)}
.measure-layer.is-ready .measure-hit:focus-visible{outline:2px solid #1f77b4;outline-offset:1px}
.practice-focus{position:fixed;inset:0;z-index:20;background:rgba(20,27,36,.94);color:#f7f8fa;display:flex;flex-direction:column;padding:18px 22px;opacity:0;transition:opacity .28s ease}
.practice-focus.is-open{opacity:1}
.practice-focus[hidden]{display:none}
.practice-focus-toolbar{display:flex;align-items:center;gap:12px;min-height:44px}
.practice-focus-toolbar .practice-range-label{flex:1;text-align:center;font-weight:650;font-size:1.05em}
.practice-focus-status{position:absolute;left:50%;top:70px;transform:translateX(-50%);padding:4px 9px;border-radius:999px;background:rgba(222,157,86,.2);color:#ffd39e;font-size:.8em;white-space:nowrap}
.practice-focus-status[hidden]{display:none}
.practice-focus button{border:1px solid rgba(255,255,255,.3);border-radius:8px;background:rgba(255,255,255,.1);color:inherit;padding:8px 12px;font-size:1em}
.practice-focus button:hover:not(:disabled){background:rgba(255,255,255,.2)}
.practice-focus button:disabled{opacity:.35;cursor:default}
.practice-focus button:focus-visible{outline:2px solid #9ed5ff;outline-offset:2px}
.practice-focus-strip{flex:1;min-height:0;display:flex;align-items:center;justify-content:center;gap:10px;overflow-x:auto;padding:16px 3vw}
.practice-measure-card{flex:none;display:flex;align-items:center;justify-content:center;background:#fff;border-radius:7px;overflow:hidden;box-shadow:0 8px 26px rgba(0,0,0,.24);transition:opacity .28s ease,transform .62s cubic-bezier(.16,1,.3,1);transform:scale(.93);opacity:.42}
.practice-measure-card.is-selected{opacity:1;transform:translate(0,0) scale(1);transform-origin:top left}
.practice-measure-card.is-selected.is-arrived{transition:transform .62s cubic-bezier(.16,1,.3,1),opacity .28s ease;transform:translate(0,0) scale(1)}
.practice-focus:not(.is-open) .practice-measure-card:not(.is-selected){opacity:0;transform:translateY(12px) scale(.93)}
.practice-measure-card svg{display:block;width:100%;height:100%}
.practice-measure-card img{width:100%;height:100%;object-fit:contain}
.practice-measure-card-label{position:absolute;align-self:flex-end;margin-bottom:8px;color:#526174;background:rgba(255,255,255,.9);padding:2px 6px;border-radius:4px;font-size:12px}
.practice-expand{flex:none!important;border-radius:50%!important;width:38px;height:38px;padding:0!important;font-size:20px!important}
.practice-neighbor{font-size:.85em;color:#aab5c2;text-align:center;margin:0 0 6px}
.practice-nav{display:flex;align-items:center;gap:8px}
.practice-context{font-size:.82em;color:#b8c2cf;margin-left:12px}
.score-view.is-focused .score-viewport{opacity:0;pointer-events:none;transition:opacity .2s ease}
@media (prefers-reduced-motion:reduce){.practice-focus,.practice-measure-card,.score-viewport{transition:none!important}}
.analysis-overlay{position:absolute;top:10px;right:10px;width:190px;max-width:calc(100% - 20px);z-index:3;pointer-events:none;background:rgba(255,255,255,.95);border:1px solid #d6d6d6;border-radius:8px;box-shadow:0 2px 10px rgba(0,0,0,.12);padding:7px 9px;font-size:0.78em;line-height:1.3;transition:opacity .15s,transform .15s}
.analysis-overlay.is-subtle{width:148px;padding:5px 7px;background:rgba(255,255,255,.78);border-color:rgba(214,214,214,.7);box-shadow:0 1px 5px rgba(0,0,0,.08);opacity:.68;font-size:.7em}
.analysis-overlay.is-subtle .analysis-percent{font-size:1.1em}
.analysis-overlay.is-subtle progress{height:5px;margin:3px 0 0}
.analysis-overlay[hidden]{display:none}
.analysis-overlay .analysis-percent{font-size:1.25em;font-weight:750;font-variant-numeric:tabular-nums}
.analysis-overlay .analysis-stage{margin-top:2px;color:#333}
.analysis-overlay progress{width:100%;height:7px;margin:5px 0 0}
.analysis-overlay.is-cached .analysis-stage,.analysis-overlay.is-complete .analysis-stage{color:#266}
.analysis-overlay.is-complete{opacity:.72;transform:scale(.96);transform-origin:top right}
.analysis-overlay.is-failed{border-color:#c00;color:#a00;opacity:1;transform:none}
.score-preparing{position:absolute;inset:48px 0 0;z-index:5;display:flex;align-items:center;justify-content:center;background:rgba(245,247,249,.9);backdrop-filter:blur(2px)}
.score-preparing[hidden]{display:none}
.score-preparing-card{width:min(320px,calc(100% - 40px));padding:18px 20px;border:1px solid #dfe3e8;border-radius:12px;background:rgba(255,255,255,.96);box-shadow:0 6px 24px rgba(30,45,60,.12);color:#354252;text-align:center}
.score-preparing-card progress{display:block;width:100%;height:8px;margin-top:12px;accent-color:#557da6}
/* The first screen is the piece list, not a dropdown plus an Analyze button. */
#pieceList{display:flex;flex-direction:column;gap:8px;margin:8px 0 12px}
.piece-item{display:flex;flex-direction:column;align-items:flex-start;gap:2px;text-align:left;padding:11px 14px;border:1px solid #d8d8d8;border-radius:9px;background:#fff;color:#243447;transition:border-color .12s,background .12s,transform .12s}
.piece-item:hover{border-color:#4a78a8;background:#f5f9fd;transform:translateX(2px)}
.piece-title{font-weight:700;font-size:1em}
.piece-composer{font-size:0.82em;color:#66717b}
.score-error{padding:14px;max-width:640px;margin:32px auto;border:1px solid #e0b4b4;border-radius:8px;background:#fff7f7;color:#8a2020;line-height:1.5}
.score-error code{background:#f4e7e7;padding:1px 4px;border-radius:3px}
.msg{margin:6px 0;padding:6px;border-radius:6px}
.user{background:#eef}
.assistant{background:#efe}
pre{white-space:pre-wrap;background:#f6f6f6;padding:8px}
.badge{background:#eef;padding:2px 6px;border-radius:4px;font-size:0.85em;margin:2px;display:inline-block}
button{cursor:pointer}
.graph-check{margin-right:12px;font-size:0.9em}
.hotspot{cursor:pointer;fill:rgba(255,165,0,0.25);stroke:#c60}
.hotspot:hover{fill:rgba(255,165,0,0.45)}
input[type=text]{padding:4px}
/* Practice Object bubble concept: notation in the centre, bubbles around it. */
.p-head{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0}
.p-badge{background:#fdf3dc;color:#8a5a00;border:1px solid #e4c98f;padding:2px 7px;border-radius:999px;font-size:0.8em}
.practice-stage{position:relative;display:grid;grid-template-columns:minmax(185px,1fr) minmax(500px,2.8fr) minmax(185px,1fr);gap:14px;align-items:center}
.p-col{display:flex;flex-direction:column;gap:12px;z-index:2}
.p-bubble{--c:#888;--soft:#eee;position:relative;display:block;text-align:left;padding:10px 11px 10px 38px;border:1.5px solid var(--c);border-radius:16px 16px 16px 5px;background:#fffdfa;box-shadow:0 4px 12px rgba(0,0,0,.06);cursor:pointer;transition:transform .12s,box-shadow .12s;color:#263348}
.p-bubble:hover{transform:translateY(-2px);box-shadow:0 8px 18px rgba(0,0,0,.12)}
.p-bubble.is-selected{background:var(--soft);box-shadow:0 0 0 3px rgba(0,0,0,.04),0 6px 16px rgba(0,0,0,.1)}
.p-bubble.is-selected::after{content:'✓';position:absolute;top:7px;right:9px;color:var(--c);font-weight:800}
.p-num{position:absolute;left:9px;top:10px;width:22px;height:22px;border-radius:50%;background:var(--c);color:#fff;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:800}
.p-kicker{font-size:9px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:var(--c)}
.p-name{font-size:14px;font-weight:750;line-height:1.2}
.p-blurb{font-size:11px;color:#66717b;margin-top:3px}
.p-focus{margin-top:7px;padding-top:6px;border-top:1px dashed rgba(0,0,0,.18);display:flex;gap:5px;flex-wrap:wrap}
.p-focus-label{font-size:9px;color:#66717b;width:100%;font-weight:700}
.p-chip{border:1px solid var(--c);background:#fff;color:var(--c);border-radius:999px;padding:2px 7px;font-size:10px;font-weight:700;cursor:pointer}
.p-chip.is-active{background:var(--c);color:#fff}
.p-score-frame{position:relative;border:1px solid #ddd;border-radius:10px;background:#fff;padding:6px;min-height:110px;z-index:1}
.p-score{display:block;width:100%;height:auto}
.p-region{position:absolute;border:2px solid var(--c);background:rgba(0,0,0,.06);border-radius:6px;opacity:.18;pointer-events:none;transition:opacity .12s}
.p-region.is-active{opacity:1}
.p-region.is-hover{opacity:.55}
.p-score-svg svg{display:block;width:100%;height:auto}
/* Emphasised notes keep their bubble hue but get darker and heavier. */
.p-score-svg svg g.note.is-emboldened .notehead use,
.p-score-svg svg g.flag.is-emboldened use{
  fill:var(--em-ink) !important;
  stroke:var(--em-ink) !important;
  stroke-width:80;
  paint-order:stroke fill;
}
.p-dot{position:absolute;left:-8px;top:-9px;width:18px;height:18px;border-radius:50%;background:var(--c);color:#fff;font-size:10px;font-weight:800;line-height:18px;text-align:center;opacity:.72}
.p-region.is-active .p-dot{opacity:1}
.p-focus-region{position:absolute;border:3px dashed var(--c);background:rgba(0,0,0,.08);border-radius:6px;pointer-events:none}
.p-focus-region span{position:absolute;left:3px;bottom:3px;background:var(--c);color:#fff;font-size:9px;font-weight:700;padding:2px 5px;border-radius:4px}
.p-connectors{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:3;overflow:visible}
.p-note{font-size:0.8em;color:#657084;margin-top:6px}
.p-tray-title{font-weight:700;font-size:0.95em;margin-bottom:5px}
.p-cards{display:flex;gap:8px;flex-wrap:wrap;min-height:32px}
.p-card{--c:#888;display:flex;gap:8px;align-items:flex-start;border:1px solid var(--c);background:#fafafa;border-radius:9px;padding:7px 9px;max-width:330px}
.p-swatch{width:10px;height:10px;border-radius:50%;background:var(--c);margin-top:3px;flex:none}
.p-card-name{font-size:12px;font-weight:750}
.p-card-detail{font-size:10px;color:#66717b;margin-top:2px}
.p-card-focus{font-size:10px;font-weight:700;color:var(--c);margin-top:2px}
.p-empty{font-size:0.85em;color:#657084;font-style:italic}
.p-overlap{margin-top:7px;border-left:3px solid #c03a63;background:#fdf1f5;color:#7d2743;padding:6px 9px;font-size:0.8em;border-radius:0 6px 6px 0}
@media (max-width: 1000px){
  .practice-stage{grid-template-columns:1fr}
  .p-col{flex-direction:row;flex-wrap:wrap}
  .p-col .p-bubble{flex:1 1 200px}
  .p-connectors{display:none}
}
@media (max-width: 900px){
  body{flex-direction:column}
  #right{max-height:none}
  #chatPanelToggle{display:block}
}
</style></head><body>
<div id="scoreView" class="score-view" style="display:none">
<div class="score-toolbar">
<button onclick="backToLibrary()">Back to piece library</button>
<button onclick="showDashboard()">Difficulty graph</button>
<strong id="scoreTitle"></strong>
<span id="scoreStatus" role="status"></span>
<span id="scoreSelectionInfo" role="status" aria-live="polite"></span>
</div>
<div id="scorePreparing" class="score-preparing" role="status" aria-live="polite" hidden>
<div class="score-preparing-card"><strong id="scorePreparingTitle">Preparing score…</strong><progress id="scorePreparingBar" max="100" value="12"></progress></div>
</div>
<div id="scoreViewport" class="score-viewport">
<div id="scoreCanvas" class="score-canvas">
<div id="scorePdfHost" class="score-pdf-host">Loading score…</div>
<div id="measureLayer" class="measure-layer" aria-hidden="true"></div>
</div>
<div id="analysisProgress" class="analysis-progress analysis-overlay" role="status" aria-live="polite" hidden>
<div id="analysisPercent" class="analysis-percent">0%</div>
<div id="analysisStageLabel" class="analysis-stage">Starting analysis…</div>
<progress id="analysisProgressBar" max="100" value="0"></progress>
</div>
</div>
</div>
<section id="practiceFocus" class="practice-focus" aria-label="Focused measure view" aria-hidden="true" hidden>
<div class="practice-focus-toolbar">
<div class="practice-nav"><button id="practicePrevious" type="button" aria-label="Shift selected range one measure earlier" onclick="shiftPracticeRange(-1)">←</button><button id="practiceExpandLeft" class="practice-expand" type="button" aria-label="Add preceding measure" onclick="expandPracticeRange(-1)">+</button></div>
<span id="practiceRangeLabel" class="practice-range-label" aria-live="polite"></span>
<span id="practiceContext" class="practice-context"></span>
<div class="practice-nav"><button id="practiceExpandRight" class="practice-expand" type="button" aria-label="Add following measure" onclick="expandPracticeRange(1)">+</button><button id="practiceNext" type="button" aria-label="Shift selected range one measure later" onclick="shiftPracticeRange(1)">→</button></div>
<button id="practiceFocusClose" type="button" aria-label="Close focused view" onclick="closePracticeFocus()">×</button>
</div>
<div id="practiceFocusStatus" class="practice-focus-status" role="status" aria-live="polite" hidden>Flagged difficult passage</div>
<div id="practiceSelectionWarning" class="practice-focus-status" role="status" aria-live="polite" style="top:102px;background:rgba(190,75,75,.22);color:#ffc0c0" hidden></div>
<div id="practiceFocusStrip" class="practice-focus-strip" aria-label="Measures in selected passage"></div>
</section>
<div id="libraryView">
<h2>Piece library</h2>
<p style="margin:0 0 10px;color:#657084;font-size:0.9em">Choose a score to open it. Analysis starts in the background.</p>
<div id="pieceList" role="list" aria-label="Available pieces"><div class="loading">Loading pieces…</div></div>
<div id="pieceInfo"></div>
<div id="libraryStatus" role="status" aria-live="polite"></div>
<div style="margin-top:10px">
<button onclick="document.getElementById('fileInput').click()">Add New Piece</button>
<input id="fileInput" type="file" accept=".musicxml,.xml,.mxl" style="display:none" onchange="addPiece(this)">
</div>
</div>
<div id="dashboardView" style="display:none">
<button onclick="backToLibrary()">Back to piece library</button>
<div id="graphSection" style="margin:10px 0">
<h3>Difficulty graph</h3>
<div id="graphStatus" class="loading">Loading analysis...</div>
<svg id="difficultyGraph" viewBox="0 0 900 260" preserveAspectRatio="none" style="width:100%;height:260px;border:1px solid #ddd;background:#fff"></svg>
<div id="graphLegend" style="margin-top:6px"></div>
<div id="passageControls" style="margin-top:6px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:0.9em">
<label>From <input id="startMeasure" type="text" placeholder="start measure" size="10" aria-label="Start measure"></label>
<label>To <input id="endMeasure" type="text" placeholder="end measure" size="10" aria-label="End measure"></label>
<button type="button" onclick="selectPassage()">Select passage</button>
<span id="passageError" style="color:#b00"></span>
</div>
<div id="nearbyMeasures" style="font-size:0.9em;margin-top:4px"></div>
</div>
<section id="notationSection" style="scroll-margin-top:16px">
<div id="practiceStage" class="practice-stage">
<div class="p-col" id="bubbleColLeft"></div>
<div id="notationPanel" class="p-score-frame">No notation rendered.</div>
<div class="p-col" id="bubbleColRight"></div>
<svg id="bubbleConnectors" class="p-connectors" aria-hidden="true"></svg>
</div>
<div id="practiceIdeas" style="margin-top:10px"></div>
</section>
<details id="objectDetails" style="margin-top:10px">
<summary>Objects in passage (optional selection for exercises)</summary>
<div id="objectList">Select a passage to see objects.</div>
<div style="margin:6px 0;display:flex;gap:6px;flex-wrap:wrap">
<button onclick="selectAllObjects()">Select all objects</button>
<button onclick="clearObjectSelection()">Clear object selection</button>
<button onclick="generateExercises()">Generate exercises</button>
</div>
</details>
<h3>Exercises</h3>
<div id="exercisePanel">No exercises yet.</div>
<div style="margin-top:6px">
<label><input type="checkbox" id="includeIndividual"> Include individual breakdowns for multiple objects</label>
</div>
<div style="display:flex;gap:16px">
<div id="left" style="flex:1">
<h3>Piece</h3>
<div id="dashboardPiece"></div>
<h3>Selection</h3>
<div id="selectionInfo">No selection yet.</div>
<h4>Difficulty annotations</h4>
<div id="diffs"></div>
<h4>Saved context</h4>
<label><input type="checkbox" id="allowContext" checked> use saved context</label>
</div>
<div id="right" style="flex:2">
<h3>Conversation</h3>
<div id="chat"></div>
<textarea id="chatInput" rows="3" style="width:100%" placeholder="Ask about the piece..."></textarea><br>
<button id="sendButton" onclick="send()">Send</button>
<label><input type="checkbox" id="debugMode" checked> show request steps</label>
<button onclick="resetSession()">Reset conversation</button>
<h4>Evidence highlights</h4><div id="highlights"></div>
<h4>Receipts</h4><div id="receipts"></div>
<h4>Claims / Uncertainty</h4><div id="claims"></div>
</div>
</div>
</div>
<script>
const SESSION_ID = 'web_' + Math.random().toString(36).slice(2);
const LEGACY_GRAPH_MODE = new URLSearchParams(window.location.search).get('view') === 'legacy-graph';
let currentPiece = null;
let currentRequestId = null;
let PIECES = [];
let BUSY = false;
// Measure interaction is gated on BOTH the revision-bound analysis payload and
// the geometry index (gradus-ad2.1's ScorePdfInfo.geometry pass-through slot).
// Either may arrive last; readiness is re-evaluated in place, no reload needed.
let ANALYSIS_READY = false;
let MEASURE_GEOMETRY = null;
function setBusy(value){
  BUSY = value;
  const analyze = document.getElementById('analyzeButton');
  if (analyze) analyze.disabled = value || !currentPiece;
  const add = document.querySelector('button[onclick*="fileInput"]');
  if (add) add.disabled = value;
}
function showAnalysisProgress(){
  const box = document.getElementById('analysisProgress');
  box.classList.remove('is-failed','is-complete','is-cached');
  box.hidden = false;
  const bar = document.getElementById('analysisProgressBar');
  bar.value = 0;
  document.getElementById('analysisPercent').textContent = '0%';
  document.getElementById('analysisStageLabel').textContent = 'Starting analysis…';
  box.removeAttribute('title');
}
function clearAnalysisProgress(){
  const box = document.getElementById('analysisProgress');
  box.classList.remove('is-failed','is-complete','is-cached');
  box.hidden = true;
}
function updateAnalysisProgress(p){
  if(!p) return;
  const box = document.getElementById('analysisProgress');
  const bar = document.getElementById('analysisProgressBar');
  // The tracker and the client both clamp to a monotonic percentage; the bar
  // only advances on real completed work, never on a timer.
  let pct = Math.round(Math.max(0, Math.min(1, Number(p.progress)||0)) * 100);
  pct = Math.max(pct, Number(bar.value)||0);
  bar.value = pct;
  document.getElementById('analysisPercent').textContent = pct + '%';
  document.getElementById('analysisStageLabel').textContent = p.message || p.stage || 'Analyzing…';
  box.title = 'analysis run '+(p.run_id||'')+(p.cached ? ' · reused cached work' : '');
  box.hidden = false;
  if(p.status === 'failed'){ failAnalysisProgress(p.error || p.message || 'Analysis failed.'); return; }
  box.classList.remove('is-failed');
  box.classList.toggle('is-cached', p.status === 'cached');
  if(p.status === 'completed' && p.stage === 'complete') completeAnalysisProgress(p.message);
}
function completeAnalysisProgress(message){
  const box = document.getElementById('analysisProgress');
  box.classList.remove('is-failed','is-cached');
  box.classList.add('is-complete');
  box.hidden = false;
  document.getElementById('analysisProgressBar').value = 100;
  document.getElementById('analysisPercent').textContent = '100%';
  document.getElementById('analysisStageLabel').textContent = message || 'Analysis ready';
}
function failAnalysisProgress(message){
  const box = document.getElementById('analysisProgress');
  box.classList.remove('is-complete','is-cached');
  box.classList.add('is-failed');
  box.hidden = false;
  document.getElementById('analysisStageLabel').textContent = 'Analysis failed: ' + message;
}
async function loadPieces(){
  const list = document.getElementById('pieceList');
  const status = document.getElementById('libraryStatus');
  list.innerHTML = '<div class="loading">Loading pieces…</div>';
  status.textContent = '';
  try {
    const res = await fetch('/api/pieces', {cache:'no-store'});
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || ('Piece list request failed ('+res.status+').'));
    PIECES = Array.isArray(data.pieces) ? data.pieces : [];
    list.innerHTML = '';
    PIECES.forEach(p=>{
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'piece-item';
      item.setAttribute('role', 'listitem');
      item.dataset.pieceId = p.piece_id;
      item.innerHTML = '<span class="piece-title">'+esc(p.title)+'</span>' +
        (p.composer ? '<span class="piece-composer">'+esc(p.composer)+'</span>' : '');
      item.addEventListener('click', function(){ openPiece(p.piece_id); });
      list.appendChild(item);
    });
    if (!PIECES.length) {
      list.innerHTML = '<p>No pieces found yet.</p>';
      status.textContent = 'No scores in '+(data.score_directory || 'the reference score folder')+'. Use Add New Piece to import a MusicXML/MXL score.';
    }
  } catch (error) {
    PIECES = [];
    list.innerHTML = '<p>Piece list unavailable.</p>';
    status.textContent = 'Could not load the piece list: '+(error.message || error)+'. Reload the page or check the server log.';
  }
}
function findPiece(pid){ return PIECES.find(p=>p.piece_id===pid) || null; }
function showPieceMetadata(pid){
  const p = findPiece(pid);
  const info = document.getElementById('pieceInfo');
  if (!p) { info.innerHTML = ''; return; }
  info.innerHTML = '<b>'+p.title+'</b>' + (p.composer? ' — '+p.composer : '');
}
function onPieceSelected(pid){
  const chosen = pid || currentPiece;
  showPieceMetadata(chosen);
  if (chosen) openPiece(chosen);
}
let ANALYSIS_POLL_TIMER = null;
let SCORE_PDF_URL = null;
let SCORE_PAGE_PIECE_ID = null;
let SELECTED_MEASURE_ID = null;
let ANALYSIS_ADOPTED = null;
let PDF_LOAD_TOKEN = 0;
let SCORE_PREPARE_TIMER = null;
let PRACTICE_RANGE = null;
let SCORE_RETURN_POSITION = null;
function stopAnalysisPolling(){
  if (ANALYSIS_POLL_TIMER){ clearTimeout(ANALYSIS_POLL_TIMER); ANALYSIS_POLL_TIMER = null; }
}
// The score opens before analysis finishes (ad2.2's piece-library flow). This
// host keeps the corner overlay and measure layer stable for the progress
// contract and the ad2.1 geometry gate.
function openScoreView(pid, data){
  document.getElementById('scoreTitle').textContent = (data && data.title) || pid || '';
  document.getElementById('scoreStatus').textContent = '';
  document.getElementById('scoreSelectionInfo').textContent = '';
  SELECTED_MEASURE_ID = null;
  PRACTICE_RANGE = null;
  SCORE_RETURN_POSITION = null;
  closePracticeFocus(true);
  document.getElementById('scorePdfHost').dataset.pieceId = '';
  document.getElementById('libraryView').style.display = 'none';
  document.getElementById('dashboardView').style.display = 'none';
  document.getElementById('scoreView').style.display = '';
  showScorePreparing((data && data.title) || pid);
  ANALYSIS_READY = false;
  SCORE_PAGE_PIECE_ID = pid;
  adoptMeasureGeometry((data && (data.geometry || data.measure_geometry)) || null);
  loadMeasureGeometry(pid);
  showAnalysisProgress();
  document.getElementById('analysisProgress').classList.add('is-subtle');
  loadScorePdf(pid, (data && (data.pdf_url || data.score_pdf_url)) || '');
}
function showScorePreparing(title){
  const overlay=document.getElementById('scorePreparing');
  const bar=document.getElementById('scorePreparingBar');
  document.getElementById('scorePreparingTitle').textContent='Preparing '+(title||'score')+'…';
  bar.value=12;
  overlay.hidden=false;
  if(SCORE_PREPARE_TIMER)clearInterval(SCORE_PREPARE_TIMER);
  SCORE_PREPARE_TIMER=setInterval(function(){bar.value=Math.min(88,bar.value+7);},90);
}
function beginScorePreparing(pid){
  document.getElementById('scoreTitle').textContent=(findPiece(pid)||{}).title||pid;
  document.getElementById('scorePdfHost').innerHTML='';
  document.getElementById('libraryView').style.display='none';
  document.getElementById('dashboardView').style.display='none';
  document.getElementById('scoreView').style.display='';
  showScorePreparing(document.getElementById('scoreTitle').textContent);
}
function cancelScorePreparing(){
  finishScorePreparing();
  document.getElementById('scoreView').style.display='none';
  document.getElementById('libraryView').style.display='';
}
function finishScorePreparing(){
  if(SCORE_PREPARE_TIMER){clearInterval(SCORE_PREPARE_TIMER);SCORE_PREPARE_TIMER=null;}
  const overlay=document.getElementById('scorePreparing');
  if(overlay.hidden)return;
  document.getElementById('scorePreparingBar').value=100;
  setTimeout(function(){overlay.hidden=true;},110);
}
function loadScorePdf(pid, url){
  const host = document.getElementById('scorePdfHost');
  const status = document.getElementById('scoreStatus');
  ++PDF_LOAD_TOKEN;
  SCORE_PDF_URL = url || null;
  if (!url){
    finishScorePreparing();
    host.innerHTML = '<div class="score-error">No PDF was returned for this piece. Add the score again with Add New Piece, or check the server log.</div>';
    status.textContent = 'Score PDF unavailable.';
    return;
  }
  status.innerHTML = '<a href="'+url+'" target="_blank" rel="noopener">Open PDF in a new tab</a>';
  renderScorePages();
}
async function openPiece(pid){
  if (!pid) return;
  stopAnalysisPolling();
  document.getElementById('libraryStatus').textContent = '';
  beginScorePreparing(pid);
  try {
    const res = await fetch('/api/piece/open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({piece_id:pid,session_id:SESSION_ID})});
    if (!res.ok){
      let err = 'Could not open this score.';
      try { const e = await res.json(); err = e.error || err; } catch(_){}
      document.getElementById('libraryStatus').textContent = err;
      cancelScorePreparing();
      document.getElementById('libraryStatus').textContent = err;
      return; // stay on the piece list: never a blank screen
    }
    const data = await res.json();
    currentPiece = pid;
    showPieceMetadata(pid);
    // Score first: the PDF loads without waiting for analysis to finish.
    openScoreView(pid, data);
    startAnalysisPolling();
  } catch (e){
    const message = (e && e.message) ? e.message : 'Network error while opening the score.';
    cancelScorePreparing();
    document.getElementById('libraryStatus').textContent = message;
  }
}
function startAnalysisPolling(){
  stopAnalysisPolling();
  ANALYSIS_ADOPTED = null;
  pollAnalysis();
}
async function pollAnalysis(){
  const pid = currentPiece;
  if (!pid) return;
  try {
    const res = await fetch('/api/piece/analysis/status',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({piece_id:pid,session_id:SESSION_ID})});
    const p = await res.json();
    if (pid !== currentPiece) return; // the user switched pieces mid-poll
    if (!res.ok) throw new Error(p.error || 'Analysis status failed.');
    updateAnalysisProgress(p.status === 'idle'
      ? {progress:0,stage:'loading_score',message:'Waiting for analysis…',status:'active'}
      : p);
    if (p.status === 'completed'){
      if (ANALYSIS_ADOPTED !== currentPiece){
        ANALYSIS_ADOPTED = currentPiece;
        // Reuse the existing analysis pipeline for graph and measure state;
        // the user never has to click a separate Analyze button.
        loadAnalysis(currentPiece).catch(function(){});
      }
      return;
    }
    if (p.status === 'failed'){ failAnalysisProgress(p.error || 'Analysis failed.'); return; }
  } catch(e){ /* transient status failure: keep polling */ }
  ANALYSIS_POLL_TIMER = setTimeout(pollAnalysis, 700);
}
function showDashboard(){
  closePracticeFocus(true);
  document.getElementById('scoreView').style.display = 'none';
  document.getElementById('libraryView').style.display = 'none';
  document.getElementById('dashboardView').style.display = '';
}
async function analyzePiece(){
  const pid = currentPiece;
  if (!pid || BUSY) return;
  setBusy(true);
  showAnalysisProgress();
  document.getElementById('libraryStatus').textContent = '';
  try {
    const res = await fetch('/api/piece/select',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({piece_id:pid,session_id:SESSION_ID})});
    if (!res.ok) {
      let err = 'Analysis failed.';
      try { const e = await res.json(); if (e.error) err = e.error; } catch(_) {}
      document.getElementById('libraryStatus').textContent = err;
      failAnalysisProgress(err);
      return;
    }
    const data = await res.json();
    currentPiece = pid;
    openScoreView(pid, data);
    document.getElementById('dashboardPiece').innerHTML = '<b>'+data.title+'</b>'+(data.composer? ' — '+data.composer : '');
    document.getElementById('chat').innerHTML = '';
    document.getElementById('highlights').innerHTML='';
    document.getElementById('receipts').innerHTML='';
    document.getElementById('claims').innerHTML='';
    document.getElementById('selectionInfo').textContent = 'No selection yet.';
    document.getElementById('startMeasure').value = '';
    document.getElementById('endMeasure').value = '';
    await loadAnalysis(pid);
    await refreshDiffs();
    completeAnalysisProgress();
    setMeasureInteractionReady();
  } catch (e) {
    const message = (e && e.message) ? e.message : 'Network error while analyzing.';
    document.getElementById('libraryStatus').textContent = message;
    failAnalysisProgress(message);
  } finally {
    setBusy(false);
  }
}
function backToLibrary(){
  finishScorePreparing();
  closePracticeFocus(true);
  stopAnalysisPolling();
  document.getElementById('dashboardView').style.display = 'none';
  document.getElementById('scoreView').style.display = 'none';
  document.getElementById('libraryView').style.display = '';
}
function fileToBase64(file){
  return new Promise((resolve,reject)=>{
    const reader = new FileReader();
    reader.onload = ()=> resolve(String(reader.result).split(',')[1] || '');
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}
async function addPiece(input){
  const file = input.files && input.files[0];
  if (!file || BUSY) { input.value=''; return; }
  setBusy(true);
  document.getElementById('libraryStatus').textContent = 'Adding piece...';
  try {
    const data = await fileToBase64(file);
    const res = await fetch('/api/piece/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({filename:file.name,data:data})});
    if (!res.ok) {
      let err = 'Could not add piece.';
      try { const e = await res.json(); if (e.error) err = e.error; } catch(_) {}
      document.getElementById('libraryStatus').textContent = err;
      return;
    }
    const rec = await res.json();
    PIECES.push(rec);
    // Refresh the piece list with metadata from the server, then highlight the
    // import; selecting it opens the score just like any other piece.
    await loadPieces();
    const added = document.querySelector('.piece-item[data-piece-id="'+rec.piece_id+'"]');
    if (added) added.scrollIntoView({block:'nearest'});
    showPieceMetadata(rec.piece_id);
    document.getElementById('libraryStatus').textContent = 'Added ' + rec.title + '. Select it to open the score.';
  } catch (e) {
    document.getElementById('libraryStatus').textContent = 'Network error while adding piece.';
  } finally {
    setBusy(false);
    input.value = '';
  }
}
async function refreshDiffs(){
  const res = await fetch('/api/difficulty/read',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({})});
  const data = await res.json();
  const diffs = (data.difficulties||[]);
  document.getElementById('diffs').innerHTML = diffs.map(d=>'<span class=badge>'+d.id+' '+(d.normalized_kind||'subjective')+'</span>').join(' ') || 'none';
}
function appendMsg(role,text,passageLabel,details){
  const div=document.createElement('div');
  div.className='msg '+(role==='user'?'user':'assistant');
  const answer=document.createElement('div');
  answer.textContent=text;
  div.appendChild(answer);
  if(passageLabel){
    const br=document.createElement('br');
    div.appendChild(br);
    const span=document.createElement('span');
    span.className='badge passage-label';
    span.textContent=passageLabel;
    div.appendChild(span);
  }
  if(details){
    const det=document.createElement('details');
    const sum=document.createElement('summary');
    sum.textContent='Analysis details';
    det.appendChild(sum);
    const pre=document.createElement('pre');
    pre.textContent=details;
    det.appendChild(pre);
    div.appendChild(det);
  }
  document.getElementById('chat').appendChild(div);
  document.getElementById('chat').scrollTop=document.getElementById('chat').scrollHeight;
  return div;
}
async function send(){
  const text=document.getElementById('chatInput').value;
  if(!text.trim() || document.getElementById('sendButton').disabled) return;
  appendMsg('user',text);
  document.getElementById('chatInput').value='';
  const debug=document.getElementById('debugMode').checked;
  const loading=appendMsg('assistant',debug?'Request submitted…':'Waiting for the assistant…');
  loading.classList.add('loading');
  const sendButton=document.getElementById('sendButton'); sendButton.disabled=true;
  const allow=document.getElementById('allowContext').checked;
  if(!currentRequestId) currentRequestId='req_'+Math.random().toString(36).slice(2)+Date.now().toString(36);
  const body={text,session_id:SESSION_ID,context_use_mode: allow?'allow':'disallow',request_id:currentRequestId};
  if(currentPiece) body.piece_id=currentPiece;
  body.active_object_ids = Array.from(ACTIVE_OBJECTS);
  try { if(window._lastExerciseSteps) body.exercise_context = window._lastExerciseSteps; } catch(e){}
  let res;
  try {
    res=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  } catch(e) {
    // network failure: retain request id for retry
    loading.classList.remove('loading'); loading.textContent='Network error; retry will reuse request id.';
    sendButton.disabled=false;
    return;
  }
  let data=null, pending='';
  try {
    const reader=res.body.getReader(), decoder=new TextDecoder();
    while(true){
      const {value,done}=await reader.read(); if(done) break;
      pending+=decoder.decode(value,{stream:true});
      const lines=pending.split(String.fromCharCode(10)); pending=lines.pop();
      for(const line of lines){ if(!line.trim()) continue; const event=JSON.parse(line);
        if(event.type==='progress' && debug) loading.textContent=event.message;
        if(event.type==='result') data=event.data;
      }
    }
    if(pending.trim()){const event=JSON.parse(pending);if(event.type==='result')data=event.data;}
  } catch(e) {
    loading.classList.remove('loading'); loading.textContent='The request ended before a complete answer arrived. Retry will reuse request id.';
    sendButton.disabled=false; return;
  }
  loading.remove(); sendButton.disabled=false;
  if(!data){appendMsg('assistant','No response was returned. Retry will reuse request id.');return;}
  if(res.ok) currentRequestId=null;
  const measures=(data.last_selection && data.last_selection.measures)? data.last_selection.measures : [];
  const portion=(data.last_selection && data.last_selection.portion)? ' ('+String(data.last_selection.portion).replace('_',' ')+')' : '';
  const passageLabel = measures.length ? 'Passage: m. ' + measures.join(', ') + portion : '';
  const details = JSON.stringify({claims:data.claims||[], highlight_occurrence_ids:data.highlight_occurrence_ids||[], highlight_event_ids:data.highlight_event_ids||[], last_selection:data.last_selection||null, uncertainty:data.uncertainty||null, clarification_request:data.clarification_request||null}, null, 2);
  appendMsg('assistant', data.explanation||'', passageLabel, details);
  if(data.clarification_request) appendMsg('assistant','Clarification: '+data.clarification_request);
  if(data.uncertainty) appendMsg('assistant','Uncertainty: '+data.uncertainty);
  document.getElementById('highlights').innerHTML=(data.highlight_occurrence_ids||[]).map(id=>'<span class=badge>'+id+'</span>').join(' ');
  document.getElementById('receipts').innerHTML=(data.mutation_receipts||[]).map(r=>'<span class=badge>'+r.kind+': '+r.record_id+' '+r.status+'</span>').join('<br>') || 'none';
  let claimsHtml='';
  if(data.claims) claimsHtml+='<details><summary>Analysis details</summary><pre>'+JSON.stringify(data.claims,null,2)+'</pre></details>';
  if(data.last_selection) claimsHtml+='<small>last selection: '+JSON.stringify(data.last_selection)+'</small>';
  document.getElementById('claims').innerHTML=claimsHtml;
  if(data.difficulty_annotations) {
    document.getElementById('diffs').innerHTML = (data.difficulty_annotations||[]).map(d=>'<span class=badge>'+d.id+' '+(d.normalized_kind||'subjective')+'</span>').join(' ') || 'none';
  }
}
async function resetSession(){
  await fetch('/api/session/reset',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:SESSION_ID})});
  document.getElementById('chat').innerHTML='';
  document.getElementById('highlights').innerHTML='';
  document.getElementById('receipts').innerHTML='';
  document.getElementById('claims').innerHTML='';
}
let ANALYSIS_DATA = null;
let VISIBLE_SERIES = new Set(['__average__']);
let SELECTION_TOKEN = 0;

let FLAGGED_MEASURES = new Set();
// ad2.1 owns every coordinate used here: page ratios come from pages[] and hit
// rectangles from placements[].bounds_normalized. No second PDF render and no
// second progress tracker are introduced by the measure layer.
function scorePageHeights(pages, width){
  const list = Array.isArray(pages) && pages.length ? pages
    : [{pdf_width_pt:595, pdf_height_pt:842}];
  return list.map(function(p){
    return width * (Number(p.pdf_height_pt) || 842) / (Number(p.pdf_width_pt) || 595);
  });
}
function scoreHitBoxes(measures, pages, width){
  const heights = scorePageHeights(pages, width);
  const boxes = [];
  (measures||[]).forEach(function(measure){
    // Canonical identity is authoritative; printed number is only a label.
    const canonical = String(measure.canonical_measure_id ?? measure.measure_id
      ?? measure.measure ?? measure.measure_number ?? '');
    const label = String(measure.measure_number ?? measure.measure ?? '');
    // A measure split across systems/pages has one placement per slice; each
    // slice gets its own target but keeps the same canonical measure identity.
    const placements = Array.isArray(measure.placements) && measure.placements.length
      ? measure.placements : [null];
    placements.forEach(function(placement){
      let x=0, y=0, w=0, h=0, page=1;
      if(placement && placement.bounds_normalized){
        const b = placement.bounds_normalized;
        x=Number(b.x)||0; y=Number(b.y)||0; w=Number(b.width)||0; h=Number(b.height)||0;
        page=Number(placement.page)||1;
      } else {
        const b = (placement && (placement.bounds || placement)) || measure.bounds || measure || {};
        x=Number(b.x ?? b.left ?? 0); y=Number(b.y ?? b.top ?? 0);
        w=Number(b.width ?? b.w ?? 0); h=Number(b.height ?? b.h ?? 0);
        page=Number(b.page ?? 1);
      }
      const height = heights[page-1] || heights[0] || width;
      let pageTop = 0;
      for(let i=1;i<page;i++){ pageTop += heights[i-1] || heights[0] || width; }
      boxes.push({canonical:canonical, label:label, page:page,
        left:x*width, top:pageTop+y*height, width:w*width, height:h*height});
    });
  });
  return boxes;
}
function scorePageLayout(pages, pageHeight, gap, padding){
  let left = padding;
  const placements = [];
  (pages||[]).forEach(function(page, index){
    const heightPt = Number(page.pdf_height_pt)||842;
    const widthPt = Number(page.pdf_width_pt)||595;
    const height = pageHeight;
    const width = height * widthPt / heightPt;
    placements.push({page:Number(page.page)||index+1,left:left,top:padding,width:width,height:height});
    left += width + gap;
  });
  return {placements:placements,width:Math.max(0,left-gap+padding),height:pageHeight+padding*2};
}
function scoreHitBoxesHorizontal(measures, pageLayouts){
  const byPage = new Map((pageLayouts||[]).map(function(p){return [p.page,p];}));
  const boxes=[];
  (measures||[]).forEach(function(measure){
    const canonical=String(measure.canonical_measure_id??measure.measure_id??measure.measure??measure.measure_number??'');
    const label=String(measure.measure_number??measure.measure??'');
    (measure.placements||[]).forEach(function(placement){
      const page=Number(placement.page)||1, layout=byPage.get(page), b=placement.bounds_normalized;
      if(!layout||!b)return;
      boxes.push({canonical:canonical,label:label,page:page,
        left:layout.left+Number(b.x||0)*layout.width,
        top:layout.top+Number(b.y||0)*layout.height,
        width:Number(b.width||0)*layout.width,
        height:Number(b.height||0)*layout.height});
    });
  });
  return boxes;
}
function orderedScoreMeasures(){
  return ((MEASURE_GEOMETRY && MEASURE_GEOMETRY.measures)||[]).slice().sort(function(a,b){
    return Number(a.measure_index||0)-Number(b.measure_index||0);
  });
}
function scoreMeasureById(id){
  return orderedScoreMeasures().find(function(m){return String(m.canonical_measure_id)===String(id);})||null;
}
function measurePageForPractice(measure){
  const placement=(measure.placements||[])[0];
  return Number(placement&&placement.page)||1;
}
function measureBoundsForPractice(measure){
  const placement=(measure.placements||[])[0];
  const bounds=placement&&(placement.bounds_svg||placement.bounds_normalized);
  if(!bounds)return null;
  if(placement.bounds_svg){return {x:Number(bounds.x),y:Number(bounds.y),width:Number(bounds.width),height:Number(bounds.height)};}
  const page=(MEASURE_GEOMETRY.pages||[])[measurePageForPractice(measure)-1]||{};
  return {x:Number(bounds.x)*Number(page.svg_width||1),y:Number(bounds.y)*Number(page.svg_height||1),width:Number(bounds.width)*Number(page.svg_width||1),height:Number(bounds.height)*Number(page.svg_height||1)};
}
function practiceMeasureView(measure){
  const placement=measure&&measure.placements&&measure.placements[0];
  const bounds=measureBoundsForPractice(measure);
  const page=measurePageForPractice(measure);
  const pageData=(MEASURE_GEOMETRY.pages||[])[page-1]||{};
  if(!placement||!bounds||!pageData.svg_width||!pageData.svg_height)return null;
  const padX=bounds.width*.035,padY=bounds.height*.08;
  const viewX=Math.max(0,bounds.x-padX),viewY=Math.max(0,bounds.y-padY);
  const viewW=Math.min(Number(pageData.svg_width)-viewX,bounds.width+padX*2);
  const viewH=Math.min(Number(pageData.svg_height)-viewY,bounds.height+padY*2);
  return {page:page,pageData:pageData,viewBox:[viewX,viewY,viewW,viewH],aspect:viewW/viewH};
}
function practiceCardLayout(measures, options){
  const opts=options||{};
  const start=Math.max(0,Number(opts.start)||0);
  const end=opts.end==null?start:Math.max(start,Number(opts.end)||start);
  const maxHeight=Math.max(120,Number(opts.maxHeight)||480);
  const minHeight=Math.max(80,Math.min(maxHeight,Number(opts.minHeight)||132));
  const contextScale=Math.max(.3,Math.min(1,Number(opts.contextScale)||.62));
  const available=Math.max(240,Number(opts.availableWidth)||maxHeight*2);
  let selectedAspect=0;
  (measures||[]).forEach(function(measure,index){
    if(index<start||index>end)return;
    const aspect=Number(measure&&measure.aspect);
    selectedAspect+=aspect>0?aspect:1.5;
  });
  let selectedHeight=selectedAspect>0?Math.min(maxHeight,available/selectedAspect):maxHeight;
  selectedHeight=Math.max(minHeight,selectedHeight);
  const cards=(measures||[]).map(function(measure,index){
    const selected=index>=start&&index<=end;
    const rawAspect=Number(measure&&measure.aspect);
    const aspect=rawAspect>0?rawAspect:1.5;
    const height=selected?selectedHeight:selectedHeight*contextScale;
    let width=height*aspect;
    if(!selected)width=Math.min(width,available*.42);
    return {selected:selected,width:width,height:width/aspect,aspect:aspect};
  });
  return {selectedHeight:selectedHeight,cards:cards};
}
function practiceRestorePosition(saved, currentPieceId, viewport){
  if(!saved||!viewport||String(saved.piece)!==String(currentPieceId))return null;
  return {left:Number(saved.left)||0,top:Number(saved.top)||0};
}
function practiceFocusTransition(hit){
  const focus=document.getElementById('practiceFocus');
  const view=document.getElementById('scoreView');
  const viewport=document.getElementById('scoreViewport');
  const rect=hit&&hit.getBoundingClientRect?hit.getBoundingClientRect():null;
  SCORE_RETURN_POSITION={left:viewport.scrollLeft,top:viewport.scrollTop,piece:SCORE_PAGE_PIECE_ID};
  const ordered=orderedScoreMeasures();
  const index=ordered.findIndex(function(m){return String(m.canonical_measure_id)===String(hit.dataset.measure);});
  if(index<0)return;
  PRACTICE_RANGE={start:index,end:index};
  view.classList.add('is-focused');
  focus.hidden=false;focus.setAttribute('aria-hidden','false');
  renderPracticeFocus();
  const reduce=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const selected=document.querySelector('#practiceFocus .practice-measure-card.is-selected');
  if(rect&&selected&&!reduce){
    const target=selected.getBoundingClientRect();
    const dx=rect.left-target.left,dy=rect.top-target.top;
    const sx=Math.max(.01,rect.width/target.width),sy=Math.max(.01,rect.height/target.height);
    selected.style.transform='translate('+dx+'px,'+dy+'px) scale('+sx+','+sy+')';
    selected.style.transformOrigin='top left';
    requestAnimationFrame(function(){requestAnimationFrame(function(){
      selected.classList.add('is-arrived');
      selected.style.transform='translate(0,0) scale(1)';
      focus.classList.add('is-open');
    });});
  }else{focus.classList.add('is-open');if(selected)selected.classList.add('is-arrived');}
  document.getElementById('practiceFocusClose').focus({preventScroll:true});
}
function focusPracticeSelection(){
  const strip=document.getElementById('practiceFocusStrip');
  if(!strip)return;
  const selected=Array.from(strip.querySelectorAll('.practice-measure-card.is-selected'));
  if(!selected.length)return;
  const first=selected[0].parentElement,last=selected[selected.length-1].parentElement;
  if(!first||!last)return;
  const sr=strip.getBoundingClientRect(),fr=first.getBoundingClientRect(),lr=last.getBoundingClientRect();
  const target=(fr.left+lr.right)/2-(sr.left+sr.width/2);
  if(Math.abs(target)>2)strip.scrollLeft=Math.max(0,strip.scrollLeft+target);
}
function renderPracticeFocus(){
  if(!PRACTICE_RANGE)return;
  const all=orderedScoreMeasures(), start=PRACTICE_RANGE.start,end=PRACTICE_RANGE.end;
  const strip=document.getElementById('practiceFocusStrip');
  const views=all.map(practiceMeasureView);
  // Reserve room for the two expand buttons and inter-card gaps. Selected
  // cards share one height and must fit together, while context cards stay
  // smaller and may scroll.
  const availableWidth=Math.max(320,strip.clientWidth-200);
  const layout=practiceCardLayout(views,{
    start:start,end:end,
    maxHeight:Math.min(window.innerHeight*.68,640),
    minHeight:Math.min(150,availableWidth*.25),
    contextScale:.62,
    availableWidth:availableWidth
  });
  strip.innerHTML='';
  all.forEach(function(measure,index){
    if(index<start-2||index>end+2)return;
    if(index===start){
      const addLeft=document.createElement('button');addLeft.type='button';addLeft.className='practice-expand';addLeft.textContent='+';addLeft.setAttribute('aria-label','Add preceding measure');addLeft.disabled=start===0;addLeft.addEventListener('click',function(){expandPracticeRange(-1);});strip.appendChild(addLeft);
    }
    const wrapper=document.createElement('div');wrapper.style.display='flex';wrapper.style.flexDirection='column';wrapper.style.alignItems='center';
    const neighbor=document.createElement('div');neighbor.className='practice-neighbor';neighbor.textContent=index<start?'Before':'After';
    const card=document.createElement('div');card.className='practice-measure-card'+(index>=start&&index<=end?' is-selected':'');
    const p=measure.placements&&measure.placements[0], view=views[index];
    const page=measurePageForPractice(measure);
    const pageData=(MEASURE_GEOMETRY.pages||[])[page-1]||{};
    if(p&&view&&pageData.svg_width&&pageData.svg_height){
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.setAttribute('viewBox',view.viewBox.join(' '));
      svg.setAttribute('preserveAspectRatio','xMidYMid meet');
      const spec=layout.cards[index];
      card.style.width=spec.width+'px';card.style.height=spec.height+'px';
      const image=document.createElementNS('http://www.w3.org/2000/svg','image');
      image.setAttribute('href','/api/score/page.svg?piece_id='+encodeURIComponent(SCORE_PAGE_PIECE_ID)+'&page='+page);
      image.setAttribute('width',String(pageData.svg_width));image.setAttribute('height',String(pageData.svg_height));svg.appendChild(image);card.appendChild(svg);
    }
    wrapper.appendChild(neighbor);wrapper.appendChild(card);
    const label=document.createElement('span');label.className='practice-context';label.textContent='m. '+measure.measure_number;wrapper.appendChild(label);
    strip.appendChild(wrapper);
    if(index===end){
      const addRight=document.createElement('button');addRight.type='button';addRight.className='practice-expand';addRight.textContent='+';addRight.setAttribute('aria-label','Add following measure');addRight.disabled=end===all.length-1;addRight.addEventListener('click',function(){expandPracticeRange(1);});strip.appendChild(addRight);
    }
  });
  const labels=all.slice(start,end+1).map(function(m){return String(m.measure_number);});
  document.getElementById('practiceRangeLabel').textContent=labels.length===1?'Measure '+labels[0]:'Measures '+labels[0]+'–'+labels[labels.length-1];
  const includesFlagged=all.slice(start,end+1).some(function(m){return FLAGGED_MEASURES.has(String(m.canonical_measure_id));});
  const focusStatus=document.getElementById('practiceFocusStatus');
  focusStatus.hidden=!includesFlagged;
  document.getElementById('practicePrevious').disabled=start===0;
  document.getElementById('practiceNext').disabled=end===all.length-1;
  document.getElementById('practiceExpandLeft').disabled=start===0;
  document.getElementById('practiceExpandRight').disabled=end===all.length-1;
  document.getElementById('practiceContext').textContent=(start>0?'‹ m. '+all[start-1].measure_number+' ':'')+(end<all.length-1?'m. '+all[end+1].measure_number+' ›':'');
  // Centre an overflowing strip on the selected range; when everything fits,
  // ordinary centring is enough. flex-start avoids inaccessible left clipping.
  strip.style.justifyContent='flex-start';
  const overflow=strip.scrollWidth>strip.clientWidth+1;
  if(!overflow)strip.style.justifyContent='center';
  else requestAnimationFrame(focusPracticeSelection);
}
async function syncPracticePassage(){
  if(!PRACTICE_RANGE)return;
  const all=orderedScoreMeasures(), start=all[PRACTICE_RANGE.start],end=all[PRACTICE_RANGE.end];
  if(!start||!end)return;
  const warning=document.getElementById('practiceSelectionWarning');
  warning.hidden=true;warning.textContent='';
  const ok=await selectPassage(String(start.measure_number),String(end.measure_number));
  if(ok===false){
    warning.textContent='This range is visible, but the analysis selection could not be updated.';
    warning.hidden=false;
  }
}
function expandPracticeRange(direction){
  if(!PRACTICE_RANGE)return;
  const count=orderedScoreMeasures().length;
  if(direction<0&&PRACTICE_RANGE.start>0)PRACTICE_RANGE.start--;
  if(direction>0&&PRACTICE_RANGE.end<count-1)PRACTICE_RANGE.end++;
  renderPracticeFocus();syncPracticePassage();
}
function shiftPracticeRange(direction){
  if(!PRACTICE_RANGE)return;
  const count=orderedScoreMeasures().length,size=PRACTICE_RANGE.end-PRACTICE_RANGE.start;
  const start=PRACTICE_RANGE.start+direction;
  if(start<0||start+size>=count)return;
  PRACTICE_RANGE={start:start,end:start+size};renderPracticeFocus();syncPracticePassage();
}
function closePracticeFocus(immediate){
  const focus=document.getElementById('practiceFocus');
  if(!focus)return;
  focus.classList.remove('is-open');focus.setAttribute('aria-hidden','true');
  document.getElementById('scoreView')?.classList.remove('is-focused');
  const restore=function(){if(!focus.classList.contains('is-open')){focus.hidden=true;focus.style.transformOrigin='';}};
  if(immediate||!focus.isConnected){restore();}
  else{setTimeout(restore,window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches?0:300);}
  const restorePosition=practiceRestorePosition(SCORE_RETURN_POSITION,SCORE_PAGE_PIECE_ID,document.getElementById('scoreViewport'));
  if(restorePosition){
    const viewport=document.getElementById('scoreViewport');viewport.scrollLeft=restorePosition.left;viewport.scrollTop=restorePosition.top;
  }
  PRACTICE_RANGE=null;
}
document.addEventListener('keydown',function(event){if(event.key==='Escape'&&!document.getElementById('practiceFocus').hidden)closePracticeFocus();});
function renderScorePages(){
  const host = document.getElementById('scorePdfHost');
  const status = document.getElementById('scoreStatus');
  if(!host || !SCORE_PDF_URL) return;
  const pages = MEASURE_GEOMETRY && MEASURE_GEOMETRY.pages;
  if(!Array.isArray(pages) || !pages.length){
    return;
  }
  const count = pages.length;
  if(host.dataset.pieceId !== SCORE_PAGE_PIECE_ID || host.querySelectorAll('.score-page').length !== count){
    host.innerHTML = '';
    host.dataset.pieceId = SCORE_PAGE_PIECE_ID || '';
    const title = document.getElementById('scoreTitle').textContent || 'score';
    for(let i=1;i<=count;i++){
      const page = document.createElement('div');
      page.className = 'score-page';
      page.dataset.page = String(i);
      const image = document.createElement('img');
      image.src = '/api/score/page.svg?piece_id='+encodeURIComponent(SCORE_PAGE_PIECE_ID)+'&page='+i;
      image.alt = title + ', page ' + i;
      image.draggable = false;
      image.addEventListener('error',function(){
        page.innerHTML = '<div class="score-error">Could not load score page '+i+'. Reopen the piece or check the score renderer.</div>';
      },{once:true});
      page.appendChild(image);
      host.appendChild(page);
    }
  }
  layoutScoreOverlay();
}
function layoutScoreOverlay(){
  const host = document.getElementById('scorePdfHost');
  const layer = document.getElementById('measureLayer');
  const viewport=document.getElementById('scoreViewport');
  const canvas=document.getElementById('scoreCanvas');
  if(!host || !layer || !viewport || !canvas || !MEASURE_GEOMETRY) return;
  const pageHeight=Math.max(280,viewport.clientHeight);
  const gap=0,padding=0;
  const layout=scorePageLayout(MEASURE_GEOMETRY.pages,pageHeight,gap,padding);
  canvas.style.width=layout.width+'px';canvas.style.height=layout.height+'px';
  host.style.height=pageHeight+'px';host.style.width=layout.width+'px';
  const pageEls=host.querySelectorAll('.score-page');
  pageEls.forEach(function(el,i){
    const p=layout.placements[i];if(!p)return;
    el.style.width=p.width+'px';el.style.height=p.height+'px';
  });
  const images=Array.from(pageEls).map(function(page){return page.querySelector('img');}).filter(Boolean);
  Promise.all(images.map(function(image){
    if(image.complete)return Promise.resolve();
    return new Promise(function(resolve){image.addEventListener('load',resolve,{once:true});image.addEventListener('error',resolve,{once:true});});
  })).then(finishScorePreparing);
  layer.style.width=layout.width+'px';layer.style.height=layout.height+'px';
  renderMeasureHits(layout.placements);
}
function renderMeasureHits(pageLayouts){
  const layer = document.getElementById('measureLayer');
  if(!layer || !MEASURE_GEOMETRY)return;
  layer.innerHTML='';
  scoreHitBoxesHorizontal(MEASURE_GEOMETRY.measures,pageLayouts).forEach(function(box){
    const hit=document.createElement('button');
    hit.type='button';
    hit.className='measure-hit'+(FLAGGED_MEASURES.has(box.canonical)?' is-flagged':'');
    if(String(box.canonical)===String(SELECTED_MEASURE_ID))hit.classList.add('is-selected');
    hit.dataset.measure=box.canonical;hit.dataset.label=box.label;hit.dataset.page=String(box.page);
    hit.style.left=box.left+'px';hit.style.top=box.top+'px';
    hit.style.width=box.width+'px';hit.style.height=box.height+'px';
    hit.title='Measure '+box.canonical;hit.setAttribute('aria-label','Select measure '+box.canonical);
    hit.setAttribute('aria-pressed',String(String(box.canonical)===String(SELECTED_MEASURE_ID)));
    hit.addEventListener('click',function(ev){ev.preventDefault();ev.stopPropagation();selectMeasure(hit);});
    layer.appendChild(hit);
  });
}
async function selectMeasure(hit){
  if(!setMeasureInteractionReady()) return;
  const label = hit.dataset.label;
  if(!label) return;
  // Give immediate visible feedback, then reuse the canonical passage path,
  // which resolves the selected measure across both hands.
  const canonical=String(hit.dataset.measure||'');
  SELECTED_MEASURE_ID=canonical;
  const info=document.getElementById('scoreSelectionInfo');
  Array.from(document.querySelectorAll('.measure-hit')).forEach(function(node){
    const selected=String(node.dataset.measure)===canonical;
    node.classList.toggle('is-selected',selected);
    node.setAttribute('aria-pressed',String(selected));
  });
  if(info)info.textContent='Selected measure '+label;
  practiceFocusTransition(hit);
  await selectPassage(label, label, {expectCanonical: canonical});
}
function applyFlagCues(){
  const layer = document.getElementById('measureLayer');
  if(!layer) return;
  Array.from(layer.querySelectorAll('.measure-hit')).forEach(function(hit){
    hit.classList.toggle('is-flagged', FLAGGED_MEASURES.has(hit.dataset.measure));
  });
}
function adoptHotspots(hotspots){
  FLAGGED_MEASURES = new Set();
  const byLabel = (MEASURE_GEOMETRY && MEASURE_GEOMETRY.by_label) || {};
  (hotspots||[]).forEach(function(hs){
    let numbers = Array.isArray(hs.measure_numbers) ? hs.measure_numbers.slice() : [];
    if(!numbers.length && hs.measure_start != null){
      numbers.push(String(hs.measure_start));
      if(hs.measure_end != null) numbers.push(String(hs.measure_end));
    }
    numbers.forEach(function(value){
      const label = String(value);
      const canonical = byLabel[label];
      if(Array.isArray(canonical) && canonical.length){
        canonical.forEach(function(id){ FLAGGED_MEASURES.add(String(id)); });
      } else if(MEASURE_GEOMETRY && Array.isArray(MEASURE_GEOMETRY.measures)){
        MEASURE_GEOMETRY.measures.forEach(function(m){
          if(String(m.measure_number) === label) FLAGGED_MEASURES.add(String(m.canonical_measure_id));
        });
      }
    });
  });
  applyFlagCues();
  return FLAGGED_MEASURES.size;
}
function setMeasureInteractionReady(){
  const layer = document.getElementById('measureLayer');
  if(!layer) return false;
  const ready = ANALYSIS_READY && !!MEASURE_GEOMETRY && Array.isArray(MEASURE_GEOMETRY.measures);
  layer.classList.toggle('is-ready', ready);
  layer.setAttribute('aria-hidden', ready ? 'false' : 'true');
  return ready;
}
async function loadMeasureGeometry(pid){
  // The server passes ad2.1's geometry through, or reports it unavailable.
  // A missing response only leaves measure interaction disabled.
  try {
    const res = await fetch('/api/score/geometry?piece_id='+encodeURIComponent(pid), {cache:'no-store'});
    if(!res.ok){ setMeasureInteractionReady(); return; }
    adoptMeasureGeometry(await res.json());
  } catch(e){ /* geometry unavailable: keep the affordance disabled */ }
  setMeasureInteractionReady();
}
function adoptMeasureGeometry(geometry){
  // ad2.1 owns the schema; never invent bounds when geometry is missing.
  MEASURE_GEOMETRY = null;
  const layer = document.getElementById('measureLayer');
  if(layer) layer.innerHTML = '';
  const measures = geometry && (Array.isArray(geometry) ? geometry
    : (geometry.measures || (geometry.measure_geometry && geometry.measure_geometry.measures)));
  if(Array.isArray(measures) && measures.length){
    // Keep ad2.1's schema identifier verbatim; no parallel version field.
    const schema = Array.isArray(geometry) ? null : (geometry.schema || geometry.schema_version || null);
    MEASURE_GEOMETRY = {
      measures: measures, schema: schema,
      pages: (geometry && geometry.pages) || [],
      by_label: (geometry && geometry.by_label) || {},
    };
    renderScorePages();
    layoutScoreOverlay();
    applyFlagCues();
  }
  setMeasureInteractionReady();
  return !!MEASURE_GEOMETRY;
}
let LAYOUT_RESIZE_TIMER = null;
window.addEventListener('resize', function(){
  if(LAYOUT_RESIZE_TIMER){ clearTimeout(LAYOUT_RESIZE_TIMER); }
  LAYOUT_RESIZE_TIMER = setTimeout(function(){
    layoutScoreOverlay();
    if(PRACTICE_RANGE) renderPracticeFocus();
  }, 100);
});

async function loadAnalysis(pid){
  document.getElementById('graphStatus').textContent = 'Loading analysis...';
  document.getElementById('graphStatus').classList.add('loading');
  try {
    const res = await fetch('/api/analysis/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({piece_id:pid,session_id:SESSION_ID})});
    if(!res.ok){ throw new Error('Analysis request failed ('+res.status+').'); }
    let data = null, pending = '';
    const reader = res.body.getReader(), decoder = new TextDecoder();
    while(true){
      const {value,done} = await reader.read();
      if(done) break;
      pending += decoder.decode(value,{stream:true});
      const lines = pending.split(String.fromCharCode(10)); pending = lines.pop();
      for(const line of lines){
        if(!line.trim()) continue;
        const event = JSON.parse(line);
        if(event.type === 'analysis_progress') updateAnalysisProgress(event.progress);
        else if(event.type === 'error') throw new Error(event.error || 'Analysis failed.');
        else if(event.type === 'result') data = event.data;
      }
    }
    if(pending.trim()){
      const event = JSON.parse(pending);
      if(event.type === 'analysis_progress') updateAnalysisProgress(event.progress);
      else if(event.type === 'error') throw new Error(event.error || 'Analysis failed.');
      else if(event.type === 'result') data = event.data;
    }
    if(!data || !data.analysis_run_id) throw new Error('The analysis finished without a dashboard payload.');
    ANALYSIS_DATA = data;
    // Flagged windows are a restrained discovery cue on the same measure
    // targets; they never gate or replace any other measure.
    adoptHotspots(data.hotspots || []);
    // Geometry arrives with the score-open payload; analysis arrives here.
    // Whichever comes last flips the same in-place readiness gate.
    ANALYSIS_READY = true;
    if(data.measure_geometry) adoptMeasureGeometry(data.measure_geometry);
    setMeasureInteractionReady();
    // default visible: average only
    VISIBLE_SERIES = new Set(['__average__']);
    renderLegend();
    renderGraph();
    document.getElementById('graphStatus').textContent = 'Loaded '+ (data.graph_samples||[]).length + ' windows, '+ (data.hotspots||[]).length + ' hotspots.';
    document.getElementById('graphStatus').classList.remove('loading');
    // The last progress event is only emitted after the payload is complete.
    updateAnalysisProgress({progress:1, status:'completed', stage:'complete', message:'Analysis ready'});
    // Auto-select the first hotspot (if any) so notation renders without extra action.
    const hs = (data.hotspots||[]);
    if(LEGACY_GRAPH_MODE){
      if(hs.length){
        const first = hs[0], measures = (first.measure_numbers||[]).map(String);
        const start = String(measures[0]||first.measure_start||'');
        const end = String(measures[measures.length-1]||first.measure_end||start);
        if(start && end) await selectPassage(start, end, {focusNotation:true});
      }
      await preloadLegacyHotspots(pid, hs);
    }
    else if(hs.length){ setTimeout(function(){ hotspotClick(0); }, 0); }
  } catch(e){
    document.getElementById('graphStatus').textContent = 'Analysis failed.';
    document.getElementById('graphStatus').classList.remove('loading');
    ANALYSIS_READY = false;
    setMeasureInteractionReady();
    failAnalysisProgress((e && e.message) ? e.message : 'Network error loading analysis.');
    throw e;
  }
}

async function preloadLegacyHotspots(pid, hotspots){
  const status = document.getElementById('graphStatus');
  const unique = new Map();
  (hotspots||[]).forEach(h=>{
    const measures = (h.measure_numbers||[]).map(String);
    const start = String(measures[0]||h.measure_start||'');
    const end = String(measures[measures.length-1]||h.measure_end||start);
    if(start && end) unique.set(start+'|'+end, {start:start,end:end});
  });
  const ranges = Array.from(unique.values());
  if(!ranges.length){ status.textContent += ' · no hotspots to preload'; return; }
  let rendered = 0, failed = 0, failureDetail = '';
  for(let i=0;i<ranges.length;i++){
    const range = ranges[i];
    status.textContent = 'Preloading notation '+(i+1)+'/'+ranges.length+' · mm. '+range.start+'–'+range.end;
    try {
      const body = JSON.stringify({session_id:SESSION_ID,piece_id:pid,start_label:range.start,end_label:range.end});
      const selected = await fetch('/api/passage/select',{method:'POST',headers:{'Content-Type':'application/json'},body:body});
      const selection = await selected.json();
      if(!selected.ok) throw new Error(selection.error || selection.reason || 'passage selection failed');
      const notation = await fetch('/api/passage/notation',{method:'POST',headers:{'Content-Type':'application/json'},body:body});
      const passage = await notation.json();
      if(!notation.ok || !passage.svg) throw new Error(passage.error || (passage.diagnostics||[]).join('; ') || 'passage notation failed');
      rendered++;
      const ids = (selection.analysis && selection.analysis.objects || []).map(o=>o.occurrence_id).filter(Boolean);
      for(const oid of ids){
        const objectRes = await fetch('/api/notation/object',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:SESSION_ID,piece_id:pid,occurrence_id:oid,mode:'context'})});
        const objectData = await objectRes.json();
        if(!objectRes.ok || !objectData.svg){
          failed++;
          if(!failureDetail) failureDetail = objectData.error || (objectData.diagnostics||[]).join('; ') || ('object preview failed: '+oid);
        }
      }
    } catch(error){
      failed++;
      if(!failureDetail) failureDetail = error.message || String(error);
      console.warn('Legacy notation preload failed for mm. '+range.start+'–'+range.end, error);
    }
  }
  status.textContent = 'Loaded '+(ANALYSIS_DATA.graph_samples||[]).length+' windows, '+(ANALYSIS_DATA.hotspots||[]).length+' hotspots · notation preloaded '+rendered+'/'+ranges.length+(failed ? ' · '+failed+' issue(s): '+failureDetail : '');
}

function renderLegend(){
  if(!ANALYSIS_DATA) return;
  const dims = Object.keys(ANALYSIS_DATA.graph_series||{});
  const legend = document.getElementById('graphLegend');
  let html = '';
  html += '<label class="graph-check"><input type="checkbox" checked onchange="toggleSeries(\\'__average__\\', this.checked)"> Average difficulty</label>';
  dims.forEach(d=>{
    const checked = VISIBLE_SERIES.has(d) ? 'checked' : '';
    html += '<label class="graph-check"><input type="checkbox" '+checked+' onchange="toggleSeries(\\''+d+'\\', this.checked)"> '+d.replace(/_/g,' ')+'</label>';
  });
  legend.innerHTML = html;
}

function toggleSeries(key, checked){
  if(checked) VISIBLE_SERIES.add(key); else VISIBLE_SERIES.delete(key);
  renderGraph();
}

function renderGraph(){
  const svg = document.getElementById('difficultyGraph');
  if(!ANALYSIS_DATA || !ANALYSIS_DATA.graph_samples || !ANALYSIS_DATA.graph_samples.length){
    svg.innerHTML = '';
    return;
  }
  const samples = ANALYSIS_DATA.graph_samples;
  const n = samples.length;
  const W = 900, H = 260, padL = 40, padR = 20, padT = 20, padB = 30;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  let svgInner = '';
  // axes
  svgInner += '<line x1="'+padL+'" y1="'+(H-padB)+'" x2="'+(W-padR)+'" y2="'+(H-padB)+'" stroke="#999"/>';
  svgInner += '<line x1="'+padL+'" y1="'+padT+'" x2="'+padL+'" y2="'+(H-padB)+'" stroke="#999"/>';
  // y labels
  for(let t=0;t<=4;t++){
    const y = padT + (t/4)*plotH;
    const val = (1 - t/4).toFixed(2);
    svgInner += '<text x="4" y="'+(y+4)+'" font-size="9" fill="#666">'+val+'</text>';
    svgInner += '<line x1="'+padL+'" y1="'+y+'" x2="'+(W-padR)+'" y2="'+y+'" stroke="#eee"/>';
  }
  // x labels (measure numbers at start of each sample maybe)
  samples.forEach((s,i)=>{
    if(i===0 || i===n-1 || i%Math.max(1,Math.floor(n/8))===0){
      const x = padL + (n>1 ? i/(n-1)*plotW : 0);
      const label = (s.measure_numbers && s.measure_numbers.length) ? s.measure_numbers[0] : (i+1);
      svgInner += '<text x="'+x+'" y="'+(H-10)+'" font-size="9" fill="#666" text-anchor="middle">'+label+'</text>';
    }
  });
  // helper to get y
  function yPos(v){ return padT + (1 - (v==null?0:v))*plotH; }
  function xPos(i){ return padL + (n>1 ? i/(n-1)*plotW : 0); }
  // draw series
  const dims = Object.keys(ANALYSIS_DATA.graph_series||{});
  // average
  if(VISIBLE_SERIES.has('__average__')){
    let d = '';
    samples.forEach((s,i)=>{
      const x=xPos(i), y=yPos(s.average);
      d += (i===0?'M':'L')+x.toFixed(1)+','+y.toFixed(1)+' ';
    });
    svgInner += '<path d="'+d+'" fill="none" stroke="#222" stroke-width="2.5"/>';
  }
  dims.forEach((dim, di)=>{
    if(!VISIBLE_SERIES.has(dim)) return;
    const colors = ['#1f77b4','#ff7f0e','#2ca02c','#d62728','#9467bd','#8c564b'];
    const color = colors[di % colors.length];
    let d = '';
    samples.forEach((s,i)=>{
      const v = s.values ? s.values[dim] : null;
      if(v==null){ d += ''; return; }
      const x=xPos(i), y=yPos(v);
      d += (d===''?'M':'L')+x.toFixed(1)+','+y.toFixed(1)+' ';
    });
    if(d) svgInner += '<path d="'+d+'" fill="none" stroke="'+color+'" stroke-width="1.5"/>';
  });
  // hotspot stars on the difficulty line
  const hotspots = ANALYSIS_DATA.hotspots||[];
  hotspots.forEach((hs, hi)=>{
    const wi = (typeof hs.window_index === 'number') ? hs.window_index : null;
    let idx = wi;
    if(idx === null || idx >= n){
      if(hs.measure_start != null){
        idx = samples.findIndex(s => (s.measure_numbers||[]).map(String).indexOf(String(hs.measure_start))>=0);
      }
    }
    if(idx === null || idx < 0 || idx >= n){ return; }
    const x = xPos(idx);
    const avg = (samples[idx] && samples[idx].average != null) ? samples[idx].average : 0.5;
    const y = yPos(avg);
    const measures = (hs.measure_numbers && hs.measure_numbers.length) ? hs.measure_numbers : [hs.measure_start, hs.measure_end].filter(v=>v!=null);
    const label = measures.join ? 'Measures ' + measures.join('-') : 'Measures ' + String(measures);
    const tooltip = label + ' · click to select this passage';
    // star polygon
    const r = 7;
    let pts = '';
    for(let k=0;k<10;k++){
      const ang = (Math.PI/5)*k - Math.PI/2;
      const rad = (k%2===0)? r : r*0.45;
      const px = x + rad*Math.cos(ang);
      const py = y + rad*Math.sin(ang);
      pts += px.toFixed(1)+','+py.toFixed(1)+' ';
    }
    svgInner += '<g class="hotspot-star" role="button" tabindex="0" aria-label="'+tooltip+'" onclick="hotspotClick('+hi+')" onkeydown="if(event.key===\\'Enter\\')hotspotClick('+hi+')">';
    svgInner += '<title>'+tooltip+'</title>';
    svgInner += '<polygon points="'+pts.trim()+'" fill="#f5a623" stroke="#b36a00" stroke-width="1.2" style="cursor:pointer"/>';
    svgInner += '</g>';
  });
  // selected passage highlight? if inputs set, find range
  svg.innerHTML = svgInner;
}

function hotspotClick(i){
  if(!ANALYSIS_DATA) return;
  const hs = (ANALYSIS_DATA.hotspots||[])[i];
  if(!hs) return;
  let measures = hs.measure_numbers || [];
  if(!measures.length && hs.measure_start != null){
    measures = [hs.measure_start, hs.measure_end].filter(x=>x!=null);
  }
  // A hotspot is just another input to the same canonical selection path.
  selectPassage(String(measures[0]||hs.measure_start||''), String(measures[measures.length-1]||hs.measure_end||measures[0]||''), {focusNotation:true});
}

async function selectPassage(startOverride, endOverride, options={}){
  const token = ++SELECTION_TOKEN;
  const startLabel = (startOverride != null) ? String(startOverride) : document.getElementById('startMeasure').value.trim();
  const endLabel = (endOverride != null) ? String(endOverride) : document.getElementById('endMeasure').value.trim();
  const err = document.getElementById('passageError');
  err.textContent = '';
  if(!startLabel || !endLabel){ err.textContent = 'Enter start and end measures.'; return false; }
  if(startOverride != null){ document.getElementById('startMeasure').value = startLabel; }
  if(endOverride != null){ document.getElementById('endMeasure').value = endLabel; }
  const btn = null;
  let res;
  try {
    res = await fetch('/api/passage/select',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:SESSION_ID, piece_id: currentPiece, start_label:startLabel, end_label:endLabel})});
  } catch(e){ err.textContent = 'Network error.'; return false; }
  if(token !== SELECTION_TOKEN){ return null; } // a newer range request superseded this one
  let data;
  try { data = await res.json(); } catch(e){ err.textContent = 'Bad response.'; return false; }
  if(!res.ok){
    if(data.candidates){
      err.textContent = data.reason || 'Ambiguous selection.';
    } else {
      err.textContent = data.error || data.reason || 'Selection failed.';
    }
    return false;
  }
  // A score target names one canonical measure. A repeated printed label may
  // resolve to a different occurrence, so refuse it rather than selecting an
  // adjacent or same-numbered measure by accident.
  if(options.expectCanonical){
    const ids = ((data.selection || {}).canonical_measure_ids || []).map(String);
    if(ids.indexOf(String(options.expectCanonical)) === -1){
      err.textContent = 'Could not resolve this exact measure; use the passage controls.';
      return false;
    }
  }
  // update UI
  const sel = data.selection;
  const measures = (sel.canonical_measure_ids||[]).join(', ');
  document.getElementById('selectionInfo').innerHTML = '<b>Selected:</b> measures '+measures+' (start '+sel.start+', end '+sel.end+')';
  renderObjectList((data.analysis && data.analysis.objects) ? data.analysis.objects : []);
  const nm = data.nearby_measures||{};
  document.getElementById('nearbyMeasures').innerHTML = 'Nearby: ' + (nm.before||[]).join(', ') + ' | <b>'+measures+'</b> | ' + (nm.after||[]).join(', ');
  // update URL hash
  try { location.hash = 'piece='+encodeURIComponent(currentPiece||'')+'&measures='+encodeURIComponent(measures); } catch(e){}
  // refresh diffs? keep
  await refreshDiffs();
  // Automatically render notation + practice ideas for this passage.
  await renderPassageNotation(data.practice_ideas);
  if(options.focusNotation){
    document.getElementById('notationSection').scrollIntoView({behavior:'smooth', block:'start'});
  }
  return true;
}

let CURRENT_OBJECTS = [];
let ACTIVE_OBJECTS = new Set();
const OBJECT_COLORS = ['#e41a1c','#377eb8','#4daf4a','#984ea3','#ff7f00','#a65628','#f781bf','#999999'];

// Practice Object bubble concept state. Groupings come from the view model
// returned by /api/practice-objects, never from the analysis layer itself.
let PRACTICE_BUBBLES = [];
let SELECTED_BUBBLES = new Set();
let BUBBLE_FOCUS = new Map();
let REVIEW_MODE = false;
let HOVERED_BUBBLE = null;

function colorForObject(oid){
  const idx = CURRENT_OBJECTS.findIndex(o=>o.occurrence_id===oid);
  return OBJECT_COLORS[(idx>=0?idx:0) % OBJECT_COLORS.length];
}

function renderObjectList(objects){
  CURRENT_OBJECTS = objects || [];
  ACTIVE_OBJECTS = new Set();
  const el = document.getElementById('objectList');
  if(!CURRENT_OBJECTS.length){ el.textContent = 'No objects in passage.'; return; }
  let html = '';
  CURRENT_OBJECTS.forEach((o,i)=>{
    const col = OBJECT_COLORS[i % OBJECT_COLORS.length];
    html += '<label style="display:block;margin:2px 0"><input type="checkbox" onchange="toggleObject(\\''+o.occurrence_id+'\\', this.checked)"> <span style="display:inline-block;width:10px;height:10px;background:'+col+';margin-right:4px"></span>'+o.label+' <small>('+o.catalog_id+', m.'+(o.measure_numbers||[]).join(',')+')</small></label>';
  });
  el.innerHTML = html;
}

function toggleObject(oid, checked){
  if(checked) ACTIVE_OBJECTS.add(oid); else ACTIVE_OBJECTS.delete(oid);
}

function selectAllObjects(){
  CURRENT_OBJECTS.forEach(o=>{ ACTIVE_OBJECTS.add(o.occurrence_id); });
  // update checkboxes
  document.querySelectorAll('#objectList input[type=checkbox]').forEach(cb=>cb.checked=true);
}

function clearObjectSelection(){
  ACTIVE_OBJECTS.clear();
  document.querySelectorAll('#objectList input[type=checkbox]').forEach(cb=>cb.checked=false);
}

async function renderActiveNotation(){
  const panel = document.getElementById('notationPanel');
  if(!ACTIVE_OBJECTS.size){ panel.textContent = 'Select at least one object.'; return; }
  panel.textContent = 'Rendering notation...';
  let html = '';
  for(const oid of ACTIVE_OBJECTS){
    try {
      const res = await fetch('/api/notation/object',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:SESSION_ID, piece_id:currentPiece, occurrence_id:oid, mode:'context'})});
      const data = await res.json();
      if(data.svg){
        html += '<div style="margin:8px 0;border:1px solid #ddd;padding:4px"><b>'+oid+'</b><br>'+data.svg+'</div>';
      } else {
        html += '<div style="margin:8px 0;color:#b00">'+oid+': '+(data.diagnostics||[]).join('; ')+'</div>';
      }
    } catch(e){ html += '<div style="color:#b00">'+oid+': network error</div>'; }
  }
  panel.innerHTML = html || 'No notation rendered.';
}

async function renderPassageNotation(ideas){
  const panel = document.getElementById('notationPanel');
  panel.textContent = 'Rendering notation...';
  const startLabel = document.getElementById('startMeasure').value.trim();
  const endLabel = document.getElementById('endMeasure').value.trim();
  try {
    const res = await fetch('/api/passage/notation',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:SESSION_ID, piece_id:currentPiece, start_label:startLabel, end_label:endLabel})});
    const data = await res.json();
    if(!res.ok || !data.svg){
      panel.textContent = (data && (data.error || (data.diagnostics||[]).join('; '))) || 'Notation unavailable.';
      await loadBubbles({ideas: ideas || (data && data.practice_ideas)});
      return;
    }
    panel.innerHTML = '<div class="p-score-svg" style="border:1px solid #ddd;padding:4px">'+data.svg+'</div>';
    await loadBubbles({ideas: data.practice_ideas || ideas});
  } catch(e){
    panel.textContent = 'Network error rendering notation.';
  }
}

async function loadBubbles(options){
  const opts = options || {};
  REVIEW_MODE = !!opts.review_example;
  const panel = document.getElementById('notationPanel');
  if(REVIEW_MODE){
    // The retained Verovio SVG has stable note ids, so the hand-authored
    // bubbles can point at individual noteheads. Keep the PNG as a fallback.
    panel.innerHTML = '<img class="p-score" src="/api/review-score" alt="Reviewed OK00181 excerpt, measures 42 to 45">';
    try {
      const svgRes = await fetch('/api/review-score.svg');
      const svgText = await svgRes.text();
      if(svgRes.ok && svgText.indexOf('<svg') >= 0){
        panel.innerHTML = '<div class="p-score-svg">'+svgText+'</div>';
      }
    } catch(e){ /* keep the PNG fallback */ }
  }
  let payload;
  try {
    const res = await fetch('/api/practice-objects',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:SESSION_ID, review_example:REVIEW_MODE, ideas:opts.ideas||null})});
    payload = await res.json();
  } catch(e){
    payload = {source:'unavailable', label:'Practice Objects', note:'Could not load the Practice Object view.', bubbles:[]};
  }
  renderBubbles(payload);
  const img = panel.querySelector('img');
  if(img) img.addEventListener('load', drawBubbleConnectors);
}

function esc(s){
  return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function pctStyle(r){
  return 'left:'+r.left+'%;top:'+r.top+'%;width:'+r.width+'%;height:'+r.height+'%;';
}
function findBubble(id){ return PRACTICE_BUBBLES.find(function(b){ return b.id === id; }) || null; }

function renderBubbles(payload){
  SELECTED_BUBBLES = new Set();
  BUBBLE_FOCUS = new Map();
  HOVERED_BUBBLE = null;
  PRACTICE_BUBBLES = (payload && payload.bubbles) || [];
  const left = document.getElementById('bubbleColLeft');
  const right = document.getElementById('bubbleColRight');
  const panel = document.getElementById('notationPanel');
  left.innerHTML = ''; right.innerHTML = '';
  panel.querySelectorAll('.p-region,.p-focus-region').forEach(function(n){ n.remove(); });

  PRACTICE_BUBBLES.forEach(function(b){
    const bubble = document.createElement('div');
    bubble.className = 'p-bubble';
    bubble.dataset.id = b.id;
    bubble.style.setProperty('--c', b.color);
    bubble.style.setProperty('--soft', b.soft);
    bubble.setAttribute('role', 'button');
    bubble.tabIndex = 0;
    bubble.setAttribute('aria-pressed', 'false');
    let inner = '<span class="p-num">'+b.number+'</span>' +
      '<div class="p-kicker">'+esc(b.kicker)+'</div>' +
      '<div class="p-name">'+esc(b.name)+'</div>' +
      '<div class="p-blurb">'+esc(b.blurb)+'</div>';
    if(b.focuses && b.focuses.length){
      inner += '<div class="p-focus"><span class="p-focus-label">Smaller focus spots (mock)</span>' +
        b.focuses.map(function(f){ return '<button type="button" class="p-chip" data-parent="'+b.id+'" data-focus="'+f.id+'">'+esc(f.label)+'</button>'; }).join('') +
        '</div>';
    }
    bubble.innerHTML = inner;
    bubble.addEventListener('click', function(e){
      const chip = e.target.closest('.p-chip');
      if(chip){ e.stopPropagation(); toggleBubbleFocus(chip.dataset.parent, chip.dataset.focus); return; }
      togglePracticeBubble(b.id);
    });
    bubble.addEventListener('keydown', function(e){
      if(e.target.closest('.p-chip')) return;
      if(e.key === 'Enter' || e.key === ' '){ e.preventDefault(); togglePracticeBubble(b.id); }
    });
    bubble.addEventListener('mouseenter', function(){ setBubbleHover(b.id, true); });
    bubble.addEventListener('mouseleave', function(){ setBubbleHover(b.id, false); });
    (b.column === 'right' ? right : left).appendChild(bubble);

    const region = document.createElement('div');
    region.className = 'p-region';
    region.dataset.id = b.id;
    region.style.setProperty('--c', b.color);
    region.style.cssText += pctStyle(b.region);
    region.innerHTML = '<span class="p-dot">'+b.number+'</span>';
    panel.appendChild(region);
  });

  const tray = document.getElementById('practiceIdeas');
  const head = '<div class="p-tray-title">Selected focus' + (payload && payload.label ? ' · '+esc(payload.label) : '') + '</div>';
  let noteText = (payload && payload.note) || '';
  if(REVIEW_MODE) noteText += ' This example uses the existing review image; exercise generation still uses detected objects from the object list below.';
  tray.innerHTML = head + '<div class="p-note">'+esc(noteText)+'</div><div class="p-cards" id="pCards"></div><div id="pOverlap"></div>';
  renderBubbleTray();
  requestAnimationFrame(drawBubbleConnectors);
}

function togglePracticeBubble(id){
  if(SELECTED_BUBBLES.has(id)){ SELECTED_BUBBLES.delete(id); BUBBLE_FOCUS.delete(id); }
  else SELECTED_BUBBLES.add(id);
  syncActiveObjectsFromBubbles();
  renderBubbleTray();
  drawBubbleConnectors();
}
function toggleBubbleFocus(parentId, focusId){
  if(!SELECTED_BUBBLES.has(parentId)) SELECTED_BUBBLES.add(parentId);
  if(BUBBLE_FOCUS.get(parentId) === focusId) BUBBLE_FOCUS.delete(parentId);
  else BUBBLE_FOCUS.set(parentId, focusId);
  syncActiveObjectsFromBubbles();
  renderBubbleTray();
}
function clearBubbleSelection(){
  SELECTED_BUBBLES = new Set();
  BUBBLE_FOCUS = new Map();
  syncActiveObjectsFromBubbles();
  renderBubbleTray();
  drawBubbleConnectors();
}
function syncActiveObjectsFromBubbles(){
  if(REVIEW_MODE) return;
  const ids = new Set();
  PRACTICE_BUBBLES.forEach(function(b){
    if(SELECTED_BUBBLES.has(b.id)) (b.occurrence_ids || []).forEach(function(id){ ids.add(id); });
  });
  ACTIVE_OBJECTS = ids;
  document.querySelectorAll('#objectList input[type=checkbox]').forEach(function(cb,i){
    const obj = CURRENT_OBJECTS[i];
    cb.checked = !!obj && ACTIVE_OBJECTS.has(obj.occurrence_id);
  });
}
function setBubbleHover(id, on){
  const region = document.querySelector('.p-region[data-id="'+id+'"]');
  if(region) region.classList.toggle('is-hover', on && !SELECTED_BUBBLES.has(id));
  if(on) HOVERED_BUBBLE = id;
  else if(HOVERED_BUBBLE === id) HOVERED_BUBBLE = null;
  updateNoteEmphasis();
  drawBubbleConnectors();
}
function darkenHex(hex, factor){
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || ''));
  if(!m) return '#000000';
  const value = parseInt(m[1], 16);
  const channel = function(shift){ return Math.round(((value >> shift) & 255) * factor); };
  return '#'+((1 << 24) | (channel(16) << 16) | (channel(8) << 8) | channel(0)).toString(16).slice(1);
}
function updateNoteEmphasis(){
  const panel = document.getElementById('notationPanel');
  if(!panel) return;
  const svg = panel.querySelector('.p-score-svg svg');
  if(!svg) return;
  svg.querySelectorAll('.note.is-emboldened, .flag.is-emboldened').forEach(function(n){
    n.classList.remove('is-emboldened');
  });
  const active = new Set(SELECTED_BUBBLES);
  if(HOVERED_BUBBLE) active.add(HOVERED_BUBBLE);
  const notes = svg.querySelectorAll('g.note');
  active.forEach(function(id){
    const b = findBubble(id);
    if(!b || !b.note_ids || !b.note_ids.length) return;
    const wanted = new Set(b.note_ids.map(String));
    notes.forEach(function(n){
      if(!wanted.has(n.getAttribute('id'))) return;
      const ink = darkenHex(b.color, .58);
      n.style.setProperty('--em-ink', ink);
      n.classList.add('is-emboldened');
      // Verovio puts flags in a sibling stem group inside the chord/beam.
      const parent = n.closest('g.chord') || n.closest('g.beam');
      if(parent) parent.querySelectorAll('g.flag').forEach(function(f){
        f.style.setProperty('--em-ink', ink);
        f.classList.add('is-emboldened');
      });
    });
  });
}
function renderBubbleTray(){
  document.querySelectorAll('.p-bubble').forEach(function(node){
    const on = SELECTED_BUBBLES.has(node.dataset.id);
    node.classList.toggle('is-selected', on);
    node.setAttribute('aria-pressed', String(on));
    node.querySelectorAll('.p-chip').forEach(function(chip){
      chip.classList.toggle('is-active', BUBBLE_FOCUS.get(node.dataset.id) === chip.dataset.focus);
    });
  });
  const panel = document.getElementById('notationPanel');
  panel.querySelectorAll('.p-region').forEach(function(node){
    node.classList.toggle('is-active', SELECTED_BUBBLES.has(node.dataset.id));
  });
  updateNoteEmphasis();
  panel.querySelectorAll('.p-focus-region').forEach(function(n){ n.remove(); });
  BUBBLE_FOCUS.forEach(function(focusId, parentId){
    const b = findBubble(parentId);
    const f = b && (b.focuses||[]).find(function(x){ return x.id === focusId; });
    if(!f) return;
    const node = document.createElement('div');
    node.className = 'p-focus-region';
    node.style.setProperty('--c', b.color);
    node.style.cssText += pctStyle(f.region);
    node.innerHTML = '<span>'+esc(f.label)+'</span>';
    panel.appendChild(node);
  });

  const cards = document.getElementById('pCards');
  if(!cards) return;
  if(!SELECTED_BUBBLES.size){
    cards.innerHTML = '<span class="p-empty">Click a bubble to see its practice focus here.</span>';
  } else {
    cards.innerHTML = PRACTICE_BUBBLES.filter(function(b){ return SELECTED_BUBBLES.has(b.id); }).map(function(b){
      const f = (b.focuses||[]).find(function(x){ return x.id === BUBBLE_FOCUS.get(b.id); });
      return '<div class="p-card" style="--c:'+b.color+'"><span class="p-swatch"></span><div>' +
        '<div class="p-card-name">'+b.number+'. '+esc(b.name)+'</div>' +
        '<div class="p-card-detail">'+esc(b.detail)+'</div>' +
        (f ? '<div class="p-card-focus">Focus spot: '+esc(f.label)+'</div>' : '') +
        '</div></div>';
    }).join('');
  }
  const overlap = document.getElementById('pOverlap');
  if(overlap){
    if(SELECTED_BUBBLES.has('bass') && SELECTED_BUBBLES.has('final')){
      overlap.innerHTML = '<div class="p-overlap">Combined selection: the bass line runs under the final measure, so those two regions overlap in m. 45. Both colors stay visible — one continuous line plus one local moment.</div>';
    } else { overlap.innerHTML = ''; }
  }
}
function drawBubbleConnectors(){
  const svg = document.getElementById('bubbleConnectors');
  if(!svg) return;
  svg.innerHTML = '';
  if(window.matchMedia('(max-width: 1000px)').matches) return;
  const stage = document.getElementById('practiceStage');
  const panel = document.getElementById('notationPanel');
  if(!stage || !panel) return;
  const sr = stage.getBoundingClientRect();
  const pr = panel.getBoundingClientRect();
  svg.setAttribute('viewBox', '0 0 '+sr.width+' '+sr.height);
  PRACTICE_BUBBLES.forEach(function(b){
    const bubble = document.querySelector('.p-bubble[data-id="'+b.id+'"]');
    if(!bubble) return;
    const br = bubble.getBoundingClientRect();
    const fromX = (b.column === 'right' ? br.left : br.right) - sr.left;
    const fromY = br.top + br.height/2 - sr.top;
    const toX = pr.left - sr.left + (b.anchor.left/100)*pr.width;
    const toY = pr.top - sr.top + (b.anchor.top/100)*pr.height;
    const mid = (fromX + toX)/2;
    const on = SELECTED_BUBBLES.has(b.id);
    const path = document.createElementNS('http://www.w3.org/2000/svg','path');
    path.setAttribute('d', 'M '+fromX+' '+fromY+' C '+mid+' '+fromY+', '+mid+' '+toY+', '+toX+' '+toY);
    path.setAttribute('fill','none');
    path.setAttribute('stroke',b.color);
    path.setAttribute('stroke-width', on ? '2.4' : '1.3');
    path.setAttribute('stroke-opacity', on ? '0.85' : '0.25');
    path.setAttribute('stroke-dasharray', on ? 'none' : '4 5');
    svg.appendChild(path);
    const dot = document.createElementNS('http://www.w3.org/2000/svg','circle');
    dot.setAttribute('cx',toX); dot.setAttribute('cy',toY);
    dot.setAttribute('r', on ? '4.5' : '3');
    dot.setAttribute('fill',b.color);
    dot.setAttribute('fill-opacity', on ? '0.95' : '0.4');
    svg.appendChild(dot);
  });
}
async function loadReviewedExample(){
  await loadBubbles({review_example:true});
  document.getElementById('notationSection').scrollIntoView({behavior:'smooth',block:'start'});
}
window.addEventListener('resize', drawBubbleConnectors);

async function generateExercises(){
  const panel = document.getElementById('exercisePanel');
  if(!ACTIVE_OBJECTS.size){ panel.textContent = 'Select at least one object.'; return; }
  panel.textContent = 'Generating exercises...';
  const includeIndividual = document.getElementById('includeIndividual').checked;
  let res;
  try {
    res = await fetch('/api/exercises',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:SESSION_ID, piece_id:currentPiece, active_object_ids:Array.from(ACTIVE_OBJECTS), include_individual:includeIndividual})});
  } catch(e){ panel.textContent='Network error.'; return; }
  const data = await res.json();
  if(!res.ok){ panel.textContent = data.error || 'Exercise generation failed.'; return; }
  let html = '';
  (data.steps||[]).forEach((step,i)=>{
    html += '<div style="border:1px solid #ddd;padding:8px;margin:6px 0">';
    html += '<b>Step '+(i+1)+': '+step.purpose+'</b><br>';
    html += '<small>Transformation: '+step.transformation+'; objects: '+(step.source_occurrence_ids||[]).join(', ')+'</small><br>';
    html += '<p>'+step.guidance+'</p>';
    if(step.notation_svg){ html += step.notation_svg; }
    else if(step.notation_status){ html += '<small>Notation: '+step.notation_status+'</small>'; }
    html += '</div>';
  });
  panel.innerHTML = html || 'No exercises generated.';
  window._lastExerciseSteps = data.steps || [];
}

// Update selectPassage success to render object list
const _origSelectPassage = selectPassage;
// monkey patch by wrapping: after original, load objects from analysis? Instead update inside selectPassage via edit below.

async function openLegacyGraph(){
  const params = new URLSearchParams(window.location.search);
  const requested = params.get('piece') || 'debussy_clair_de_lune';
  const status = document.getElementById('libraryStatus');
  status.textContent = 'Opening '+requested+' in the graph-first workshop…';
  try {
    const listResponse = await fetch('/api/pieces', {cache:'no-store'});
    const listing = await listResponse.json();
    if (!listResponse.ok) throw new Error(listing.error || 'Could not load pieces.');
    PIECES = Array.isArray(listing.pieces) ? listing.pieces : [];
    const piece = PIECES.find(p => p.piece_id === requested || p.title === requested);
    if (!piece) throw new Error('Piece "'+requested+'" was not found. Available pieces: '+PIECES.map(p=>p.piece_id).join(', '));
    const response = await fetch('/api/piece/select', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({piece_id:piece.piece_id,session_id:SESSION_ID})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not select this piece.');
    currentPiece = piece.piece_id;
    showPieceMetadata(currentPiece);
    document.getElementById('dashboardPiece').innerHTML = '<b>'+esc(data.title)+'</b>'+(data.composer? ' — '+esc(data.composer) : '');
    document.getElementById('chat').innerHTML = '';
    document.getElementById('highlights').innerHTML = '';
    document.getElementById('receipts').innerHTML = '';
    document.getElementById('claims').innerHTML = '';
    document.getElementById('selectionInfo').textContent = 'No selection yet.';
    document.getElementById('startMeasure').value = '';
    document.getElementById('endMeasure').value = '';
    showDashboard();
    status.textContent = '';
    await loadAnalysis(currentPiece);
    await refreshDiffs();
  } catch (error) {
    status.textContent = 'Could not open the graph-first workshop: '+(error.message || error);
  }
}
window.onload=()=>LEGACY_GRAPH_MODE ? openLegacyGraph() : loadPieces();
</script></body></html>
"""


# Lightweight identity for a running Gradus demo instance.
GRADUS_SERVICE_NAME = "gradus-assistant-demo"
GRADUS_HEALTH_PATH = "/api/health"


registry = ScoreRegistry()
catalog = PieceCatalog()
learner_store = LearnerStore("artifacts/runs/assistant/learner.db")
difficulty_store = DifficultyStore("artifacts/runs/assistant/learner.db")
retriever = KnowledgeRetriever()

# in-memory sessions: session_id -> {current_piece_id, score, revision, bundle, resolved_selections, conversation, user_id}
_SESSIONS: dict[str, dict] = {}


def get_session(session_id: str) -> dict:
    if session_id not in _SESSIONS:
        _SESSIONS[session_id] = {
            "current_piece_id": None,
            "score": None,
            "revision": None,
            "bundle": None,
            "resolved_selections": {},
            "active_selection_handle": None,
            "active_object_ids": [],
            "exercise_steps": [],
            "analysis_cache": {},
            "analysis_runs": {},
            "occurrence_run": {},
            "conversation": [],
            "user_id": "synthetic_user",
        }
    return _SESSIONS[session_id]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(HTML_PAGE.encode())
            return
        if parsed.path in (GRADUS_HEALTH_PATH, "/health"):
            payload = {"status": "ok", "service": GRADUS_SERVICE_NAME}
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/pieces":
            try:
                pieces = catalog.list_pieces()
            except Exception as exc:
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(json.dumps({"error": f"Could not read piece catalog: {exc}"}).encode())
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(json.dumps({"pieces": pieces, "score_directory": str(catalog.score_dir)}).encode())
            return
        if parsed.path == "/api/score/pdf":
            self._handle_score_pdf(parse_qs(parsed.query))
            return
        if parsed.path == "/api/score/page.svg":
            self._handle_score_page_svg(parse_qs(parsed.query))
            return
        if parsed.path == "/api/score/geometry":
            self._handle_score_geometry(parse_qs(parsed.query))
            return
        if parsed.path in ("/api/review-score", "/api/review-score.svg"):
            is_svg = parsed.path.endswith(".svg")
            relative_path = REVIEW_SCORE_SVG_RELATIVE_PATH if is_svg else REVIEW_SCORE_RELATIVE_PATH
            try:
                payload = (_REPO_ROOT / relative_path).read_bytes()
                if is_svg:
                    # Give each hand-authored bubble's notes its own ink, as
                    # the live passage renderer already does for practice ideas.
                    color_map: dict[str, str] = {}
                    for bubble in REVIEWED_PRACTICE_BUBBLES:
                        for note_id in bubble.get("note_ids", []):
                            color_map[note_id] = bubble["color"]
                    payload = self._color_passage_svg(
                        payload.decode("utf-8"), color_map
                    ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml" if is_svg else "image/png")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except OSError:
                self.send_response(404)
                self.end_headers()
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(body.decode() or "{}")
        except Exception:
            data = {}
        if parsed.path == "/api/chat":
            self._handle_chat(data)
        elif parsed.path == "/api/piece/select":
            self._handle_piece_select(data)
        elif parsed.path == "/api/piece/open":
            self._handle_piece_open(data)
        elif parsed.path == "/api/piece/analysis/status":
            self._handle_piece_analysis_status(data)
        elif parsed.path == "/api/piece/add":
            self._handle_piece_add(data)
        elif parsed.path == "/api/session/reset":
            self._handle_session_reset(data)
        elif parsed.path == "/api/learner/delete":
            self._handle_delete(data)
        elif parsed.path == "/api/learner/read":
            self._handle_read(data)
        elif parsed.path == "/api/difficulty/delete":
            self._handle_difficulty_delete(data)
        elif parsed.path == "/api/difficulty/read":
            self._handle_difficulty_read(data)
        elif parsed.path in ("/api/analysis", "/api/dashboard", "/api/workspace", "/api/piece/analysis", "/api/dashboard/analysis"):
            self._handle_analysis(data)
        elif parsed.path in ("/api/analysis/stream", "/api/dashboard/stream"):
            self._handle_analysis_stream(data)
        elif parsed.path in ("/api/passage/select", "/api/selection/resolve", "/api/selection"):
            self._handle_passage_select(data)
        elif parsed.path in ("/api/notation/object", "/api/notation/render"):
            self._handle_notation_object(data)
        elif parsed.path in ("/api/passage/notation", "/api/notation/passage"):
            self._handle_passage_notation(data)
        elif parsed.path in ("/api/exercises", "/api/practice/exercises"):
            self._handle_exercises(data)
        elif parsed.path == "/api/objects/active":
            self._handle_active_objects(data)
        elif parsed.path == "/api/practice-objects":
            self._handle_practice_objects(data)
        else:
            self.send_response(404)
            self.end_headers()

    def _handle_practice_objects(self, data: dict):
        """Return a small bubble view model for the Practice Object concept UI.

        The reviewed excerpt uses the owner's hand-authored grouping. Other
        passages get display bubbles built from existing detections, clearly
        labelled as such; neither case claims automatic Practice Object grouping.
        """
        if data.get("review_example"):
            payload = {
                "source": "hand-authored",
                "label": "River Flows in You · mm. 42–45 (OK00181)",
                "note": "Owner's hand-authored grouping from the review notes. Highlight regions are mock approximations, not detected Practice Objects.",
                "bubbles": REVIEWED_PRACTICE_BUBBLES,
            }
        else:
            ideas = data.get("ideas") or {}
            raw = ideas.get("ideas") or []
            friendly_labels = {
                "leap_to_chord": "Leap into a chord",
                "wide_broken_chord": "Wide broken-chord pattern",
                "intervallic_melody": "Melody with wide jumps",
                "arpeggiated_accompaniment": "Arpeggiated accompaniment",
                "broken_chord_accompaniment": "Broken-chord pattern",
                # Recurrence is a modifier, not a learner-facing object label.
                # Unresolved recurring sonorities stay detector evidence only.
                "arpeggiated": "Arpeggiated pattern",
                "ascending_scalar_run": "Rising run",
                "descending_scalar_run": "Falling run",
                "chord_landing": "Chord landing",
            }
            bubbles = []
            for i, idea in enumerate(raw[:4]):
                hand = str(idea.get("hand") or "").lower()
                if hand.startswith("left") or hand == "lh":
                    region = {"left": 2, "top": 58, "width": 96, "height": 38}
                    anchor = {"left": 20, "top": 74}
                elif hand.startswith("right") or hand == "rh":
                    region = {"left": 2, "top": 6, "width": 96, "height": 44}
                    anchor = {"left": 20, "top": 24}
                else:
                    region = {"left": 2, "top": 10, "width": 96, "height": 82}
                    anchor = {"left": 20, "top": 40}
                measures = [str(m) for m in (idea.get("measure_numbers") or [])]
                label = friendly_labels.get(
                    str(idea.get("catalog_id") or ""),
                    str(idea.get("label") or "Practice idea"),
                ).replace(" (role unresolved)", "")
                recurrence = str(idea.get("recurrence_note") or "")
                if recurrence:
                    label = f"{label} · {recurrence}"
                bubbles.append({
                    "id": "idea-" + str(idea.get("idea_id", i + 1)),
                    "number": i + 1,
                    "column": "left" if i % 2 == 0 else "right",
                    "name": label,
                    "kicker": "m. " + ", ".join(measures[:3]) if measures else "Detected idea",
                    "blurb": "An existing detection, shown as a selectable bubble.",
                    "detail": "This bubble groups a detected idea for display. It is not an owner-reviewed Practice Object and is not automatic Practice Object grouping.",
                    "color": str(idea.get("color") or "#377eb8"),
                    "soft": "#eef4fa",
                    "region": region,
                    "anchor": anchor,
                    "focuses": [],
                    "note_ids": [str(x) for x in (idea.get("note_ids") or [])],
                    "occurrence_ids": [str(x) for x in (idea.get("occurrence_ids") or [])],
                })
            if not bubbles:
                bubbles = [{
                    "id": "passage", "number": 1, "column": "left",
                    "name": "Selected passage", "kicker": "Whole selection",
                    "blurb": "No reviewed bubble breakdown for this passage.",
                    "detail": "Only the reviewed OK00181 excerpt has a hand-authored bubble breakdown. This single bubble is a placeholder, not a detected Practice Object.",
                    "color": "#377eb8", "soft": "#eef4fa",
                    "region": {"left": 2, "top": 8, "width": 96, "height": 86},
                    "anchor": {"left": 20, "top": 30},
                    "focuses": [], "note_ids": [], "occurrence_ids": [],
                }]
            payload = {
                "source": "idea-based" if raw else "placeholder",
                "label": "Current passage",
                "note": "Bubbles group existing detections for display. They are not owner-reviewed Practice Objects and are not automatic Practice Object grouping.",
                "bubbles": bubbles,
            }
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _handle_chat(self, data: dict):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def emit(event: dict) -> None:
            try:
                self.wfile.write((json.dumps(event) + "\n").encode())
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

        emit({"type": "progress", "message": "Request received; loading score and session context"})
        text = str(data.get("text", ""))
        session_id = str(data.get("session_id", "web_session"))
        piece_id = data.get("piece_id")
        score_id = data.get("score_id")
        mode = str(data.get("context_use_mode", "allow"))
        session = get_session(session_id)

        # Resolve score from piece catalog or legacy fixture
        score = None
        rev = None
        bundle = None
        if piece_id:
            try:
                rec = catalog.preanalyze(str(piece_id))
                score = rec.score
                rev = rec.revision
                bundle = rec.bundle
                session["current_piece_id"] = str(piece_id)
            except Exception:
                piece_id = None
        if score is None and score_id:
            score = FIXTURES.get(str(score_id))
            if score is not None:
                rev = registry.register(score).revision
        if score is None and session.get("score") is not None:
            score = session["score"]
            rev = session["revision"]
            bundle = session["bundle"]
            piece_id = session["current_piece_id"]
        if score is None:
            score = fixture_clean_two_measures()
            rev = registry.register(score).revision

        session["score"] = score
        session["revision"] = rev
        session["bundle"] = bundle
        # bounded history before current turn
        prior_history = list(session["conversation"])[-12:]
        from gradus.assistant.providers.factory import get_provider
        provider = get_provider(_SERVER_PROVIDER, model=_SERVER_MODEL, base_url=_SERVER_BASE_URL)
        store = learner_store if mode == "allow" else None
        dstore = difficulty_store if mode == "allow" else None
        active_handle = session.get("active_selection_handle")
        if active_handle and active_handle in (session.get("resolved_selections") or {}):
            passed_selections = {active_handle: session["resolved_selections"][active_handle]}
        else:
            passed_selections = {}
        # Phase 6: contextual teacher inputs
        active_object_ids = data.get("active_object_ids")
        if active_object_ids is not None:
            session["active_object_ids"] = [str(x) for x in active_object_ids]
        exercise_context = data.get("exercise_context")
        if exercise_context is not None:
            session["exercise_context"] = exercise_context
        ui_selection = data.get("ui_selection")
        if not isinstance(ui_selection, dict):
            ui_selection = {}
        ui_selection = dict(ui_selection)
        ui_selection.setdefault("active_object_ids", session.get("active_object_ids", []))
        if session.get("active_selection_handle") and session.get("resolved_selections", {}).get(session.get("active_selection_handle")):
            _sel = session["resolved_selections"][session["active_selection_handle"]]
            ui_selection.setdefault("selected_measures", list(getattr(_sel, "canonical_measure_ids", []) or []))
        if exercise_context is not None:
            ui_selection.setdefault("exercise_context", exercise_context)
        orch = Orchestrator(
            provider, registry, learner_store=store, retriever=retriever,
            difficulty_store=dstore, resolved_selections=passed_selections,
            bundle=bundle,
            analysis_cache=session.get("analysis_cache", {}),
            analysis_runs=session.get("analysis_runs", {}),
            occurrence_run=session.get("occurrence_run", {}),
            progress_callback=lambda message: emit({"type": "progress", "message": message}),
        )
        import uuid as _uuid
        client_req = data.get("request_id")
        req_id = str(client_req) if client_req else f"req_{_uuid.uuid4().hex}"
        req = AssistantRequest(
            request_id=req_id, session_id=session_id, text=text,
            score_revision=rev, context_use_mode=mode, user_id=session.get("user_id", "synthetic_user"),  # type: ignore
            idempotency_key=req_id,
            ui_selection=ui_selection,
        )
        resp = orch.handle(req, score, history=prior_history)
        # update session resolved handles and analysis state
        for _h, _sel in (orch.resolved_selections or {}).items():
            session["resolved_selections"][_h] = _sel
        if orch.resolved_selections:
            session["active_selection_handle"] = list(orch.resolved_selections.keys())[-1]
        session["analysis_cache"] = orch.analysis_cache
        session["analysis_runs"] = orch.analysis_runs
        session["occurrence_run"] = orch.occurrence_run
        session["conversation"].append({"role": "user", "content": text, "learner_persistence": any(m in text.lower() for m in ("remember", "save", "note that", "keep in mind", "store", "prefer", "i like"))})
        session["conversation"].append({"role": "assistant", "content": resp.explanation, "used_learner_record_ids": list(resp.used_learner_record_ids)})
        payload = resp.to_dict()
        payload["score_revision"] = rev
        payload["piece_id"] = piece_id or session.get("current_piece_id")
        payload["session_id"] = session_id
        try:
            payload["difficulty_annotations"] = difficulty_store.read("synthetic_user", score_revision=rev)[:20] if mode == "allow" else []
        except Exception:
            payload["difficulty_annotations"] = []
        # include last resolved selection measures if any
        last_sel = None
        active_handle = session.get("active_selection_handle")
        if active_handle and active_handle in session["resolved_selections"]:
            last = session["resolved_selections"][active_handle]
        elif session["resolved_selections"]:
            last = list(session["resolved_selections"].values())[-1]
        else:
            last = None
        if last is not None:
            last_sel = {"start": str(last.start), "end": str(last.end), "measures": list(last.canonical_measure_ids), "portion": (last.filters or {}).get("portion")}
        payload["last_selection"] = last_sel
        emit({"type": "result", "data": payload})

    @staticmethod
    def _prepare_piece_session(session: dict, piece_id: str, rec) -> None:
        session["current_piece_id"] = piece_id
        session["score"] = rec.score
        session["revision"] = rec.revision
        session["bundle"] = None
        session["resolved_selections"] = {}
        session["active_selection_handle"] = None
        session["analysis_cache"] = {}
        session["analysis_runs"] = {}
        session["occurrence_run"] = {}
        session["conversation"] = []

    def _handle_score_pdf(self, query: dict) -> None:
        """Serve the adapter's PDF so the browser can fetch and report errors."""
        piece_id = (query.get("piece_id") or [""])[0]
        if not piece_id:
            self._send_json(self, 400, {"error": "piece_id is required.", "code": "missing_piece"})
            return
        try:
            rec = catalog.load(piece_id)
        except KeyError:
            self._send_json(self, 404, {
                "error": f"Unknown piece '{piece_id}'. Choose a piece from the library.",
                "code": "unknown_piece", "piece_id": piece_id,
            })
            return
        except Exception as exc:
            self._send_json(self, 400, {"error": _score_error_message(exc), "code": "score_unavailable"})
            return
        try:
            info = resolve_score_pdf(piece_id, rec.source_path, revision=rec.revision)
        except ScorePdfError as exc:
            self._send_json(self, 500, {"error": str(exc), "code": "pdf_unavailable", "piece_id": piece_id})
            return
        except Exception as exc:
            self._send_json(self, 500, {
                "error": f"Could not prepare the score PDF: {_analysis_error_message(exc)}. "
                         "Add the piece again or check the server log.",
                "code": "pdf_unavailable", "piece_id": piece_id,
            })
            return
        try:
            payload = info.pdf_path.read_bytes()
        except OSError:
            self._send_json(self, 500, {
                "error": f"The generated PDF disappeared: {info.pdf_path}. Reopen the piece to render it again.",
                "code": "pdf_unavailable", "piece_id": piece_id,
            })
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Score-Piece", piece_id)
        self.send_header("X-Score-Revision", str(rec.revision or ""))
        self.send_header("X-Score-PDF-Renderer", info.renderer)
        self.end_headers()
        self.wfile.write(payload)

    def _handle_score_page_svg(self, query: dict) -> None:
        """Serve the exact engraved SVG page used to create the cached PDF."""
        piece_id = (query.get("piece_id") or [""])[0]
        try:
            page_number = int((query.get("page") or ["0"])[0])
        except (TypeError, ValueError):
            page_number = 0
        if not piece_id or page_number < 1:
            self._send_json(self, 400, {
                "error": "piece_id and a positive page number are required.",
                "code": "invalid_score_page",
            })
            return
        try:
            rec = catalog.load(piece_id)
            info = resolve_score_pdf(piece_id, rec.source_path, revision=rec.revision)
            if page_number > len(info.page_svg_paths):
                self._send_json(self, 404, {
                    "error": f"Score page {page_number} does not exist.",
                    "code": "score_page_not_found",
                })
                return
            path = info.page_svg_paths[page_number - 1]
            payload = path.read_bytes()
        except KeyError:
            self._send_json(self, 404, {
                "error": f"Unknown piece '{piece_id}'. Choose a piece from the library.",
                "code": "unknown_piece",
            })
            return
        except Exception as exc:
            self._send_json(self, 500, {
                "error": f"Could not load score page: {_analysis_error_message(exc)}",
                "code": "score_page_unavailable",
            })
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Score-Piece", piece_id)
        self.send_header("X-Score-Revision", str(rec.revision or ""))
        self.end_headers()
        self.wfile.write(payload)

    def _handle_score_geometry(self, query: dict) -> None:
        """Pass through ad2.1 geometry when available; never invent a schema."""
        piece_id = (query.get("piece_id") or [""])[0]
        if not piece_id:
            self._send_json(self, 400, {"error": "piece_id is required.", "code": "missing_piece"})
            return
        try:
            rec = catalog.load(piece_id)
        except KeyError:
            self._send_json(self, 404, {"error": f"Unknown piece '{piece_id}'.", "code": "unknown_piece"})
            return
        try:
            info = resolve_score_pdf(piece_id, rec.source_path, revision=rec.revision)
        except Exception as exc:
            self._send_json(self, 503, {
                "error": f"Measure geometry is unavailable: {_analysis_error_message(exc)}",
                "code": "geometry_unavailable", "measures": [],
            })
            return
        if info.geometry is None:
            self._send_json(self, 404, {
                "error": "Measure geometry is not available for this score yet (gradus-ad2.1). "
                         "The score remains readable without it.",
                "code": "geometry_unavailable", "measures": [],
            })
            return
        self._send_json(self, 200, info.geometry)

    def _handle_piece_open(self, data: dict) -> None:
        """Piece-library selection: metadata and PDF URL now, analysis in background."""
        piece_id = str(data.get("piece_id", "")).strip()
        session_id = str(data.get("session_id", "web_session"))
        if not piece_id:
            self._send_json(self, 400, {
                "error": "Choose a piece from the library first.", "code": "missing_piece",
            })
            return
        try:
            rec = catalog.load(piece_id)
        except KeyError:
            self._send_json(self, 404, {
                "error": f"Unknown piece '{piece_id}'. Choose a piece from the library.",
                "code": "unknown_piece", "piece_id": piece_id,
            })
            return
        except Exception as exc:
            self._send_json(self, 400, {
                "error": _score_error_message(exc), "code": "score_unavailable", "piece_id": piece_id,
            })
            return
        session = get_session(session_id)
        self._prepare_piece_session(session, piece_id, rec)
        # Check the PDF seam before switching views so a renderer failure is an
        # actionable message on the library screen, not a blank iframe.
        try:
            info = resolve_score_pdf(piece_id, rec.source_path, revision=rec.revision)
        except ScorePdfError as exc:
            self._send_json(self, 500, {"error": str(exc), "code": "pdf_unavailable", "piece_id": piece_id})
            return
        except Exception as exc:
            self._send_json(self, 500, {
                "error": f"Could not prepare the score PDF: {_analysis_error_message(exc)}.",
                "code": "pdf_unavailable", "piece_id": piece_id,
            })
            return
        state = _start_background_analysis(session_id, piece_id, rec.revision)
        self._send_json(self, 200, {
            "piece_id": piece_id,
            "title": rec.title,
            "composer": rec.composer,
            "revision": rec.revision,
            "measure_count": rec.measure_count,
            "session_id": session_id,
            "pdf_url": "/api/score/pdf?piece_id=" + quote(piece_id),
            "pdf_renderer": info.renderer,
            "analysis": {
                "status": state.get("status"),
                "run_id": state.get("run_id"),
                "progress": state.get("progress", 0.0),
            },
        })

    def _handle_piece_analysis_status(self, data: dict) -> None:
        """Non-blocking snapshot for the corner progress window."""
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        piece_id = str(data.get("piece_id") or session.get("current_piece_id") or "")
        idle = {
            "status": "idle", "progress": 0.0, "piece_id": piece_id,
            "message": "Open a piece from the library to start analysis.",
        }
        if not piece_id:
            self._send_json(self, 200, idle)
            return
        state = _background_analysis_snapshot(session_id, piece_id)
        if not state:
            self._send_json(self, 200, idle)
            return
        self._send_json(self, 200, {
            "status": state.get("status"),
            "piece_id": piece_id,
            "run_id": state.get("run_id"),
            "revision": state.get("revision"),
            "progress": state.get("progress", 0.0),
            "stage": state.get("stage"),
            "message": state.get("message"),
            "error": state.get("error"),
            "events": list(state.get("events") or [])[-8:],
        })

    def _handle_piece_select(self, data: dict):
        piece_id = str(data.get("piece_id", ""))
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        # Selection is deliberately lightweight: load/parse the score for its
        # identity, but leave semantic and difficulty analysis to the single
        # analysis run started by the dashboard.
        try:
            rec = catalog.load(piece_id)
        except Exception as e:
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": _analysis_error_message(e)}).encode())
            return
        self._prepare_piece_session(session, piece_id, rec)
        payload = {
            "piece_id": piece_id,
            "title": rec.title,
            "composer": rec.composer,
            "measure_count": rec.measure_count,
            "measure_labels": rec.measure_labels,
            "revision": rec.revision,
            "session_id": session_id,
        }
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    @staticmethod
    def _store_analysis_in_session(session: dict, result) -> None:
        session["current_piece_id"] = result.piece_id
        session["score"] = result.score
        session["revision"] = result.revision
        session["bundle"] = result.bundle
        session["analysis_run_id"] = result.run_id

    @staticmethod
    def _send_json(handler, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def _handle_analysis(self, data: dict):
        """Synchronous JSON view; the browser uses /api/analysis/stream."""
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        piece_id = data.get("piece_id") or session.get("current_piece_id")
        client_rev = data.get("score_revision")
        tracker = None
        try:
            if piece_id:
                tracker = AnalysisProgressTracker(
                    run_id=str(data.get("run_id") or f"analysis_{uuid.uuid4().hex}")
                )
                result = run_piece_analysis(
                    str(piece_id), catalog=catalog, tracker=tracker, complete=False
                )
                self._store_analysis_in_session(session, result)
                payload = dict(result.payload)
                rev = result.revision
                result.complete()
                progress = [event.to_dict() for event in result.events]
            else:
                # Legacy fixture callers may hold a score in the session only.
                if session.get("score") is None:
                    self._send_json(self, 400, {"error": "no piece selected"})
                    return
                analysis = build_dashboard_analysis(
                    session["score"],
                    registry=registry,
                    bundle=session.get("bundle"),
                    piece_id=session.get("current_piece_id"),
                )
                payload = analysis.to_dict()
                rev = session.get("revision") or analysis.score_revision
                progress = []
            stale = client_rev is not None and str(client_rev) != str(rev)
            payload["session_id"] = session_id
            payload["stale_revision"] = stale
            payload["requested_revision"] = client_rev
            if tracker is not None:
                payload["analysis_progress"] = progress
            self._send_json(self, 200, payload)
        except Exception as exc:
            error = {"error": _analysis_error_message(exc)}
            if tracker is not None:
                error["analysis_run_id"] = tracker.run_id
                error["analysis_progress"] = [event.to_dict() for event in tracker.events]
            self._send_json(self, 500, error)

    def _handle_analysis_stream(self, data: dict):
        """NDJSON stream of structured milestones, one result, or one error."""
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def emit(event: dict) -> None:
            try:
                self.wfile.write((json.dumps(event) + "\n").encode())
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

        tracker = AnalysisProgressTracker(
            run_id=str(data.get("run_id") or f"analysis_{uuid.uuid4().hex}"),
            on_emit=lambda event: emit({"type": "analysis_progress", "progress": event.to_dict()}),
        )
        try:
            piece_id = data.get("piece_id") or session.get("current_piece_id")
            if not piece_id:
                raise ValueError("no piece selected")
            result = run_piece_analysis(
                str(piece_id), catalog=catalog, tracker=tracker, complete=False
            )
            self._store_analysis_in_session(session, result)
            payload = dict(result.payload)
            client_rev = data.get("score_revision")
            stale = client_rev is not None and str(client_rev) != str(result.revision)
            payload["session_id"] = session_id
            payload["stale_revision"] = stale
            payload["requested_revision"] = client_rev
            result_event = {"type": "result", "data": payload}
            # Only now, with the dashboard payload fully prepared, report 100%.
            result.complete()
            emit(result_event)
        except Exception as exc:
            emit({
                "type": "error",
                "error": _analysis_error_message(exc),
                "analysis_run_id": tracker.run_id,
                "progress": tracker.progress,
            })

    def _handle_passage_select(self, data: dict):
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        piece_id = data.get("piece_id") or session.get("current_piece_id")
        start_label = str(data.get("start_label") or data.get("start") or data.get("measure_start") or "").strip()
        end_label = str(data.get("end_label") or data.get("end") or data.get("measure_end") or "").strip()
        if not start_label or not end_label:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "start and end measure labels are required", "code": "missing_labels"}).encode())
            return
        # Resolve score
        score = None
        rec = None
        rev = None
        bundle = None
        if piece_id:
            try:
                rec = catalog.preanalyze(str(piece_id))
                score = rec.score
                rev = rec.revision
                bundle = rec.bundle
                session["current_piece_id"] = str(piece_id)
            except Exception as exc:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(exc)}).encode())
                return
        if score is None and session.get("score") is not None:
            score = session["score"]
            rev = session["revision"]
            bundle = session["bundle"]
        if score is None:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "no piece selected", "code": "no_score"}).encode())
            return
        from gradus.assistant.selection_resolver import resolve_selection, Ambiguity
        from gradus.assistant.contracts import SelectionRequest
        from gradus.assistant.analysis_adapter import build_analysis_view

        req = SelectionRequest(original_phrase=f"measures {start_label} through {end_label}", measure_labels=(start_label, end_label))
        res = resolve_selection(score, rev, req)
        if isinstance(res, Ambiguity):
            self.send_response(409)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "status": "ambiguous",
                "reason": res.reason,
                "candidates": [c.to_dict() for c in res.candidates],
                "score_revision": rev,
            }).encode())
            return
        # store selection
        session["resolved_selections"][res.selection_handle] = res
        session["active_selection_handle"] = res.selection_handle
        session["score"] = score
        session["revision"] = rev
        session["bundle"] = bundle
        # nearby measures: previous 3 and next 3 labels around span
        measures = score.measures
        try:
            start_idx = next(i for i, m in enumerate(measures) if m.measure_number == str(res.canonical_measure_ids[0]))
            end_idx = next(i for i, m in enumerate(measures) if m.measure_number == str(res.canonical_measure_ids[-1]))
        except StopIteration:
            start_idx = 0
            end_idx = len(measures) - 1
        before = [m.measure_number for m in measures[max(0, start_idx - 3):start_idx]]
        after = [m.measure_number for m in measures[end_idx + 1:end_idx + 4]]
        # build analysis view
        if bundle is None:
            from gradus.score_understanding import build_semantic_bundle

            try:
                bundle = build_semantic_bundle(score)
            except Exception:
                bundle = None
            session["bundle"] = bundle
        view = build_analysis_view(score, res, registry, bundle=bundle)
        cache_key = f"{res.score_revision}:{res.selection_handle}:{res.start}:{res.end}"
        session.setdefault("analysis_cache", {})[cache_key] = view
        session.setdefault("analysis_runs", {})[view.analysis_run_id] = {
            "score_revision": view.score_revision,
            "analysis_run_id": view.analysis_run_id,
            "view": view.to_dict(),
            "bundle": bundle,
            "occurrence_ids": {o.occurrence_id for o in view.objects},
        }
        for o in view.objects:
            session.setdefault("occurrence_run", {})[o.occurrence_id] = view.analysis_run_id
        try:
            from gradus.assistant.practice_ideas import select_practice_ideas
            _ideas = select_practice_ideas(view.objects, max_ideas=5)
        except Exception as _exc:
            _ideas = {"ideas": [], "omitted_count": 0, "total_candidates": 0, "message": f"practice_idea_error:{_exc}", "max_ideas": 5}
        session["last_practice_ideas"] = _ideas
        payload = {
            "status": "resolved",
            "session_id": session_id,
            "piece_id": str(piece_id) if piece_id is not None else session.get("current_piece_id"),
            "score_revision": rev,
            "selection": res.to_dict(),
            "analysis": view.to_dict(),
            "analysis_run_id": view.analysis_run_id,
            "nearby_measures": {"before": before, "after": after},
            "practice_ideas": _ideas,
        }
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def _handle_passage_notation(self, data: dict):
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        piece_id = data.get("piece_id") or session.get("current_piece_id")
        start_label = str(data.get("start_label") or data.get("start") or data.get("measure_start") or "").strip()
        end_label = str(data.get("end_label") or data.get("end") or data.get("measure_end") or "").strip()
        score = None
        bundle = None
        rec = None
        rev = session.get("revision")
        if piece_id:
            try:
                rec = catalog.preanalyze(str(piece_id))
                score = rec.score
                bundle = rec.bundle
                rev = rec.revision
                session["current_piece_id"] = str(piece_id)
            except Exception as exc:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(exc)}).encode())
                return
        if score is None and session.get("score") is not None:
            score = session["score"]
            bundle = session["bundle"]
            rev = session.get("revision", rev)
        if score is None or bundle is None:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "no score/bundle", "code": "no_score"}).encode())
            return

        # Resolve selection
        from gradus.assistant.selection_resolver import resolve_selection, Ambiguity
        from gradus.assistant.contracts import SelectionRequest
        from gradus.assistant.analysis_adapter import build_analysis_view
        if (not start_label or not end_label) and session.get("active_selection_handle") in (session.get("resolved_selections") or {}):
            active = session["resolved_selections"][session["active_selection_handle"]]
            start_label = str(active.start)
            end_label = str(active.end)
        if not start_label or not end_label:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "start and end measure labels are required", "code": "missing_labels"}).encode())
            return
        req = SelectionRequest(original_phrase=f"measures {start_label} through {end_label}", measure_labels=(start_label, end_label))
        res = resolve_selection(score, rev, req)
        if isinstance(res, Ambiguity):
            self.send_response(409)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ambiguous", "reason": res.reason, "candidates": [c.to_dict() for c in res.candidates]}).encode())
            return

        # Build analysis view + ideas
        view = build_analysis_view(score, res, registry, bundle=bundle)
        try:
            from gradus.assistant.practice_ideas import select_practice_ideas
            ideas = select_practice_ideas(view.objects, max_ideas=5)
        except Exception as exc:
            ideas = {"ideas": [], "omitted_count": 0, "total_candidates": 0, "message": f"practice_idea_error:{exc}", "max_ideas": 5}

        # Collect events for selected measures
        selected_labels = set(str(x) for x in (res.canonical_measure_ids or []))
        selected_events = [e for e in getattr(bundle, "events", []) or [] if str(getattr(e, "measure_number", "")) in selected_labels and not getattr(e, "is_rest", False)]
        if not selected_events:
            # fallback by onset range
            selected_events = [e for e in getattr(bundle, "events", []) or [] if getattr(e, "onset", None) is not None and res.start <= e.onset < res.end and not getattr(e, "is_rest", False)]
        if not selected_events:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "no events in selected passage", "code": "no_events"}).encode())
            return

        # Build a synthetic full-passage object spanning all selected events.
        from fractions import Fraction
        from gradus.score_understanding.models import MusicalObject, SemanticBundle

        def _msort(v):
            try:
                return (0, int(v))
            except Exception:
                return (1, str(v))

        start_onset = min(e.onset for e in selected_events)
        end_onset = max(e.end for e in selected_events)
        measure_start = min((e.measure_index for e in selected_events if getattr(e, "measure_index", None) is not None), default=None)
        measure_end = max((e.measure_index for e in selected_events if getattr(e, "measure_index", None) is not None), default=None)
        measure_numbers = tuple(sorted({str(getattr(e, "measure_number", "")) for e in selected_events if getattr(e, "measure_number", None) is not None}, key=_msort))
        event_ids = tuple(e.event_id for e in selected_events)
        synthetic_id = "passage:full_notation"
        synthetic = MusicalObject(
            object_id="melodic_line",
            occurrence_id=synthetic_id,
            kind="full_passage",
            label="Full passage",
            hand=None,
            start_onset=start_onset,
            end_onset=end_onset,
            measure_start=measure_start,
            measure_end=measure_end,
            measure_numbers=measure_numbers,
            evidence_event_ids=event_ids,
            token_ids=(),
            gesture_ids=(),
            confidence=1.0,
            payload={},
            caveats=(),
            category="part",
            constituent_event_ids=event_ids,
            context_event_ids=(),
            boundary_reason="passage_selection",
            separation_ambiguity=(),
            related_occurrence_ids=(),
        )
        bundle2 = SemanticBundle(
            events=tuple(bundle.events),
            derived_tokens=tuple(getattr(bundle, "derived_tokens", ()) or ()),
            gestures=tuple(getattr(bundle, "gestures", ()) or ()),
            musical_objects=tuple(getattr(bundle, "musical_objects", ()) or ()) + (synthetic,),
            object_components=tuple(getattr(bundle, "object_components", ()) or ()),
            micro_moments=tuple(getattr(bundle, "micro_moments", ()) or ()),
            score_id=getattr(bundle, "score_id", None),
        )

        try:
            from gradus.io.musicxml import load_musicxml_document
            from gradus.output.object_notation import build_notation_source, build_object_excerpt
            from gradus.output.notation_renderer import render_excerpt, VerovioRenderer
            doc = load_musicxml_document(rec.source_path if rec is not None else score.source_path)
            source = build_notation_source(doc, score)
            excerpt = build_object_excerpt(source, bundle2, synthetic_id, options={"mode": "context"})
            if excerpt.status != "success":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({
                    "status": excerpt.status,
                    "diagnostics": list(excerpt.diagnostics),
                    "practice_ideas": ideas,
                }).encode())
                return
            result = render_excerpt(excerpt, renderer=VerovioRenderer())
            svg = result.svg
            # Color map from idea event ids to written note ids. The same map
            # is returned to the browser so bubbles can emphasise their notes.
            by_idea, by_occurrence = _idea_note_ids(
                ideas.get("ideas", []), getattr(bundle, "events", []) or []
            )
            color_map: dict[str, str] = {}
            for idea in ideas.get("ideas", []):
                note_ids = by_idea.get(str(idea.get("idea_id") or ""), [])
                idea["note_ids"] = note_ids
                for written_id in note_ids:
                    if written_id not in color_map:
                        color_map[written_id] = str(idea.get("color") or "")
            if svg and color_map:
                svg = self._color_passage_svg(svg, color_map)
            payload = {
                "status": result.status,
                "svg": svg,
                "diagnostics": list(result.diagnostics) + list(excerpt.diagnostics),
                "practice_ideas": ideas,
                "color_map": color_map,
                "note_ids_by_idea": by_idea,
                "note_ids_by_occurrence": by_occurrence,
                "occurrence_ids": [i.get("occurrence_ids", []) for i in ideas.get("ideas", [])],
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())
        except Exception as exc:
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(exc), "code": "render_failed", "practice_ideas": ideas}).encode())

    def _color_passage_svg(self, svg: str, color_map: dict[str, str]) -> str:
        import xml.etree.ElementTree as ET
        ET.register_namespace("", "http://www.w3.org/2000/svg")
        ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
        try:
            root = ET.fromstring(svg)
        except Exception:
            return svg
        for g in root.iter():
            tag = g.tag.rsplit("}", 1)[-1]
            if tag != "g":
                continue
            cls = (g.get("class") or "")
            if "note" not in cls.split():
                continue
            nid = g.get("id")
            if nid is None:
                continue
            color = color_map.get(nid)
            if color is None:
                continue

            # Verovio's notehead, stem and sometimes beam glyphs are separate
            # SVG shapes inside the note group. Set inline styles as well as
            # presentation attributes so renderer CSS cannot leave them black.
            for child in g.iter():
                ccls = set((child.get("class") or "").split())
                ctag = child.tag.rsplit("}", 1)[-1]
                if child is g or ctag in {"path", "use", "polygon", "ellipse", "rect"} or ccls & {"notehead", "stem", "beam"}:
                    child.set("color", color)
                    child.set("fill", color)
                    if "stem" in ccls or "beam" in ccls:
                        child.set("stroke", color)
                    style = child.get("style", "")
                    declarations = [d for d in style.split(";") if d.strip() and not d.strip().startswith(("fill:", "stroke:", "color:"))]
                    declarations.extend((f"fill:{color}", f"color:{color}"))
                    if "stem" in ccls or "beam" in ccls:
                        declarations.append(f"stroke:{color}")
                    child.set("style", ";".join(declarations))
        return ET.tostring(root, encoding="unicode")

    def _handle_notation_object(self, data: dict):
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        piece_id = data.get("piece_id") or session.get("current_piece_id")
        occurrence_id = str(data.get("occurrence_id") or data.get("object_id") or "").strip()
        mode = str(data.get("mode", "context"))
        if not occurrence_id:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "occurrence_id required", "code": "missing_id"}).encode())
            return
        score = None
        bundle = None
        rec = None
        if piece_id:
            try:
                rec = catalog.preanalyze(str(piece_id))
                score = rec.score
                bundle = rec.bundle
                session["current_piece_id"] = str(piece_id)
            except Exception as exc:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(exc)}).encode())
                return
        if score is None and session.get("score") is not None:
            score = session["score"]
            bundle = session["bundle"]
        if score is None or bundle is None:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "no score/bundle", "code": "no_score"}).encode())
            return
        try:
            from gradus.io.musicxml import load_musicxml_document
            from gradus.output.object_notation import build_notation_source, build_object_excerpt
            from gradus.output.notation_renderer import render_excerpt, VerovioRenderer
            doc = load_musicxml_document(rec.source_path if rec is not None else score.source_path)
            source = build_notation_source(doc, score)
            excerpt = build_object_excerpt(source, bundle, occurrence_id, options={"mode": mode})
            if excerpt.status != "success":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"status": excerpt.status, "diagnostics": list(excerpt.diagnostics), "manifest": excerpt.manifest}).encode())
                return
            result = render_excerpt(excerpt, renderer=VerovioRenderer())
            payload = {
                "status": result.status,
                "svg": result.svg,
                "diagnostics": list(result.diagnostics) + list(excerpt.diagnostics),
                "manifest": excerpt.manifest,
                "occurrence_id": occurrence_id,
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())
        except Exception as exc:
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(exc), "code": "render_failed"}).encode())

    def _handle_exercises(self, data: dict):
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        piece_id = data.get("piece_id") or session.get("current_piece_id")
        active_ids = data.get("active_object_ids") or data.get("occurrence_ids") or session.get("active_object_ids") or []
        include_individual = bool(data.get("include_individual", False))
        score = None
        bundle = None
        rec = None
        if piece_id:
            try:
                rec = catalog.preanalyze(str(piece_id))
                score = rec.score
                bundle = rec.bundle
                session["current_piece_id"] = str(piece_id)
            except Exception as exc:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(exc)}).encode())
                return
        if score is None and session.get("score") is not None:
            score = session["score"]
            bundle = session["bundle"]
        rev = session.get("revision")
        if rec is not None:
            rev = rec.revision
        from gradus.assistant.exercise_builder import build_exercises
        steps = build_exercises([str(x) for x in active_ids], bundle=bundle, include_individual=include_individual, score_revision=rev)
        # Optionally render notation SVG for each step's first source object.
        for step in steps:
            step["notation_svg"] = None
            srcs = step.get("source_occurrence_ids") or []
            if srcs:
                try:
                    # reuse cached? simple render
                    from gradus.io.musicxml import load_musicxml_document
                    from gradus.output.object_notation import build_notation_source, build_object_excerpt
                    from gradus.output.notation_renderer import render_excerpt, VerovioRenderer
                    doc = load_musicxml_document(rec.source_path if rec is not None else score.source_path)
                    source = build_notation_source(doc, score)
                    excerpt = build_object_excerpt(source, bundle, str(srcs[0]), options={"mode": "context"})
                    if excerpt.status == "success":
                        res = render_excerpt(excerpt, renderer=VerovioRenderer())
                        if res.status in ("success", "cache_hit"):
                            step["notation_svg"] = res.svg
                            step["notation_status"] = res.status
                        else:
                            step["notation_status"] = res.status
                    else:
                        step["notation_status"] = excerpt.status
                except Exception as exc:
                    step["notation_status"] = f"render_error:{exc}"
        session["active_object_ids"] = [str(x) for x in active_ids]
        session["exercise_steps"] = steps
        payload = {
            "status": "ok",
            "session_id": session_id,
            "piece_id": str(piece_id) if piece_id is not None else session.get("current_piece_id"),
            "score_revision": rev,
            "active_object_ids": [str(x) for x in active_ids],
            "include_individual": include_individual,
            "steps": steps,
        }
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def _handle_active_objects(self, data: dict):
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        ids = data.get("active_object_ids")
        if ids is not None:
            session["active_object_ids"] = [str(x) for x in ids]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"status": "ok", "active_object_ids": session.get("active_object_ids", [])}).encode())

    def _handle_piece_add(self, data: dict):
        filename = str(data.get("filename") or "")
        encoded = data.get("data") or data.get("content_base64")
        if not filename or not encoded:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "filename and base64 data are required"}).encode())
            return
        try:
            import base64

            content = base64.b64decode(str(encoded), validate=True)
        except Exception:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "invalid base64 data"}).encode())
            return
        try:
            rec = catalog.add_uploaded(filename, content)
        except Exception as exc:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(exc)}).encode())
            return
        payload = {
            "piece_id": rec.piece_id,
            "title": rec.title,
            "composer": rec.composer,
            "measure_count": rec.measure_count,
            "measure_labels": rec.measure_labels,
            "revision": rec.revision,
            "source_path": str(rec.source_path),
        }
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def _handle_session_reset(self, data: dict):
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        user_id = session.get("user_id", "synthetic_user")
        # Clear ephemeral learner records for this user/session, preserving durable records and other sessions.
        try:
            learner_store.reset_session(user_id, session_id)
        except Exception:
            try:
                learner_store.clear_session(user_id, session_id)
            except Exception:
                pass
        session["resolved_selections"] = {}
        session["active_selection_handle"] = None
        session["analysis_cache"] = {}
        session["analysis_runs"] = {}
        session["occurrence_run"] = {}
        session["conversation"] = []
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"status": "reset", "session_id": session_id}).encode())

    def _handle_delete(self, data: dict):
        rec_id = str(data.get("record_id", ""))
        if rec_id:
            try:
                learner_store.delete("synthetic_user", rec_id)
                # Invalidate any cached derivations? For now just delete
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"deleted"}')
                return
            except KeyError:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":"not found"}')
                return
        self.send_response(400)
        self.end_headers()

    def _handle_read(self, data: dict):
        recs = learner_store.read("synthetic_user", scope=str(data.get("scope", "all")))
        diffs = difficulty_store.read("synthetic_user")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"records": recs, "difficulties": diffs}).encode())

    def _handle_difficulty_delete(self, data: dict):
        ann_id = str(data.get("annotation_id", "") or data.get("record_id", ""))
        if ann_id:
            try:
                difficulty_store.delete("synthetic_user", ann_id)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"deleted"}')
                return
            except KeyError:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":"not found"}')
                return
        self.send_response(400)
        self.end_headers()

    def _handle_difficulty_read(self, data: dict):
        anns = difficulty_store.read("synthetic_user")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"difficulties": anns}).encode())

    def log_message(self, format, *args):
        # suppress noisy
        return


_SERVER_PROVIDER: str | None = None
_SERVER_MODEL: str | None = None
_SERVER_BASE_URL: str | None = None

# Handle to the currently running HTTP server, if any. Exposed for clean
# shutdown from another thread (for example in tests).
_SERVER: ThreadingHTTPServer | None = None
_SERVER_LOCK = None

try:
    import threading as _threading

    _SERVER_LOCK = _threading.Lock()
except Exception:  # pragma: no cover
    _SERVER_LOCK = None


def _server_lock():
    global _SERVER_LOCK
    if _SERVER_LOCK is None:
        import threading

        _SERVER_LOCK = threading.Lock()
    return _SERVER_LOCK


DEFAULT_HOST = "127.0.0.1"


def probe_listener(host: str, port: int, timeout: float = 0.25):
    """Return (is_gradus, url, detail).

    ``is_gradus`` is True only when the listener answers the read-only health
    endpoint with this demo's service identity. Network/HTTP failures are
    reported through ``detail`` and never treated as Gradus.
    """
    url = f"http://{host}:{port}/"
    health_url = f"http://{host}:{port}{GRADUS_HEALTH_PATH}"
    try:
        with urllib.request.urlopen(health_url, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except (OSError, urllib.error.URLError, ValueError) as exc:
        return False, None, str(exc)
    try:
        payload = json.loads(raw)
    except (ValueError, json.JSONDecodeError):
        return False, None, "listener did not return JSON health data"
    if (
        isinstance(payload, dict)
        and payload.get("service") == GRADUS_SERVICE_NAME
        and payload.get("status") == "ok"
    ):
        return True, url, None
    return False, None, "listener did not identify as the Gradus demo"


# Backwards/alternative names for callers and tests.
probe_existing_gradus = probe_listener
check_existing_gradus = probe_listener
is_gradus_listener = lambda host, port, timeout=0.25: probe_listener(host, port, timeout)[0]


def _print_conflict(host: str, port: int, detail: str | None = None) -> None:
    print(f"Cannot start Gradus demo on {host}:{port}: port is already in use.")
    if detail:
        print(f"Listener details: {detail}")
    print("Safe next steps:")
    print(f"  - Use a different port: PYTHONPATH=src:. python scripts/assistant_demo.py --server --port {_safe_port_example(port)}")
    print("  - Or stop the other service yourself, then retry.")
    print("The existing process was not terminated.")


def _safe_port_example(port: int) -> int:
    if port and port < 65535:
        return port + 1
    return 8766


def run_server(
    port: int = 8765,
    *,
    host: str = DEFAULT_HOST,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    on_ready: Callable[[str], None] | None = None,
) -> None:
    global _SERVER_PROVIDER, _SERVER_MODEL, _SERVER_BASE_URL, _SERVER
    _SERVER_PROVIDER, _SERVER_MODEL, _SERVER_BASE_URL = provider, model, base_url

    try:
        Path("artifacts/runs/assistant").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"Could not create artifact directory for Gradus demo: {exc}")
        return

    # If a specific port was requested, check for an existing listener first.
    # Port 0 is left to the operating system.
    if port not in (0, None):
        is_gradus, url, detail = probe_listener(host, port)
        if is_gradus and url:
            print(f"Gradus demo is already running at {url}")
            print("No new process was started; the existing instance was not terminated.")
            if on_ready is not None:
                try:
                    on_ready(url)
                except Exception as exc:
                    print(f"Could not run the demo ready action: {exc}")
            return
        # If the probe could not connect, the port is likely free. If it connected
        # but was not Gradus, the bind attempt below will fail and report it.

    try:
        # Background analysis and the PDF/status polls must be able to overlap.
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        if port not in (0, None):
            # Re-probe in case the listener appeared after the first check.
            is_gradus, url, detail = probe_listener(host, port)
            if is_gradus and url:
                print(f"Gradus demo is already running at {url}")
                print("No new process was started; the existing instance was not terminated.")
                if on_ready is not None:
                    try:
                        on_ready(url)
                    except Exception as exc:
                        print(f"Could not run the demo ready action: {exc}")
                return
            if exc.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", errno.EADDRINUSE)):
                _print_conflict(host, port, detail or str(exc))
                return
        print(f"Could not start Gradus demo on {host}:{port}: {exc}")
        return

    assigned_port = int(server.server_port)
    url = f"http://{host}:{assigned_port}/"
    _SERVER = server

    prov_name = provider or "fake (default)"
    print(f"Gradus assistant demo: {url}")
    print(f"URL: {url}")
    print(f"Serving on {url}  provider={prov_name}  model={model or 'default'}")
    if on_ready is not None:
        try:
            on_ready(url)
        except Exception as exc:
            print(f"Could not run the demo ready action: {exc}")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Gradus demo...")
    finally:
        try:
            server.server_close()
        except Exception:
            pass
        with _server_lock():
            if _SERVER is server:
                _SERVER = None


def shutdown_server() -> None:
    global _SERVER
    with _server_lock():
        server = _SERVER
    if server is not None:
        try:
            server.shutdown()
        except Exception:
            pass


if __name__ == "__main__":
    import sys
    # allow: python -m gradus.app.assistant_server 8765 --provider openai --model gpt-4o-mini
    prov = None
    model = None
    base_url = None
    args = sys.argv[1:]
    p = 8765
    if args and args[0].isdigit():
        p = int(args.pop(0))
    # simple parse
    for i, a in enumerate(args):
        if a == "--provider" and i+1 < len(args):
            prov = args[i+1]
        if a == "--model" and i+1 < len(args):
            model = args[i+1]
        if a == "--base-url" and i+1 < len(args):
            base_url = args[i+1]
    run_server(p, provider=prov, model=model, base_url=base_url)
