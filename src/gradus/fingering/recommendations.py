"""Optional fingering recommendation research baseline (Phase F7).

This module only *proposes* assignments. It never writes to learner storage and
never overwrites existing learner input. It can be disabled by the caller.
"""
from __future__ import annotations

from typing import Any

from gradus.normalize.schema import WrittenNoteIR


def rule_based_proposals(
    score: Any,
    *,
    score_revision: str,
    user_id: str,
    piece_id: str | None = None,
    existing_annotations: list[dict[str, Any]] | None = None,
    disabled: bool = False,
) -> list[dict[str, Any]]:
    """Return proposed fingering assignments using a transparent baseline.

    The baseline assigns 1-5 cyclically by note order within each hand stream.
    Proposals are state='proposed' and origin='model'. If disabled, returns [].
    If a note already has an active/accepted learner assignment, no proposal is
    emitted for that note (never overwrite learner input).
    """
    if disabled:
        return []
    existing = existing_annotations or []
    protected = {
        a.get("source_note_id")
        for a in existing
        if a.get("deleted_at") is None and a.get("state") in ("active", "accepted")
        and a.get("user_id", user_id) == user_id
        and a.get("piece_id", piece_id) == piece_id
        and a.get("score_revision", score_revision) == score_revision
    }

    notes: list[WrittenNoteIR] = list(getattr(score, "written_notes", []) or [])
    # group by staff/hand for independent streams
    by_stream: dict[str, list[WrittenNoteIR]] = {}
    for n in notes:
        key = "right" if (n.hand == "right" or n.staff == 1) else "left" if (n.hand == "left" or n.staff == 2) else "unknown"
        by_stream.setdefault(key, []).append(n)
    for key in by_stream:
        by_stream[key].sort(key=lambda n: (n.onset, n.staff or 0, n.pitch_midi or 0))

    proposals: list[dict[str, Any]] = []
    for stream, stream_notes in by_stream.items():
        if stream == "unknown":
            continue
        for i, note in enumerate(stream_notes):
            if note.note_id in protected:
                continue
            finger = (i % 5) + 1
            proposals.append(
                {
                    "user_id": user_id,
                    "piece_id": piece_id,
                    "score_revision": score_revision,
                    "source_note_id": note.note_id,
                    "hand": stream,
                    "finger": finger,
                    "hand_provenance": "staff_default",
                    "origin": "model",
                    "state": "proposed",
                    "model_id": "rule_based_baseline",
                    "method": "cyclic_1_5",
                    "confidence": 0.3,
                    "reason": "baseline cyclic assignment; requires learner review",
                }
            )
    return proposals


def compare_proposals(proposals_a: list[dict[str, Any]], proposals_b: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare exact proposals, treating missing/abstained notes separately."""
    def index(proposals):
        out = {}
        for proposal in proposals:
            note_id = proposal.get("source_note_id")
            if note_id is not None:
                out.setdefault(note_id, set())
                finger = proposal.get("finger")
                if finger is not None and proposal.get("state") != "abstain":
                    out[note_id].add(finger)
        return out

    ids_a, ids_b = index(proposals_a), index(proposals_b)
    notes = set(ids_a) | set(ids_b)
    comparable = [note for note in notes if ids_a.get(note) and ids_b.get(note)]
    agree = sum(bool(ids_a[note] & ids_b[note]) for note in comparable)
    both_abstain = sum(not ids_a.get(note) and not ids_b.get(note) for note in notes)
    only_one_abstains = sum(bool(ids_a.get(note)) != bool(ids_b.get(note)) for note in notes)
    return {
        "agreement_count": agree,
        "comparable_notes": len(comparable),
        "total_notes": len(notes),
        "agreement_rate": (agree / len(comparable)) if comparable else 0.0,
        "both_abstain_count": both_abstain,
        "one_abstains_count": only_one_abstains,
    }
