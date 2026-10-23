"""Selection modes over logical and written note events.

Definitions (all use exact Fraction timing, half-open [start, end)):

- **Starts within**: ``start <= onset < end``
- **Active during**: ``onset < end and (onset+duration) > start`` for
  positive duration; for zero-duration/grace notes, equivalent to
  ``start <= onset < end`` and never carried-in.
- **Carried in**: ``onset < start and (onset+duration) > start`` and
  ``duration > 0``.

Zero-duration / grace policy:
  - Include zero-duration events when their onset lies within the span.
  - Flag their zero-duration status explicitly.
  - Never classify them as carried_in.
  - Do not infer acoustic duration; ``duration`` is score-implied, not
    pedaled/sounded length.

Hand / staff / voice filters are independent. ``None`` means no filter;
missing hand (None) never matches a specific hand filter like ``"right"``.

Written-note retrieval uses the same temporal formulas over the written
note's own ``onset``/``duration`` (not the logical attack). This ensures a
tie continuation symbol is included when its written onset lies inside the
span even though its logical attack occurred earlier. ``WrittenSelectionView``
exposes ``starts_within`` for this written-token fact; it is not a logical
attack (``LogicalSelectionView.is_attack`` retains logical-attack semantics
derived from the collapsed event's onset). If logical-attack information is
needed for a written token, derive it via ``ScoreEvidenceIndex`` mapping,
not from ``tie_stop`` alone.

Results preserve original event identity, onset, and duration. Overlap
metadata is exposed separately via ``overlap`` and never mutates the source
duration.

Invalid modes raise ``ValueError`` before processing events, even when the
input list is empty or filters exclude every event (shared validation via
``_validate_mode``).

A small interval helper ``intervals_overlap`` is provided for objects that
cross span boundaries without clipping.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from gradus.normalize.schema import LogicalNoteIR, ScoreIR, WrittenNoteIR

SelectionMode = Literal["starts_within", "active_during", "carried_in"]
WrittenMode = Literal["starts_within", "active_during"]

_ALLOWED_MODES: tuple[str, ...] = ("starts_within", "active_during", "carried_in")


def _validate_mode(mode: str) -> None:
    if mode not in _ALLOWED_MODES:
        raise ValueError(f"Unknown selection mode {mode!r}")


def validate_interval(start: Fraction, end: Fraction) -> None:
    if start is None or end is None:
        raise ValueError("Selection requires non-None start and end.")
    # Ensure Fractions
    if not isinstance(start, Fraction) or not isinstance(end, Fraction):
        raise ValueError("Selection interval bounds must be Fraction.")
    if start >= end:
        raise ValueError("Selection requires a non-empty interval with start < end.")


def intervals_overlap(a_start: Fraction, a_end: Fraction, b_start: Fraction, b_end: Fraction) -> bool:
    """Return True if half-open intervals [a_start,a_end) and [b_start,b_end) overlap."""
    if a_start is None or a_end is None or b_start is None or b_end is None:
        raise ValueError("intervals_overlap requires non-None bounds.")
    if a_start >= a_end or b_start >= b_end:
        raise ValueError("Intervals must be non-empty with start < end.")
    return a_start < b_end and b_start < a_end


def overlap_interval(
    event_onset: Fraction,
    event_end: Fraction,
    span_start: Fraction,
    span_end: Fraction,
) -> tuple[Fraction, Fraction] | None:
    """Return clipped overlap ``[max(onsets), min(ends))`` if overlapping, else None.

    Grace/zero-duration: if event_end == event_onset == onset within span,
    return ``(onset, onset)`` as point overlap (zero-length) — caller should
    check ``is_zero_duration``.
    """
    validate_interval(span_start, span_end)
    if event_onset is None or event_end is None:
        raise ValueError("Event onset/end must be non-None Fractions.")
    # Zero-duration case
    if event_end == event_onset:
        if span_start <= event_onset < span_end:
            return (event_onset, event_onset)
        return None
    if event_end < event_onset:
        raise ValueError("Event end must be >= onset.")
    if not intervals_overlap(event_onset, event_end, span_start, span_end):
        return None
    return (max(event_onset, span_start), min(event_end, span_end))


def _event_end(onset: Fraction, duration: Fraction) -> Fraction:
    return onset + duration


def _matches_filters(
    event,
    hand: str | None,
    staff: int | None,
    voice: str | None,
) -> bool:
    # Independent filters: each specified filter must match exactly.
    # Missing hand (None) does not match "left"/"right".
    if hand is not None:
        if getattr(event, "hand", None) != hand:
            return False
    if staff is not None:
        if getattr(event, "staff", None) != staff:
            return False
    if voice is not None:
        if getattr(event, "voice", None) != voice:
            return False
    return True


def _is_starts_within(onset: Fraction, start: Fraction, end: Fraction) -> bool:
    return start <= onset < end


def _is_active_during(onset: Fraction, duration: Fraction, start: Fraction, end: Fraction) -> bool:
    if duration == 0:
        return start <= onset < end
    event_end = onset + duration
    return onset < end and event_end > start


def _is_carried_in(onset: Fraction, duration: Fraction, start: Fraction, end: Fraction) -> bool:
    if duration == 0:
        return False
    event_end = onset + duration
    return onset < start and event_end > start


@dataclass(frozen=True, slots=True)
class LogicalSelectionView:
    """Non-mutating view over a LogicalNoteIR intersected with a span."""

    note: LogicalNoteIR
    is_zero_duration: bool
    is_attack: bool  # starts within
    is_active: bool
    is_carried_in: bool
    overlap: tuple[Fraction, Fraction] | None

    @property
    def onset(self) -> Fraction:
        return self.note.onset

    @property
    def duration(self) -> Fraction:
        return self.note.duration

    @property
    def end(self) -> Fraction:
        return self.note.onset + self.note.duration


@dataclass(frozen=True, slots=True)
class WrittenSelectionView:
    """Non-mutating view over a WrittenNoteIR intersected with a span.

    ``starts_within`` indicates the written token's own onset lies in
    ``[start, end)``. It is *not* a logical attack; a tied continuation
    can have ``starts_within=True`` while its logical attack occurred
    earlier. Logical-attack information for a written token must be
    derived via ``ScoreEvidenceIndex`` mapping, not from tie flags alone.
    """

    note: WrittenNoteIR
    is_zero_duration: bool
    starts_within: bool
    is_active: bool
    is_carried_in: bool
    overlap: tuple[Fraction, Fraction] | None

    @property
    def onset(self) -> Fraction:
        return self.note.onset

    @property
    def duration(self) -> Fraction:
        return self.note.duration

    @property
    def end(self) -> Fraction:
        return self.note.onset + self.note.duration

    @property
    def is_attack(self) -> bool:  # type: ignore[override]
        """Deprecated alias for ``starts_within``.

        Retained for backward compatibility; written tokens do not have a
        logical-attack concept. Use ``starts_within`` instead.
        """
        import warnings

        warnings.warn(
            "WrittenSelectionView.is_attack is deprecated; use starts_within (not a logical attack).",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.starts_within


@dataclass(frozen=True, slots=True)
class GenericSelectionView:
    """Generic view for ScoreEvent or any onset/duration-bearing object."""

    event: object
    is_zero_duration: bool
    is_attack: bool
    is_active: bool
    is_carried_in: bool
    overlap: tuple[Fraction, Fraction] | None
    onset: Fraction
    end: Fraction
    duration: Fraction


def _view_for_event(
    event,
    start: Fraction,
    end: Fraction,
) -> tuple[bool, bool, bool, bool, tuple[Fraction, Fraction] | None]:
    onset: Fraction = getattr(event, "onset")
    duration: Fraction = getattr(event, "duration", None)
    # Support ScoreEvent which has end/duration/onset
    if duration is None:
        # derive from end - onset if present
        ev_end = getattr(event, "end", None)
        if ev_end is None:
            raise AttributeError("Event missing duration and end")
        duration = ev_end - onset
    is_zero = duration == 0
    is_attack = _is_starts_within(onset, start, end)
    is_active = _is_active_during(onset, duration, start, end)
    is_carried = _is_carried_in(onset, duration, start, end)
    ev_end = onset + duration
    if is_active:
        ov = overlap_interval(onset, ev_end, start, end)
    else:
        ov = None
    return is_zero, is_attack, is_active, is_carried, ov


def select_logical_notes(
    notes: list[LogicalNoteIR],
    start: Fraction,
    end: Fraction,
    *,
    mode: SelectionMode = "starts_within",
    hand: str | None = None,
    staff: int | None = None,
    voice: str | None = None,
) -> list[LogicalSelectionView]:
    """Select logical notes by mode with independent filters.

    Returns enriched views preserving original note identity and duration.
    """
    validate_interval(start, end)
    _validate_mode(mode)  # type: ignore[arg-type]
    out: list[LogicalSelectionView] = []
    for n in notes:
        if not _matches_filters(n, hand, staff, voice):
            continue
        is_zero, is_attack, is_active, is_carried, ov = _view_for_event(n, start, end)
        include = False
        if mode == "starts_within":
            include = is_attack
        elif mode == "active_during":
            include = is_active
        elif mode == "carried_in":
            include = is_carried
        if include:
            out.append(
                LogicalSelectionView(
                    note=n,
                    is_zero_duration=is_zero,
                    is_attack=is_attack,
                    is_active=is_active,
                    is_carried_in=is_carried,
                    overlap=ov,
                )
            )
    return out


def select_logical_notes_starts_within(notes, start, end, **filters):
    return select_logical_notes(notes, start, end, mode="starts_within", **filters)


def select_logical_notes_active(notes, start, end, **filters):
    return select_logical_notes(notes, start, end, mode="active_during", **filters)


def select_logical_notes_carried(notes, start, end, **filters):
    return select_logical_notes(notes, start, end, mode="carried_in", **filters)


def select_written_notes(
    notes: list[WrittenNoteIR],
    start: Fraction,
    end: Fraction,
    *,
    mode: SelectionMode = "starts_within",
    hand: str | None = None,
    staff: int | None = None,
    voice: str | None = None,
) -> list[WrittenSelectionView]:
    """Select written notes by their own onset/duration.

    Mode semantics identical to logical selection but over written timing.
    This ensures tie continuations are included when their written onset lies
    within or overlaps the span, independent of logical attack time.
    """
    validate_interval(start, end)
    _validate_mode(mode)  # type: ignore[arg-type]
    out: list[WrittenSelectionView] = []
    for n in notes:
        if not _matches_filters(n, hand, staff, voice):
            continue
        is_zero, starts_within, is_active, is_carried, ov = _view_for_event(n, start, end)
        include = False
        if mode == "starts_within":
            include = starts_within
        elif mode == "active_during":
            include = is_active
        elif mode == "carried_in":
            include = is_carried
        if include:
            out.append(
                WrittenSelectionView(
                    note=n,
                    is_zero_duration=is_zero,
                    starts_within=starts_within,
                    is_active=is_active,
                    is_carried_in=is_carried,
                    overlap=ov,
                )
            )
    return out


def select_written_notes_starts_within(notes, start, end, **filters):
    return select_written_notes(notes, start, end, mode="starts_within", **filters)


def select_written_notes_active(notes, start, end, **filters):
    return select_written_notes(notes, start, end, mode="active_during", **filters)


def select_events_generic(
    events: list,
    start: Fraction,
    end: Fraction,
    *,
    mode: SelectionMode = "starts_within",
    hand: str | None = None,
    staff: int | None = None,
    voice: str | None = None,
) -> list[GenericSelectionView]:
    """Generic selection over ScoreEvent or any onset/duration-bearing objects."""
    validate_interval(start, end)
    _validate_mode(mode)  # type: ignore[arg-type]
    out: list[GenericSelectionView] = []
    for ev in events:
        if not _matches_filters(ev, hand, staff, voice):
            continue
        onset = getattr(ev, "onset")
        # duration may be on event directly or derived
        dur = getattr(ev, "duration", None)
        if dur is None:
            ev_end = getattr(ev, "end", None)
            if ev_end is None:
                continue
            dur = ev_end - onset
        is_zero, is_attack, is_active, is_carried, ov = _view_for_event(ev, start, end)
        include = False
        if mode == "starts_within":
            include = is_attack
        elif mode == "active_during":
            include = is_active
        elif mode == "carried_in":
            include = is_carried
        if include:
            out.append(
                GenericSelectionView(
                    event=ev,
                    is_zero_duration=is_zero,
                    is_attack=is_attack,
                    is_active=is_active,
                    is_carried_in=is_carried,
                    overlap=ov,
                    onset=onset,
                    end=onset + dur,
                    duration=dur,
                )
            )
    return out


# ----------------------------------------------------------------------
# ScoreIR convenience helpers (no partial score building)
# ----------------------------------------------------------------------
def select_score_logical_views(
    score: ScoreIR,
    start: Fraction,
    end: Fraction,
    *,
    mode: SelectionMode = "starts_within",
    hand: str | None = None,
    staff: int | None = None,
    voice: str | None = None,
) -> list[LogicalSelectionView]:
    return select_logical_notes(score.logical_notes, start, end, mode=mode, hand=hand, staff=staff, voice=voice)


def select_score_written_views(
    score: ScoreIR,
    start: Fraction,
    end: Fraction,
    *,
    mode: SelectionMode = "starts_within",
    hand: str | None = None,
    staff: int | None = None,
    voice: str | None = None,
) -> list[WrittenSelectionView]:
    return select_written_notes(score.written_notes, start, end, mode=mode, hand=hand, staff=staff, voice=voice)
