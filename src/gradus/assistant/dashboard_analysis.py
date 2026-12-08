"""Revision-bound dashboard/workspace analysis payload.

This module assembles one shared payload from the existing score, difficulty, and
score-understanding pipelines. It is the Phase 2 deliverable: graph samples,
hotspot intervals, per-dimension/per-aspect evidence, MusicalObject occurrences,
measure boundaries, diagnostics, and an average difficulty series, all bound to
one score revision and analysis run.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from gradus.assistant.contracts import (
    ANALYSIS_VIEW_SCHEMA_VERSION,
    AnalysisView,
)
from gradus.assistant.score_registry import (
    ScoreRegistry,
    ANALYZER_VERSION,
    CONFIG_HASH,
    new_analysis_run_id,
)
from gradus.normalize.schema import ScoreIR
from gradus.score_understanding import build_semantic_bundle
from gradus.score_understanding.models import SemanticBundle


DASHBOARD_ANALYSIS_SCHEMA_VERSION = "dashboard_analysis/v1"
WORKSPACE_ANALYSIS_SCHEMA_VERSION = DASHBOARD_ANALYSIS_SCHEMA_VERSION


def _frac_str(value: Any) -> str:
    if isinstance(value, Fraction):
        return str(value)
    return str(value)


def _compute_difficulty_payload(
    score: ScoreIR,
    detail_callback: Callable[[str, float], None] | None = None,
) -> tuple[dict[str, Any] | None, list[str]]:
    diagnostics: list[str] = []

    def _report(label: str, floor: float, ceiling: float, fraction: float = 1.0) -> None:
        if detail_callback is None:
            return
        detail_callback(label, floor + (ceiling - floor) * min(1.0, max(0.0, fraction)))

    try:
        from gradus.pipeline import ExtractionResult
        from gradus.features import extract_all
        from gradus.aggregation.measure_summary import summarize_measures
        from gradus.aggregation.piece_summary import summarize_piece
        from gradus.difficulty_analysis.aspects import DifficultyAspectsProfile

        features = extract_all(score)
        _report("Reading notation features", 0.00, 0.06)
        extraction = ExtractionResult(
            score=score,
            features=features,
            piece_summary=summarize_piece(features),
            measure_summaries=summarize_measures(features),
        )
        _report("Summarizing score", 0.06, 0.10)
        profile = DifficultyAspectsProfile().analyze(
            extraction,
            None,
            detail_callback=lambda label, fraction: _report(label, 0.10, 0.95, fraction),
        )
        payload = profile.to_payload()
        _report("Preparing difficulty payload", 0.95, 1.00)
        return payload, diagnostics
    except Exception as exc:  # pragma: no cover - defensive
        diagnostics.append(f"difficulty_analysis_error:{type(exc).__name__}:{exc}")
        return None, diagnostics


def _build_measures(score: ScoreIR) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in getattr(score, "measures", []) or []:
        out.append(
            {
                "measure_index": getattr(m, "measure_index", None),
                "measure_number": str(getattr(m, "measure_number", getattr(m, "measure_index", ""))),
                "start": _frac_str(getattr(m, "start", None)),
                "end": _frac_str(getattr(m, "end", None)),
            }
        )
    return out


def _build_graph_samples(difficulty_payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not difficulty_payload:
        return []
    fg = difficulty_payload.get("front_graph_taxonomy") or difficulty_payload.get("graph_taxonomy") or {}
    gs = fg.get("graph_series") or fg.get("series") or {}
    if not isinstance(gs, dict) or not gs:
        # fall back to aspect series
        gs = difficulty_payload.get("graph_series") or {}
    composite = fg.get("graph_composite") or fg.get("composite") or difficulty_payload.get("graph_composite") or difficulty_payload.get("composite") or {}
    comp_vals = composite.get("normalized_values") if isinstance(composite, dict) else None
    if comp_vals is None and isinstance(composite, dict):
        comp_vals = composite.get("smoothed_values") or composite.get("raw_values")
    comp_vals = comp_vals or []
    first_series = next(iter(gs.values()), None) if isinstance(gs, dict) else None
    regions = first_series.get("regions") if isinstance(first_series, dict) else []
    regions = regions or []
    contributors_per_window = fg.get("graph_contributors_per_window") or fg.get("contributors_per_window") or []
    samples: list[dict[str, Any]] = []
    for i, region in enumerate(regions):
        values: dict[str, Any] = {}
        if isinstance(gs, dict):
            for dim_id, series in gs.items():
                if not isinstance(series, dict):
                    continue
                vals = series.get("normalized_values") or series.get("smoothed_values") or series.get("raw_values") or []
                values[dim_id] = vals[i] if i < len(vals) else None
        avg = comp_vals[i] if i < len(comp_vals) else None
        sample = {
            "window_index": region.get("window_index", i),
            "start": region.get("start_offset", region.get("start")),
            "end": region.get("end_offset", region.get("end")),
            "measure_numbers": list(region.get("measure_numbers", []) or []),
            "measure_start": region.get("measure_start"),
            "measure_end": region.get("measure_end"),
            "position": region.get("position"),
            "values": values,
            "average": avg,
        }
        if isinstance(contributors_per_window, list) and i < len(contributors_per_window):
            sample["contributors"] = contributors_per_window[i]
        samples.append(sample)
    return samples


def _build_hotspots(difficulty_payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not difficulty_payload:
        return []
    fg = difficulty_payload.get("front_graph_taxonomy") or difficulty_payload.get("graph_taxonomy") or {}
    hotspots = fg.get("graph_hotspots") or fg.get("hotspots") or difficulty_payload.get("graph_hotspots") or difficulty_payload.get("hotspots") or []
    if not isinstance(hotspots, list):
        return []
    raw = [dict(h) for h in hotspots]
    # Deterministic conservative grouping of nearby hotspot intervals. This is a
    # navigation/presentation step only; original intervals are retained as
    # constituents of each (possibly merged) hotspot.
    try:
        from gradus.pedagogy.hotspot_grouping import group_hotspot_intervals

        return group_hotspot_intervals(
            raw,
            max_gap_measures=1,
            max_span_measures=6,
        )
    except Exception:
        return raw


def _build_objects(bundle: SemanticBundle | None) -> list[dict[str, Any]]:
    if bundle is None:
        return []
    out: list[dict[str, Any]] = []
    for obj in getattr(bundle, "musical_objects", []) or []:
        try:
            out.append(obj.to_dict())
        except Exception:
            out.append({"occurrence_id": getattr(obj, "occurrence_id", None)})
    return out


@dataclass(slots=True)
class DashboardAnalysis:
    schema_version: str = DASHBOARD_ANALYSIS_SCHEMA_VERSION
    piece_id: str | None = None
    title: str | None = None
    composer: str | None = None
    source_path: str | None = None
    score_revision: str = ""
    analysis_run_id: str = ""
    analyzer_version: str = ANALYZER_VERSION
    config_hash: str = CONFIG_HASH
    measure_labels: list[str] = field(default_factory=list)
    measures: list[dict[str, Any]] = field(default_factory=list)
    graph_samples: list[dict[str, Any]] = field(default_factory=list)
    graph_series: dict[str, Any] = field(default_factory=dict)
    aspect_series: dict[str, Any] = field(default_factory=dict)
    aspects: list[dict[str, Any]] = field(default_factory=list)
    average_series: dict[str, Any] = field(default_factory=dict)
    hotspots: list[dict[str, Any]] = field(default_factory=list)
    objects: list[dict[str, Any]] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    provenance: list[str] = field(default_factory=lambda: ["score_ir", "semantic_bundle", "difficulty_aspects", "assistant.dashboard_analysis"])
    # retained difficulty payload for richer consumers
    difficulty_payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "piece_id": self.piece_id,
            "title": self.title,
            "composer": self.composer,
            "source_path": self.source_path,
            "score_revision": self.score_revision,
            "analysis_run_id": self.analysis_run_id,
            "analyzer_version": self.analyzer_version,
            "config_hash": self.config_hash,
            "measure_labels": list(self.measure_labels),
            "measures": [dict(m) for m in self.measures],
            "graph_samples": [dict(s) for s in self.graph_samples],
            "graph": [dict(s) for s in self.graph_samples],
            "graph_series": {k: (v if not hasattr(v, "to_dict") else v.to_dict()) for k, v in self.graph_series.items()},
            "aspect_series": {k: (v if not hasattr(v, "to_dict") else v.to_dict()) for k, v in self.aspect_series.items()},
            "aspects": [dict(a) for a in self.aspects],
            "average_series": dict(self.average_series),
            "average_difficulty": dict(self.average_series),
            "average_difficulty_series": dict(self.average_series),
            "hotspots": [dict(h) for h in self.hotspots],
            "objects": [dict(o) for o in self.objects],
            "diagnostics": list(self.diagnostics),
            "provenance": list(self.provenance),
            "difficulty_payload": dict(self.difficulty_payload),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "DashboardAnalysis":
        return cls(
            schema_version=str(d.get("schema_version", DASHBOARD_ANALYSIS_SCHEMA_VERSION)),
            piece_id=d.get("piece_id"),
            title=d.get("title"),
            composer=d.get("composer"),
            source_path=d.get("source_path"),
            score_revision=str(d.get("score_revision", "")),
            analysis_run_id=str(d.get("analysis_run_id", "")),
            analyzer_version=str(d.get("analyzer_version", ANALYZER_VERSION)),
            config_hash=str(d.get("config_hash", CONFIG_HASH)),
            measure_labels=[str(x) for x in d.get("measure_labels", []) or []],
            measures=[dict(x) for x in d.get("measures", []) or []],
            graph_samples=[dict(x) for x in d.get("graph_samples", []) or []],
            graph_series=dict(d.get("graph_series", {}) or {}),
            aspect_series=dict(d.get("aspect_series", {}) or {}),
            aspects=[dict(x) for x in d.get("aspects", []) or []],
            average_series=dict(d.get("average_series", {}) or {}),
            hotspots=[dict(x) for x in d.get("hotspots", []) or []],
            objects=[dict(x) for x in d.get("objects", []) or []],
            diagnostics=[str(x) for x in d.get("diagnostics", []) or []],
            provenance=[str(x) for x in d.get("provenance", []) or []],
            difficulty_payload=dict(d.get("difficulty_payload", {}) or {}),
        )


# Backward/forward aliases.
WorkspaceAnalysis = DashboardAnalysis
DashboardAnalysisPayload = DashboardAnalysis
WorkspaceAnalysisPayload = DashboardAnalysis


def build_dashboard_analysis(
    score: ScoreIR,
    registry: ScoreRegistry | None = None,
    bundle: SemanticBundle | None = None,
    *,
    piece_id: str | None = None,
    title: str | None = None,
    composer: str | None = None,
    source_path: str | None = None,
    analysis_run_id: str | None = None,
    stage_callback: Callable[[str], None] | None = None,
    detail_callback: Callable[[str, float], None] | None = None,
) -> DashboardAnalysis:
    if registry is None:
        registry = ScoreRegistry()
    rev = registry.register(score)
    if bundle is None:
        try:
            bundle = build_semantic_bundle(score)
        except Exception:
            bundle = None
    if title is None:
        title = getattr(score, "title", None)
    if composer is None:
        composer = getattr(score, "composer", None)
    if source_path is None and getattr(score, "source_path", None) is not None:
        source_path = str(score.source_path)

    if stage_callback is not None:
        stage_callback("difficulty_started")
    difficulty_payload, diagnostics = _compute_difficulty_payload(
        score, detail_callback=detail_callback
    )
    if stage_callback is not None:
        stage_callback("difficulty_completed")

    fg: dict[str, Any] = {}
    if difficulty_payload:
        fg = difficulty_payload.get("front_graph_taxonomy") or difficulty_payload.get("graph_taxonomy") or {}

    graph_series = {}
    if isinstance(fg, dict):
        graph_series = fg.get("graph_series") or fg.get("series") or {}
    if not isinstance(graph_series, dict):
        graph_series = {}
    if not graph_series and isinstance(difficulty_payload, dict):
        graph_series = difficulty_payload.get("graph_series") or {}
    if not isinstance(graph_series, dict):
        graph_series = {}

    aspect_series: dict[str, Any] = {}
    aspects: list[dict[str, Any]] = []
    if isinstance(difficulty_payload, dict):
        aspect_series = difficulty_payload.get("aspect_series") or difficulty_payload.get("series") or {}
        if not isinstance(aspect_series, dict):
            aspect_series = {}
        aspects = difficulty_payload.get("aspects") or []
        if not isinstance(aspects, list):
            aspects = []

    # average series: reuse graph composite (canonical aggregate)
    composite = {}
    if isinstance(fg, dict):
        composite = fg.get("graph_composite") or fg.get("composite") or {}
    if not isinstance(composite, dict) and isinstance(difficulty_payload, dict):
        composite = difficulty_payload.get("graph_composite") or difficulty_payload.get("composite") or {}
    if not isinstance(composite, dict):
        composite = {}
    average_series = {
        "series_id": composite.get("feature_id", "average_difficulty"),
        "label": composite.get("label", "Average difficulty"),
        "units": composite.get("units", "normalized_score"),
        "values": composite.get("normalized_values") or composite.get("smoothed_values") or composite.get("raw_values") or [],
        "regions": composite.get("regions", []),
        "provenance": composite.get("provenance", "aspect_composite"),
    }

    if stage_callback is not None:
        stage_callback("dashboard_started")
    graph_samples = _build_graph_samples(difficulty_payload)
    hotspots = _build_hotspots(difficulty_payload)
    objects = _build_objects(bundle)

    diag = list(diagnostics)
    if difficulty_payload is None:
        diag.append("no difficulty payload available")

    analysis = DashboardAnalysis(
        schema_version=DASHBOARD_ANALYSIS_SCHEMA_VERSION,
        piece_id=piece_id,
        title=title,
        composer=composer,
        source_path=source_path,
        score_revision=rev.revision,
        analysis_run_id=analysis_run_id or new_analysis_run_id(),
        analyzer_version=ANALYZER_VERSION,
        config_hash=CONFIG_HASH,
        measure_labels=[m.measure_number for m in getattr(score, "measures", []) or []],
        measures=_build_measures(score),
        graph_samples=graph_samples,
        graph_series=graph_series,
        aspect_series=aspect_series,
        aspects=aspects,
        average_series=average_series,
        hotspots=hotspots,
        objects=objects,
        diagnostics=diag,
        difficulty_payload=difficulty_payload or {},
    )
    if stage_callback is not None:
        stage_callback("dashboard_completed")
    return analysis


# Aliases for compatibility with alternate naming.
build_workspace_analysis = build_dashboard_analysis
build_shared_dashboard_analysis = build_dashboard_analysis
build_dashboard_payload = build_dashboard_analysis
WorkspaceAnalysisBuilder = build_dashboard_analysis


def build_analysis_view_with_dashboard(*args, **kwargs) -> AnalysisView:
    """Compatibility helper: delegates to assistant analysis_adapter."""
    from gradus.assistant.analysis_adapter import build_analysis_view

    return build_analysis_view(*args, **kwargs)
