"""Reconcile local patterns, musical parts and roles without changing score facts.

Policies are conservative heuristics. They retain compatible lines and explicitly
link local cells to scoped marked groups rather than treating every match as a
complete part. No rendering, advice, or source-voice rewriting belongs here.
"""
from collections import defaultdict
from dataclasses import replace
from fractions import Fraction


MELODIC_IDS = {'melodic_line', 'stepwise_melody', 'intervallic_melody',
               'repeated_note_melody', 'octave_doubled_melody'}
ARPEGGIO_IDS = {'broken_chord_accompaniment', 'arpeggiated_accompaniment'}


def local_broken_chord_evidence(event_ids, events):
    """Require an unambiguous local note sequence outlining a triad or seventh.

    This is pitch collection evidence, not a claim about key, fingering or role.
    """
    by_id = {event.event_id: event for event in events}
    notes = [by_id[eid] for eid in event_ids if eid in by_id]
    if len(notes) != len(event_ids) or len(notes) < 4:
        return None
    if any(note.is_rest or note.pitch_midi is None for note in notes):
        return None
    notes.sort(key=lambda note: (note.onset, note.event_id))
    if len({note.onset for note in notes}) != len(notes):
        return None
    pitches = [note.pitch_midi for note in notes]
    classes = {pitch % 12 for pitch in pitches}
    if len(classes) not in (3, 4):
        return None
    triads = ((0, 4, 7), (0, 3, 7), (0, 3, 6), (0, 4, 8))
    sevenths = ((0, 4, 7, 11), (0, 4, 7, 10), (0, 3, 7, 10),
                (0, 3, 7, 11), (0, 3, 6, 10), (0, 3, 6, 9))
    matches = [(root, quality) for root in range(12)
               for quality in (triads if len(classes) == 3 else sevenths)
               if {(root + interval) % 12 for interval in quality} == classes]
    if not matches:
        return None
    directions = [b - a for a, b in zip(pitches, pitches[1:])]
    if not (all(iv > 0 for iv in directions) or all(iv < 0 for iv in directions)
            or len(classes) < len(pitches)):
        return None
    root, quality = matches[0]
    return {'chord_root_pc': root, 'chord_intervals': quality,
            'chord_member_pitch_classes': tuple(sorted(classes)),
            'harmonic_evidence': 'exact_local_triad_or_seventh_collection'}


def distinct_pedal_candidates(events):
    """Require a distinct sustained/reiterated stream and concurrent variation.

    Incidental tones in block chords and an unrelated change outside the span
    are insufficient. No hand, clef or absolute-register requirement is imposed.
    """
    streams = defaultdict(list)
    for event in events:
        if not event.is_rest and event.pitch_midi is not None and not event.is_grace:
            streams[(event.hand, event.staff, event.voice)].append(event)
    for key, stream in streams.items():
        pitches = defaultdict(list)
        for event in stream:
            pitches[event.pitch_midi].append(event)
        for pitch, matching in sorted(pitches.items()):
            matching.sort(key=lambda e: (e.onset, e.event_id))
            runs = []
            run = []
            for event in matching:
                if run and event.onset-max(e.end for e in run) > 1:
                    runs.append(run)
                    run = []
                run.append(event)
            if run:
                runs.append(run)
            for members in runs:
                start, end = members[0].onset, max(e.end for e in members)
                duration = end-start
                if duration < 2 or (len({e.onset for e in members}) < 3 and max(e.duration for e in members) < 2):
                    continue
                if sum((e.duration for e in members), Fraction(0)) < duration*Fraction(4, 5):
                    continue
                # Other pitches in the same declared stream make this an
                # ambiguous common tone, not a distinct accompaniment voice.
                if any(e.pitch_midi != pitch and e.onset < end and e.end > start for e in stream):
                    continue
                support = [e for e in events if not e.is_rest and e.pitch_midi is not None
                           and e.pitch_midi != pitch and start <= e.onset < end
                           and (e.hand, e.staff, e.voice) != key]
                groups = defaultdict(set)
                for event in support:
                    groups[event.onset].add(event.pitch_midi)
                if len(groups) < 3 or len({tuple(sorted(g)) for g in groups.values()}) < 2:
                    continue
                yield members, support, {'pedal_pitch': pitch, 'occurrences': len(members),
                                         'duration_quarters': str(duration), 'stream_staff': key[1],
                                         'stream_voice': key[2], 'role': 'support_candidate',
                                         'support_variation_onsets': len(groups),
                                         'role_basis': 'independent_stable_stream_with_concurrent_variation'}


def _bounds(notes):
    return (min(e.onset for e in notes), max(e.end for e in notes),
            min((e.measure_index for e in notes if e.measure_index is not None), default=None),
            max((e.measure_index for e in notes if e.measure_index is not None), default=None),
            tuple(dict.fromkeys(str(e.measure_number) for e in notes if e.measure_number)))


def _primary_beam_groups(score):
    """Return complete primary beam groups, allowing their notes to cross staves."""
    records = sorted(getattr(score, 'written_notes', ()) or (),
                     key=lambda note: (note.measure_index, note.xml_order))
    active = {}
    groups = []
    for note in records:
        state = next((value for number, value in note.beams if number == '1'), None)
        key = (note.measure_index, note.voice)
        if state == 'begin':
            active[key] = []
        if state is None or key not in active:
            continue
        active[key].append(note.note_id)
        if state == 'end':
            groups.append(tuple(active.pop(key)))
    return tuple(groups)


def refine_semantic_parts(objects, events, spans, make_object, score=None):
    """Unify equivalent findings, scope marked parents, and clarify role claims."""
    by_id = {event.event_id: event for event in events}
    # Equivalent arpeggio/broken-chord evidence is one local pattern, not two
    # separately established musical parts. Keep both descriptions as provenance.
    arpeggios = {}
    output = []
    for obj in objects:
        if obj.object_id not in ARPEGGIO_IDS:
            output.append(obj)
            continue
        key = frozenset(obj.constituent_event_ids)
        if key not in arpeggios or obj.object_id == 'arpeggiated_accompaniment':
            arpeggios[key] = obj
    cells = list(arpeggios.values())
    parents = []
    marked_beam_event_ids = set()
    event_ids_by_source = defaultdict(list)
    for event in events:
        for source_id in event.source_note_ids:
            event_ids_by_source[source_id].append(event.event_id)
    beam_groups = _primary_beam_groups(score) if score is not None else ()
    for span in spans:
        if span.kind not in ('slur', 'phrase'):
            continue
        # A slur that begins in the LH and ends in the RH staff can mark one
        # cross-staff LH arpeggio. The complete primary beam group defines the
        # object, even when staff-based hand assignment flips for its final
        # notes. Other voices (including the RH melody) remain outside it.
        start_context = tuple(eid for eid in span.start_event_ids if eid in by_id)
        stop_context = tuple(eid for eid in span.stop_event_ids if eid in by_id)
        beam = next((group for group in beam_groups
                     if span.start_source_id in group and span.stop_source_id in group), None)
        if not start_context or not stop_context:
            continue
        if beam is not None:
            member_ids = {event_id for source_id in beam
                          for event_id in event_ids_by_source.get(source_id, ())}
            marked_beam_event_ids.update(member_ids)
            beam_source_note_ids: list = list(beam)
            coverage_basis = 'phrase_mark_and_complete_primary_beam_group'
            grouping_caveat = 'grouping_basis_phrase_mark_and_beam'
            is_beam_group = True
        elif score is None:
            # Without written input there are no beam groups, and event
            # markings are the fallback grouping evidence. Scope the group to
            # the span's own voice within the marked onset range so another
            # voice sounding beneath the same arc is not absorbed.
            member_ids = {event.event_id for event in events
                          if event.voice == span.voice
                          and span.start <= event.onset <= span.stop}
            beam_source_note_ids = []
            coverage_basis = 'phrase_mark_and_voice_scoped_group'
            grouping_caveat = 'grouping_basis_phrase_mark_and_voice'
            is_beam_group = False
        else:
            continue
        target_hand = span.start_hand or (by_id[start_context[0]].hand if start_context else None)
        notes = sorted([by_id[event_id] for event_id in member_ids
                        if event_id in by_id and not by_id[event_id].is_rest
                        and by_id[event_id].pitch_midi is not None],
                       key=lambda event: (event.onset, event.event_id))
        attacks = defaultdict(list)
        for event in notes:
            attacks[event.onset].append(event)
        if len(attacks) < 3 or any(len(group) != 1 for group in attacks.values()):
            continue
        pitches = [group[0].pitch_midi for _, group in sorted(attacks.items())]
        intervals = [right - left for left, right in zip(pitches, pitches[1:])]
        # Reviewed marked figures keep boundary whole steps (seconds) at the
        # edges of an otherwise arpeggiated figure, so seconds are allowed.
        # Unisons, semitones and leaps beyond an octave still reject the group.
        if len(set(pitches)) < 3 or any(not 2 <= abs(interval) <= 12 for interval in intervals):
            continue
        ids = tuple(event.event_id for event in notes)
        id_set = set(ids)
        if any(set(parent.constituent_event_ids) == id_set for parent in parents):
            continue
        start, end, ms, me, numbers = _bounds(notes)
        hands = {event.hand for event in notes if event.hand is not None}
        # Event hands remain staff-derived. The occurrence itself spans both
        # hands when the complete marked beam group crosses that assignment.
        hand = 'both' if len(hands) > 1 else target_hand or (next(iter(hands)) if hands else None)
        staffs = sorted({event.staff for event in notes if event.staff is not None})
        voices = sorted({str(event.voice) for event in notes if event.voice is not None})
        covered = [cell for cell in cells
                   if len(set(cell.constituent_event_ids) & member_ids) >= 3]
        boundary_context = tuple(eid for eid in dict.fromkeys(start_context + stop_context)
                                 if eid not in id_set)
        caveats = [grouping_caveat]
        parent = make_object('arpeggiated_accompaniment', hand, start, end, ms, me,
            numbers, ids, tuple(dict.fromkeys(t for c in covered for t in c.token_ids)),
            tuple(dict.fromkeys(g for c in covered for g in c.gesture_ids)), .78,
            {'structural_scope': 'marked_group', 'grouping_basis': span.kind,
             'marking_spans': [span.to_dict()], 'role': 'unresolved',
             'local_pattern_occurrence_ids': [c.occurrence_id for c in covered],
             'pattern_descriptors': [c.payload.get('interval_pattern') for c in covered],
             'source_staffs': staffs, 'source_voices': voices,
             'source_event_hands': sorted(hands),
             'interval_pattern': intervals, 'beam_number': '1',
             'beam_source_note_ids': beam_source_note_ids,
             'coverage_basis': coverage_basis},
            tuple(caveats + (['cross_hand_beam_group_spans_staff_assigned_hands'] if is_beam_group and len(hands) > 1 else [])),
            'marked_beamed_arpeggio_group',
            constituent_event_ids=ids, context_event_ids=boundary_context,
            boundary_reason=span.kind+'_group_end')
        if parent:
            group_kind = 'beamed phrase group' if is_beam_group else 'phrase group'
            label = f'Cross-hand arpeggio ({group_kind})' if len(hands) > 1 else f'{hand.capitalize()}-hand arpeggio ({group_kind})'
            parents.append(replace(parent, label=label))
    for cell in cells:
        cell_ids = set(cell.constituent_event_ids)
        if len(cell_ids & marked_beam_event_ids) >= max(3, len(cell_ids) // 2 + 1):
            # The marked beam group supersedes split local detectors, including
            # their upper-staff continuation notes, for this arpeggio figure.
            continue
        containing = [p for p in parents
                      if len(cell_ids & set(p.constituent_event_ids)) >= max(3, len(cell_ids) // 2 + 1)]
        if any(cell_ids == set(p.constituent_event_ids) for p in parents):
            continue
        payload = {**cell.payload, 'structural_scope': 'local_cell' if containing else 'pattern_candidate',
                   'grouping_parent_occurrence_ids': [p.occurrence_id for p in containing],
                   'role': 'unresolved'}
        output.append(replace(cell, label='Arpeggio cell' if containing else 'Arpeggiated pattern (role unresolved)',
                              payload=payload, related_occurrence_ids=tuple(p.occurrence_id for p in containing)))
    output.extend(parents)
    mains = [o for o in output if o.payload.get('melodic_role') == 'main_melody']
    reconciled = []
    for obj in output:
        payload = dict(obj.payload)
        if obj.object_id in MELODIC_IDS:
            role = payload.get('melodic_role') or payload.get('role') or 'unresolved'
            payload['melodic_role'] = role
            payload['role'] = role
            related = [main for main in mains if main.occurrence_id != obj.occurrence_id
                       and set(main.constituent_event_ids) & set(obj.constituent_event_ids)]
            if role == 'unresolved' and related:
                payload['alternative_to_occurrence_ids'] = [main.occurrence_id for main in related]
            shape = payload.get('shape') or {
                'stepwise_melody': 'stepwise', 'intervallic_melody': 'intervallic',
                'repeated_note_melody': 'repeated', 'octave_doubled_melody': 'octave_doubled',
            }.get(obj.object_id, 'mixed')
            payload['shape'] = shape
            if role == 'unresolved':
                obj = replace(obj, label=f'{shape.capitalize()} melodic line (role unresolved)')
            elif role == 'main_melody' and obj.object_id != 'octave_doubled_melody':
                obj = replace(obj, label='Principal melody — '+('mixed intervals' if shape == 'mixed_stepwise_intervallic' else shape))
        if obj.object_id == 'sequence':
            containing = [p for p in parents if set(obj.constituent_event_ids) <= set(p.constituent_event_ids)]
            payload.update(structural_scope='local_cell', grouping_parent_occurrence_ids=[p.occurrence_id for p in containing])
            obj = replace(obj, label='Sequence cell', related_occurrence_ids=tuple(p.occurrence_id for p in containing))
        reconciled.append(replace(obj, payload=payload))
    # A relation describes same-hand harmonization without another flat part type.
    for main in mains:
        primary = set(main.constituent_event_ids)
        accompaniment = [e for e in events if not e.is_rest and e.pitch_midi is not None
                         and e.hand == main.hand and e.staff == main.payload.get('stream_staff')
                         and main.start_onset <= e.onset < main.end_onset and e.event_id not in primary
                         and any(pitch.onset == e.onset and pitch.pitch_midi > e.pitch_midi
                                 for eid in primary if (pitch := by_id.get(eid)) is not None)]
        if len({e.onset for e in accompaniment}) < 3:
            continue
        main_onsets = {by_id[eid].onset for eid in primary if eid in by_id}
        support_keys = {(e.staff, e.voice) for e in accompaniment}
        if any(not e.is_rest and (e.staff, e.voice) in support_keys
               and main.start_onset <= e.onset < main.end_onset and e.onset not in main_onsets
               for e in events):
            continue  # Independent offbeat line: do not assert chordal support.
        ids = tuple(e.event_id for e in accompaniment)
        start, end, ms, me, numbers = _bounds(accompaniment)
        support = make_object('chordal_homophonic_texture', main.hand, start, end, ms, me, numbers,
                             ids, (), (), .56, {'role': 'harmonic_support', 'melodic_role': 'harmonic_support',
                             'support_for_occurrence_id': main.occurrence_id, 'structural_scope': 'supporting_part'},
                             ('same_hand_harmonization_heuristic',), 'same_hand_harmonic_support',
                             constituent_event_ids=ids, context_event_ids=(),
                             related_occurrence_ids=(main.occurrence_id,), category='texture')
        if support:
            support = replace(support, label='Harmonic support group (same hand)')
            reconciled.append(support)
            union = tuple(dict.fromkeys((*main.constituent_event_ids, *ids)))
            relation = make_object('melody_embedded_in_chords', main.hand, main.start_onset,
                                  max(main.end_onset, end), main.measure_start, max(main.measure_end or 0, me or 0),
                                  tuple(dict.fromkeys((*main.measure_numbers, *numbers))), union, (), (), .62,
                                  {'relation': 'same_hand_harmonization', 'melody_occurrence_id': main.occurrence_id,
                                   'support_occurrence_id': support.occurrence_id},
                                  ('harmonization_role_heuristic',), 'identified_same_hand_parts',
                                  constituent_event_ids=union, context_event_ids=(),
                                  related_occurrence_ids=(main.occurrence_id, support.occurrence_id), category='texture')
            if relation:
                reconciled.append(relation)
    # Exact alternate detections contribute descriptors to the identified main
    # rather than producing another part with identical membership.
    descriptors = defaultdict(list)
    keep = []
    for obj in reconciled:
        equivalent = next((main for main in mains if main.occurrence_id != obj.occurrence_id
                           and obj.object_id in MELODIC_IDS and obj.payload.get('role') == 'unresolved'
                           and set(main.constituent_event_ids) == set(obj.constituent_event_ids)), None)
        if equivalent:
            descriptors[equivalent.occurrence_id].append({'object_id': obj.object_id,
                'shape': obj.payload.get('shape'), 'heuristic': obj.payload.get('detection_heuristic')})
        else:
            keep.append(obj)
    return [replace(obj, payload={**obj.payload, 'supporting_detections': descriptors[obj.occurrence_id]})
            if obj.occurrence_id in descriptors else obj for obj in keep]


def interval_runs(tokens, allowed):
    """Coherent local interval runs; never interleave different written lanes."""
    streams = defaultdict(list)
    for token in tokens:
        if token.kind == 'melodic_interval':
            streams[(token.hand, token.staff, token.payload.get('stream_voice'),
                     token.payload.get('candidate_lane'))].append(token)
    for key, stream in sorted(streams.items(), key=lambda item: str(item[0])):
        run = []
        for token in sorted(stream, key=lambda t: (t.start_onset, t.end_onset)):
            if run and token.start_onset != run[-1].end_onset:
                yield key, run
                run = []
            if allowed(abs(token.payload.get('interval_semitones', 0))):
                run.append(token)
            else:
                if run:
                    yield key, run
                run = []
        if run:
            yield key, run


def attach_cross_hand_doubling(objects, events):
    """Attach conservative, exact rhythmic octave-copy evidence to main parts.

    Copies stay separate from principal membership. Only complete correspondence
    across a moving principal segment is asserted; partial/asynchronous copies
    remain unresolved rather than being filled in from shared pitch classes.
    """
    by_id = {e.event_id: e for e in events}
    streams = defaultdict(list)
    for event in events:
        if not event.is_rest and not event.is_grace and event.pitch_midi is not None:
            streams[(event.hand, event.staff, event.voice)].append(event)
    output = []
    for obj in objects:
        if obj.payload.get('melodic_role') != 'main_melody':
            output.append(obj)
            continue
        groups = defaultdict(list)
        for eid in obj.constituent_event_ids:
            event = by_id[eid]
            groups[event.onset].append(event)
        tops = [max(group, key=lambda e: e.pitch_midi) for _, group in sorted(groups.items())]
        if len(tops) < 3 or len({e.pitch_midi for e in tops}) < 2:
            output.append(obj)
            continue
        copies = []
        for (hand, staff, voice), stream in sorted(streams.items(), key=lambda item: str(item[0])):
            if hand not in ('left', 'right') or hand == obj.hand:
                continue
            for offset in sorted({e.pitch_midi-tops[0].pitch_midi for e in stream
                                  if e.onset == tops[0].onset
                                  and (e.pitch_midi-tops[0].pitch_midi) % 12 == 0}):
                matches = []
                for top in tops:
                    candidates = [e for e in stream if e.onset == top.onset
                                  and e.duration == top.duration
                                  and e.pitch_midi-top.pitch_midi == offset]
                    if len(candidates) != 1:
                        break
                    matches.append(candidates[0])
                if len(matches) != len(tops):
                    continue
                # Additional offbeat attacks make rhythmic identity uncertain.
                if any(tops[0].onset <= e.onset < max(t.end for t in tops)
                       and e.onset not in groups for e in stream):
                    continue
                copies.append({'hand': hand, 'staff': staff, 'voice': voice,
                               'interval_semitones': offset,
                               'principal_event_ids': tuple(e.event_id for e in tops),
                               'copy_event_ids': tuple(e.event_id for e in matches),
                               'basis': 'complete_exact_onset_duration_and_octave_correspondence'})
        if not copies:
            output.append(obj)
            continue
        copy_ids = tuple(dict.fromkeys(eid for copy in copies for eid in copy['copy_event_ids']))
        output.append(replace(obj,
            label='Melody doubled across hands',
            payload={**obj.payload, 'cross_hand_doubling': copies},
            context_event_ids=tuple(dict.fromkeys((*obj.context_event_ids, *copy_ids))),
            evidence_event_ids=tuple(dict.fromkeys((*obj.evidence_event_ids, *copy_ids))),
            caveats=tuple(dict.fromkeys((*obj.caveats, 'cross_hand_doubling_heuristic')))))
    return output


def assign_bass_roles(objects, events):
    """Relative bass function is separate from contour, hand and absolute register."""
    by_id = {e.event_id: e for e in events}
    result = []
    for obj in objects:
        if obj.object_id not in MELODIC_IDS or obj.payload.get('melodic_role') != 'unresolved':
            result.append(obj)
            continue
        notes = [by_id[eid] for eid in obj.constituent_event_ids]
        if len({e.onset for e in notes}) < 3:
            result.append(obj)
            continue
        supported = 0
        for note in notes:
            others = [e for e in events if not e.is_rest and e.pitch_midi is not None
                      and e.event_id not in obj.constituent_event_ids
                      and e.onset <= note.onset < e.end]
            # Require independent material above the candidate, not merely the
            # lowest member of an otherwise isolated line or chord.
            independent = [e for e in others if (e.staff, e.voice) != (note.staff, note.voice)]
            if (independent and any(e.pitch_midi > note.pitch_midi for e in independent)
                    and any(note.duration > e.duration for e in independent)
                    and all(e.pitch_midi >= note.pitch_midi for e in others)):
                supported += 1
        if supported / len(notes) >= .8:
            payload = {**obj.payload, 'role': 'bassline', 'melodic_role': 'bassline',
                       'role_basis': 'lowest_active_line_against_independent_upper_material',
                       'bass_support_ratio': supported / len(notes)}
            result.append(replace(obj, label='Bassline — '+str(payload.get('shape', 'mixed')),
                                  payload=payload, caveats=(*obj.caveats, 'bass_role_heuristic')))
        else:
            result.append(obj)
    return result
