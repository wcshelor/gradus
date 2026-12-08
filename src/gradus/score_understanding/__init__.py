"""Semantic score-tokenization layer (native adapter, no external dep).

Architecture:
 MusicXML/MXL -> ScoreIR -> normalized event table -> derived tokens -> gestures
                  -> musical objects (+ components) -> passages + practice units
                  -> local inspection / explanation
 Legacy PracticeChunk builder retired; passages/units are now native.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from fractions import Fraction

from gradus.normalize.schema import ScoreIR

# Fixed sub-windows of the score-understanding stage, expressed as fractions of
# that stage's own work. They follow the real number of sub-steps (detectors,
# builders, passes), not elapsed time: a callback only fires when a named
# sub-step has actually finished.
SUB_STAGE_WINDOWS: dict[str, tuple[float, float]] = {
    "events": (0.00, 0.02),
    "tokens": (0.02, 0.25),
    "gestures": (0.25, 0.40),
    "objects": (0.40, 0.85),
    "marking_spans": (0.85, 0.86),
    "components": (0.86, 0.94),
    "micro_moments": (0.94, 0.95),
    "practice_structure": (0.95, 0.99),
    "evidence_validation": (0.99, 1.00),
}

from .derived_tokens import derive_all
from .event_table import build_event_table, event_table_to_dataframe, event_table_to_dicts
from .gestures import build_gestures
from .models import (
    CATALOG_OBJECT_IDS,
    CHUNK_KINDS,
    CHUNK_LABELS,
    MicroMoment,
    OBJECT_CATALOG,
    OBJECT_DIMENSIONS,
    OBJECT_LABELS,
    ObjectComponent,
    DerivedToken,
    Gesture,
    MusicalObject,
    PracticeChunk,  # deprecated legacy — migration only
    PracticeUnit,
    MusicalPassage,
    ScoreEvent,
    SemanticBundle,
)

from .practice_units import build_practice_structure

try:
    from .musical_objects import build_musical_objects  # noqa: F401
except Exception:  # pragma: no cover
    build_musical_objects = None  # type: ignore[assignment]

try:
    from .narration import MusicalObservation, build_musical_observations  # noqa: F401
except Exception:  # pragma: no cover - narration optional at import time
    MusicalObservation = None  # type: ignore[assignment]
    build_musical_observations = None  # type: ignore[assignment]

try:
    from .local_inspection import (  # noqa: F401
        BroadObjectCard,
        EvidenceSummary,
        InstructionUnit,
        LocalInspection,
        LocalObjectCard,
        build_local_inspection,
        render_markdown as render_local_inspection_markdown,
    )
except Exception:  # pragma: no cover
    LocalInspection = None  # type: ignore[assignment]
    InstructionUnit = None  # type: ignore[assignment]
    LocalObjectCard = None  # type: ignore[assignment]
    BroadObjectCard = None  # type: ignore[assignment]
    EvidenceSummary = None  # type: ignore[assignment]
    build_local_inspection = None  # type: ignore[assignment]
    render_local_inspection_markdown = None  # type: ignore[assignment]

__all__ = [
    "ScoreEvent",
    "DerivedToken",
    "Gesture",
    "SemanticBundle",
    "MusicalObject",
    "ObjectComponent",
    "MicroMoment",
    "PracticeChunk",
    "PracticeUnit",
    "MusicalPassage",
    "build_practice_structure",
    "CATALOG_OBJECT_IDS",
    "CHUNK_KINDS",
    "CHUNK_LABELS",
    "OBJECT_LABELS",
    "OBJECT_DIMENSIONS",
    "OBJECT_CATALOG",
    "MusicalObservation",
    "LocalInspection",
    "InstructionUnit",
    "LocalObjectCard",
    "BroadObjectCard",
    "EvidenceSummary",
    "build_event_table",
    "event_table_to_dicts",
    "event_table_to_dataframe",
    "derive_all",
    "build_gestures",
    "build_musical_objects",
    "build_semantic_bundle",
    "explain_with_semantic_tokens",
    "build_musical_observations",
    "build_local_inspection",
    "render_local_inspection_markdown",
]


def build_semantic_bundle(
    score: ScoreIR,
    *,
    include_rests: bool = True,
    stage_timings: dict[str, float] | None = None,
    stage_callback: Callable[[str, float], None] | None = None,
) -> SemanticBundle:
    """Build full semantic bundle, optionally recording nested stage timings.

    When ``stage_timings`` is provided (mutable dict), wall-clock timings for
    each pipeline stage are recorded. Stages are nested within the total
    extraction time and must not be summed twice. Default (None) preserves
    existing behavior with no overhead.

    ``stage_callback`` optionally receives (label, fraction) whenever a real
    sub-step finishes; ``fraction`` is within this stage and stays between 0
    and 1. It is never called by a timer, and costs nothing when omitted.
    """
    import time as _time

    def _stage(name: str, start: float) -> None:
        if stage_timings is not None:
            stage_timings[name] = _time.monotonic() - start

    def _report(name: str, label: str, fraction: float = 1.0) -> None:
        if stage_callback is None:
            return
        floor, ceiling = SUB_STAGE_WINDOWS[name]
        stage_callback(label, floor + (ceiling - floor) * min(1.0, max(0.0, fraction)))

    t0 = _time.monotonic() if stage_timings is not None else 0.0
    t = _time.monotonic() if stage_timings is not None else 0.0
    events = build_event_table(score, include_rests=include_rests)
    _stage("events", t)
    _report("events", "Reading score events")
    t = _time.monotonic() if stage_timings is not None else 0.0
    tokens = derive_all(
        events,
        stage_callback=lambda label, fraction: _report("tokens", label, fraction),
    )
    _stage("tokens", t)
    t = _time.monotonic() if stage_timings is not None else 0.0
    gestures = build_gestures(
        events,
        tokens,
        stage_callback=lambda label, fraction: _report("gestures", label, fraction),
    )
    _stage("gestures", t)
    diagnostics: tuple[str, ...] = ()
    t = _time.monotonic() if stage_timings is not None else 0.0
    try:
        from .musical_objects import build_musical_objects as _build_objs

        musical_objects = _build_objs(
            events,
            tokens,
            gestures,
            score,
            stage_callback=lambda label, fraction: _report("objects", label, fraction),
        )
    except Exception as exc:
        musical_objects = []
        diagnostics = (f"musical_objects_error: {type(exc).__name__}: {exc}",)
    _stage("objects", t)
    t = _time.monotonic() if stage_timings is not None else 0.0
    from .marking_spans import build_marking_spans
    _, marking_diagnostics = build_marking_spans(events, score)
    diagnostics += marking_diagnostics
    _stage("marking_spans", t)
    _report("marking_spans", "Mapping notation markings")
    score_id = str(score.source_path) if score.source_path is not None else score.title
    bundle = SemanticBundle(
        events=tuple(events),
        derived_tokens=tuple(tokens),
        gestures=tuple(gestures),
        musical_objects=tuple(musical_objects),
        score_id=score_id,
        diagnostics=diagnostics,
    )
    # Build object components and micro-moments (additive, backward-compatible)
    t = _time.monotonic() if stage_timings is not None else 0.0
    try:
        from .object_components import build_micro_moments, build_object_components

        object_components = build_object_components(bundle)
        _stage("components", t)
        _report("components", "Building object components")
        t2 = _time.monotonic() if stage_timings is not None else 0.0
        micro_moments = build_micro_moments(bundle, object_components)
        _stage("micro_moments", t2)
        _report("micro_moments", "Building micro-moments")
        # recreate bundle with new layers — occurrence-aware
        bundle = SemanticBundle(
            events=bundle.events,
            derived_tokens=bundle.derived_tokens,
            gestures=bundle.gestures,
            musical_objects=bundle.musical_objects,
            object_components=object_components,
            micro_moments=micro_moments,
            score_id=bundle.score_id,
            diagnostics=bundle.diagnostics,
        )
    except Exception as exc:
        _stage("components", t)
        _report("components", "Building object components")
        # conservative: keep bundle without components but add diagnostic
        bundle = SemanticBundle(
            events=bundle.events,
            derived_tokens=bundle.derived_tokens,
            gestures=bundle.gestures,
            musical_objects=bundle.musical_objects,
            score_id=bundle.score_id,
            diagnostics=bundle.diagnostics + (f"object_components_error: {type(exc).__name__}: {exc}",),
        )
    # Build passages and practice units directly from occurrences and events
    # Legacy PracticeChunk builder is retired; fresh analysis never manufactures chunks.
    t = _time.monotonic() if stage_timings is not None else 0.0
    try:
        passages, units = build_practice_structure(bundle)
        from .source_groups import build_source_groups
        source_passages, source_units = build_source_groups(bundle, score)
        units = (*units, *source_units)
        source_passages = tuple(replace(p, practice_unit_ids=tuple(
            u.unit_id for u in units if set(u.primary_event_ids) <= set(p.primary_event_ids)))
            for p in source_passages)
        passages = (*passages, *source_passages)
    except Exception as exc:
        passages, units = (), ()
        bundle = replace(bundle, diagnostics=bundle.diagnostics + (f"practice_structure_error: {type(exc).__name__}: {exc}",))
    _stage("practice_structure", t)
    _report("practice_structure", "Grouping passages and practice units")
    # No legacy practice_chunks manufactured; retain empty tuple for historical payload compatibility
    bundle = replace(bundle, musical_passages=passages, practice_units=units, practice_chunks=())
    # Optional validation diagnostics (non-blocking)
    t = _time.monotonic() if stage_timings is not None else 0.0
    try:
        issues = bundle.validate_evidence_resolves()
        if issues:
            bundle = replace(bundle, diagnostics=bundle.diagnostics + tuple(f"evidence_validation: {i}" for i in issues[:3]))
    except Exception:
        pass
    _stage("evidence_validation", t)
    _report("evidence_validation", "Validating evidence links")
    if stage_timings is not None:
        stage_timings["_total_stages"] = _time.monotonic() - t0
    return bundle


def explain_with_semantic_tokens(bundle: SemanticBundle) -> list[str]:
    """Plain-language explanations grounded in concrete evidence."""
    explanations: list[str] = []
    for g in bundle.gestures:
        meas = "-".join(g.measure_numbers) if g.measure_numbers else f"{g.measure_start}-{g.measure_end}"
        hand = g.hand or "both"
        if g.kind == "bass_to_chord":
            explanations.append(f"Bass-to-chord motion ({hand}, measures {meas}) spans {g.payload.get('movement')} semitones into {g.payload.get('chord_shape')}.")
        elif g.kind == "melody_with_accompaniment":
            explanations.append(f"Melody with accompaniment ({meas}): right-hand melodic motion over aligned left-hand support.")
        elif g.kind == "block_chord_landing":
            explanations.append(f"Block-chord landing ({hand}, {meas}) {g.payload.get('note_count')} notes spanning {g.payload.get('span_semitones')} semitones.")
        elif g.kind == "arpeggio":
            explanations.append(f"Arpeggio/broken chord ({hand}, {meas}) {g.payload.get('type')} pattern {g.payload.get('interval_pattern')}.")
        elif g.kind == "scalar_run":
            explanations.append(f"Scalar run {g.payload.get('direction')} ({hand}, {meas}) {g.payload.get('steps')} notes.")
        elif g.kind == "repeated_note_figure":
            explanations.append(f"Repeated-note figure pitch {g.payload.get('pitch')} ({hand}, {meas}) repeated {g.payload.get('repeat_count')} times.")
        elif g.kind == "cadence_like_arrival":
            explanations.append(f"Cadence-like arrival ({hand}, {meas}) wide span {g.payload.get('span_semitones')} semitones.")
        elif g.kind == "accompaniment_pattern":
            explanations.append(f"Accompaniment pattern ({hand}, {meas}) intervals {g.payload.get('pattern_intervals')}.")
        else:
            explanations.append(f"{g.kind} ({meas})")
    # Also summarize derived tokens if no gestures
    if not explanations:
        for t in bundle.derived_tokens[:5]:
            meas = "-".join(t.measure_numbers) if t.measure_numbers else str(t.measure_start)
            explanations.append(f"{t.kind} ({t.hand or 'both'}, {meas}) evidence {len(t.evidence_event_ids)} events.")
    return explanations
