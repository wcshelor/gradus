"""Deterministic fingering-aware descriptors and candidates (Phase F4).

Measurements and named interpretations are kept separate. No composite
difficulty score is produced.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from fractions import Fraction
from typing import Any

from gradus.normalize.schema import WrittenNoteIR


@dataclass
class FingerTransition:
    transition_id: str
    hand: str
    from_note_id: str
    to_note_id: str
    from_event_id: str | None
    to_event_id: str | None
    from_pitch: int | None
    to_pitch: int | None
    pitch_interval: int | None
    from_finger: int | None
    to_finger: int | None
    finger_change: int | None
    from_onset: str
    to_onset: str
    elapsed: str
    overlap: bool
    same_finger: bool
    hand_provenance: str
    annotation_revision: int | None
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FingeringCandidate:
    candidate_id: str
    kind: str
    hand: str | None
    note_ids: list[str]
    event_ids: list[str]
    reason: str
    caveat: str
    confidence: float
    measurements: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FingeringAnalysisResult:
    state: str  # complete | partial | missing_fingering | unresolved_hand
    score_revision: str
    annotation_revision: int | None
    transitions: list[FingerTransition]
    candidates: list[FingeringCandidate]
    chord_summaries: list[dict[str, Any]]
    finger_use: dict[str, Any]
    repeated_finger_patterns: list[dict[str, Any]]
    substitutions: list[dict[str, Any]]
    diagnostics: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "score_revision": self.score_revision,
            "annotation_revision": self.annotation_revision,
            "transitions": [t.to_dict() for t in self.transitions],
            "candidates": [c.to_dict() for c in self.candidates],
            "chord_summaries": self.chord_summaries,
            "finger_use": self.finger_use,
            "repeated_finger_patterns": self.repeated_finger_patterns,
            "substitutions": self.substitutions,
            "diagnostics": self.diagnostics,
        }


def _note_event_map(bundle) -> dict[str, str]:
    m: dict[str, str] = {}
    if bundle is None:
        return m
    for ev in getattr(bundle, "events", ()) or ():
        for nid in getattr(ev, "source_note_ids", ()) or ():
            m.setdefault(nid, ev.event_id)
    return m


def _active_annotation(annotations: list[dict], note_id: str) -> dict | None:
    cands = [a for a in annotations if a.get("source_note_id") == note_id and a.get("deleted_at") is None]
    if not cands:
        return None
    for a in cands:
        if a.get("state") in ("active", "accepted"):
            return a
    return cands[0]


def analyze_fingering(score, score_revision: str, annotations: list[dict], *, bundle=None, current_score_revision: str | None = None) -> FingeringAnalysisResult:
    diagnostics: list[str] = []
    notes: list[WrittenNoteIR] = list(getattr(score, "written_notes", []) or [])
    note_by_id = {n.note_id: n for n in notes}
    event_map = _note_event_map(bundle)

    # stale check
    stale = current_score_revision is not None and current_score_revision != score_revision
    if stale:
        diagnostics.append("stale score revision: analysis uses provided revision")

    # resolve assignments
    resolved: dict[str, dict] = {}
    for n in notes:
        ann = _active_annotation(annotations, n.note_id)
        if ann is not None:
            resolved[n.note_id] = ann

    if not resolved:
        diagnostics.append("missing fingering: no learner/model assignments for this score revision")
        return FingeringAnalysisResult(
            state="missing_fingering",
            score_revision=score_revision,
            annotation_revision=None,
            transitions=[],
            candidates=[],
            chord_summaries=[],
            finger_use={},
            repeated_finger_patterns=[],
            substitutions=[],
            diagnostics=diagnostics,
        )

    # annotation revision (max)
    ann_revs = [a.get("annotation_revision") for a in resolved.values() if a.get("annotation_revision") is not None]
    ann_rev = max(ann_revs) if ann_revs else None

    # hand provenance uncertainty
    unresolved_notes = [nid for nid, a in resolved.items() if a.get("hand") == "unresolved" or a.get("hand_provenance") in ("unresolved", "staff_default")]
    # staff_default is a default, not confirmed; track
    staff_default_notes = [nid for nid, a in resolved.items() if a.get("hand_provenance") == "staff_default"]

    # build per-hand streams of resolved assignments
    by_hand: dict[str, list[tuple[WrittenNoteIR, dict]]] = {"left": [], "right": []}
    for nid, ann in resolved.items():
        note = note_by_id.get(nid)
        if note is None:
            continue
        hand = ann.get("hand")
        if hand in ("left", "right"):
            by_hand[hand].append((note, ann))

    for hand in ("left", "right"):
        by_hand[hand].sort(key=lambda x: (x[0].onset, x[0].staff or 0, x[0].pitch_midi or 0))

    # transitions
    transitions: list[FingerTransition] = []
    t_counter = 0
    for hand in ("left", "right"):
        stream = by_hand[hand]
        for i in range(len(stream) - 1):
            n1, a1 = stream[i]
            n2, a2 = stream[i + 1]
            t_counter += 1
            pitch_interval = None
            if n1.pitch_midi is not None and n2.pitch_midi is not None:
                pitch_interval = n2.pitch_midi - n1.pitch_midi
            f1 = a1.get("finger")
            f2 = a2.get("finger")
            finger_change = None
            if f1 is not None and f2 is not None:
                finger_change = f2 - f1
            elapsed = n2.onset - n1.onset
            overlap = not (n1.onset + n1.duration <= n2.onset or n2.onset + n2.duration <= n1.onset)
            same_finger = f1 is not None and f1 == f2
            transitions.append(
                FingerTransition(
                    transition_id=f"ft:{hand}:{n1.note_id}:{n2.note_id}",
                    hand=hand,
                    from_note_id=n1.note_id,
                    to_note_id=n2.note_id,
                    from_event_id=event_map.get(n1.note_id),
                    to_event_id=event_map.get(n2.note_id),
                    from_pitch=n1.pitch_midi,
                    to_pitch=n2.pitch_midi,
                    pitch_interval=pitch_interval,
                    from_finger=f1,
                    to_finger=f2,
                    finger_change=finger_change,
                    from_onset=str(n1.onset),
                    to_onset=str(n2.onset),
                    elapsed=str(elapsed),
                    overlap=overlap,
                    same_finger=same_finger,
                    hand_provenance=a2.get("hand_provenance", "unresolved"),
                    annotation_revision=a2.get("annotation_revision"),
                    reason=f"successive {hand}-hand attacks: pitch interval {pitch_interval}, finger {f1}->{f2}, elapsed {elapsed}",
                )
            )

    # repeated finger patterns
    repeated_patterns: list[dict[str, Any]] = []
    for t in transitions:
        if t.same_finger:
            repeated_patterns.append(
                {
                    "note_ids": [t.from_note_id, t.to_note_id],
                    "event_ids": [x for x in (t.from_event_id, t.to_event_id) if x],
                    "hand": t.hand,
                    "finger": t.from_finger,
                    "reason": "same finger used on two successive attacks",
                }
            )

    # candidates
    candidates: list[FingeringCandidate] = []
    c_counter = 0
    # relocation candidates: large pitch move in short time
    for t in transitions:
        if t.pitch_interval is None:
            continue
        large = abs(t.pitch_interval) >= 7
        short = _fraction(t.elapsed) <= 1  # <= 1 quarter? elapsed in quarters? onset units; compare numeric
        # elapsed is Fraction string; convert
        try:
            short = Fraction(t.elapsed) <= 1
        except Exception:
            short = False
        if large and short:
            c_counter += 1
            candidates.append(
                FingeringCandidate(
                    candidate_id=f"relocation:{c_counter}",
                    kind="reposition_candidate",
                    hand=t.hand,
                    note_ids=[t.from_note_id, t.to_note_id],
                    event_ids=[x for x in (t.from_event_id, t.to_event_id) if x],
                    reason=f"same-hand pitch move of {t.pitch_interval} semitones in {t.elapsed}",
                    caveat="score/fingering pattern, not measured hand travel",
                    confidence=0.6,
                    measurements={"pitch_interval": t.pitch_interval, "elapsed": t.elapsed, "fingers": [t.from_finger, t.to_finger]},
                )
            )
    # thumb-pass candidates
    for t in transitions:
        if t.pitch_interval is None or t.from_finger is None or t.to_finger is None:
            continue
        ascending = t.pitch_interval > 0
        descending = t.pitch_interval < 0
        thumb_under = ascending and t.from_finger > t.to_finger and t.to_finger == 1
        thumb_over = descending and t.from_finger < t.to_finger and t.to_finger == 1
        if thumb_under or thumb_over:
            c_counter += 1
            kind = "thumb_pass_candidate"
            candidates.append(
                FingeringCandidate(
                    candidate_id=f"thumb_pass:{c_counter}",
                    kind=kind,
                    hand=t.hand,
                    note_ids=[t.from_note_id, t.to_note_id],
                    event_ids=[x for x in (t.from_event_id, t.to_event_id) if x],
                    reason=f"finger order reverses relative to pitch direction ({t.from_finger}->{t.to_finger}, interval {t.pitch_interval})",
                    caveat="consistent with thumb passing, not confirmed physical motion",
                    confidence=0.55,
                    measurements={"pitch_interval": t.pitch_interval, "fingers": [t.from_finger, t.to_finger]},
                )
            )
    # hand-register crossover candidates
    # overlapping notes between left and right with crossing/overlapping register
    left_notes = [x[0] for x in by_hand["left"]]
    right_notes = [x[0] for x in by_hand["right"]]
    for ln in left_notes:
        for rn in right_notes:
            # temporal overlap
            if ln.onset < rn.onset + rn.duration and rn.onset < ln.onset + ln.duration:
                if ln.pitch_midi is not None and rn.pitch_midi is not None and ln.pitch_midi >= rn.pitch_midi:
                    c_counter += 1
                    candidates.append(
                        FingeringCandidate(
                            candidate_id=f"hand_crossover:{c_counter}",
                            kind="hand_register_crossover_candidate",
                            hand=None,
                            note_ids=[ln.note_id, rn.note_id],
                            event_ids=[x for x in (event_map.get(ln.note_id), event_map.get(rn.note_id)) if x],
                            reason=f"left-hand pitch {ln.pitch_midi} is not below right-hand pitch {rn.pitch_midi} during overlapping notes",
                            caveat="register/time evidence only; no physical trajectory claimed",
                            confidence=0.6,
                            measurements={"left_pitch": ln.pitch_midi, "right_pitch": rn.pitch_midi, "onsets": [str(ln.onset), str(rn.onset)]},
                        )
                    )

    # chord fingering summaries
    chord_summaries: list[dict[str, Any]] = []
    # group written notes by onset
    by_onset: dict[Fraction, list[WrittenNoteIR]] = {}
    for n in notes:
        by_onset.setdefault(n.onset, []).append(n)
    for onset, grp in by_onset.items():
        if len(grp) < 2:
            continue
        # only if at least one resolved assignment
        resolved_members = [n for n in grp if n.note_id in resolved]
        if not resolved_members:
            continue
        fingers = [resolved[n.note_id].get("finger") for n in resolved_members]
        pitches = [n.pitch_midi for n in grp if n.pitch_midi is not None]
        span = (max(pitches) - min(pitches)) if len(pitches) >= 2 else 0
        missing = [f for f in (1, 2, 3, 4, 5) if f not in [x for x in fingers if x is not None]]
        dupes = len(fingers) - len(set(x for x in fingers if x is not None))
        chord_summaries.append(
            {
                "onset": str(onset),
                "note_ids": [n.note_id for n in grp],
                "event_ids": [x for x in (event_map.get(n.note_id) for n in grp) if x],
                "hands": {n.note_id: resolved.get(n.note_id, {}).get("hand") for n in grp},
                "fingers": {n.note_id: resolved.get(n.note_id, {}).get("finger") for n in grp},
                "pitch_span": span,
                "missing_fingers": missing,
                "duplicate_finger_count": dupes,
            }
        )

    # finger use summary
    finger_use: dict[str, Any] = {"left": {}, "right": {}, "unknown": {}}
    for nid, ann in resolved.items():
        hand = ann.get("hand")
        if hand not in ("left", "right"):
            hand = "unknown"
        f = ann.get("finger")
        key = str(f) if f is not None else "unassigned"
        finger_use[hand][key] = finger_use[hand].get(key, 0) + 1
    # rapid transitions count per finger
    rapid = {}
    for t in transitions:
        if t.finger_change is not None and t.finger_change != 0:
            rapid.setdefault(str(t.from_finger), 0)
            rapid[str(t.from_finger)] = rapid.get(str(t.from_finger), 0) + 1
    finger_use["rapid_transition_counts"] = rapid

    # substitutions
    substitutions: list[dict[str, Any]] = []
    # from source printed
    for n in notes:
        for f in getattr(n, "source_fingerings", ()) or ():
            if getattr(f, "substitution", False) or getattr(f, "alternate", False):
                substitutions.append(
                    {
                        "note_id": n.note_id,
                        "event_id": event_map.get(n.note_id),
                        "kind": "substitution" if getattr(f, "substitution", False) else "alternate",
                        "value_text": f.value_text,
                        "parsed_finger": f.parsed_finger,
                    }
                )
    # from annotations with substitution? none specific; include state proposed alternates? skip.

    # unresolved hand handling: suppress hand-specific candidates if all unresolved? 
    # If some staff defaults, add diagnostic.
    if staff_default_notes:
        diagnostics.append(f"staff_default hand provenance used for notes: {', '.join(staff_default_notes)}; hand-specific claims may be uncertain")
    unresolved_hand_state = "complete"
    if not resolved:
        unresolved_hand_state = "missing_fingering"
    elif all(a.get("hand") == "unresolved" for a in resolved.values()):
        unresolved_hand_state = "unresolved_hand"
        # suppress hand-specific candidates
        candidates = [c for c in candidates if c.hand is not None]
        transitions = []
        diagnostics.append("unresolved hand assignments: hand-specific claims suppressed")
    elif unresolved_notes:
        unresolved_hand_state = "partial"

    # sort for determinism
    transitions.sort(key=lambda t: (t.hand, t.from_onset, t.from_note_id))
    candidates.sort(key=lambda c: (c.kind, c.candidate_id))
    chord_summaries.sort(key=lambda c: c["onset"])
    repeated_patterns.sort(key=lambda p: (p["hand"], p["note_ids"]))

    return FingeringAnalysisResult(
        state=unresolved_hand_state,
        score_revision=score_revision,
        annotation_revision=ann_rev,
        transitions=transitions,
        candidates=candidates,
        chord_summaries=chord_summaries,
        finger_use=finger_use,
        repeated_finger_patterns=repeated_patterns,
        substitutions=substitutions,
        diagnostics=diagnostics,
    )


def _fraction(value: Any) -> Fraction:
    if isinstance(value, Fraction):
        return value
    return Fraction(str(value))
