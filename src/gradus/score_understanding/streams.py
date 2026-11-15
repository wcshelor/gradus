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
    """Candidate lines with explicit doubling and conservative inner continuity.

    An added chord tone must not turn an octave partner into an inner line by
    changing its rank. Written streams remain alternatives, not principal roles.
    """
    for key, stream in build_streams(events).items():
        ordered = ordered_events_for_stream(stream)
        primary = []
        remaining_groups = []
        for _, group in ordered:
            descending = tuple(sorted(group, key=lambda e: (-e.pitch_midi, e.event_id)))
            top = descending[0]
            partners = tuple(e for e in descending[1:] if top.pitch_midi-e.pitch_midi == 12)
            chosen = (top, *partners)
            remaining = tuple(e for e in descending if e not in chosen)
            primary.append((chosen, remaining))
            remaining_groups.append((remaining, descending))
        yield key, 0, primary, ("upper_candidate_role_unresolved",)
        lanes = max((len(group) for group, _ in remaining_groups), default=0)
        sequences = [[] for _ in range(lanes)]
        previous = [None] * lanes
        for available, context in remaining_groups:
            available = list(available)
            # Existing lines get their nearest continuation before new lines
            # start. Missing attacks end a candidate; no events are invented.
            for lane in range(lanes):
                chosen = min(available, key=lambda e: (
                    abs(e.pitch_midi-previous[lane]) if previous[lane] is not None else -e.pitch_midi,
                    -e.pitch_midi, e.event_id), default=None)
                if chosen is not None and previous[lane] is not None and abs(chosen.pitch_midi-previous[lane]) > 7:
                    chosen = None
                if chosen is None:
                    if sequences[lane]:
                        yield key, lane+1, sequences[lane], ("inner_continuity_candidate_role_unresolved",)
                    sequences[lane] = []
                    previous[lane] = None
                    continue
                available.remove(chosen)
                previous[lane] = chosen.pitch_midi
                sequences[lane].append(((chosen,), tuple(e for e in context if e != chosen)))
        for lane, sequence in enumerate(sequences):
            if sequence:
                yield key, lane+1, sequence, ("inner_continuity_candidate_role_unresolved",)


def main_melody_streams(events):
    """Add a conservative upper-line bridge across changing written labels.

    This is an inference view only: source staff, voice and event IDs are never
    changed. Large register jumps, long gaps and lower-only attacks under a
    sustaining upper note do not establish a bridge. Original streams remain
    available for counterpoint and for the existing register competition.
    """
    streams = build_streams(events)
    by_staff = defaultdict(list)
    for event in events:
        if event.hand == "right" and not event.is_rest and not event.is_grace and event.pitch_midi is not None:
            by_staff[(event.hand, event.staff)].append(event)
    for (hand, staff), notes in by_staff.items():
        ordered = ordered_events_for_stream(notes)
        sequence = []
        runs = []
        previous = None
        for onset, group in ordered:
            top = max(group, key=lambda e: (e.pitch_midi, e.event_id))
            if previous is not None and previous.end > onset and top.voice != previous.voice and top.pitch_midi < previous.pitch_midi:
                continue
            if previous is not None and (onset-previous.end > 1 or abs(top.pitch_midi-previous.pitch_midi) > 5):
                runs.append(sequence)
                sequence = []
            sequence.append((top, group))
            previous = top
        runs.append(sequence)
        for index, run in enumerate(runs):
            if len(run) >= 4 and len({top.voice for top, _ in run}) > 1:
                # Virtual candidate keys are inference metadata, never written
                # voice labels. Separate keys preserve earlier coherent groups.
                streams[(hand, staff, ('upper_bridge', index))] = [event for _, group in run for event in group]
    return streams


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
