"""Gradus score software.

Public difficulty/extraction APIs are available here. Musical understanding is
exposed explicitly by gradus.score_understanding.build_semantic_bundle; both use
normalized score evidence. Research harnesses and archived applications are not
part of the installed runtime package.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

__all__ = ["AnalysisResult", "ExtractionResult", "analyze_score", "extract_score"]

if TYPE_CHECKING:
    from .pipeline import AnalysisResult, ExtractionResult, analyze_score, extract_score


def __getattr__(name: str) -> Any:
    if name in {"AnalysisResult", "ExtractionResult", "analyze_score", "extract_score"}:
        from .pipeline import AnalysisResult, ExtractionResult, analyze_score, extract_score

        exports = {
            "AnalysisResult": AnalysisResult,
            "ExtractionResult": ExtractionResult,
            "analyze_score": analyze_score,
            "extract_score": extract_score,
        }
        return exports[name]

    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
