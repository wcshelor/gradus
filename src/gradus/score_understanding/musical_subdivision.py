"""Native, evidence-based subdivision of pitched event streams.

These are heuristic musical boundaries, independent of practice-window size and
legacy chunks. Each result retains simultaneous events and its boundary reason.
"""
from dataclasses import dataclass
from fractions import Fraction
from statistics import median

from .models import ScoreEvent


@dataclass(frozen=True, slots=True)
class MusicalSubdivision:
    kind: str
    events: tuple[ScoreEvent, ...]
    boundary_reason: str


def subdivide_pitched_stream(events: tuple[ScoreEvent, ...]) -> tuple[MusicalSubdivision, ...]:
    groups: dict[Fraction, list[ScoreEvent]] = {}
    for event in events:
        if not event.is_rest and event.pitch_midi is not None:
            groups.setdefault(event.onset, []).append(event)
    ordered = [tuple(sorted(groups[o], key=lambda e: e.event_id)) for o in sorted(groups)]
    if len(ordered) < 3:
        return ()
    pitches = [median(e.pitch_midi for e in group) for group in ordered]
    intervals = [b - a for a, b in zip(pitches, pitches[1:])]
    boundaries = {0: "start", len(ordered): "end"}
    from .marking_spans import build_marking_spans
    spans, _ = build_marking_spans(events)
    for span in spans:
        relevant = [i for i, group in enumerate(ordered)
                    if span.start <= group[0].onset <= span.stop
                    and any(e.staff == span.staff and e.voice == span.voice for e in group)]
        if relevant and (span.kind == "phrase" or len(relevant) >= 4):
            boundaries[relevant[0]] = f"{span.kind}_group_start"
            boundaries[relevant[-1] + 1] = f"{span.kind}_group_end"
    turns = []
    anchor = 0
    for i, interval in enumerate(intervals):
        following = ordered[i + 1]
        # Slur/phrase boundaries are musically supported per-stream (not whole-texture split)
        # Distinguish slur vs phrase via separate flags; slurs are grouping evidence, not automatically phrase.
        if any(e.phrase_stop for e in ordered[i]):
            boundaries[i + 1] = "phrase_mark_end"
            anchor = i + 1
        elif any(e.phrase_start for e in following):
            boundaries[i + 1] = "phrase_mark"
            anchor = i + 1
        elif interval < -5 and i >= 1 and intervals[i - 1] > 0:
            # Leap drop after ascent — musically supported reset, exposes reason
            boundaries[i + 1] = "contour_reset_or_leap_drop"
            anchor = i + 1
        elif i >= 1 and i not in boundaries and interval * intervals[i - 1] < 0:
            # Contour reversal: valid for generic cell subdivision, but must not be treated as phrase boundary alone.
            # Keep as cell boundary with explicit turn reason, not phrase_mark.
            boundaries[i] = "contour_turn"
            turns.append(i)
            anchor = i
        elif i - anchor >= 3 and i + 2 <= len(intervals):
            pattern = intervals[anchor:anchor + 2]
            # Constant-step runs alone do not establish repeated musical cells.
            if len(set(pattern)) > 1 and intervals[i:i + 2] == pattern:
                boundaries[i] = "repeated_interval_pattern"
                anchor = i
    if len(boundaries) == 2:
        return ()
    out = []
    cuts = sorted(boundaries)
    for start, stop in zip(cuts, cuts[1:]):
        end = stop + 1 if boundaries[stop] == "contour_turn" else stop
        selected = tuple(e for group in ordered[start:end] for e in group)
        if not selected:
            continue
        motion = [x for x in intervals[start:end - 1] if x]
        kind = "ascent" if motion and all(x > 0 for x in motion) else "descent" if motion and all(x < 0 for x in motion) else "cell"
        out.append(MusicalSubdivision(kind, selected, boundaries[start]))
    for pivot in turns:
        out.append(MusicalSubdivision("turn", tuple(e for group in ordered[pivot - 1:pivot + 2] for e in group), "contour_turn"))
    out.append(MusicalSubdivision("landing", ordered[-1], "final_onset"))
    return tuple(out)
