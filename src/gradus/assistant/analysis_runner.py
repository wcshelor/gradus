"""Reusable piece-analysis run with truthful, ordered stage milestones.

The runner owns the real pipeline boundaries (score load, normalization,
semantic bundle, difficulty calculation, dashboard assembly) and reports them
through :class:`AnalysisProgressTracker`. It has no knowledge of HTTP or the
browser UI.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from gradus.assistant.analysis_progress import AnalysisProgressEvent, AnalysisProgressTracker
from gradus.assistant.dashboard_analysis import DashboardAnalysis, build_dashboard_analysis
from gradus.assistant.piece_catalog import PieceCatalog
from gradus.assistant.score_registry import ScoreRegistry
from gradus.normalize.schema import ScoreIR
from gradus.score_understanding.models import SemanticBundle

StageCallback = Callable[[str], None]
DashboardBuilder = Callable[..., DashboardAnalysis]


@dataclass(slots=True)
class PieceAnalysisResult:
    """One completed analysis run, including its stage evidence."""

    run_id: str
    analysis: DashboardAnalysis
    payload: dict[str, Any]
    events: tuple[AnalysisProgressEvent, ...]
    score: ScoreIR
    bundle: SemanticBundle | None
    revision: str
    piece_id: str
    tracker: AnalysisProgressTracker

    def complete(self) -> AnalysisProgressEvent:
        """Report the final stage; callers do this once the payload is ready."""
        event = self.tracker.emit("complete", "completed")
        self.events = self.tracker.events
        return event

    @property
    def progress(self) -> float:
        return self.events[-1].progress if self.events else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "analysis_run_id": self.run_id,
            "progress": [event.to_dict() for event in self.events],
            "analysis": self.payload,
        }


def run_piece_analysis(
    piece_id: str,
    *,
    catalog: PieceCatalog,
    registry: ScoreRegistry | None = None,
    tracker: AnalysisProgressTracker | None = None,
    dashboard_builder: DashboardBuilder | None = None,
    title: str | None = None,
    composer: str | None = None,
    source_path: str | None = None,
    complete: bool = True,
) -> PieceAnalysisResult:
    """Run one piece analysis, emitting progress at actual pipeline boundaries."""

    tracker = tracker or AnalysisProgressTracker()
    builder = dashboard_builder or build_dashboard_analysis
    active_registry = registry or catalog.registry
    pid = str(piece_id)

    try:
        score_was_cached = catalog.is_loaded(pid)
        tracker.emit("loading_score", "active")

        def on_score_load(marker: str) -> None:
            if marker == "score_loaded":
                tracker.emit("loading_score", "completed")
                tracker.emit("normalizing_score", "active")

        rec = catalog.load(pid, progress=on_score_load)
        if score_was_cached:
            tracker.emit("loading_score", "cached", cached=True)
            tracker.emit("normalizing_score", "cached", cached=True)
        else:
            tracker.emit("normalizing_score", "completed")

        score = rec.score
        if score is None:  # pragma: no cover - catalog.load guarantees a score
            raise ValueError(f"score for {pid} could not be loaded")
        revision = rec.revision or active_registry.register(score).revision

        tracker.emit("score_understanding", "active")

        def on_bundle_step(label: str, fraction: float) -> None:
            tracker.report_detail("score_understanding", label, fraction)

        bundle_was_cached = catalog.has_cached_bundle(pid)
        rec = catalog.preanalyze(pid, progress=on_bundle_step)
        tracker.emit(
            "score_understanding",
            "cached" if bundle_was_cached else "completed",
            cached=bundle_was_cached,
        )

        def on_difficulty_step(label: str, fraction: float) -> None:
            tracker.report_detail("difficulty_calculation", label, fraction)

        def on_stage(marker: str) -> None:
            if marker == "difficulty_started":
                tracker.emit("difficulty_calculation", "active")
            elif marker == "difficulty_completed":
                tracker.emit("difficulty_calculation", "completed")
            elif marker == "dashboard_started":
                tracker.emit("dashboard_preparation", "active")
            elif marker == "dashboard_completed":
                tracker.emit("dashboard_preparation", "completed")

        analysis = builder(
            score,
            registry=active_registry,
            bundle=rec.bundle,
            piece_id=pid,
            title=title if title is not None else rec.title,
            composer=composer if composer is not None else rec.composer,
            source_path=source_path if source_path is not None else str(rec.source_path),
            analysis_run_id=tracker.run_id,
            stage_callback=on_stage,
            detail_callback=on_difficulty_step,
        )
        # Serialize the dashboard payload here; callers report completion only
        # after they have consumed it (see PieceAnalysisResult.complete).
        payload = analysis.to_dict()

        result = PieceAnalysisResult(
            run_id=tracker.run_id,
            analysis=analysis,
            payload=payload,
            events=tracker.events,
            score=score,
            bundle=rec.bundle,
            revision=revision,
            piece_id=pid,
            tracker=tracker,
        )
        if complete:
            result.complete()
        return result
    except Exception as exc:
        try:
            tracker.emit(tracker.active_stage, "failed", error=str(exc))
        except ValueError:
            # Completion was already truthfully reported; do not mask the
            # original post-completion exception with a progress error.
            pass
        raise
