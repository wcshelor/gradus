"""Thin local web UI: chat + score/selection, uses headless orchestrator.

No secrets in browser — provider credentials never exposed.
Rendered claims use validated IDs only.
"""
from __future__ import annotations

import errno
import json
import mimetypes
import socket
import uuid
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from gradus.assistant.contracts import AssistantRequest
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.piece_catalog import PieceCatalog
from gradus.assistant.analysis_progress import AnalysisProgressTracker
from gradus.assistant.analysis_runner import run_piece_analysis
from gradus.assistant.dashboard_analysis import build_dashboard_analysis, DashboardAnalysis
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

# Hand-authored Practice Object view for the reviewed OK00181 excerpt. This is
# owner reading from docs/assistant_demo_practice_object_review.md, not analysis
# output. Regions are approximate percentages of the existing review PNG.
REVIEW_SCORE_RELATIVE_PATH = Path(
    "artifacts/runs/oktav_practice_object_review_2026-11-22_batch2/"
    "random_OK00181_i042-045.png"
)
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
            {"id": "bass-early", "label": "mm. 42–43", "region": {"left": 11.5, "top": 57, "width": 29.7, "height": 32}},
            {"id": "bass-late", "label": "mm. 44–45", "region": {"left": 41.3, "top": 57, "width": 55.7, "height": 32}},
        ],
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
        "focuses": [], "occurrence_ids": [],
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
            {"id": "sixteenths-43", "label": "m. 43", "region": {"left": 41.3, "top": 12.5, "width": 19.8, "height": 30.5}},
            {"id": "sixteenths-44", "label": "m. 44", "region": {"left": 61.2, "top": 12.5, "width": 16.9, "height": 30.5}},
        ],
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
        "focuses": [], "occurrence_ids": [],
    },
]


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
<div id="libraryView">
<h2>Piece library</h2>
<select id="pieceSel" onchange="onPieceSelected()"><option value="">-- select piece --</option></select>
<div id="pieceInfo"></div>
<div id="libraryStatus"></div>
<div id="analysisProgress" class="analysis-progress" role="status" aria-live="polite" style="display:none">
<div id="analysisStageLabel">Starting analysis…</div>
<progress id="analysisProgressBar" max="100" value="0"></progress>
<span id="analysisPercent">0%</span>
</div>
<button id="analyzeButton" onclick="analyzePiece()" disabled>Analyze</button>
<div style="margin-top:8px">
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
let currentPiece = null;
let currentRequestId = null;
let PIECES = [];
let BUSY = false;
function setBusy(value){
  BUSY = value;
  const analyze = document.getElementById('analyzeButton');
  if (analyze) analyze.disabled = value || !document.getElementById('pieceSel').value;
  const add = document.querySelector('button[onclick*="fileInput"]');
  if (add) add.disabled = value;
}
function showAnalysisProgress(){
  const box = document.getElementById('analysisProgress');
  box.classList.remove('is-failed');
  box.style.display = 'block';
  const bar = document.getElementById('analysisProgressBar');
  bar.value = 0;
  document.getElementById('analysisPercent').textContent = '0%';
  document.getElementById('analysisStageLabel').textContent = 'Starting analysis…';
  box.removeAttribute('title');
}
function clearAnalysisProgress(){
  const box = document.getElementById('analysisProgress');
  box.classList.remove('is-failed');
  box.style.display = 'none';
}
function updateAnalysisProgress(p){
  if(!p) return;
  const bar = document.getElementById('analysisProgressBar');
  // Both server and client keep progress monotonic.
  let pct = Math.round(Math.max(0, Math.min(1, Number(p.progress)||0)) * 100);
  pct = Math.max(pct, Number(bar.value)||0);
  bar.value = pct;
  document.getElementById('analysisPercent').textContent = pct + '%';
  document.getElementById('analysisStageLabel').textContent = p.message || p.stage || 'Analyzing…';
  const box = document.getElementById('analysisProgress');
  box.title = 'analysis run '+(p.run_id||'')+(p.cached ? ' · reused cached work' : '');
  if(p.status === 'failed') failAnalysisProgress(p.error || p.message || 'Analysis failed.');
}
function failAnalysisProgress(message){
  const box = document.getElementById('analysisProgress');
  box.classList.add('is-failed');
  box.style.display = 'block';
  document.getElementById('analysisStageLabel').textContent = 'Analysis failed: ' + message;
}
async function loadPieces(){
  const sel = document.getElementById('pieceSel');
  const status = document.getElementById('libraryStatus');
  sel.innerHTML = '<option value="">Loading pieces…</option>';
  status.textContent = '';
  try {
    const res = await fetch('/api/pieces', {cache:'no-store'});
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || ('Piece list request failed ('+res.status+').'));
    PIECES = Array.isArray(data.pieces) ? data.pieces : [];
    sel.innerHTML = '<option value="">-- select piece --</option>';
    PIECES.forEach(p=>{
      const opt = document.createElement('option');
      opt.value = p.piece_id;
      opt.textContent = p.title + (p.composer? ' — '+p.composer : '');
      sel.appendChild(opt);
    });
    if (!PIECES.length) {
      status.textContent = 'No pieces found in '+(data.score_directory || 'the reference score folder')+'. Add a MusicXML/MXL score or check the server log.';
    }
  } catch (error) {
    PIECES = [];
    sel.innerHTML = '<option value="">Piece list unavailable</option>';
    status.textContent = 'Could not load the piece list: '+(error.message || error);
  }
  document.getElementById('analyzeButton').disabled = !sel.value;
}
function findPiece(pid){ return PIECES.find(p=>p.piece_id===pid) || null; }
function showPieceMetadata(pid){
  const p = findPiece(pid);
  const info = document.getElementById('pieceInfo');
  if (!p) { info.innerHTML = ''; return; }
  info.innerHTML = '<b>'+p.title+'</b>' + (p.composer? ' — '+p.composer : '') +
    '<br>measures: '+p.measure_count;
}
function onPieceSelected(){
  const pid = document.getElementById('pieceSel').value;
  showPieceMetadata(pid);
  document.getElementById('analyzeButton').disabled = BUSY || !pid;
  document.getElementById('libraryStatus').textContent = '';
}
async function analyzePiece(){
  const pid = document.getElementById('pieceSel').value;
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
    document.getElementById('dashboardPiece').innerHTML = '<b>'+data.title+'</b><br>measures: '+data.measure_count;
    document.getElementById('chat').innerHTML = '';
    document.getElementById('highlights').innerHTML='';
    document.getElementById('receipts').innerHTML='';
    document.getElementById('claims').innerHTML='';
    document.getElementById('selectionInfo').textContent = 'No selection yet.';
    document.getElementById('startMeasure').value = '';
    document.getElementById('endMeasure').value = '';
    await loadAnalysis(pid);
    await refreshDiffs();
    document.getElementById('libraryView').style.display = 'none';
    document.getElementById('dashboardView').style.display = '';
    clearAnalysisProgress();
  } catch (e) {
    const message = (e && e.message) ? e.message : 'Network error while analyzing.';
    document.getElementById('libraryStatus').textContent = message;
    failAnalysisProgress(message);
  } finally {
    setBusy(false);
  }
}
function backToLibrary(){
  document.getElementById('dashboardView').style.display = 'none';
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
    // refresh dropdown with metadata from server list
    await loadPieces();
    const sel = document.getElementById('pieceSel');
    sel.value = rec.piece_id;
    showPieceMetadata(rec.piece_id);
    document.getElementById('libraryStatus').textContent = 'Added ' + rec.title;
    document.getElementById('analyzeButton').disabled = false;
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
    if(hs.length){ setTimeout(function(){ hotspotClick(0); }, 0); }
  } catch(e){
    document.getElementById('graphStatus').textContent = 'Analysis failed.';
    document.getElementById('graphStatus').classList.remove('loading');
    failAnalysisProgress((e && e.message) ? e.message : 'Network error loading analysis.');
    throw e;
  }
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
  if(!startLabel || !endLabel){ err.textContent = 'Enter start and end measures.'; return; }
  if(startOverride != null){ document.getElementById('startMeasure').value = startLabel; }
  if(endOverride != null){ document.getElementById('endMeasure').value = endLabel; }
  const btn = null;
  let res;
  try {
    res = await fetch('/api/passage/select',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:SESSION_ID, piece_id: currentPiece, start_label:startLabel, end_label:endLabel})});
  } catch(e){ err.textContent = 'Network error.'; return; }
  if(token !== SELECTION_TOKEN){ return; } // stale
  let data;
  try { data = await res.json(); } catch(e){ err.textContent = 'Bad response.'; return; }
  if(!res.ok){
    if(data.candidates){
      err.textContent = data.reason || 'Ambiguous selection.';
    } else {
      err.textContent = data.error || data.reason || 'Selection failed.';
    }
    return;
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
    panel.innerHTML = '<div style="border:1px solid #ddd;padding:4px">'+data.svg+'</div>';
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
    panel.innerHTML = '<img class="p-score" src="/api/review-score" alt="Reviewed OK00181 excerpt, measures 42 to 45">';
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
  drawBubbleConnectors();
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

window.onload=loadPieces;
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
        if parsed.path == "/api/review-score":
            try:
                image = (_REPO_ROOT / REVIEW_SCORE_RELATIVE_PATH).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(image)))
                self.end_headers()
                self.wfile.write(image)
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
                "repeated_chord_accompaniment": "Repeating chord pattern",
                "repeated_chord_pattern": "Repeating chord pattern",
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
                    "focuses": [], "occurrence_ids": [],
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
            self.wfile.write(json.dumps({"error": str(e)}).encode())
            return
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
            error = {"error": str(exc)}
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
                "error": str(exc),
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
            # Color map from idea event ids to written note ids.
            color_map: dict[str, str] = {}
            event_by_id = {e.event_id: e for e in getattr(bundle, "events", []) or []}
            for idea in ideas.get("ideas", []):
                color = idea.get("color")
                for eid in idea.get("event_ids", []) or []:
                    ev = event_by_id.get(eid)
                    if ev is None:
                        continue
                    for wid in getattr(ev, "source_note_ids", ()) or ():
                        if wid not in color_map:
                            color_map[str(wid)] = str(color)
            if svg and color_map:
                svg = self._color_passage_svg(svg, color_map)
            payload = {
                "status": result.status,
                "svg": svg,
                "diagnostics": list(result.diagnostics) + list(excerpt.diagnostics),
                "practice_ideas": ideas,
                "color_map": color_map,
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
_SERVER: HTTPServer | None = None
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
        server = HTTPServer((host, port), Handler)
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
