"""Shared, revision-bound passage analysis contract.

This module re-exports the assistant AnalysisView as a score-revision-bound
passage analysis view and provides a thin builder that keeps the existing
score, difficulty, and score-understanding pipelines as the source of truth.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from gradus.assistant.analysis_adapter import build_analysis_view
from gradus.assistant.dashboard_analysis import (
    build_dashboard_analysis,
    build_workspace_analysis,
    build_shared_dashboard_analysis,
    build_dashboard_payload,
    DashboardAnalysis,
    WorkspaceAnalysis,
    DashboardAnalysisPayload,
    WorkspaceAnalysisPayload,
)
from gradus.assistant.contracts import (
    ANALYSIS_VIEW_SCHEMA_VERSION,
    AnalysisView,
    AnalysisViewObject,
    ResolvedSelection,
)
from gradus.assistant.score_registry import ScoreRegistry

# Backward/forward-compatible aliases.
PassageAnalysis = AnalysisView
PassageAnalysisView = AnalysisView
SharedPassageAnalysis = AnalysisView
PassageAnalysisContract = AnalysisView


def build_passage_analysis(*args, **kwargs) -> AnalysisView:
    """Alias for build_analysis_view (shared passage-analysis builder)."""
    return build_analysis_view(*args, **kwargs)


def build_passage_analysis_view(*args, **kwargs) -> AnalysisView:
    return build_analysis_view(*args, **kwargs)


def build_shared_passage_analysis(*args, **kwargs) -> AnalysisView:
    return build_analysis_view(*args, **kwargs)


__all__ = [
    "ANALYSIS_VIEW_SCHEMA_VERSION",
    "AnalysisView",
    "AnalysisViewObject",
    "ResolvedSelection",
    "PassageAnalysis",
    "PassageAnalysisView",
    "SharedPassageAnalysis",
    "PassageAnalysisContract",
    "build_analysis_view",
    "build_dashboard_analysis",
    "build_workspace_analysis",
    "build_shared_dashboard_analysis",
    "build_dashboard_payload",
    "DashboardAnalysis",
    "WorkspaceAnalysis",
    "DashboardAnalysisPayload",
    "WorkspaceAnalysisPayload",
    "build_passage_analysis",
    "build_passage_analysis_view",
    "build_shared_passage_analysis",
    "ScoreRegistry",
    "Fraction",
    "Any",
]