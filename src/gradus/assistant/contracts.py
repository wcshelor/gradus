"""Versioned boundary contracts for assistant.

All timing as rational strings (Fraction) never float.
Serialize exact timing as numerator/denominator or string.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Literal

SCHEMA_VERSION = "assistant/v1"
ANALYSIS_VIEW_SCHEMA_VERSION = "analysis_view/v1"

AnalysisStatus = Literal["complete", "partial", "failed", "unsupported", "empty"]
ClaimKind = Literal["score_fact", "detector_interpretation", "learner_report", "pedagogy_claim", "assistant_proposal"]


def _frac_str(f: Fraction) -> str:
    return str(f)


def _parse_frac(s: str | Fraction) -> Fraction:
    if isinstance(s, Fraction):
        return s
    return Fraction(str(s))


@dataclass(frozen=True, slots=True)
class AssistantRequest:
    request_id: str
    session_id: str
    text: str
    score_revision: str | None = None
    ui_selection: dict[str, Any] | None = None
    context_use_mode: Literal["allow", "disallow"] = "allow"
    user_id: str = "synthetic_user"
    idempotency_key: str | None = None


@dataclass(frozen=True, slots=True)
class SelectionRequest:
    """Natural-language location fields; original phrase preserved."""
    original_phrase: str
    measure_labels: tuple[str, ...] = ()
    beat_start: Fraction | None = None
    beat_end: Fraction | None = None
    staff: int | None = None
    voice: str | None = None
    relative_to: str | None = None  # e.g., selection handle for "next two bars"
    portion: str | None = None  # "first_half" or "second_half" of selected interval


@dataclass(frozen=True, slots=True)
class ResolvedSelection:
    """Canonical resolved selection — exact interval, identities, assumptions."""
    score_revision: str
    canonical_measure_ids: tuple[str, ...]
    start: Fraction
    end: Fraction
    filters: dict[str, Any] = field(default_factory=dict)
    display_labels: tuple[str, ...] = ()
    resolution_assumptions: tuple[str, ...] = ()
    selection_handle: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "score_revision": self.score_revision,
            "canonical_measure_ids": list(self.canonical_measure_ids),
            "start": _frac_str(self.start),
            "end": _frac_str(self.end),
            "filters": dict(self.filters),
            "display_labels": list(self.display_labels),
            "resolution_assumptions": list(self.resolution_assumptions),
            "selection_handle": self.selection_handle,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ResolvedSelection:
        return cls(
            score_revision=str(d["score_revision"]),
            canonical_measure_ids=tuple(str(x) for x in d.get("canonical_measure_ids", [])),
            start=_parse_frac(d["start"]),
            end=_parse_frac(d["end"]),
            filters=dict(d.get("filters", {})),
            display_labels=tuple(str(x) for x in d.get("display_labels", [])),
            resolution_assumptions=tuple(str(x) for x in d.get("resolution_assumptions", [])),
            selection_handle=str(d.get("selection_handle", "")),
        )


@dataclass(frozen=True, slots=True)
class AnalysisViewObject:
    """Bounded view of one MusicalObject occurrence within a selection."""
    occurrence_id: str
    catalog_id: str
    label: str
    category: str
    start: Fraction
    end: Fraction
    measure_numbers: tuple[str, ...]
    constituent_event_ids: tuple[str, ...]
    context_event_ids: tuple[str, ...]
    related_occurrence_ids: tuple[str, ...]
    caveats: tuple[str, ...]
    confidence: float
    # overlap interval with selection [max(start, sel.start), min(end, sel.end))
    overlap_start: Fraction | None = None
    overlap_end: Fraction | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "occurrence_id": self.occurrence_id,
            "catalog_id": self.catalog_id,
            "label": self.label,
            "category": self.category,
            "start": _frac_str(self.start),
            "end": _frac_str(self.end),
            "measure_numbers": list(self.measure_numbers),
            "constituent_event_ids": list(self.constituent_event_ids),
            "context_event_ids": list(self.context_event_ids),
            "related_occurrence_ids": list(self.related_occurrence_ids),
            "caveats": list(self.caveats),
            "confidence": float(self.confidence),
            "overlap_start": _frac_str(self.overlap_start) if self.overlap_start is not None else None,
            "overlap_end": _frac_str(self.overlap_end) if self.overlap_end is not None else None,
            "payload": dict(self.payload),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AnalysisViewObject":
        return cls(
            occurrence_id=str(d["occurrence_id"]),
            catalog_id=str(d["catalog_id"]),
            label=str(d["label"]),
            category=str(d.get("category", "")),
            start=_parse_frac(d["start"]),
            end=_parse_frac(d["end"]),
            measure_numbers=tuple(str(x) for x in d.get("measure_numbers", [])),
            constituent_event_ids=tuple(str(x) for x in d.get("constituent_event_ids", [])),
            context_event_ids=tuple(str(x) for x in d.get("context_event_ids", [])),
            related_occurrence_ids=tuple(str(x) for x in d.get("related_occurrence_ids", [])),
            caveats=tuple(str(x) for x in d.get("caveats", [])),
            confidence=float(d.get("confidence", 0.0)),
            overlap_start=_parse_frac(d["overlap_start"]) if d.get("overlap_start") is not None else None,
            overlap_end=_parse_frac(d["overlap_end"]) if d.get("overlap_end") is not None else None,
            payload=dict(d.get("payload", {})),
        )


@dataclass(frozen=True, slots=True)
class AnalysisView:
    """Adapter view over SemanticBundle, never cropping before detection."""
    schema_version: str
    score_revision: str
    analysis_run_id: str
    analyzer_version: str
    config_hash: str
    resolved_selection: ResolvedSelection
    context_window_start: Fraction
    context_window_end: Fraction
    status: AnalysisStatus
    diagnostics: tuple[str, ...]
    supported_capabilities: tuple[str, ...]
    objects: tuple[AnalysisViewObject, ...]
    summary: str
    evidence_handles: tuple[str, ...] = ()
    # Shared passage-analysis extensions (all optional, backward compatible).
    graph_samples: tuple[dict[str, Any], ...] = ()
    hotspots: tuple[dict[str, Any], ...] = ()
    context_evidence: tuple[dict[str, Any], ...] = ()
    provenance: tuple[str, ...] = ()
    priority_reasons: tuple[dict[str, Any], ...] = ()
    direct_evidence_refs: tuple[str, ...] = ()
    temporal_overlap_refs: tuple[str, ...] = ()
    contextual_evidence_refs: tuple[str, ...] = ()
    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "score_revision": self.score_revision,
            "analysis_run_id": self.analysis_run_id,
            "analyzer_version": self.analyzer_version,
            "config_hash": self.config_hash,
            "resolved_selection": self.resolved_selection.to_dict(),
            "context_window_start": _frac_str(self.context_window_start),
            "context_window_end": _frac_str(self.context_window_end),
            "status": self.status,
            "diagnostics": list(self.diagnostics),
            "supported_capabilities": list(self.supported_capabilities),
            "objects": [o.to_dict() for o in self.objects],
            "summary": self.summary,
            "evidence_handles": list(self.evidence_handles),
            "graph_samples": [dict(x) for x in self.graph_samples],
            "hotspots": [dict(x) for x in self.hotspots],
            "context_evidence": [dict(x) for x in self.context_evidence],
            "provenance": list(self.provenance),
            "priority_reasons": [dict(x) for x in self.priority_reasons],
            "direct_evidence_refs": list(self.direct_evidence_refs),
            "temporal_overlap_refs": list(self.temporal_overlap_refs),
            "contextual_evidence_refs": list(self.contextual_evidence_refs),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AnalysisView":
        return cls(
            schema_version=str(d.get("schema_version", ANALYSIS_VIEW_SCHEMA_VERSION)),
            score_revision=str(d["score_revision"]),
            analysis_run_id=str(d.get("analysis_run_id", "")),
            analyzer_version=str(d.get("analyzer_version", "")),
            config_hash=str(d.get("config_hash", "")),
            resolved_selection=ResolvedSelection.from_dict(d["resolved_selection"]),
            context_window_start=_parse_frac(d.get("context_window_start", d["resolved_selection"]["start"])),
            context_window_end=_parse_frac(d.get("context_window_end", d["resolved_selection"]["end"])),
            status=d.get("status", "complete"),
            diagnostics=tuple(str(x) for x in d.get("diagnostics", [])),
            supported_capabilities=tuple(str(x) for x in d.get("supported_capabilities", [])),
            objects=tuple(AnalysisViewObject.from_dict(o) for o in d.get("objects", [])),
            summary=str(d.get("summary", "")),
            evidence_handles=tuple(str(x) for x in d.get("evidence_handles", [])),
            graph_samples=tuple(dict(x) for x in d.get("graph_samples", []) or []),
            hotspots=tuple(dict(x) for x in d.get("hotspots", []) or []),
            context_evidence=tuple(dict(x) for x in d.get("context_evidence", []) or []),
            provenance=tuple(str(x) for x in d.get("provenance", []) or []),
            priority_reasons=tuple(dict(x) for x in d.get("priority_reasons", []) or []),
            direct_evidence_refs=tuple(str(x) for x in d.get("direct_evidence_refs", []) or []),
            temporal_overlap_refs=tuple(str(x) for x in d.get("temporal_overlap_refs", []) or []),
            contextual_evidence_refs=tuple(str(x) for x in d.get("contextual_evidence_refs", []) or []),
        )


@dataclass(frozen=True, slots=True)
class Claim:
    """Distinguished claim kinds per plan §4."""
    kind: ClaimKind
    text: str
    evidence_refs: tuple[str, ...] = ()
    source_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MutationReceipt:
    kind: str  # save|revise|delete
    record_id: str
    status: str  # committed|duplicate|failed
    detail: str = ""


@dataclass(frozen=True, slots=True)
class AssistantResponse:
    explanation: str
    claims: tuple[Claim, ...] = ()
    practice_suggestions: tuple[str, ...] = ()
    source_citations: tuple[str, ...] = ()
    used_learner_record_ids: tuple[str, ...] = ()
    uncertainty: str | None = None
    clarification_request: str | None = None
    mutation_receipts: tuple[MutationReceipt, ...] = ()
    validated: bool = True
    # score highlights — validated IDs only
    highlight_occurrence_ids: tuple[str, ...] = ()
    highlight_event_ids: tuple[str, ...] = ()
    invalid_refs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "explanation": self.explanation,
            "claims": [{"kind": c.kind, "text": c.text, "evidence_refs": list(c.evidence_refs), "source_refs": list(c.source_refs)} for c in self.claims],
            "practice_suggestions": list(self.practice_suggestions),
            "source_citations": list(self.source_citations),
            "used_learner_record_ids": list(self.used_learner_record_ids),
            "uncertainty": self.uncertainty,
            "clarification_request": self.clarification_request,
            "mutation_receipts": [{"kind": m.kind, "record_id": m.record_id, "status": m.status, "detail": m.detail} for m in self.mutation_receipts],
            "validated": self.validated,
            "highlight_occurrence_ids": list(self.highlight_occurrence_ids),
            "highlight_event_ids": list(self.highlight_event_ids),
            "invalid_refs": list(self.invalid_refs),
        }


# Backward/forward-compatible aliases for the shared passage-analysis contract.
PassageAnalysis = AnalysisView
PassageAnalysisView = AnalysisView
SharedPassageAnalysis = AnalysisView
