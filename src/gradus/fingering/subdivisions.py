"""Fingering-informed practice subdivisions (Phase F5)."""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from gradus.fingering.analysis import FingeringAnalysisResult
from gradus.score_understanding.models import PracticeUnit, SemanticBundle


@dataclass
class TransitionAnchor:
    anchor_id: str
    candidate_id: str
    kind: str
    parent_occurrence_id: str | None
    event_ids: tuple[str, ...]
    note_ids: tuple[str, ...]
    confidence: float
    reason: str
    fingering_provenance: str = "learner"


@dataclass
class SubdivisionState:
    """In-memory review state; persistent storage is intentionally not implied."""

    accepted: list[str] = field(default_factory=list)
    dismissed: list[str] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)


def _event_map(bundle: SemanticBundle):
    return {event.event_id: event for event in bundle.events}


def _ordered_event_ids(bundle: SemanticBundle) -> list[str]:
    events = sorted(bundle.events, key=lambda e: (e.onset, e.pitch_midi or 0, e.event_id))
    return [e.event_id for e in events]


def _object_event_ids(obj) -> set[str]:
    # Subdivision membership is bounded by parent constituents. Supporting
    # evidence/context may justify an anchor, but is not practice membership.
    return set(obj.constituent_event_ids)


def _parent_for_events(bundle: SemanticBundle, event_ids: list[str]) -> str | None:
    event_set = set(event_ids)
    if not event_set:
        return None
    ranked = []
    for obj in bundle.musical_objects:
        members = _object_event_ids(obj)
        overlap = len(members & event_set)
        if overlap:
            # Prefer the occurrence covering the most anchor evidence, then
            # the more specific constituent set, then stable occurrence ID.
            ranked.append((overlap, -len(members), obj.occurrence_id))
    return max(ranked)[2] if ranked else None


def detect_transition_anchors(bundle: SemanticBundle, analysis: FingeringAnalysisResult) -> list[TransitionAnchor]:
    anchors: list[TransitionAnchor] = []
    for candidate in analysis.candidates:
        if candidate.kind not in ("reposition_candidate", "thumb_pass_candidate", "hand_register_crossover_candidate"):
            continue
        parent = _parent_for_events(bundle, candidate.event_ids)
        anchors.append(TransitionAnchor(
            anchor_id=f"anchor:{candidate.candidate_id}",
            candidate_id=candidate.candidate_id,
            kind=candidate.kind,
            parent_occurrence_id=parent,
            event_ids=tuple(candidate.event_ids),
            note_ids=tuple(candidate.note_ids),
            confidence=candidate.confidence,
            reason=candidate.reason,
            fingering_provenance="learner",
        ))
    return anchors


def _window_events(ordered: list[str], anchor_event_ids: list[str], lead_in: int, landing: int,
                   allowed_event_ids: set[str] | None = None) -> list[str]:
    ordered = [eid for eid in ordered if allowed_event_ids is None or eid in allowed_event_ids]
    indices = [ordered.index(eid) for eid in anchor_event_ids if eid in ordered]
    if not indices:
        return []
    lo = max(0, min(indices) - max(0, lead_in))
    hi = min(len(ordered), max(indices) + 1 + max(0, landing))
    return ordered[lo:hi]


def group_anchors(anchors: list[TransitionAnchor], *, event_order: list[str] | None = None,
                  max_gap_events: int = 3, max_group_size: int = 4) -> list[list[TransitionAnchor]]:
    """Group anchors only when their event spans are near and group is bounded."""
    if not anchors:
        return []
    positions = {event_id: i for i, event_id in enumerate(event_order or [])}

    def span(anchor: TransitionAnchor) -> tuple[int, int]:
        indices = [positions[eid] for eid in anchor.event_ids if eid in positions]
        if indices:
            return min(indices), max(indices)
        # Unknown events are isolated and ordered deterministically.
        return (10**12, 10**12)

    ordered = sorted(anchors, key=lambda a: (span(a), a.anchor_id))
    groups: list[list[TransitionAnchor]] = []
    current: list[TransitionAnchor] = []
    current_end = -1
    for anchor in ordered:
        start, end = span(anchor)
        gap = start - current_end - 1
        if current and (len(current) >= max(1, max_group_size) or gap > max_gap_events):
            groups.append(current)
            current = []
        current.append(anchor)
        current_end = max(current_end, end)
    if current:
        groups.append(current)
    return groups


def generate_fingering_subunits(bundle: SemanticBundle, anchors: list[TransitionAnchor], *,
                                 lead_in: int = 2, landing: int = 2,
                                 confidence_threshold: float = 0.0) -> list[PracticeUnit]:
    ordered = _ordered_event_ids(bundle)
    evmap = _event_map(bundle)
    objects = {obj.occurrence_id: obj for obj in bundle.musical_objects}
    by_parent: dict[str | None, list[TransitionAnchor]] = {}
    for anchor in anchors:
        by_parent.setdefault(anchor.parent_occurrence_id, []).append(anchor)

    units: list[PracticeUnit] = []
    counter = 0
    for parent, parent_anchors in by_parent.items():
        # Unknown parents cannot safely produce a parent-linked subdivision.
        obj = objects.get(parent) if parent is not None else None
        if obj is None:
            continue
        allowed = _object_event_ids(obj)
        for group in group_anchors(parent_anchors, event_order=ordered):
            anchor_events = list(dict.fromkeys(eid for a in group for eid in a.event_ids if eid in allowed))
            primary = _window_events(ordered, anchor_events, lead_in, landing, allowed)
            if not primary:
                continue
            confidence = sum(a.confidence for a in group) / len(group)
            if confidence < confidence_threshold:
                continue
            start_onset = min(evmap[eid].onset for eid in primary)
            end_onset = max(evmap[eid].onset + evmap[eid].duration for eid in primary)
            counter += 1
            kinds = ",".join(sorted({a.kind for a in group}))
            reason = "; ".join(a.reason for a in group)
            units.append(PracticeUnit(
                unit_id=f"pu:fingering:{parent}:{counter:04d}",
                label=f"Fingering subdivision ({kinds})",
                primary_event_ids=tuple(primary),
                context_event_ids=tuple(anchor_events),
                source_object_ids=(obj.object_id,),
                source_occurrence_ids=(parent,),
                start_onset=start_onset,
                end_onset=end_onset,
                hand=None,
                confidence=confidence,
                caveats=("fingering-informed heuristic subdivision",),
                kind="selection",
                boundary_reason=f"fingering transition: {reason}",
            ))
    return units


def manual_adjust_unit(unit: PracticeUnit, new_primary_event_ids: tuple[str, ...],
                       bundle: SemanticBundle, reason: str = "manual adjustment") -> PracticeUnit:
    """Return a validated manual revision bounded to the source parent occurrence."""
    if not new_primary_event_ids:
        raise ValueError("manual subdivision must include at least one event")
    evmap = _event_map(bundle)
    unknown = set(new_primary_event_ids) - evmap.keys()
    if unknown:
        raise ValueError(f"unknown event IDs: {', '.join(sorted(unknown))}")
    if len(set(new_primary_event_ids)) != len(new_primary_event_ids):
        raise ValueError("manual subdivision event IDs must be unique")
    occurrence_ids = set(unit.source_occurrence_ids)
    objects = {obj.occurrence_id: obj for obj in bundle.musical_objects}
    if len(occurrence_ids) != 1 or next(iter(occurrence_ids)) not in objects:
        raise ValueError("manual subdivision requires exactly one valid parent occurrence")
    parent = objects[next(iter(occurrence_ids))]
    allowed = _object_event_ids(parent)
    if not set(new_primary_event_ids) <= allowed:
        raise ValueError("manual subdivision events must remain within parent constituents")
    ordered = _ordered_event_ids(bundle)
    if list(new_primary_event_ids) != [eid for eid in ordered if eid in set(new_primary_event_ids)]:
        raise ValueError("manual subdivision events must follow score event order")
    start_onset = min(evmap[eid].onset for eid in new_primary_event_ids)
    end_onset = max(evmap[eid].onset + evmap[eid].duration for eid in new_primary_event_ids)
    return PracticeUnit(
        unit_id=unit.unit_id + ":manual",
        label=unit.label + " (manual)",
        primary_event_ids=new_primary_event_ids,
        context_event_ids=unit.context_event_ids,
        source_object_ids=unit.source_object_ids,
        source_occurrence_ids=unit.source_occurrence_ids,
        start_onset=start_onset,
        end_onset=end_onset,
        hand=unit.hand,
        confidence=unit.confidence,
        caveats=unit.caveats + ("manual adjustment",),
        kind="selection",
        boundary_reason=reason,
    )
