"""Score-visible sustained short-note streams, without inferred fingering."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from gradus.features._common import feature_record, score_duration_quarters
from gradus.features.base import FeatureRecord
from gradus.normalize.schema import LogicalNoteIR, ScoreIR

FEATURE_ID = "passagework.sustained_short_note_demand"
SHORT_VALUE = Fraction(1, 2)  # eighth note or shorter, in quarter-note units
MAX_GAP = Fraction(1)  # a one-beat interruption separates longer phrases


@dataclass(frozen=True)
class PassageworkRun:
    hand: str
    start: Fraction
    end: Fraction
    note_ids: tuple[str, ...]
    evidence_note_ids: tuple[str, ...]
    pitch_range: int
    mean_interval: float
    score: float


def detect_runs(score: ScoreIR, hand: str) -> list[PassageworkRun]:
    """Find sequential short attacks; distinct-pitch chords break a run.

    Multiple voices may notate the same piano key at the same onset with
    different durations.  That is one keyboard attack for passagework
    continuity, while every source identity remains available as evidence.
    """
    if hand not in {"left", "right"}:
        raise ValueError("hand must be left or right")
    by_onset: dict[Fraction, list[LogicalNoteIR]] = {}
    for note in score.logical_notes:
        if note.hand == hand and 0 < note.duration <= SHORT_VALUE:
            by_onset.setdefault(note.onset, []).append(note)

    streams: list[list[tuple[LogicalNoteIR, tuple[str, ...]]]] = []
    current: list[tuple[LogicalNoteIR, tuple[str, ...]]] = []
    for onset in sorted(by_onset):
        notes = by_onset[onset]
        pitches = {note.pitch_midi for note in notes}
        if len(pitches) != 1:
            if current:
                streams.append(current)
            current = []
            continue
        # Prefer the shortest member as the moving-line representative; retain
        # all coincident source IDs separately for provenance.
        note = min(notes, key=lambda item: (item.duration, item.note_id))
        evidence_ids = tuple(sorted(item.note_id for item in notes))
        if current and onset - current[-1][0].onset > MAX_GAP:
            streams.append(current)
            current = []
        current.append((note, evidence_ids))
    if current:
        streams.append(current)

    duration = score_duration_quarters(score)
    runs: list[PassageworkRun] = []
    for attacks in streams:
        if len(attacks) < 6 or duration <= 0:
            continue
        notes = [attack[0] for attack in attacks]
        span = notes[-1].onset + notes[-1].duration - notes[0].onset
        if span <= 0:
            continue
        pitches = [n.pitch_midi for n in notes]
        intervals = [abs(b - a) for a, b in zip(pitches, pitches[1:])]
        pitch_range = max(pitches) - min(pitches)
        mean_interval = sum(intervals) / len(intervals)
        # Each factor is bounded: a lone flourish, a slow line, or one large
        # jump cannot substitute for sustained short-note activity.
        activity = min(1.0, len(notes) / 12) * min(1.0, len(notes) / float(span) / 2.5)
        continuity = min(1.0, float(span / duration) / 0.7)
        travel = 0.7 * min(1.0, pitch_range / 24) + 0.3 * min(1.0, mean_interval / 6)
        value = activity * continuity * (0.72 + 0.28 * travel)
        evidence_note_ids = tuple(
            note_id for _representative, source_ids in attacks for note_id in source_ids
        )
        runs.append(PassageworkRun(
            hand,
            notes[0].onset,
            notes[-1].onset + notes[-1].duration,
            tuple(n.note_id for n in notes),
            evidence_note_ids,
            pitch_range,
            mean_interval,
            value,
        ))
    return runs


def extract(score: ScoreIR) -> list[FeatureRecord]:
    records = []
    notes_by_id = {n.note_id: n for n in score.logical_notes}
    for hand in ("left", "right"):
        runs = detect_runs(score, hand)
        strongest = max(runs, key=lambda run: run.score, default=None)
        evidence = [notes_by_id[nid] for nid in strongest.evidence_note_ids] if strongest else []
        records.append(feature_record(FEATURE_ID, value=strongest.score if strongest else 0.0,
                                      units="bounded_demand", events=evidence,
                                      scope="hand", scope_ref=hand,
                                      diagnostics=([f"run_note_ids:{','.join(strongest.note_ids)}",
                                                    f"pitch_range_semitones:{strongest.pitch_range}"]
                                                   if strongest else [])))
    return records
