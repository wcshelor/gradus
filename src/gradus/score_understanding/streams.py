"""Musical stream decomposition — voice/staff-aware, not hand-median reduction.

Identifies streams before assigning roles. Uses notated voice/staff as evidence,
without equating hand, staff, voice, and musical role. Preserves simultaneous parts
and octave doublings. Exposes ambiguity where separation is unclear.
"""
from __future__ import annotations

from collections import defaultdict
from fractions import Fraction

from .models import ScoreEvent

# Represent an ordered stream: list of onsets each with simultaneous events.
# Each onset maps to tuple of ScoreEvents simultaneous.

def build_streams(events: list[ScoreEvent]) -> dict[tuple, list[ScoreEvent]]:
    """Group events into streams keyed by (hand, staff, voice).

    - Uses notated voice/staff context as evidence.
    - Does not equate hand, staff, voice, and musical role: keys keep them separate.
    - Preserves simultaneous notes (chord tones, octave doublings) within stream.
    Returns dict key -> sorted list of events by onset.
    """
    streams: dict[tuple, list[ScoreEvent]] = defaultdict(list)
    for e in events:
        if e.is_rest or e.pitch_midi is None:
            continue
        key = (e.hand, e.staff, e.voice)
        streams[key].append(e)
    # sort each stream by onset, pitch, event_id
    for k, lst in streams.items():
        lst.sort(key=lambda x: (x.onset, x.pitch_midi or 0, x.event_id))
    return dict(streams)

def stream_ambiguity_notes(events: list[ScoreEvent]) -> list[str]:
    """Diagnose ambiguous separation: multiple voices same hand at overlapping time.

    Returns list of human-readable ambiguity notes.
    """
    # Check for hand having multiple voices with overlapping onsets
    by_hand: dict[str, dict[str, list[ScoreEvent]]] = defaultdict(lambda: defaultdict(list))
    for e in events:
        if e.is_rest:
            continue
        if e.hand in ("right", "left"):
            by_hand[e.hand][e.voice or "__none__"].append(e)
    notes: list[str] = []
    for hand, voice_map in by_hand.items():
        if len(voice_map) >= 2:
            # Check temporal overlap: if time spans intersect
            spans = {}
            for v, evs in voice_map.items():
                if not evs:
                    continue
                spans[v] = (min(x.onset for x in evs), max(x.end for x in evs))
            voices = list(spans.keys())
            overlapping = False
            for i in range(len(voices)):
                for j in range(i + 1, len(voices)):
                    a0, a1 = spans[voices[i]]
                    b0, b1 = spans[voices[j]]
                    if not (a1 <= b0 or b1 <= a0):
                        overlapping = True
            if overlapping:
                notes.append(f"{hand} hand has {len(voice_map)} notated voices with overlapping time; separation relies on voice/staff evidence")
    # Also check single voice but chordal simultaneity where melody vs inner ambiguous
    for key, lst in build_streams(events).items():
        # if stream has many onsets with 3+ notes at same onset, top vs inner ambiguous unless contextual
        groups: dict[Fraction, list[ScoreEvent]] = defaultdict(list)
        for e in lst:
            groups[e.onset].append(e)
        chordal_onsets = sum(1 for v in groups.values() if len(v) >= 3)
        if chordal_onsets >= 3 and len(groups) >= 4:
            hand, staff, voice = key
            # Could be melody embedded in chords ambiguous
            pass  # not adding generic note; specific detectors will expose
    return notes

def ordered_events_for_stream(stream_events: list[ScoreEvent]) -> list[tuple[Fraction, tuple[ScoreEvent, ...]]]:
    """Return ordered (onset, simultaneous events tuple) for a stream.

    Preserves simultaneity and ordering, including octave doublings and repeated attacks.
    Tie-collapsed logical identity already ensures tied continuations are not repeated attacks.
    """
    groups: dict[Fraction, list[ScoreEvent]] = defaultdict(list)
    for e in stream_events:
        groups[e.onset].append(e)
    ordered: list[tuple[Fraction, tuple[ScoreEvent, ...]]] = []
    for onset in sorted(groups.keys()):
        evts = tuple(sorted(groups[onset], key=lambda x: (x.pitch_midi or 0, x.event_id)))
        ordered.append((onset, evts))
    return ordered

def pitch_sequence_for_stream(stream_events: list[ScoreEvent]) -> list[tuple[Fraction, tuple[int, ...], tuple[str, ...]]]:
    """Return sequence of (onset, tuple of pitches sorted, tuple of event ids) preserving doublings.

    Unlike median-per-onset, this keeps all constituent pitches at onset.
    """
    seq: list[tuple[Fraction, tuple[int, ...], tuple[str, ...]]] = []
    for onset, evts in ordered_events_for_stream(stream_events):
        mids = tuple(sorted(e.pitch_midi for e in evts if e.pitch_midi is not None))
        ids = tuple(e.event_id for e in evts)
        if mids:
            seq.append((onset, mids, ids))
    return seq


def melodic_candidates(events):
    """Yield register-ranked candidate lines, never a confirmed melody role.

    Preserve pure octave doublings together. In other chords retain each rank
    as an alternative line; rank changes/absent ranks are ambiguous and missing
    ranks break continuity. No fingering or cross-staff reassignment is inferred.
    """
    for key, stream in build_streams(events).items():
        ordered = ordered_events_for_stream(stream)
        pure_octaves = all(len(group) > 1 and len({e.pitch_midi % 12 for e in group}) == 1
                           for _, group in ordered)
        lanes = 1 if pure_octaves else max(len(group) for _, group in ordered)
        ambiguity = ("register_rank_candidate_role_unresolved",) if lanes > 1 else ("musical_role_unresolved",)
        for lane in range(lanes):
            sequence = []
            for _, group in ordered:
                descending = tuple(sorted(group, key=lambda e: (-e.pitch_midi, e.event_id)))
                chosen = descending if pure_octaves else descending[lane:lane + 1]
                if not chosen:
                    if sequence:
                        yield key, lane, sequence, ambiguity
                    sequence = []
                    continue
                context = tuple(e for e in group if e not in chosen)
                sequence.append((chosen, context))
            if sequence:
                yield key, lane, sequence, ambiguity


def split_candidate(sequence, key, events, spans):
    """Split before extraction: relevant rests, explicit phrases, longer slurs.

    Two-note slurs remain articulation evidence. Longer slurs are heuristic
    grouping boundaries, not assertions that they are musical phrases.
    """
    hand, staff, voice = key
    cuts = {0: "stream_start", len(sequence): "stream_end"}
    for i in range(1, len(sequence)):
        previous = max(e.end for e in sequence[i - 1][0])
        onset = min(e.onset for e in sequence[i][0])
        for rest in events:
            if not rest.is_rest or rest.duration <= 0:
                continue
            if any(a is not None and b is not None and a != b
                   for a, b in ((hand, rest.hand), (staff, rest.staff), (voice, rest.voice))):
                continue
            if previous <= rest.onset < onset and rest.end > previous:
                cuts[i] = "stream_rest"
    ids = {e.event_id for group, _ in sequence for e in group}
    for span in spans:
        if span.staff != staff or span.voice != voice:
            continue
        if not (set(span.start_event_ids) & ids and set(span.stop_event_ids) & ids):
            continue
        inside = [i for i, (group, _) in enumerate(sequence)
                  if span.start <= group[0].onset <= span.stop]
        if not inside or (span.kind == "slur" and len(inside) < 4):
            continue
        # An endpoint inside a tied logical event must not create a new attack.
        start_index = next((i for i, (g, _) in enumerate(sequence) if g[0].onset >= span.start), len(sequence))
        stop_index = next((i for i, (g, _) in enumerate(sequence) if g[0].onset > span.stop), len(sequence))
        if any(e.event_id in span.start_event_ids and e.onset == span.start
               for group, _ in sequence for e in group):
            cuts.setdefault(start_index, f"{span.kind}_group_start")
        cuts.setdefault(stop_index, f"{span.kind}_group_end")
    indices = sorted(cuts)
    for start, end in zip(indices, indices[1:]):
        if start < end:
            yield sequence[start:end], cuts[start], cuts[end]
