"""Stage contract and pipeline tests for truthful piece-analysis progress."""
from __future__ import annotations

import io
import json
import shutil
from pathlib import Path

import pytest

from gradus.app import assistant_server
from gradus.assistant.analysis_progress import ANALYSIS_STAGES, AnalysisProgressTracker
from gradus.assistant.analysis_runner import run_piece_analysis
from gradus.assistant.piece_catalog import PieceCatalog

SMALL_SCORE = Path("data/scores/reference/beethoven_bagatelle-a-major-op-119-no-10.musicxml")


@pytest.fixture
def small_catalog(tmp_path):
    scores = tmp_path / "scores"
    scores.mkdir()
    shutil.copyfile(SMALL_SCORE, scores / "bagatelle.musicxml")
    return PieceCatalog(score_dir=scores, cache_dir=tmp_path / "cache")


class StubHandler(assistant_server.Handler):
    """Minimal request-handler surface for calling POST handlers directly."""

    def __init__(self):
        self.wfile = io.BytesIO()
        self.headers: dict[str, str] = {}
        self.status: int | None = None

    def send_response(self, status: int) -> None:
        self.status = status

    def send_header(self, name: str, value: str) -> None:
        pass

    def end_headers(self) -> None:
        pass

    def ndjson_events(self) -> list[dict]:
        return [json.loads(line) for line in self.wfile.getvalue().decode().splitlines() if line.strip()]


class CountingCatalog:
    def __init__(self, inner: PieceCatalog):
        self.inner = inner
        self.preanalyze_calls = 0
        self.load_calls = 0

    def preanalyze(self, piece_id: str):
        self.preanalyze_calls += 1
        return self.inner.preanalyze(piece_id)

    def load(self, piece_id: str, progress=None):
        self.load_calls += 1
        return self.inner.load(piece_id, progress=progress)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_stages_are_ordered_and_progress_is_monotonic():
    tracker = AnalysisProgressTracker(run_id="run_fixed")
    for stage in ANALYSIS_STAGES:
        tracker.emit(stage, "active")
        tracker.emit(stage, "completed")
    events = tracker.events
    assert [event.stage for event in events] == [
        stage for stage in ANALYSIS_STAGES for _ in (0, 1)
    ]
    assert [event.stage_index for event in events] == sorted(
        event.stage_index for event in events
    )
    assert [event.progress for event in events] == sorted(
        event.progress for event in events
    )
    assert all(event.run_id == "run_fixed" for event in events)
    assert all(0.0 <= event.progress <= 1.0 for event in events)
    assert tracker.progress == 1.0
    assert events[-1].stage == "complete"
    with pytest.raises(ValueError):
        tracker.emit(ANALYSIS_STAGES[0], "completed")


def test_active_stage_does_not_fabricate_percentage():
    tracker = AnalysisProgressTracker()
    assert tracker.emit("loading_score", "active").progress == 0.0
    assert tracker.emit("loading_score", "completed").progress == 0.15
    assert tracker.emit("normalizing_score", "active").progress == 0.15
    assert tracker.emit("normalizing_score", "completed").progress == 0.30


def test_successful_analysis_reaches_completion_after_payload(small_catalog):
    tracker = AnalysisProgressTracker()
    result = run_piece_analysis("bagatelle", catalog=small_catalog, tracker=tracker)
    assert result.run_id == tracker.run_id
    assert result.progress == 1.0
    assert result.payload["analysis_run_id"] == result.run_id
    assert result.payload["graph_samples"]
    assert result.payload["hotspots"] is not None
    completed_stages = [
        event.stage for event in tracker.events if event.status in ("completed", "cached")
    ]
    assert completed_stages == list(ANALYSIS_STAGES)
    assert tracker.events[-1].status == "completed"


def test_failure_stays_below_full_progress(small_catalog):
    def boom(score, **kwargs):
        kwargs["stage_callback"]("difficulty_started")
        raise RuntimeError("difficulty exploded")

    tracker = AnalysisProgressTracker()
    with pytest.raises(RuntimeError, match="difficulty exploded"):
        run_piece_analysis(
            "bagatelle", catalog=small_catalog, tracker=tracker, dashboard_builder=boom
        )
    assert tracker.events[-1].status == "failed"
    assert tracker.events[-1].stage == "difficulty_calculation"
    assert tracker.progress < 1.0
    assert all(event.progress < 1.0 for event in tracker.events)


def test_cached_analysis_reuses_semantic_bundle(small_catalog, monkeypatch):
    run_piece_analysis("bagatelle", catalog=small_catalog)
    assert small_catalog.has_cached_bundle("bagatelle")

    import gradus.assistant.piece_catalog as piece_catalog_module

    def forbidden(*args, **kwargs):
        raise AssertionError("semantic bundle was recomputed despite a cache hit")

    monkeypatch.setattr(piece_catalog_module, "build_semantic_bundle", forbidden)
    tracker = AnalysisProgressTracker()
    result = run_piece_analysis("bagatelle", catalog=small_catalog, tracker=tracker)
    understanding = [e for e in tracker.events if e.stage == "score_understanding"]
    assert understanding
    assert understanding[-1].status == "cached"
    assert understanding[-1].cached is True
    assert result.progress == 1.0
    assert result.payload["analysis_run_id"] == result.run_id


def test_selection_then_analysis_preanalyzes_once(small_catalog, monkeypatch):
    spy = CountingCatalog(small_catalog)
    monkeypatch.setattr(assistant_server, "catalog", spy)
    session_id = "test_select_then_analyze"
    StubHandler()._handle_piece_select(
        {"piece_id": "bagatelle", "session_id": session_id}
    )
    assert spy.preanalyze_calls == 0
    run_piece_analysis("bagatelle", catalog=spy)
    assert spy.preanalyze_calls == 1


def test_stream_sends_structured_milestones_then_result(small_catalog, monkeypatch):
    monkeypatch.setattr(assistant_server, "catalog", small_catalog)
    handler = StubHandler()
    handler._handle_analysis_stream(
        {"piece_id": "bagatelle", "session_id": "test_stream_success"}
    )
    events = handler.ndjson_events()
    progress_events = [e for e in events if e["type"] == "analysis_progress"]
    assert progress_events
    run_ids = {e["progress"]["run_id"] for e in progress_events}
    assert len(run_ids) == 1
    assert all(event["progress"]["stages"] == list(ANALYSIS_STAGES) for event in progress_events)
    assert [event["progress"]["progress"] for event in progress_events] == sorted(
        event["progress"]["progress"] for event in progress_events
    )
    assert events[-1]["type"] == "result"
    assert events[-1]["data"]["analysis_run_id"] == next(iter(run_ids))


def test_stream_failure_does_not_send_completion(small_catalog, monkeypatch):
    def boom(piece_id):
        raise RuntimeError("bundle unavailable")

    monkeypatch.setattr(small_catalog, "preanalyze", boom)
    monkeypatch.setattr(assistant_server, "catalog", small_catalog)
    handler = StubHandler()
    handler._handle_analysis_stream(
        {"piece_id": "bagatelle", "session_id": "test_stream_failure"}
    )
    events = handler.ndjson_events()
    progress_events = [e for e in events if e["type"] == "analysis_progress"]
    assert any(e["progress"]["status"] == "failed" for e in progress_events)
    assert all(e["progress"]["progress"] < 1.0 for e in progress_events)
    assert events[-1]["type"] == "error"
    assert "bundle unavailable" in events[-1]["error"]
