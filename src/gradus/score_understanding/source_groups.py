"""Source-backed parent passages and selections, distinct from local patterns.

Full written context establishes the marking identity; only selected event IDs
become members. A clipped window retains the source span without inventing
out-of-window attacks, voice associations or phrase interpretations.
"""
from collections import defaultdict
from hashlib import sha256
from types import SimpleNamespace

from .marking_spans import build_marking_spans
from .models import MusicalPassage, PracticeUnit


def build_source_groups(bundle, score):
    written = list(score.grouping_written_notes or score.written_notes)
    if not written:
        return (), ()
    # Pair endpoints against the full written source. The resulting identities
    # are source identities, not fictitious members of the selected bundle.
    identities = [SimpleNamespace(event_id=n.note_id, source_note_ids=(n.note_id,)) for n in written]
    spans, _ = build_marking_spans(identities, SimpleNamespace(written_notes=written))
    candidates = []
    for span in spans:
        members = [n for n in written if n.staff == span.staff and n.voice == span.voice
                   and span.start <= n.onset <= span.stop]
        if len({n.onset for n in members}) < 4 and span.kind != 'phrase':
            continue  # Short articulation arcs do not become phrase-level parents.
        candidates.append((span.kind, members, str(span.staff)+':'+str(span.voice),
                           span.start_source_id, span.stop_source_id))
    # Primary beams connect rhythmic figures, including hidden shared attacks,
    # octave departures and cross-staff continuations of the same written voice.
    active = {}
    for note in sorted(written, key=lambda n: n.xml_order or 0):
        state = dict(note.beams).get('1')
        key = note.voice
        if state == 'begin':
            active[key] = [note]
        elif state in ('continue', 'end') and key in active:
            active[key].append(note)
            if state == 'end':
                members = active.pop(key)
                if len({n.onset for n in members}) >= 4:
                    candidates.append(('beam', members, 'voice:'+str(key), members[0].note_id, members[-1].note_id))
        elif key in active and not note.is_chord_continuation:
            active.pop(key)  # Unsupported/missing beam continuity stays unresolved.
    passages, units = [], []
    for kind, members, scope, first, last in candidates:
        sources = {n.note_id for n in members}
        selected = sorted([e for e in bundle.events if not e.is_rest and sources.intersection(e.source_note_ids)],
                          key=lambda e: (e.onset, e.event_id))
        if len({e.onset for e in selected}) < 2:
            continue
        primary = tuple(e.event_id for e in selected)
        full_start, full_end = min(n.onset for n in members), max(n.onset+n.duration for n in members)
        visible_sources = {sid for e in selected for sid in e.source_note_ids}
        clipped = not sources <= visible_sources
        identity = 'source:' + sha256(f'{kind}|{scope}|{first}|{last}'.encode()).hexdigest()[:16]
        exact_children = [o for o in bundle.musical_objects if o.category in ('part', 'component')
                          and o.constituent_event_ids and set(o.constituent_event_ids) <= set(primary)]
        overlapping = [o.occurrence_id for o in bundle.musical_objects
                       if set(o.constituent_event_ids) & set(primary) and o not in exact_children]
        label = {'slur': 'Source-marked slur group', 'phrase': 'Source-marked phrase group',
                 'beam': 'Beamed musical figure'}[kind] + (' (clipped)' if clipped else '')
        evidence = {'source_span_id': identity, 'kind': kind, 'scope': scope,
                    'source_start_onset': str(full_start), 'source_end_onset': str(full_end),
                    'source_start_id': first, 'source_stop_id': last,
                    'source_note_ids': [n.note_id for n in members],
                    'clipped': clipped, 'overlapping_occurrence_ids': overlapping,
                    'voice': members[0].voice}
        caveats = ('source_marking_not_proof_of_phrase',) if kind == 'slur' else ()
        if clipped:
            caveats += ('source_span_clipped_by_selection',)
        hands = {e.hand for e in selected}
        hand = next(iter(hands)) if len(hands) == 1 else None
        unit_id = 'pu:'+identity
        units.append(PracticeUnit(unit_id, label, primary, (),
            tuple(dict.fromkeys(o.object_id for o in exact_children)),
            tuple(o.occurrence_id for o in exact_children), min(e.onset for e in selected),
            max(e.end for e in selected), hand, .8, caveats, kind='source_'+kind,
            boundary_reason='source_'+kind))
        passages.append(MusicalPassage(identity, label, primary, (),
            tuple(dict.fromkeys(o.object_id for o in exact_children)),
            tuple(o.occurrence_id for o in exact_children), (unit_id,),
            min(e.onset for e in selected), max(e.end for e in selected), hand, .8, caveats,
            grouping_basis='source_'+kind, grouping_evidence=evidence))
    return tuple(passages), tuple(units)
