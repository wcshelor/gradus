"""Checks for the score-first piece library: PDF now, analysis in background.

The stdlib server serves one HTML string with inline JS, so UI checks are
source-level; the HTTP checks exercise the real endpoints on an ephemeral port
with a temporary catalog and an injected renderer/analysis run.
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from gradus.app import assistant_server as srv
from gradus.app.assistant_server import HTML_PAGE
from gradus.assistant.piece_catalog import PieceCatalog
from gradus.assistant.score_pdf import ScorePdfError, ScorePdfInfo, resolve_score_pdf


def _script() -> str:
    return HTML_PAGE.split("<script>", 1)[1].split("</script>", 1)[0]


def _js_function(name: str) -> str:
    script = _script()
    match = re.search(rf"(?:async\s+)?function {name}\(", script)
    assert match, name
    tail = script[match.start():]
    next_function = re.search(r"\n(?:async\s+)?function ", tail[1:])
    return tail[: next_function.start() + 1] if next_function else tail


def test_first_screen_is_a_focused_piece_list():
    library = HTML_PAGE.split('<div id="libraryView">', 1)[1].split('<div id="dashboardView"', 1)[0]
    assert 'id="pieceList"' in library
    assert "role=\"list\"" in library
    assert 'id="pieceSel"' not in library
    assert 'onclick="analyzePiece()"' not in library
    assert "Add New Piece" in library
    script = _script()
    assert "function openPiece(" in script
    assert "'/api/piece/open'" in _js_function("openPiece")


def test_selecting_a_piece_opens_the_pdf_without_an_analyze_click():
    open_piece = _js_function("openPiece")
    assert "openScoreView(pid, data)" in open_piece
    assert "startAnalysisPolling()" in open_piece
    pdf = _js_function("loadScorePdf")
    # The demo renders the score as horizontal SVG page images; the PDF link
    # stays available as an escape hatch.
    assert "renderScorePages()" in pdf
    assert "Open PDF in a new tab" in pdf
    assert "class=\"score-error\"" in pdf
    assert ".score-page img" in HTML_PAGE
    # The score view is switched on before analysis finishes.
    score_view = _js_function("openScoreView")
    assert "document.getElementById('scoreView').style.display = ''" in score_view
    assert "loadScorePdf(" in score_view
    assert "showAnalysisProgress()" in score_view


def test_background_analysis_is_polled_without_blocking_the_score():
    poll = _js_function("pollAnalysis")
    assert "'/api/piece/analysis/status'" in poll
    assert "setTimeout(pollAnalysis" in poll
    assert "updateAnalysisProgress(" in poll
    assert "loadAnalysis(currentPiece)" in poll
    assert "stopAnalysisPolling()" in _js_function("backToLibrary")


# --- HTTP-level checks -----------------------------------------------------

_REFERENCE_SCORE = (
    Path(__file__).resolve().parents[2]
    / "data/scores/reference/beethoven_bagatelle-a-major-op-119-no-10.musicxml"
)


class _FakeResult:
    def __init__(self, tracker, piece_id: str, revision: str) -> None:
        self.run_id = tracker.run_id
        self.payload = {
            "analysis_run_id": tracker.run_id,
            "graph_samples": [],
            "hotspots": [],
        }
        self.events = tracker.events
        self.score = SimpleNamespace(measures=[])
        self.bundle = None
        self.revision = revision
        self.piece_id = piece_id
        self.tracker = tracker

    def complete(self):
        self.events = self.tracker.events
        return self.events[-1]


def _fake_run(piece_id, *, catalog, tracker, complete=False):
    tracker.emit("loading_score", "completed")
    tracker.emit("score_understanding", "completed")
    tracker.emit("dashboard_preparation", "completed")
    return _FakeResult(tracker, piece_id, "rev-test")


def _fixture_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "fixture.pdf"
    path.write_bytes(b"%PDF-1.4\n" + b"x" * 2048)
    return path


@pytest.fixture()
def demo_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    score_dir = tmp_path / "scores"
    score_dir.mkdir()
    (score_dir / _REFERENCE_SCORE.name).write_bytes(_REFERENCE_SCORE.read_bytes())
    catalog = PieceCatalog(score_dir=score_dir, cache_dir=tmp_path / "cache")
    pdf_path = _fixture_pdf(tmp_path)

    monkeypatch.setattr(srv, "catalog", catalog)
    monkeypatch.setattr(srv, "_SESSIONS", {})
    monkeypatch.setattr(srv, "_BACKGROUND_ANALYSES", {})
    monkeypatch.setattr(srv, "run_piece_analysis", _fake_run)
    monkeypatch.setattr(
        srv, "resolve_score_pdf",
        lambda piece_id, source_path, *, revision=None: ScorePdfInfo(
            piece_id=piece_id, pdf_path=pdf_path, source_path=Path(source_path),
            source_sha256="test", revision=revision, renderer="fixture",
        ),
    )

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}", catalog
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _request(base: str, path: str, payload=None):
    if payload is None:
        request = urllib.request.Request(base + path)
    else:
        request = urllib.request.Request(
            base + path,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def _piece_id(catalog: PieceCatalog) -> str:
    return catalog.list_pieces()[0]["piece_id"]


def test_open_piece_serves_pdf_and_attaches_background_analysis(demo_server):
    base, catalog = demo_server
    pid = _piece_id(catalog)
    status, _, body = _request(base, "/api/piece/open", {"piece_id": pid, "session_id": "s1"})
    assert status == 200
    data = json.loads(body)
    assert data["piece_id"] == pid
    assert data["pdf_url"].startswith("/api/score/pdf?piece_id=")
    assert data["analysis"]["run_id"]

    pdf_status, headers, pdf_body = _request(base, data["pdf_url"])
    assert pdf_status == 200
    assert headers["Content-Type"] == "application/pdf"
    assert pdf_body.startswith(b"%PDF-")

    deadline = time.time() + 5
    while time.time() < deadline:
        _, _, status_body = _request(base, "/api/piece/analysis/status", {
            "piece_id": pid, "session_id": "s1",
        })
        snapshot = json.loads(status_body)
        if snapshot["status"] == "completed":
            break
        time.sleep(0.02)
    assert snapshot["status"] == "completed"
    assert snapshot["progress"] == 1
    assert snapshot["run_id"] == data["analysis"]["run_id"]

    # Reopening the piece attaches to the same analysis instead of restarting.
    _, _, reopened_body = _request(base, "/api/piece/open", {"piece_id": pid, "session_id": "s1"})
    assert json.loads(reopened_body)["analysis"]["run_id"] == snapshot["run_id"]


def test_pdf_and_piece_errors_are_actionable_and_do_not_blank_the_page(demo_server, monkeypatch):
    base, catalog = demo_server
    pid = _piece_id(catalog)

    status, _, body = _request(base, "/api/piece/open", {"piece_id": "not-a-piece", "session_id": "s2"})
    assert status == 404
    assert "Unknown piece" in json.loads(body)["error"]

    status, _, body = _request(base, "/api/score/pdf?piece_id=not-a-piece")
    assert status == 404
    assert json.loads(body)["code"] == "unknown_piece"

    monkeypatch.setattr(
        srv, "resolve_score_pdf",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ScorePdfError("Score PDF renderer failed: Verovio unavailable. Install gradus[notation].")
        ),
    )
    status, _, body = _request(base, "/api/score/pdf?piece_id=" + pid)
    assert status == 500
    payload = json.loads(body)
    assert payload["code"] == "pdf_unavailable"
    assert "Verovio" in payload["error"]

    status, _, body = _request(base, "/api/piece/open", {"piece_id": pid, "session_id": "s3"})
    assert status == 500
    assert "Verovio" in json.loads(body)["error"]

    status, _, page = _request(base, "/")
    assert status == 200
    assert b"Piece library" in page and b"Add New Piece" in page


def test_add_piece_regression_and_geometry_deferral(demo_server):
    base, catalog = demo_server
    before = len(catalog.list_pieces())
    payload = {
        "filename": "Imported Etude.musicxml",
        "data": base64.b64encode(_REFERENCE_SCORE.read_bytes()).decode(),
    }
    status, _, body = _request(base, "/api/piece/add", payload)
    assert status == 200
    imported = json.loads(body)["piece_id"]

    pieces = catalog.list_pieces()
    assert len(pieces) == before + 1
    assert any(p["piece_id"] == imported for p in pieces)
    status, _, body = _request(base, "/api/piece/open", {"piece_id": imported, "session_id": "s4"})
    assert status == 200
    assert json.loads(body)["pdf_url"].endswith(imported)

    # The fixture adapter has no geometry; the endpoint says so explicitly
    # instead of inventing a format, and the PDF still serves.
    status, _, body = _request(base, "/api/score/geometry?piece_id=" + imported)
    assert status == 404
    assert json.loads(body)["code"] == "geometry_unavailable"


def test_legacy_piece_select_still_works(demo_server):
    base, catalog = demo_server
    pid = _piece_id(catalog)
    status, _, body = _request(base, "/api/piece/select", {"piece_id": pid, "session_id": "legacy"})
    assert status == 200
    data = json.loads(body)
    assert data["piece_id"] == pid
    assert data["title"]
    assert data["session_id"] == "legacy"


def test_geometry_endpoint_passes_ad2_1_index_through_unchanged(demo_server, monkeypatch):
    base, catalog = demo_server
    pid = _piece_id(catalog)
    geometry = {
        "schema": "gradus.measure_geometry.v1",
        "measures": [{"canonical_measure_id": "1", "placements": []}],
    }
    fixture_pdf = _fixture_pdf(Path(catalog.cache_dir))
    monkeypatch.setattr(
        srv, "resolve_score_pdf",
        lambda piece_id, source_path, *, revision=None: ScorePdfInfo(
            piece_id=piece_id, pdf_path=fixture_pdf, source_path=Path(source_path),
            source_sha256="test", revision=revision, renderer="ad2.1-fixture",
            geometry=geometry,
        ),
    )
    status, _, body = _request(base, "/api/score/geometry?piece_id=" + pid)
    assert status == 200
    assert json.loads(body) == geometry


# --- Adapter checks --------------------------------------------------------

def _render_result(pdf_path=None, *, status="success", geometry=None, diagnostics=(), source_hash="hash"):
    return SimpleNamespace(
        status=status, pdf_path=pdf_path, geometry=geometry,
        page_svg_paths=(), manifest_path=None,
        identity=SimpleNamespace(source_sha256=source_hash),
        diagnostics=diagnostics,
    )


def test_adapter_passes_through_contract_pdf_and_geometry(tmp_path: Path, monkeypatch):
    from gradus.assistant import score_pdf as adapter

    source = tmp_path / "score.musicxml"
    source.write_bytes(b"<score>" * 100)
    pdf_path = _fixture_pdf(tmp_path)
    geometry = {
        "schema": "gradus.measure_geometry.v1",
        "measures": [{"canonical_measure_id": "1", "placements": []}],
    }
    seen: dict[str, object] = {}

    def fake_render(src, out_dir=None):
        seen["source"] = src
        seen["out_dir"] = out_dir
        return _render_result(pdf_path, geometry=geometry, source_hash="digest")

    monkeypatch.setattr(adapter, "render_score_pdf", fake_render)
    info = resolve_score_pdf("piece", source, cache_dir=tmp_path / "cache", revision="rev")
    assert info.geometry == geometry
    assert info.to_dict()["geometry"] == geometry
    assert info.source_sha256 == "digest"
    assert info.status == "success"
    assert seen["source"] == source
    assert seen["out_dir"] == tmp_path / "cache"


def test_adapter_surfaces_render_failures_and_bad_sources(tmp_path: Path, monkeypatch):
    from gradus.assistant import score_pdf as adapter

    source = tmp_path / "score.musicxml"
    source.write_bytes(b"<score>" * 100)
    monkeypatch.setattr(
        adapter, "render_score_pdf",
        lambda *args, **kwargs: _render_result(
            status="render_failed", diagnostics=("Verovio unavailable",)
        ),
    )
    with pytest.raises(ScorePdfError, match="Verovio unavailable"):
        resolve_score_pdf("piece", source)

    unreadable = tmp_path / "unreadable.pdf"
    unreadable.write_bytes(b"not a pdf")
    monkeypatch.setattr(
        adapter, "render_score_pdf",
        lambda *args, **kwargs: _render_result(unreadable),
    )
    with pytest.raises(ScorePdfError, match="renderer failed"):
        resolve_score_pdf("piece", source)

    with pytest.raises(ScorePdfError, match="Score source is missing"):
        resolve_score_pdf("piece", tmp_path / "missing.musicxml")
    unsupported = tmp_path / "score.txt"
    unsupported.write_bytes(b"text")
    with pytest.raises(ScorePdfError, match="Unsupported or empty"):
        resolve_score_pdf("piece", unsupported)


@pytest.mark.skipif(
    shutil.which("rsvg-convert") is None or shutil.which("pdfunite") is None,
    reason="ad2.1 PDF converters not installed",
)
def test_clair_de_lune_pdf_and_geometry_via_contract():
    source = (
        Path(__file__).resolve().parents[2]
        / "data/scores/reference/debussy_clair-de-lune.musicxml"
    )
    # Default output stays inside artifacts/, as the ad2.1 contract requires.
    info = resolve_score_pdf("clair_de_lune", source)
    assert info.pdf_path.read_bytes().startswith(b"%PDF-")
    assert info.pdf_path.stat().st_size > 10_000
    assert info.geometry is not None
    assert info.geometry["schema"] == "gradus.measure_geometry.v1"
    assert info.geometry["measures"]
