"""Thin local web UI: chat + score/selection, uses headless orchestrator.

No secrets in browser — provider credentials never exposed.
Rendered claims use validated IDs only.
"""
from __future__ import annotations

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

from gradus.assistant.contracts import AssistantRequest
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.piece_catalog import PieceCatalog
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


HTML_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Gradus Assistant</title>
<style>
body{font-family:system-ui;max-width:1100px;margin:20px auto;display:flex;gap:16px}
#left{flex:1;border:1px solid #ddd;padding:12px;max-height:90vh;overflow:auto}
#right{flex:2;border:1px solid #ddd;padding:12px;display:flex;flex-direction:column;max-height:90vh}
#chat{flex:1;overflow:auto;border:1px solid #eee;padding:8px;margin-bottom:8px;background:#fafafa}
.msg{margin:6px 0;padding:6px;border-radius:6px}
.user{background:#eef}
.assistant{background:#efe}
pre{white-space:pre-wrap;background:#f6f6f6;padding:8px}
.badge{background:#eef;padding:2px 6px;border-radius:4px;font-size:0.85em;margin:2px;display:inline-block}
button{cursor:pointer}
</style></head><body>
<div id="left">
<h3>Piece</h3>
<select id="pieceSel" onchange="selectPiece()"><option value="">-- select piece --</option></select>
<div id="pieceInfo"></div>
<h3>Selection</h3>
<div id="selectionInfo">No selection yet.</div>
<h4>Difficulty annotations</h4>
<div id="diffs"></div>
<h4>Saved context</h4>
<label><input type="checkbox" id="allowContext" checked> use saved context</label>
</div>
<div id="right">
<h3>Conversation</h3>
<div id="chat"></div>
<textarea id="chatInput" rows="3" style="width:100%" placeholder="Ask about the piece..."></textarea><br>
<button onclick="send()">Send</button>
<button onclick="resetSession()">Reset conversation</button>
<h4>Evidence highlights</h4><div id="highlights"></div>
<h4>Receipts</h4><div id="receipts"></div>
<h4>Claims / Uncertainty</h4><div id="claims"></div>
</div>
<script>
const SESSION_ID = 'web_' + Math.random().toString(36).slice(2);
let currentPiece = null;
async function loadPieces(){
  const res = await fetch('/api/pieces');
  const data = await res.json();
  const sel = document.getElementById('pieceSel');
  (data.pieces||[]).forEach(p=>{
    const opt = document.createElement('option');
    opt.value = p.piece_id;
    opt.textContent = p.title + (p.composer? ' — '+p.composer : '');
    sel.appendChild(opt);
  });
}
async function selectPiece(){
  const pid = document.getElementById('pieceSel').value;
  if(!pid) return;
  const res = await fetch('/api/piece/select',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({piece_id:pid,session_id:SESSION_ID})});
  const data = await res.json();
  currentPiece = pid;
  document.getElementById('pieceInfo').innerHTML = '<b>'+data.title+'</b><br>measures: '+data.measure_count+'<br><small>'+data.measure_labels.slice(0,20).join(', ')+(data.measure_labels.length>20?'...':'')+'</small>';
  document.getElementById('chat').innerHTML = '';
  document.getElementById('highlights').innerHTML='';
  document.getElementById('receipts').innerHTML='';
  document.getElementById('claims').innerHTML='';
  await refreshDiffs();
}
async function refreshDiffs(){
  const res = await fetch('/api/difficulty/read',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({})});
  const data = await res.json();
  const diffs = (data.difficulties||[]);
  document.getElementById('diffs').innerHTML = diffs.map(d=>'<span class=badge>'+d.id+' '+(d.normalized_kind||'subjective')+'</span>').join(' ') || 'none';
}
function appendMsg(role,text){
  const div=document.createElement('div');
  div.className='msg '+(role==='user'?'user':'assistant');
  div.textContent=text;
  document.getElementById('chat').appendChild(div);
  document.getElementById('chat').scrollTop=document.getElementById('chat').scrollHeight;
}
async function send(){
  const text=document.getElementById('chatInput').value;
  if(!text.trim()) return;
  appendMsg('user',text);
  document.getElementById('chatInput').value='';
  const allow=document.getElementById('allowContext').checked;
  const body={text,session_id:SESSION_ID,context_use_mode: allow?'allow':'disallow'};
  if(currentPiece) body.piece_id=currentPiece;
  const res=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const data=await res.json();
  appendMsg('assistant',data.explanation||'');
  if(data.clarification_request) appendMsg('assistant','Clarification: '+data.clarification_request);
  if(data.uncertainty) appendMsg('assistant','Uncertainty: '+data.uncertainty);
  document.getElementById('highlights').innerHTML=(data.highlight_occurrence_ids||[]).map(id=>'<span class=badge>'+id+'</span>').join(' ');
  document.getElementById('receipts').innerHTML=(data.mutation_receipts||[]).map(r=>'<span class=badge>'+r.kind+': '+r.record_id+' '+r.status+'</span>').join('<br>') || 'none';
  let claimsHtml='';
  if(data.claims) claimsHtml+='<pre>'+JSON.stringify(data.claims,null,2)+'</pre>';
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
window.onload=loadPieces;
</script></body></html>
"""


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
        if parsed.path == "/api/pieces":
            pieces = catalog.list_pieces()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"pieces": pieces}).encode())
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
        else:
            self.send_response(404)
            self.end_headers()

    def _handle_chat(self, data: dict):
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
        orch = Orchestrator(
            provider, registry, learner_store=store, retriever=retriever,
            difficulty_store=dstore, resolved_selections=session["resolved_selections"],
            bundle=bundle,
        )
        import uuid as _uuid
        client_req = data.get("request_id")
        req_id = str(client_req) if client_req else f"req_{_uuid.uuid4().hex}"
        req = AssistantRequest(
            request_id=req_id, session_id=session_id, text=text,
            score_revision=rev, context_use_mode=mode, user_id=session.get("user_id", "synthetic_user"),  # type: ignore
            idempotency_key=req_id,
        )
        resp = orch.handle(req, score, history=prior_history)
        # update session resolved handles
        session["resolved_selections"] = orch.resolved_selections
        session["conversation"].append({"role": "user", "content": text})
        session["conversation"].append({"role": "assistant", "content": resp.explanation, "used_learner_record_ids": list(resp.used_learner_record_ids)})
        if len(session["conversation"]) > 24:
            session["conversation"] = session["conversation"][-24:]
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
        if session["resolved_selections"]:
            last = list(session["resolved_selections"].values())[-1]
            last_sel = {"start": str(last.start), "end": str(last.end), "measures": list(last.canonical_measure_ids)}
        payload["last_selection"] = last_sel
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def _handle_piece_select(self, data: dict):
        piece_id = str(data.get("piece_id", ""))
        session_id = str(data.get("session_id", "web_session"))
        session = get_session(session_id)
        try:
            rec = catalog.preanalyze(piece_id)
        except Exception as e:
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(e)}).encode())
            return
        session["current_piece_id"] = piece_id
        session["score"] = rec.score
        session["revision"] = rec.revision
        session["bundle"] = rec.bundle
        session["resolved_selections"] = {}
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

def run_server(port: int = 8765, *, provider: str | None = None, model: str | None = None, base_url: str | None = None) -> None:
    global _SERVER_PROVIDER, _SERVER_MODEL, _SERVER_BASE_URL
    _SERVER_PROVIDER, _SERVER_MODEL, _SERVER_BASE_URL = provider, model, base_url
    Path("artifacts/runs/assistant").mkdir(parents=True, exist_ok=True)
    server = HTTPServer(("127.0.0.1", port), Handler)
    prov_name = provider or "fake (default)"
    print(f"Serving on http://127.0.0.1:{port}  provider={prov_name}  model={model or 'default'}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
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
