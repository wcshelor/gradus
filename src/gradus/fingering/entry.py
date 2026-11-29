"""Service-level support for the Enter fingering popup (Phase F3).

This module keeps the entry state, note ordering, and save/reload logic out of
the browser. The GUI is expected to call these helpers; the same helpers are
used by service tests.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from gradus.learner_context.fingering_store import FingeringStore
from gradus.normalize.schema import WrittenNoteIR


def default_hand_for_note(note: WrittenNoteIR) -> tuple[str, str]:
    """Return (hand, provenance) using staff-based defaults."""
    if note.hand in ("left", "right"):
        prov = "source_convention" if note.hand_confidence and note.hand_confidence != "staff" else "staff_default"
        return note.hand, prov
    if note.staff == 1:
        return "right", "staff_default"
    if note.staff == 2:
        return "left", "staff_default"
    return "unresolved", "unresolved"


@dataclass
class FingeringSlot:
    note_id: str
    pitch_midi: int | None
    onset: Fraction
    staff: int | None
    hand_default: str
    hand_provenance_default: str
    imported_marks: list[dict[str, Any]] = field(default_factory=list)
    learner_assignment: dict[str, Any] | None = None


@dataclass
class FingeringEntrySession:
    revision: str
    user_id: str
    piece_id: str | None
    slots: list[FingeringSlot]
    assignments: dict[str, dict[str, Any]] = field(default_factory=dict)
    active_index: int = 0
    history: list[dict[str, Any]] = field(default_factory=list)
    stale: bool = False

    def __post_init__(self) -> None:
        # Seed working assignments from existing learner annotations.
        for slot in self.slots:
            if slot.learner_assignment is not None:
                self.assignments[slot.note_id] = dict(slot.learner_assignment)

    def _push_history(self) -> None:
        self.history.append(
            {
                "assignments": copy.deepcopy(self.assignments),
                "active_index": self.active_index,
            }
        )

    def _advance_to_next_unassigned(self, start: int) -> None:
        idx = start + 1
        while idx < len(self.slots) and self.slots[idx].note_id in self.assignments:
            idx += 1
        if idx < len(self.slots):
            self.active_index = idx
        else:
            # stay at end
            self.active_index = min(len(self.slots), start + 1)

    def active_slot(self) -> FingeringSlot | None:
        if 0 <= self.active_index < len(self.slots):
            return self.slots[self.active_index]
        return None

    def set_finger(self, finger: int, hand: str | None = None) -> dict[str, Any] | None:
        slot = self.active_slot()
        if slot is None:
            return None
        if finger not in (1, 2, 3, 4, 5):
            return None
        self._push_history()
        current_hand = hand
        if current_hand is None:
            current_hand = self.assignments.get(slot.note_id, {}).get("hand", slot.hand_default)
        provenance = "learner" if hand is not None else self.assignments.get(slot.note_id, {}).get("hand_provenance", slot.hand_provenance_default)
        if hand is not None:
            provenance = "learner"
        self.assignments[slot.note_id] = {
            "finger": finger,
            "hand": current_hand,
            "hand_provenance": provenance,
            "state": "active",
        }
        self._advance_to_next_unassigned(self.active_index)
        return self.assignments[slot.note_id]

    def skip(self) -> None:
        if self.active_slot() is None:
            return
        self._push_history()
        self._advance_to_next_unassigned(self.active_index)

    def select_note(self, note_id: str) -> bool:
        for idx, slot in enumerate(self.slots):
            if slot.note_id == note_id:
                self._push_history()
                self.active_index = idx
                return True
        return False

    def back(self) -> bool:
        if self.active_index <= 0:
            return False
        self._push_history()
        self.active_index -= 1
        return True

    def undo(self) -> bool:
        if not self.history:
            return False
        snap = self.history.pop()
        self.assignments = copy.deepcopy(snap["assignments"])
        self.active_index = snap["active_index"]
        return True

    def clear(self) -> None:
        self._push_history()
        self.assignments.clear()
        self.active_index = 0

    def finish(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self.assignments)

    def save(self, store: FingeringStore, current_score_revision: str | None = None) -> list[dict[str, Any]]:
        if current_score_revision is not None and current_score_revision != self.revision:
            self.stale = True
            raise ValueError("stale score revision")
        saved = []
        for note_id, data in self.assignments.items():
            slot = next((s for s in self.slots if s.note_id == note_id), None)
            rec = store.create(
                user_id=self.user_id,
                score_revision=self.revision,
                source_note_id=note_id,
                hand=data.get("hand", slot.hand_default if slot else "unresolved"),
                finger=data.get("finger"),
                hand_provenance=data.get("hand_provenance", "learner"),
                origin="learner",
                state=data.get("state", "active"),
                piece_id=self.piece_id,
                semantic_event_id=None,
                valid_source_note_ids={s.note_id for s in self.slots},
                current_score_revision=self.revision,
            )
            saved.append(rec)
        return saved

    def reload(self, store: FingeringStore, current_score_revision: str | None = None) -> None:
        if current_score_revision is not None and current_score_revision != self.revision:
            self.stale = True
            return
        rows = store.list(self.user_id, score_revision=self.revision)
        self.assignments.clear()
        for row in rows:
            if row.get("deleted_at") is not None:
                continue
            self.assignments[row["source_note_id"]] = {
                "finger": row.get("finger"),
                "hand": row.get("hand", "unresolved"),
                "hand_provenance": row.get("hand_provenance", "learner"),
                "state": row.get("state", "active"),
            }


def build_fingering_slots(
    score: Any,
    revision: str,
    user_id: str,
    store: FingeringStore | None = None,
    selected_note_ids: set[str] | None = None,
    piece_id: str | None = None,
) -> FingeringEntrySession:
    written = list(getattr(score, "written_notes", []))
    if selected_note_ids is not None:
        written = [n for n in written if n.note_id in selected_note_ids]
    # stable order: onset, staff, pitch (chord tones low->high)
    written.sort(key=lambda n: (n.onset, n.staff or 0, n.pitch_midi or 0))

    slots: list[FingeringSlot] = []
    existing_by_note: dict[str, dict[str, Any]] = {}
    if store is not None:
        for row in store.list(user_id, score_revision=revision):
            if row.get("deleted_at") is None:
                existing_by_note[row["source_note_id"]] = row

    for note in written:
        hand, prov = default_hand_for_note(note)
        imported = []
        for f in getattr(note, "source_fingerings", ()) or ():
            imported.append(
                {
                    "value_text": f.value_text,
                    "parsed_finger": f.parsed_finger,
                    "alternate": f.alternate,
                    "substitution": f.substitution,
                    "placement": f.placement,
                }
            )
        slots.append(
            FingeringSlot(
                note_id=note.note_id,
                pitch_midi=note.pitch_midi,
                onset=note.onset,
                staff=note.staff,
                hand_default=hand,
                hand_provenance_default=prov,
                imported_marks=imported,
                learner_assignment=existing_by_note.get(note.note_id),
            )
        )
    return FingeringEntrySession(
        revision=revision,
        user_id=user_id,
        piece_id=piece_id,
        slots=slots,
    )
