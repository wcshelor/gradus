"""Reversible review series; these are not additional semantic detections.

A single bounded layer references existing occurrences. Scope and rhythm must
agree; repeated report references, overlapping alternatives and rests cannot
manufacture a series. Defaults are review heuristics, not musical phrase laws.
"""
from dataclasses import dataclass, replace, field
from fractions import Fraction
from hashlib import sha256


@dataclass(frozen=True)
class PresentationSeries:
    group_id: str
    label: str
    child_occurrence_ids: tuple[str, ...]
    primary_event_ids: tuple[str, ...]
    context_event_ids: tuple[str, ...]
    start_onset: Fraction
    end_onset: Fraction
    hand: str | None
    basis: str = 'same type, written stream and attack rhythm; bounded temporal proximity'
    group_kind: str = 'presentation_series'
    source_evidence: dict = field(default_factory=dict)


    def to_dict(self):
        from dataclasses import asdict
        record = asdict(self)
        record['start_onset'] = str(self.start_onset)
        record['end_onset'] = str(self.end_onset)
        record['type'] = self.group_kind
        record['caveats'] = ['grouping_not_proof_of_phrase'] + (['source_span_clipped_by_selection'] if self.source_evidence.get('clipped') else [])
        return record


def build_presentation_series(objects, events, *, max_span=Fraction(8), max_gap=Fraction(1, 2)):
    """Return disjoint series of distinct, nonoverlapping, comparable claims.

    A fixed total-span bound prevents transitive chain merging. Different pitches
    are allowed, but attack rhythm, duration and written stream must agree. This
    intentionally leaves uncertain/cross-voice groups as individual findings.
    """
    by_id = {event.event_id: event for event in events}
    unique = {obj.occurrence_id: obj for obj in objects}
    # Distinct detector claims with identical membership are not distinct
    # repetitions. Leave them inspectable rather than picking a winner here.
    memberships = {}
    for obj in unique.values():
        if obj.category in ('part', 'component') and obj.constituent_event_ids:
            membership = frozenset(obj.constituent_event_ids)
            memberships[membership] = memberships.get(membership, 0) + 1
    lanes = {}
    for obj in sorted(unique.values(), key=lambda o: (o.start_onset, o.occurrence_id)):
        if obj.category not in ('part', 'component') or obj.payload.get('alternative_to_occurrence_ids'):
            continue
        if obj.payload.get('grouping_parent_occurrence_ids') or obj.separation_ambiguity:
            continue
        if memberships.get(frozenset(obj.constituent_event_ids), 0) > 1:
            continue
        notes = [by_id[eid] for eid in obj.constituent_event_ids if eid in by_id]
        if not notes or len(notes) != len(obj.constituent_event_ids) or any(e.is_rest for e in notes):
            continue
        scope = {(e.hand, e.staff, e.voice) for e in notes}
        if len(scope) != 1 or obj.end_onset <= obj.start_onset:
            continue
        attacks = sorted({e.onset-obj.start_onset for e in notes})
        rhythm = (tuple(attacks), tuple(sorted({(e.onset-obj.start_onset, e.duration) for e in notes})))
        key = (obj.object_id, next(iter(scope)), obj.end_onset-obj.start_onset, rhythm,
               obj.payload.get("melodic_role") or obj.payload.get("role"))
        lanes.setdefault(key, []).append(obj)
    result = []
    def emit(run):
        if len(run) < 2:
            return
        ids = tuple(o.occurrence_id for o in run)
        primary = set(eid for o in run for eid in o.constituent_event_ids)
        context = set(eid for o in run for eid in o.context_event_ids)-primary
        ordered = lambda ids: tuple(sorted(ids, key=lambda eid: (by_id[eid].onset, eid)))
        identity = 'series:' + sha256('\0'.join(ids).encode()).hexdigest()[:16]
        result.append(PresentationSeries(identity, f'Series of {run[0].label.lower()} — {len(run)} occurrences',
            ids, ordered(primary), ordered(context), run[0].start_onset,
            max(o.end_onset for o in run), run[0].hand))
    for (_, scope, _, _, _), candidates in lanes.items():
        run = []
        for obj in candidates:
            if run:
                previous = run[-1]
                gap = obj.start_onset-previous.end_onset
                interruption = any(e.is_rest and (e.hand, e.staff, e.voice) == scope
                                   and e.onset < obj.start_onset and e.end > previous.end_onset for e in events)
                # An independently detected different figure occupying the gap is
                # a boundary, not permission to leap across unrelated material.
                interruption |= any(other.occurrence_id not in {o.occurrence_id for o in candidates}
                    and other.category == 'part' and previous.end_onset <= other.start_onset < obj.start_onset
                    and any(eid in by_id and (by_id[eid].hand, by_id[eid].staff, by_id[eid].voice) == scope
                            for eid in other.constituent_event_ids) for other in unique.values())
                if gap < 0 or gap > max_gap or obj.end_onset-run[0].start_onset > max_span or interruption:
                    emit(run)
                    run = []
            run.append(obj)
        emit(run)
    return sorted(result, key=lambda group: (group.start_onset, group.group_id))


def build_review_groups(objects, events, passages=()):
    """Combine source parents, local child occurrences and bounded beam series."""
    by_event = {e.event_id: e for e in events}
    source = []
    seen = {}
    for passage in sorted(passages, key=lambda p: (p.grouping_basis != 'source_beam', p.passage_id)):
        if not passage.grouping_basis:
            continue
        membership = frozenset(passage.primary_event_ids)
        if membership in seen:
            continue
        seen[membership] = passage.passage_id
        source.append(PresentationSeries(passage.passage_id, passage.label,
            passage.source_occurrence_ids, passage.primary_event_ids, passage.context_event_ids,
            passage.start_onset, passage.end_onset, passage.hand,
            passage.grouping_basis, 'source_group',
            {**passage.grouping_evidence, 'practice_unit_ids': list(passage.practice_unit_ids)}))
    # Comparable source beams can themselves be the children of a short series.
    beams = {}
    for group in source:
        if group.basis != 'source_beam' or group.source_evidence.get('clipped'):
            continue
        notes = [by_event[eid] for eid in group.primary_event_ids]
        rhythm = tuple(sorted({(e.onset-group.start_onset, e.duration) for e in notes}))
        key = (group.source_evidence.get('voice'),
               tuple(e.staff for e in sorted(notes, key=lambda e: (e.onset, e.event_id))),
               group.end_onset-group.start_onset, rhythm)
        beams.setdefault(key, []).append(group)
    for candidates in beams.values():
        run = []
        def emit():
            if len(run) < 2:
                return
            ids = tuple(g.group_id for g in run)
            primary = tuple(dict.fromkeys(eid for g in run for eid in g.primary_event_ids))
            source.append(PresentationSeries('beam-series:'+sha256('|'.join(ids).encode()).hexdigest()[:16],
                f'Series of beamed figures — {len(run)} occurrences', ids, primary, (),
                run[0].start_onset, run[-1].end_onset, run[0].hand,
                'same written voice and beam rhythm; bounded repetition', 'presentation_series'))
        for group in sorted(candidates, key=lambda g: (g.start_onset, g.group_id)):
            interruption = bool(run) and any(e.is_rest and e.voice == group.source_evidence.get('voice')
                and e.onset < group.start_onset and e.end > run[-1].end_onset
                and e.staff in {by_event[eid].staff for eid in group.primary_event_ids} for e in events)
            if run and (interruption or group.start_onset < run[-1].end_onset
                        or group.start_onset-run[-1].end_onset > Fraction(1, 2)
                        or group.end_onset-run[0].start_onset > 8):
                emit()
                run = []
            run.append(group)
        emit()
    # Explicit subset containment supplies the hierarchy. No temporal envelope
    # or common label can claim unrelated notes as child membership.
    rebuilt = []
    for parent in source:
        primary = set(parent.primary_event_ids)
        def contains(outer, inner):
            a, b = set(outer.primary_event_ids), set(inner.primary_event_ids)
            return b < a or (b == a and outer.basis in ('source_slur', 'source_phrase')
                             and inner.group_id.startswith('beam-series:'))
        smaller = [g for g in source if g.group_id != parent.group_id and contains(parent, g)]
        immediate = [g for g in smaller if not any(mid.group_id != g.group_id and contains(mid, g) for mid in smaller)]
        covered = {eid for g in immediate for eid in g.primary_event_ids}
        children = [g.group_id for g in sorted(immediate, key=lambda g: (g.start_onset, g.group_id))]
        children += [o.occurrence_id for o in objects if o.category in ('part', 'component')
                     and o.constituent_event_ids and set(o.constituent_event_ids) <= primary
                     and not set(o.constituent_event_ids) <= covered]
        rebuilt.append(replace(parent, child_occurrence_ids=tuple(dict.fromkeys(children))))
    contained = {oid for g in rebuilt for oid in g.child_occurrence_ids}
    individual = [o for o in objects if o.occurrence_id not in contained]
    return [*rebuilt, *build_presentation_series(individual, events)]


def root_review_groups(groups):
    nested = {oid for group in groups for oid in group.child_occurrence_ids}
    return [group for group in groups if group.group_id not in nested]


def presentation_notation_bundle(bundle, groups):
    """Ephemeral union selections for the existing notation exporter only.

    Never write these adapters into semantic bundle JSON or run detection on
    them. Their IDs are presentation IDs and their notes are exact child unions.
    """
    by_id = {obj.occurrence_id: obj for obj in bundle.musical_objects}
    adapters = []
    for group in groups:
        from gradus.score_understanding.models import MusicalObject
        notes = [e for e in bundle.events if e.event_id in group.primary_event_ids]
        first = next((by_id[oid] for oid in group.child_occurrence_ids if oid in by_id), None)
        if first is None:
            first = MusicalObject('melodic_line', group.group_id, 'melodic_line', group.label,
                group.hand, group.start_onset, group.end_onset,
                min(e.measure_index for e in notes), max(e.measure_index for e in notes),
                tuple(dict.fromkeys(e.measure_number for e in notes)), group.primary_event_ids, (), (), .8)
        children = [by_id[oid] for oid in group.child_occurrence_ids if oid in by_id] or [first]
        adapters.append(replace(first, occurrence_id=group.group_id, label=group.label, hand=group.hand,
            start_onset=group.start_onset, end_onset=group.end_onset,
            measure_start=min((o.measure_start for o in children if o.measure_start is not None), default=None),
            measure_end=max((o.measure_end for o in children if o.measure_end is not None), default=None),
            measure_numbers=tuple(dict.fromkeys(m for o in children for m in o.measure_numbers)),
            constituent_event_ids=group.primary_event_ids, context_event_ids=group.context_event_ids,
            evidence_event_ids=group.primary_event_ids+group.context_event_ids,
            payload={'presentation_only': True, 'child_occurrence_ids': group.child_occurrence_ids}))
    return replace(bundle, musical_objects=(*bundle.musical_objects, *adapters))
