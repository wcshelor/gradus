"""Structured progress contract for piece analysis.

This module is deliberately independent of the web UI: it describes real
pipeline boundaries, carries a stable run identifier, and keeps progress
monotonic. A percentage only advances when a named stage has actually finished;
an active stage reports the previously completed percentage.
"""
from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

# Ordered, named boundaries of one piece-analysis run.
ANALYSIS_STAGES: tuple[str, ...] = (
    "loading_score",
    "normalizing_score",
    "score_understanding",
    "difficulty_calculation",
    "dashboard_preparation",
    "complete",
)

# Percentage reached when the corresponding stage finishes. These are stage
# boundaries, not a timer: no intermediate values are invented for work in
# progress.
STAGE_BOUNDARIES: tuple[float, ...] = (0.15, 0.30, 0.55, 0.80, 0.95, 1.0)

STAGE_LABELS: dict[str, str] = {
    "loading_score": "Loading score",
    "normalizing_score": "Normalizing score",
    "score_understanding": "Analyzing musical objects",
    "difficulty_calculation": "Calculating difficulty",
    "dashboard_preparation": "Preparing dashboard",
    "complete": "Analysis ready",
}

VALID_STATUSES = frozenset({"active", "completed", "cached", "failed"})


@dataclass(frozen=True, slots=True)
class AnalysisProgressEvent:
    """One observable milestone in an analysis run."""

    run_id: str
    stage: str
    stage_index: int
    stage_count: int
    stages: tuple[str, ...]
    status: str
    progress: float
    message: str
    cached: bool = False
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "analysis_run_id": self.run_id,
            "stage": self.stage,
            "stage_index": self.stage_index,
            "stage_count": self.stage_count,
            "stages": list(self.stages),
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "cached": self.cached,
            "error": self.error,
        }


class AnalysisProgressTracker:
    """Collect and validate ordered, monotonic analysis milestones."""

    def __init__(
        self,
        run_id: str | None = None,
        *,
        on_emit: Callable[[AnalysisProgressEvent], None] | None = None,
        stages: tuple[str, ...] = ANALYSIS_STAGES,
        boundaries: tuple[float, ...] = STAGE_BOUNDARIES,
    ) -> None:
        if len(stages) != len(boundaries):
            raise ValueError("stages and boundaries must have the same length")
        self.run_id = run_id or f"analysis_{uuid.uuid4().hex}"
        self.stages = tuple(stages)
        self.boundaries = tuple(boundaries)
        self._on_emit = on_emit
        self._events: list[AnalysisProgressEvent] = []
        self._lock = threading.Lock()
        self._progress = 0.0
        self._last_index = -1
        self._active_stage = self.stages[0]

    @property
    def progress(self) -> float:
        return self._progress

    @property
    def active_stage(self) -> str:
        return self._active_stage

    @property
    def events(self) -> tuple[AnalysisProgressEvent, ...]:
        with self._lock:
            return tuple(self._events)

    def emit(
        self,
        stage: str,
        status: str = "completed",
        *,
        message: str | None = None,
        cached: bool = False,
        error: str | None = None,
    ) -> AnalysisProgressEvent:
        if stage not in self.stages:
            raise ValueError(f"unknown analysis stage: {stage}")
        if status not in VALID_STATUSES:
            raise ValueError(f"unknown analysis progress status: {status}")
        index = self.stages.index(stage)
        with self._lock:
            if index < self._last_index:
                raise ValueError(f"analysis stage went backwards: {stage}")
            if status == "failed":
                # A failure never advances the bar and must never report 100%.
                progress = self._progress
            elif status == "active":
                # Work has started but is not finished: report the last real
                # completed boundary rather than a fabricated percentage.
                progress = self._progress
            else:
                progress = max(self._progress, self.boundaries[index])
            if progress > 1.0 or (status == "failed" and progress >= 1.0):
                raise ValueError("analysis progress cannot reach completion on failure")
            self._progress = progress
            self._last_index = index
            self._active_stage = stage
            label = STAGE_LABELS.get(stage, stage)
            if status == "active":
                default_message = f"{label}…"
            elif status == "cached":
                default_message = f"{label} (reused cached work)"
            elif status == "failed":
                default_message = f"{label} failed"
            else:
                default_message = f"{label} complete"
            event = AnalysisProgressEvent(
                run_id=self.run_id,
                stage=stage,
                stage_index=index,
                stage_count=len(self.stages),
                stages=self.stages,
                status=status,
                progress=progress,
                message=message or default_message,
                cached=bool(cached),
                error=error,
            )
            self._events.append(event)
            listener = self._on_emit
        if listener is not None:
            listener(event)
        return event
