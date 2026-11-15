"""Pair written marking endpoints without moving them to tie-collapsed attacks."""
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class MarkingSpan:
    kind: str
    number: str
    staff: int | None
    voice: str | None
    start: Fraction
    stop: Fraction  # endpoint onset, not the end of its note
    start_source_id: str
    stop_source_id: str
    start_event_ids: tuple[str, ...]
    stop_event_ids: tuple[str, ...]
    stop_staff: int | None = None
    start_hand: str | None = None
    stop_hand: str | None = None

    def to_dict(self):
        return {**self.__dict__, "start": str(self.start), "stop": str(self.stop)}


def build_marking_spans(events, score=None):
    """Return paired spans and explicit endpoint/mapping diagnostics.

    Staff/voice scopes disambiguate reused numbers. Cross-scope endpoints stay
    unresolved rather than guessing. Without written input, event markings are
    a fallback and cannot recover endpoints inside a tied event.
    """
    sources = defaultdict(list)
    for event in events:
        for source_id in event.source_note_ids:
            sources[source_id].append(event.event_id)
    written = list(getattr(score, "written_notes", ()) or ())
    records = written if written else list(events)
    active = defaultdict(list)
    spans, diagnostics = [], []
    for record in sorted(records, key=lambda r: (r.onset, getattr(r, "xml_order", 0) or 0)):
        source_id = record.note_id if written else record.event_id
        mapped = tuple(sources.get(source_id, ())) if written else (record.event_id,)
        for kind in ("slur", "phrase"):
            starts = tuple(getattr(record, f"{kind}_start_numbers", ()))
            stops = tuple(getattr(record, f"{kind}_stop_numbers", ()))
            if not starts and getattr(record, "has_slur_start" if kind == "slur" else "phrase_start", False):
                starts = ("1",)
            if not stops and getattr(record, "has_slur_stop" if kind == "slur" else "phrase_stop", False):
                stops = ("1",)
            continued = set(starts) & set(stops) if kind == "slur" and getattr(record, "slur_continuation", False) else set()
            for number in continued:
                key = (kind, number, record.staff, record.voice)
                if len(active[key]) != 1:
                    diagnostics.append(f"marking_unmatched_or_ambiguous_continuation:{key}:{source_id}")
            for number in stops:
                if number in continued:
                    continue
                key = (kind, number, record.staff, record.voice)
                pair_key = key
                candidates = active.get(key, [])
                if not candidates:
                    cross_staff = [(candidate_key, active[candidate_key])
                                   for candidate_key in active
                                   if candidate_key[0] == kind and candidate_key[1] == number
                                   and candidate_key[2] != record.staff
                                   and candidate_key[3] == record.voice
                                   and active[candidate_key]]
                    total = sum(len(items) for _, items in cross_staff)
                    if total == 1:
                        pair_key, candidates = cross_staff[0]
                    elif total > 1:
                        diagnostics.append(f"marking_ambiguous_cross_staff_stop:{key}:{source_id}")
                        continue
                candidates = active.pop(pair_key, [])
                if len(candidates) != 1:
                    diagnostics.append(f"marking_unmatched_or_ambiguous_stop:{key}:{source_id}")
                    continue
                first, first_id, first_mapped = candidates[0]
                if len(mapped) != 1 or len(first_mapped) != 1:
                    diagnostics.append(f"marking_unresolved_endpoint:{key}:{first_id}:{source_id}")
                    continue
                spans.append(MarkingSpan(kind, number, first.staff, first.voice,
                                         first.onset, record.onset, first_id, source_id,
                                         first_mapped, mapped, stop_staff=record.staff,
                                         start_hand=first.hand, stop_hand=record.hand))
            for number in starts:
                if number in continued:
                    continue
                key = (kind, number, record.staff, record.voice)
                if active[key]:
                    diagnostics.append(f"marking_ambiguous_start:{key}:{source_id}")
                active[key].append((record, source_id, mapped))
    for key, candidates in active.items():
        for _, source_id, _ in candidates:
            diagnostics.append(f"marking_unmatched_start:{key}:{source_id}")
    return tuple(spans), tuple(diagnostics)
