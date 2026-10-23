"""Native musical groupings and small repeatable selections.

Passages are broad coherent groupings referencing actual musical material and
object occurrences. Units are small overlapping selections (heuristic windows)
suitable for isolation and linking. Both are built directly from events and
MusicalObject occurrences without legacy PracticeChunk mediation.

Evidence, timing and occurrence references are explicit; barlines never split a
selection; simultaneous notes stay together; rests split only with relevant
voice/hand context. Window size is configurable (max_onsets) and bounded
selections carry an explicit heuristic caveat.
"""
from __future__ import annotations

from collections import defaultdict
from fractions import Fraction

from .models import MusicalPassage, PracticeUnit, SemanticBundle


def _measure_sort_key(value: str) -> tuple[int, str | int]:
    try:
        return (0, int(value))
    except Exception:
        return (1, value)


def _ids_for_object(obj) -> tuple[str, ...]:
    # Prefer exact constituent membership when available (corrected path), fallback to evidence for legacy/textures.
    const = getattr(obj, "constituent_event_ids", None)
    if const:
        return tuple(const)
    return tuple(getattr(obj, "evidence_event_ids", ()))

def _events_for_ids(bundle: SemanticBundle, ids: tuple[str, ...]):
    mp = {e.event_id: e for e in bundle.events}
    out = []
    for i in ids:
        ev = mp.get(i)
        if ev is not None:
            out.append(ev)
    return sorted(out, key=lambda e: (e.onset, e.pitch_midi or 0))

def _events_for_object(bundle: SemanticBundle, obj) -> list:
    return _events_for_ids(bundle, _ids_for_object(obj))


def _has_rest_between(rests, end_a: Fraction, start_b: Fraction, hand: str | None, relevant_events=()) -> bool:
    """Only explicit rests in a participating staff/voice can break continuity."""
    streams = {(e.hand, e.staff, e.voice) for e in relevant_events}
    for rest in rests:
        if not rest.is_rest or rest.onset >= start_b or rest.end <= end_a:
            continue
        if hand is not None and rest.hand not in (None, hand):
            continue
        if streams and not any(
            (rest.hand is None or h is None or rest.hand == h)
            and (rest.staff is None or staff is None or rest.staff == staff)
            and (rest.voice is None or voice is None or rest.voice == voice)
            for h, staff, voice in streams
        ):
            continue
        return True
    return False


def _infer_passage_confidence(source_objs) -> float:
    if not source_objs:
        return 0.55
    return max(0.5, min(0.85, sum(float(o.confidence) for o in source_objs) / len(source_objs) * 0.9))


# ---------------------------------------------------------------------------
# Passage builders — direct from events and object occurrences
# ---------------------------------------------------------------------------

def _passages_from_octave(bundle: SemanticBundle, counter: list[int]) -> list[MusicalPassage]:
    out: list[MusicalPassage] = []
    for obj in bundle.musical_objects:
        if obj.object_id != "octave_doubled_melody":
            continue
        events = _events_for_ids(bundle, obj.evidence_event_ids)
        by_onset: dict[Fraction, list] = defaultdict(list)
        for e in events:
            by_onset[e.onset].append(e)
        primary_ids: list[str] = []
        context_ids: list[str] = []
        for onset in sorted(by_onset.keys()):
            evts = sorted(by_onset[onset], key=lambda x: x.pitch_midi or 0)
            if len(evts) < 2:
                primary_ids.extend(ev.event_id for ev in evts)
                continue
            mids = [ev.pitch_midi for ev in evts if ev.pitch_midi is not None]
            if len(mids) >= 2 and max(mids) - min(mids) == 12 and len(evts) == 2:
                primary_ids.extend(ev.event_id for ev in evts)
            elif len(evts) >= 3:
                low = min(evts, key=lambda x: x.pitch_midi or 999)
                high = max(evts, key=lambda x: x.pitch_midi or -1)
                if low.pitch_midi is not None and high.pitch_midi is not None and high.pitch_midi - low.pitch_midi == 12:
                    primary_ids.extend([low.event_id, high.event_id])
                    for ev in evts:
                        if ev.event_id not in (low.event_id, high.event_id):
                            context_ids.append(ev.event_id)
                else:
                    primary_ids.extend([low.event_id, high.event_id])
                    for ev in evts:
                        if ev.event_id not in (low.event_id, high.event_id):
                            context_ids.append(ev.event_id)
            else:
                primary_ids.extend(ev.event_id for ev in evts)
        primary_ids = list(dict.fromkeys(primary_ids))
        context_ids = list(dict.fromkeys(context_ids))
        if not primary_ids:
            continue
        counter[0] += 1
        pid = f"mp:octave:{obj.hand or 'both'}:{str(obj.start_onset)}:{counter[0]:04d}"
        caveats = tuple(obj.caveats)
        # Preserve heuristic but not converting to score fact
        out.append(MusicalPassage(
            passage_id=pid,
            label=f"{'RH' if obj.hand=='right' else 'LH' if obj.hand=='left' else 'Both'} octave-doubled melody",
            primary_event_ids=tuple(primary_ids),
            context_event_ids=tuple(context_ids),
            source_object_ids=(obj.object_id,),
            source_occurrence_ids=(obj.occurrence_id,),
            practice_unit_ids=(),
            start_onset=obj.start_onset,
            end_onset=obj.end_onset,
            hand=obj.hand,
            confidence=float(obj.confidence) * 0.95,
            caveats=caveats,
        ))
    return out


def _passages_from_layered(bundle: SemanticBundle, counter: list[int]) -> list[MusicalPassage]:
    out: list[MusicalPassage] = []
    for obj in bundle.musical_objects:
        if obj.object_id != "single_hand_multi_voice_texture":
            continue
        events = _events_for_ids(bundle, obj.evidence_event_ids)
        if not events:
            continue
        counter[0] += 1
        pid = f"mp:layered:{obj.hand or 'both'}:{str(obj.start_onset)}:{counter[0]:04d}"
        # Use all evidence as primary for passage; components already isolate layers
        out.append(MusicalPassage(
            passage_id=pid,
            label=f"{'RH' if obj.hand=='right' else 'LH' if obj.hand=='left' else ''} layered texture".strip() or "Layered texture",
            primary_event_ids=tuple(obj.evidence_event_ids),
            context_event_ids=(),
            source_object_ids=(obj.object_id,),
            source_occurrence_ids=(obj.occurrence_id,),
            practice_unit_ids=(),
            start_onset=obj.start_onset,
            end_onset=obj.end_onset,
            hand=obj.hand,
            confidence=float(obj.confidence) * 0.93,
            caveats=tuple(obj.caveats),
        ))
    return out


def _detect_chordal_passages(bundle: SemanticBundle, counter: list[int]) -> list[MusicalPassage]:
    events = [e for e in bundle.events if not e.is_rest]
    if len(events) < 4:
        return []
    by_onset: dict[Fraction, list] = defaultdict(list)
    for e in events:
        by_onset[e.onset].append(e)
    sorted_onsets = sorted(by_onset.keys())
    # Find runs of chordal onsets (>=2 notes per onset or per-hand >=2) with gap <=4 quarters per old logic
    runs: list[list[Fraction]] = []
    cur: list[Fraction] = []
    prev_onset: Fraction | None = None
    for onset in sorted_onsets:
        evs = by_onset[onset]
        is_chordal = len(evs) >= 2
        if not is_chordal:
            for hand in ("right", "left"):
                if len([e for e in evs if e.hand == hand]) >= 2:
                    is_chordal = True
                    break
        if is_chordal:
            if prev_onset is not None and cur:
                gap = onset - prev_onset
                if gap > Fraction(4):
                    if len(cur) >= 3:
                        runs.append(cur)
                    cur = []
            cur.append(onset)
        else:
            if cur and len(cur) >= 3:
                runs.append(cur)
                cur = []
        prev_onset = onset
    if cur and len(cur) >= 3:
        runs.append(cur)
    if not runs:
        total = len(sorted_onsets)
        chordal_cnt = sum(1 for o in sorted_onsets if len(by_onset[o]) >= 2 or any(len([e for e in by_onset[o] if e.hand == h]) >= 2 for h in ("right", "left")))
        if total >= 4 and chordal_cnt / total >= 0.5:
            chordal_onsets = [o for o in sorted_onsets if len(by_onset[o]) >= 2 or any(len([e for e in by_onset[o] if e.hand == h]) >= 2 for h in ("right", "left"))]
            if len(chordal_onsets) >= 3:
                runs = [chordal_onsets]
    out: list[MusicalPassage] = []
    for onset_run in runs[:4]:
        primary_events: list = []
        for o in onset_run:
            primary_events.extend(by_onset[o])
        if len(primary_events) < 6:
            continue
        has_roll = any(getattr(e, "is_arpeggiated", False) for e in primary_events)
        # Hand overlap
        hand_overlap = False
        for o in onset_run:
            evs = by_onset[o]
            if len({e.hand for e in evs if e.hand in ("right", "left")}) >= 2:
                hand_overlap = True
                break
        if not hand_overlap:
            hands = {e.hand for e in primary_events if e.hand in ("right", "left")}
            if len(hands) >= 2:
                # check any onset with both hands
                for o in onset_run:
                    evs = by_onset[o]
                    if len({e.hand for e in evs if e.hand in ("right", "left")}) >= 2:
                        hand_overlap = True
                        break
        start = min(o for o in onset_run)
        end = max(e.end for e in primary_events)
        ms = min(e.measure_index for e in primary_events if e.measure_index is not None) if any(e.measure_index is not None for e in primary_events) else None
        me = max(e.measure_index for e in primary_events if e.measure_index is not None) if any(e.measure_index is not None for e in primary_events) else None
        mns = tuple(sorted({str(e.measure_number) for e in primary_events if e.measure_number}, key=_measure_sort_key)) or ()
        # Find overlapping object occurrences
        primary_set = {e.event_id for e in primary_events}
        overlapping_objs = [o for o in bundle.musical_objects if primary_set.intersection(o.evidence_event_ids)]
        source_cat = tuple(dict.fromkeys(o.object_id for o in overlapping_objs))
        source_occ = tuple(dict.fromkeys(o.occurrence_id for o in overlapping_objs))
        caveats: tuple[str, ...] = ()
        if has_roll:
            caveats = ("rolled_chord_evidence",)
        # Determine hand for passage
        hand_val = None if hand_overlap else (primary_events[0].hand if len({e.hand for e in primary_events if e.hand in ("right","left")}) == 1 else None)
        counter[0] += 1
        pid = f"mp:chordal:{hand_val or 'both'}:{str(start)}:{counter[0]:04d}"
        label = "Rolled chordal phrase" if has_roll else "Chordal texture"
        if hand_overlap and not has_roll:
            label = "Chordal texture (hands overlapping)"
        # Collect context: for chordal passage, context empty (all chordal) but preserve inner? Keep empty
        out.append(MusicalPassage(
            passage_id=pid,
            label=label,
            primary_event_ids=tuple(e.event_id for e in primary_events),
            context_event_ids=(),
            source_object_ids=source_cat,
            source_occurrence_ids=source_occ,
            practice_unit_ids=(),
            start_onset=start,
            end_onset=end,
            hand=hand_val,
            confidence=0.70 if has_roll else 0.65,
            caveats=caveats,
        ))
    return out


def _passages_from_hand_streams(bundle: SemanticBundle, counter: list[int]) -> list[MusicalPassage]:
    events = [e for e in bundle.events if not e.is_rest]
    if not events:
        return []
    by_hand: dict[str, list] = defaultdict(list)
    for e in events:
        key = e.hand if e.hand in ("right", "left") else "unknown"
        by_hand[key].append(e)
    out: list[MusicalPassage] = []
    rests = [e for e in bundle.events if e.is_rest]
    # Per-hand streams segmented by gap/rest for localization (avoid whole-piece passages)
    for hand_key in ("right", "left", "unknown"):
        hand = None if hand_key == "unknown" else hand_key
        h_events = sorted(by_hand.get(hand_key, []), key=lambda e: e.onset)
        if not h_events:
            continue
        # Segment by gap >2 quarters or relevant rest
        segments: list[list] = []
        cur: list = [h_events[0]]
        for prev, cur_ev in zip(h_events, h_events[1:]):
            gap = cur_ev.onset - prev.end
            has_rest = _has_rest_between(rests, prev.end, cur_ev.onset, hand, (prev, cur_ev))
            large_gap = gap > Fraction(2)
            if has_rest or large_gap:
                if cur:
                    segments.append(cur)
                cur = [cur_ev]
            else:
                cur.append(cur_ev)
        if cur:
            segments.append(cur)
        # If segmentation produced no segment (e.g., continuous), fallback to whole
        if not segments:
            segments = [h_events]
        for seg in segments:
            h_start = min(e.onset for e in seg)
            h_end = max(e.end for e in seg)
            h_ms = min(e.measure_index for e in seg if e.measure_index is not None) if any(e.measure_index is not None for e in seg) else None
            h_me = max(e.measure_index for e in seg if e.measure_index is not None) if any(e.measure_index is not None for e in seg) else None
            h_mns = tuple(sorted({str(e.measure_number) for e in seg if e.measure_number}, key=_measure_sort_key)) if seg else ()
            primary_set = {e.event_id for e in seg}
            overlapping = [o for o in bundle.musical_objects if primary_set.intersection(o.evidence_event_ids) and (o.hand == hand or o.hand is None)]
            source_cat = tuple(dict.fromkeys(o.object_id for o in overlapping)) if overlapping else ()
            source_occ = tuple(dict.fromkeys(o.occurrence_id for o in overlapping)) if overlapping else ()
            counter[0] += 1
            pid = f"mp:hand_stream:{hand}:{str(h_start)}:{counter[0]:04d}"
            out.append(MusicalPassage(
                passage_id=pid,
                label=f"{'RH' if hand=='right' else 'LH' if hand=='left' else 'Unassigned'} stream",
                primary_event_ids=tuple(e.event_id for e in seg),
                context_event_ids=(),
                source_object_ids=source_cat,
                source_occurrence_ids=source_occ,
                practice_unit_ids=(),
                start_onset=h_start,
                end_onset=h_end,
                hand=hand,
                confidence=0.55,
                caveats=("fallback_chunk", "heuristic_passage"),
            ))
    # If no hand streams, create single passage fallback covering all events
    if not out:
        start = min(e.onset for e in events)
        end = max(e.end for e in events)
        ms = min(e.measure_index for e in events if e.measure_index is not None) if any(e.measure_index is not None for e in events) else None
        me = max(e.measure_index for e in events if e.measure_index is not None) if any(e.measure_index is not None for e in events) else None
        mns = tuple(sorted({str(e.measure_number) for e in events if e.measure_number}, key=_measure_sort_key)) if events else ()
        counter[0] += 1
        pid = f"mp:passage:both:{str(start)}:{counter[0]:04d}"
        overlapping = [o for o in bundle.musical_objects if {e.event_id for e in events}.intersection(o.evidence_event_ids)]
        source_cat = tuple(dict.fromkeys(o.object_id for o in overlapping)) if overlapping else ()
        source_occ = tuple(dict.fromkeys(o.occurrence_id for o in overlapping)) if overlapping else ()
        out.append(MusicalPassage(
            passage_id=pid,
            label="Passage",
            primary_event_ids=tuple(e.event_id for e in events),
            context_event_ids=(),
            source_object_ids=source_cat,
            source_occurrence_ids=source_occ,
            practice_unit_ids=(),
            start_onset=start,
            end_onset=end,
            hand=None,
            confidence=0.50,
            caveats=("fallback_chunk", "heuristic_passage"),
        ))
    return out


def _build_passages(bundle: SemanticBundle) -> tuple[MusicalPassage, ...]:
    # Collect candidate passages from multiple evidence sources
    counter = [0]
    passages: list[MusicalPassage] = []
    # 1. Octave doubled
    passages.extend(_passages_from_octave(bundle, counter))
    # 2. Layered texture
    passages.extend(_passages_from_layered(bundle, counter))
    # 3. Chordal texture
    passages.extend(_detect_chordal_passages(bundle, counter))
    # 4. Hand streams fallback / general
    # Only add hand streams if not already covering same span via more specific passages
    # For now, always add hand streams as baseline broad groupings (low confidence fallback)
    hand_streams = _passages_from_hand_streams(bundle, counter)
    # Deduplicate: if passage primary ids identical to existing, keep higher confidence
    seen: dict[tuple, MusicalPassage] = {}
    for p in passages:
        key = (p.hand, p.start_onset, p.primary_event_ids)
        if key not in seen or p.confidence > seen[key].confidence:
            seen[key] = p
    passages = list(seen.values())
    # Add hand streams that are not duplicates
    for hs in hand_streams:
        key = (hs.hand, hs.start_onset, hs.primary_event_ids)
        if key not in seen:
            passages.append(hs)
        else:
            # If duplicate, prefer specific over fallback: keep existing (not hand stream)
            pass
    # If still no passage but events exist, ensure fallback (already handled)
    if not passages and any(not e.is_rest for e in bundle.events):
        passages.extend(hand_streams)
    # Sort by onset
    passages.sort(key=lambda p: (p.start_onset, p.hand or ""))
    # Link to object occurrences: enrich source_occurrence_ids already done; ensure source_object_ids include related
    return tuple(passages)


def _build_units_for_passages(
    bundle: SemanticBundle,
    passages: tuple[MusicalPassage, ...],
    max_onsets: int,
) -> tuple[PracticeUnit, ...]:
    events_by_id = {e.event_id: e for e in bundle.events}
    rests = [e for e in bundle.events if e.is_rest]
    units: list[PracticeUnit] = []
    unit_counter = [0]
    for passage in passages:
        # Build onset groups for this passage's primary events
        groups: dict[Fraction, list] = defaultdict(list)
        for eid in passage.primary_event_ids:
            ev = events_by_id.get(eid)
            if ev is not None and not ev.is_rest:
                groups[ev.onset].append(ev)
        if not groups:
            continue
        sorted_onsets = sorted(groups.keys())
        # Build runs split by rests with hand context
        runs: list[list[list]] = [[]]
        for onset in sorted_onsets:
            if runs[-1]:
                previous_group = runs[-1][-1]
                prev_end = max(e.end for e in previous_group)
                if _has_rest_between(rests, prev_end, onset, passage.hand, (*previous_group, *groups[onset])):
                    runs.append([])
            runs[-1].append(sorted(groups[onset], key=lambda e: e.event_id))
        # Also need to handle gap without rest but large? Keep all in same run (no barline split)
        for run in runs:
            if not run:
                continue
            start = 0
            while start < len(run):
                window = run[start : start + max_onsets]
                selected = [e for grp in window for e in grp]
                if not selected:
                    break
                unit_counter[0] += 1
                ids = tuple(e.event_id for e in selected)
                start_onset = min(e.onset for e in selected)
                end_onset = max(e.end for e in selected)
                bounded = len(run) > max_onsets
                # Source occurrences: occurrences whose evidence overlaps this window
                window_set = set(ids)
                # Simpler: any overlap of event ids
                overlapping = [o for o in bundle.musical_objects if window_set.intersection(o.evidence_event_ids)]
                # Caveats: inherit passage and overlapping object caveats plus heuristic window
                caveats_list = list(dict.fromkeys(list(passage.caveats) + [c for o in overlapping for c in o.caveats] + (["heuristic_practice_window"] if bounded else [])))
                # If no direct overlap but objects nearby within 1 quarter, include as bridging? Keep strict event overlap for provenance.
                # To support bridging, include objects whose evidence is within window's onset range even if not exact ids? Already handled via set intersection.
                # For units bridging two objects, they will have two overlapping objects.
                source_cat = tuple(dict.fromkeys(o.object_id for o in overlapping))
                source_occ = tuple(dict.fromkeys(o.occurrence_id for o in overlapping))
                # Context ids: those in passage context that fall within window span
                context_ids = tuple(eid for eid in passage.context_event_ids if eid in events_by_id and events_by_id[eid].onset >= start_onset and events_by_id[eid].onset < end_onset)
                # Confidence: average of overlapping objects or passage confidence
                if overlapping:
                    conf = sum(float(o.confidence) for o in overlapping) / len(overlapping) * 0.9
                    conf = max(0.4, min(0.85, conf))
                else:
                    conf = float(passage.confidence) * 0.95
                label = f"{passage.label}: selection {unit_counter[0]}"
                # Hand: if all selected same hand, keep that, else passage hand or None
                hands = {e.hand for e in selected if e.hand in ("right", "left")}
                hand_val = passage.hand
                if len(hands) == 1:
                    hand_val = next(iter(hands))
                elif len(hands) > 1:
                    hand_val = None
                units.append(PracticeUnit(
                    unit_id=f"pu:{passage.passage_id}:{unit_counter[0]:04d}",
                    label=label,
                    primary_event_ids=ids,
                    context_event_ids=context_ids,
                    source_object_ids=source_cat,
                    source_occurrence_ids=source_occ,
                    start_onset=start_onset,
                    end_onset=end_onset,
                    hand=hand_val,
                    confidence=conf,
                    caveats=tuple(dict.fromkeys(caveats_list)),
                ))
                if start + max_onsets >= len(run):
                    break
                start += max_onsets - 1
    # Also generate global bridging units that span across passages for cross-object linking
    # Build global onset groups across all events to ensure bridging windows exist even if passages are fragmented
    # Only if multiple passages exist
    if len(passages) > 1:
        all_groups: dict[Fraction, list] = defaultdict(list)
        for e in bundle.events:
            if not e.is_rest:
                all_groups[e.onset].append(e)
        sorted_all = sorted(all_groups.keys())
        # Create global runs split by any rest (hand None)
        global_runs: list[list[list]] = [[]]
        for onset in sorted_all:
            if global_runs[-1]:
                prev_end = max(e.end for e in global_runs[-1][-1])
                if _has_rest_between(rests, prev_end, onset, None, (*global_runs[-1][-1], *all_groups[onset])):
                    global_runs.append([])
            global_runs[-1].append(sorted(all_groups[onset], key=lambda e: e.event_id))
        # Generate windows but only keep those that bridge at least two different object occurrences
        for run in global_runs:
            if len(run) < 2:
                continue
            start = 0
            while start < len(run):
                window = run[start : start + max_onsets]
                selected = [e for grp in window for e in grp]
                window_set = {e.event_id for e in selected}
                overlapping = [o for o in bundle.musical_objects if window_set.intersection(o.evidence_event_ids)]
                # Need at least two distinct occurrence ids to be bridging
                if len({o.occurrence_id for o in overlapping}) >= 2:
                    # Check if this bridging window already exists as a passage-derived unit (same primary set)
                    ids = tuple(e.event_id for e in selected)
                    if not any(u.primary_event_ids == ids for u in units):
                        start_onset = min(e.onset for e in selected)
                        end_onset = max(e.end for e in selected)
                        unit_counter[0] += 1
                        source_cat = tuple(dict.fromkeys(o.object_id for o in overlapping))
                        source_occ = tuple(dict.fromkeys(o.occurrence_id for o in overlapping))
                        hands = {e.hand for e in selected if e.hand in ("right","left")}
                        hand_val = None if len(hands) > 1 else (next(iter(hands)) if hands else None)
                        units.append(PracticeUnit(
                            unit_id=f"pu:bridge:global:{unit_counter[0]:04d}",
                            label=f"Bridging selection {unit_counter[0]}",
                            primary_event_ids=ids,
                            context_event_ids=(),
                            source_object_ids=source_cat,
                            source_occurrence_ids=source_occ,
                            start_onset=start_onset,
                            end_onset=end_onset,
                            hand=hand_val,
                            confidence=sum(float(o.confidence) for o in overlapping)/len(overlapping)*0.85,
                            caveats=tuple(dict.fromkeys(("heuristic_practice_window", "bridging_objects", *(c for o in overlapping for c in o.caveats)))),
                        ))
                if start + max_onsets >= len(run):
                    break
                start += max_onsets - 1
    # Deduplicate units by primary_event_ids keep highest confidence
    dedup: dict[tuple, PracticeUnit] = {}
    for u in units:
        key = u.primary_event_ids
        if key not in dedup or u.confidence > dedup[key].confidence:
            dedup[key] = u
    units = list(dedup.values())
    units.sort(key=lambda u: (u.start_onset, u.hand or ""))
    return tuple(units)


def _build_musical_units(bundle: SemanticBundle) -> tuple[PracticeUnit, ...]:
    """Expose native musical subdivisions alongside experimental size windows."""
    from .musical_subdivision import subdivide_pitched_stream

    streams = defaultdict(list)
    for event in bundle.events:
        if not event.is_rest and event.pitch_midi is not None:
            streams[(event.hand, event.staff, event.voice)].append(event)
    rests = [e for e in bundle.events if e.is_rest]
    units = []
    for stream in streams.values():
        groups = defaultdict(list)
        for event in stream:
            groups[event.onset].append(event)
        runs = [[]]
        for onset in sorted(groups):
            group = groups[onset]
            if runs[-1]:
                previous_end = max(e.end for e in runs[-1] if e.onset == runs[-1][-1].onset)
                if onset - previous_end > 2 or _has_rest_between(rests, previous_end, onset, group[0].hand, group):
                    runs.append([])
            runs[-1].extend(group)
        for run in runs:
            onsets = {e.onset for e in run}
            if len(onsets) < 3:
                continue
            ids = {e.event_id for e in run}
            objects = [o for o in bundle.musical_objects if ids.intersection(o.evidence_event_ids)]
            # Retain the conservative density/range gate for generic recognition.
            span = max(onsets) - min(onsets)
            marked = any(e.phrase_start or e.phrase_stop or e.has_slur_start or e.has_slur_stop for e in run)
            if not objects and not marked and (len(onsets) < 6 or span <= 0 or len(onsets) / float(span) < 1.5 or max(e.pitch_midi for e in run) - min(e.pitch_midi for e in run) < 7):
                continue
            for subdivision in subdivide_pitched_stream(tuple(run)):
                selected = subdivision.events
                selected_ids = {e.event_id for e in selected}
                sources = [o for o in objects if selected_ids.intersection(o.evidence_event_ids)]
                units.append(PracticeUnit(
                    unit_id=f"pu:musical:{len(units) + 1:04d}",
                    label=f"{subdivision.kind.capitalize()} ({subdivision.boundary_reason})",
                    primary_event_ids=tuple(e.event_id for e in selected), context_event_ids=(),
                    source_object_ids=tuple(dict.fromkeys(o.object_id for o in sources)),
                    source_occurrence_ids=tuple(o.occurrence_id for o in sources),
                    start_onset=min(e.onset for e in selected), end_onset=max(e.end for e in selected),
                    hand=selected[0].hand, confidence=min([0.6, *(o.confidence for o in sources)]),
                    caveats=tuple(dict.fromkeys(("heuristic_musical_subdivision", *(c for o in sources for c in o.caveats)))),
                    kind=subdivision.kind, boundary_reason=subdivision.boundary_reason,
                ))
    return tuple(units)


def build_practice_structure(
    bundle: SemanticBundle, *, max_onsets: int = 4,
) -> tuple[tuple[MusicalPassage, ...], tuple[PracticeUnit, ...]]:
    """Build passages and overlapping practice units directly from events and occurrences.

    max_onsets is an experimental size policy, not a musical boundary rule.
    Simultaneous notes stay together. Windows overlap by one onset to support
    linking; barlines never split a selection. Explicit rests split sequences
    with hand/voice relevance.
    """
    if max_onsets < 2:
        raise ValueError("max_onsets must be at least two")
    if not bundle.events:
        return (), ()
    passages = _build_passages(bundle)
    if not passages:
        # No musical material to group
        return (), ()
    units = (*_build_units_for_passages(bundle, passages, max_onsets), *_build_musical_units(bundle))
    # Link passages to contained units: update practice_unit_ids
    # Need to recreate passages with updated practice_unit_ids (since units now known)
    updated_passages: list[MusicalPassage] = []
    for p in passages:
        primary_set = set(p.primary_event_ids)
        contained = tuple(u.unit_id for u in units if set(u.primary_event_ids) <= primary_set)
        if contained != p.practice_unit_ids:
            # recreate passage with updated ids
            updated_passages.append(MusicalPassage(
                passage_id=p.passage_id,
                label=p.label,
                primary_event_ids=p.primary_event_ids,
                context_event_ids=p.context_event_ids,
                source_object_ids=p.source_object_ids,
                source_occurrence_ids=p.source_occurrence_ids,
                practice_unit_ids=contained,
                start_onset=p.start_onset,
                end_onset=p.end_onset,
                hand=p.hand,
                confidence=p.confidence,
                caveats=p.caveats,
            ))
        else:
            updated_passages.append(p)
    return tuple(updated_passages), units
