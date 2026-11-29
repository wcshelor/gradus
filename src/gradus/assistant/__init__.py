"""Gradus learning assistant — modular application.

One orchestrator, one replaceable provider adapter, minimal dependencies.
Score analysis remains independent of LLM/learner memory.
"""

from .contracts import (
    AnalysisView,
    AnalysisViewObject,
    PassageAnalysis,
    PassageAnalysisView,
    AssistantRequest,
    AssistantResponse,
    Claim,
    ClaimKind,
    ResolvedSelection,
    SelectionRequest,
)

__all__ = [
    "AnalysisView",
    "AnalysisViewObject",
    "PassageAnalysis",
    "PassageAnalysisView",
    "AssistantRequest",
    "AssistantResponse",
    "Claim",
    "ClaimKind",
    "ResolvedSelection",
    "SelectionRequest",
]
