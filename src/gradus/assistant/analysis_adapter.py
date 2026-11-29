"""AnalysisView adapter — selection-aware, exact timing, status-aware.

Build full-score bundle first, select overlapping objects, never crop notes
before detection. Preserve cross-staff grouping and overlapping objects.
Status: complete/partial/failed/unsupported/empty — distinguish failures.
"""
from __future__ import annotations

import hashlib
from fractions import Fraction
from typing import Any

from gradus.assistant.contracts import (
    ANALYSIS_VIEW_SCHEMA_VERSION,
    AnalysisView,
    AnalysisViewObject,
    ResolvedSelection,
)
from gradus.assistant.score_registry import ANALYZER_VERSION, CONFIG_HASH, ScoreRegistry, new_analysis_run_id
from gradus.evidence.selection import intervals_overlap, overlap_interval
from gradus.normalize.schema import ScoreIR
from gradus.score_understanding import build_semantic_bundle
from gradus.assistant.dashboard_analysis import (
    _compute_difficulty_payload,
    _build_graph_samples,
    _build_hotspots,
    build_dashboard_analysis,
    build_workspace_analysis,
    build_shared_dashboard_analysis,
    build_dashboard_payload,
    DashboardAnalysis,
    WorkspaceAnalysis,
    DashboardAnalysisPayload,
    WorkspaceAnalysisPayload,
)


def _should_fail_bundle(bundle) -> bool:
    return any("musical_objects_error" in d for d in bundle.diagnostics)


def build_analysis_view(
    score: ScoreIR,
    resolved_selection: ResolvedSelection,
    registry: ScoreRegistry,
    *,
    config_hash: str = CONFIG_HASH,
    bundle=None,
) -> AnalysisView:
    # Validate interval
    if resolved_selection.start >= resolved_selection.end:
        raise ValueError("ResolvedSelection requires start < end")

    # Content revision
    rev = registry.register(score)
    # Build bundle full-score first, catch failures
    diagnostics: list[str] = []
    status: str = "complete"
    supported = ("musical_objects", "passages", "practice_units", "evidence_selection")
    if bundle is None:
        try:
            bundle = build_semantic_bundle(score)
        except Exception as exc:  # pragma: no cover
            return AnalysisView(
                schema_version=ANALYSIS_VIEW_SCHEMA_VERSION,
                score_revision=rev.revision,
                analysis_run_id=new_analysis_run_id(),
                analyzer_version=ANALYZER_VERSION,
                config_hash=config_hash,
                resolved_selection=resolved_selection,
                context_window_start=resolved_selection.start,
                context_window_end=resolved_selection.end,
                status="failed",
                diagnostics=(f"bundle_exception:{type(exc).__name__}:{exc}",),
                supported_capabilities=(),
                objects=(),
                summary="Analysis failed — no MusicalObjects available.",
                evidence_handles=(),
            )

    # Check diagnostics for partial/failed
    if bundle.diagnostics:
        for d in bundle.diagnostics:
            if "musical_objects_error" in d or "practice_structure_error" in d:
                status = "partial"
                diagnostics.append(d)
            else:
                diagnostics.append(d)
        # If bundle has musical_objects_error and no objects -> treat as failed if no objects?
        if any("musical_objects_error" in d for d in bundle.diagnostics):
            if not bundle.musical_objects:
                status = "failed"
    # If no diagnostics but empty objects -> empty (success with no detections)
    if not bundle.musical_objects and status == "complete":
        # Distinguish empty from failed: status stays complete but summary says empty
        pass

    # Context window actually analysed — full score (since we analyzed whole)
    all_starts = [m.start for m in score.measures]
    all_ends = [m.end for m in score.measures]
    ctx_start = min(all_starts) if all_starts else resolved_selection.start
    ctx_end = max(all_ends) if all_ends else resolved_selection.end

    # Select overlapping objects — preserve full membership even when clipped
    staff_filter = resolved_selection.filters.get("staff")
    voice_filter = resolved_selection.filters.get("voice")

    # Map constituent events to staff/voice for filtering through evidence.
    event_staff: dict[str, Any] = {}
    event_voice: dict[str, Any] = {}
    for ev in getattr(bundle, "events", []) or []:
        event_staff[ev.event_id] = getattr(ev, "staff", None)
        event_voice[ev.event_id] = getattr(ev, "voice", None)

    objects: list[AnalysisViewObject] = []
    for obj in bundle.musical_objects:
        try:
            overlaps = intervals_overlap(obj.start_onset, obj.end_onset, resolved_selection.start, resolved_selection.end)
        except ValueError:
            overlaps = False
        if not overlaps:
            continue
        # Apply staff/voice filters through constituent-event evidence.
        # Retain complete membership of relevant cross-staff objects: keep object
        # if any constituent event matches the requested staff/voice. Do not split.
        const_ids = list(obj.constituent_event_ids or obj.evidence_event_ids or ())
        if staff_filter is not None and const_ids:
            if not any(event_staff.get(eid) == staff_filter for eid in const_ids if eid in event_staff):
                # If no event staff info available, fall back to payload stream_staff
                payload_staff = obj.payload.get("stream_staff")
                if payload_staff is not None and payload_staff != staff_filter:
                    continue
                if payload_staff is None:
                    # no evidence to decide -> exclude to honor filter
                    continue
        if voice_filter is not None and const_ids:
            if not any(event_voice.get(eid) == voice_filter for eid in const_ids if eid in event_voice):
                payload_voice = obj.payload.get("stream_voice")
                if payload_voice is not None and payload_voice != voice_filter:
                    continue
                if payload_voice is None:
                    continue

        # Compute overlap interval
        try:
            ov = overlap_interval(obj.start_onset, obj.end_onset, resolved_selection.start, resolved_selection.end)
        except ValueError:
            ov = None
        ov_start, ov_end = (ov[0], ov[1]) if ov else (None, None)
        # Build view object preserving complete membership
        objects.append(AnalysisViewObject(
            occurrence_id=obj.occurrence_id,
            catalog_id=obj.object_id,
            label=obj.label,
            category=obj.category or "",
            start=obj.start_onset,
            end=obj.end_onset,
            measure_numbers=tuple(obj.measure_numbers),
            constituent_event_ids=tuple(obj.constituent_event_ids or obj.evidence_event_ids),
            context_event_ids=tuple(obj.context_event_ids),
            related_occurrence_ids=tuple(obj.related_occurrence_ids),
            caveats=tuple(obj.caveats),
            confidence=float(obj.confidence),
            overlap_start=ov_start,
            overlap_end=ov_end,
            payload=dict(obj.payload),
        ))

    # Determine status refinement
    if status == "complete" and not objects:
        # Successful empty — not failed
        summary = f"Measures {','.join(resolved_selection.display_labels)} — no MusicalObjects detected in selection (empty). Full analysis succeeded."
        status_out: str = "complete"
    elif status == "failed":
        summary = f"Analysis failed for measures {','.join(resolved_selection.display_labels)} — diagnostics: {'; '.join(diagnostics[:2])}"
        status_out = "failed"
    elif status == "partial":
        summary = f"Measures {','.join(resolved_selection.display_labels)} — partial analysis: {len(objects)} object(s) overlapping selection; diagnostics present."
        status_out = "partial"
    else:
        summary = f"Measures {','.join(resolved_selection.display_labels)} — {len(objects)} object(s) overlapping selection."
        status_out = "complete"
        if len(objects) == 0:
            # still complete empty handled above
            pass

    # Unsupported capability check: if filters include beat limits that adapter didn't honor? For now assume supported.
    # Bounded summary
    if len(summary) > 500:
        summary = summary[:497] + "..."

    run_id = new_analysis_run_id()

    # Phase 2: shared dashboard difficulty graph (average + per-dimension series).
    difficulty_payload, _diff_diag = _compute_difficulty_payload(score)
    graph_samples = _build_graph_samples(difficulty_payload)
    hotspots = _build_hotspots(difficulty_payload)
    if _diff_diag:
        diagnostics = list(diagnostics) + list(_diff_diag)

    # Context evidence: key changes, dynamics spans, texture/layer entries.
    context_evidence: list[dict[str, Any]] = []
    # Key changes across the analysed score (broader contextual evidence).
    prev_key = None
    for m in getattr(score, "measures", []) or []:
        kf = getattr(m, "key_fifths", None)
        if kf is None:
            continue
        if prev_key is not None and kf != prev_key:
            context_evidence.append({
                "kind": "key_change",
                "evidence_type": "contextual",
                "measure_index": m.measure_index,
                "measure_numbers": [str(getattr(m, "measure_number", m.measure_index))],
                "from_key_fifths": prev_key,
                "to_key_fifths": kf,
            })
        prev_key = kf
    # Dynamics spans overlapping the context window.
    ctx_start_frac = ctx_start if isinstance(ctx_start, Fraction) else resolved_selection.start
    ctx_end_frac = ctx_end if isinstance(ctx_end, Fraction) else resolved_selection.end
    for d in getattr(score, "directions", []) or []:
        d_start = getattr(d, "start", None)
        d_end = getattr(d, "end", None)
        if d_start is None:
            continue
        try:
            ds = d_start if isinstance(d_start, Fraction) else Fraction(str(d_start))
            de = d_end if isinstance(d_end, Fraction) else (Fraction(str(d_end)) if d_end is not None else ds)
        except Exception:
            continue
        if not (ds < ctx_end_frac and de > ctx_start_frac):
            continue
        context_evidence.append({
            "kind": "dynamics_span",
            "evidence_type": "contextual",
            "direction_id": getattr(d, "direction_id", None),
            "direction_kind": getattr(d, "kind", None),
            "value": getattr(d, "value", None),
            "start": str(ds),
            "end": str(de),
            "measure_index": getattr(d, "measure_index", None),
        })
    # Texture/layer entries from objects overlapping the selection (temporal overlap).
    for obj in objects:
        cat = getattr(obj, "category", "") or obj.catalog_id
        if "texture" in str(cat).lower() or "layer" in str(cat).lower() or "accompaniment" in str(cat).lower():
            context_evidence.append({
                "kind": "texture_layer_entry",
                "evidence_type": "temporal_overlap",
                "occurrence_id": obj.occurrence_id,
                "catalog_id": obj.catalog_id,
                "measure_numbers": list(obj.measure_numbers),
            })

    # Priority reasons: inspectable criteria, not an opaque score.
    priority_reasons: list[dict[str, Any]] = []
    for ev in context_evidence:
        if ev.get("kind") == "key_change":
            priority_reasons.append({
                "criterion": "section_transition",
                "reason": "Key change at this measure.",
                "measure_numbers": ev.get("measure_numbers", []),
                "evidence": [f"key_change:{ev.get('measure_index')}"],
            })
        if ev.get("kind") == "dynamics_span" and ev.get("value") in {"crescendo", "diminuendo"}:
            priority_reasons.append({
                "criterion": "simultaneous_demands",
                "reason": f"{ev.get('value').capitalize()} across the phrase.",
                "measure_numbers": [],
                "evidence": [f"dynamics_span:{ev.get('direction_id')}"],
            })
    # New/recurring pattern or texture change: flag when distinct object categories
    # appear on adjacent measures within the selection.
    cats_by_measure: dict[str, set[str]] = {}
    for obj in objects:
        for mn in obj.measure_numbers:
            cats_by_measure.setdefault(str(mn), set()).add(str(obj.catalog_id))
    if len(cats_by_measure) >= 2:
        measures_sorted = sorted(cats_by_measure)
        for i in range(1, len(measures_sorted)):
            prev_cats = cats_by_measure[measures_sorted[i - 1]]
            cur_cats = cats_by_measure[measures_sorted[i]]
            if cur_cats and prev_cats and not (cur_cats <= prev_cats):
                priority_reasons.append({
                    "criterion": "new_or_recurring_pattern",
                    "reason": "New musical object category enters in this measure.",
                    "measure_numbers": [measures_sorted[i]],
                    "evidence": [f"object_category_change:{measures_sorted[i-1]}->{measures_sorted[i]}"],
                })

    direct_refs = tuple(
        eid for obj in objects for eid in (obj.constituent_event_ids or ())
    )
    temporal_refs = tuple(obj.occurrence_id for obj in objects)
    contextual_refs = tuple(
        f"{ev.get('kind')}:{ev.get('measure_index') or ev.get('direction_id') or i}"
        for i, ev in enumerate(context_evidence)
    )

    provenance = (
        "score_ir",
        "semantic_bundle",
        "assistant.analysis_adapter",
    )

    return AnalysisView(
        schema_version=ANALYSIS_VIEW_SCHEMA_VERSION,
        score_revision=rev.revision,
        analysis_run_id=run_id,
        analyzer_version=ANALYZER_VERSION,
        config_hash=config_hash,
        resolved_selection=resolved_selection,
        context_window_start=ctx_start,
        context_window_end=ctx_end,
        status=status_out,  # type: ignore
        diagnostics=tuple(diagnostics),
        supported_capabilities=tuple(supported),
        objects=tuple(objects),
        summary=summary,
        evidence_handles=tuple(o.occurrence_id for o in objects),
        graph_samples=tuple(graph_samples),
        hotspots=tuple(hotspots),
        context_evidence=tuple(context_evidence),
        provenance=provenance,
        priority_reasons=tuple(priority_reasons),
        direct_evidence_refs=direct_refs,
        temporal_overlap_refs=temporal_refs,
        contextual_evidence_refs=contextual_refs,
    )


# Phase 2 aliases for compatibility.
build_dashboard_analysis = build_dashboard_analysis
build_workspace_analysis = build_workspace_analysis
build_shared_dashboard_analysis = build_shared_dashboard_analysis
build_dashboard_payload = build_dashboard_payload
DashboardAnalysis = DashboardAnalysis
WorkspaceAnalysis = WorkspaceAnalysis
DashboardAnalysisPayload = DashboardAnalysisPayload
WorkspaceAnalysisPayload = WorkspaceAnalysisPayload
