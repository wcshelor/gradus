"""Bidirectional mapping between written and logical notes.

WrittenNoteIR: individual notated symbols (including tie segments).
LogicalNoteIR: tie-collapsed events with attack time and full duration.

ScoreIR remains authoritative; this index provides non-mutating views.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from gradus.normalize.schema import LogicalNoteIR, RestEventIR, ScoreIR, WrittenNoteIR


@dataclass(frozen=True, slots=True)
class TieMappingDiagnostic:
    """Unresolved or ambiguous tie reference."""

    code: str
    message: str
    logical_id: str | None = None
    written_id: str | None = None


class AmbiguousMappingError(LookupError):
    """Written token maps to multiple logical events; resolution is ambiguous."""

    def __init__(self, written_id: str, candidate_logical_ids: tuple[str, ...], message: str | None = None) -> None:
        self.written_id = written_id
        self.candidate_logical_ids = candidate_logical_ids
        super().__init__(message or f"Written {written_id!r} is ambiguous across logicals {candidate_logical_ids!r}.")


class DuplicateIdError(LookupError):
    """Duplicate written or logical ID prevents unambiguous lookup."""

    def __init__(self, duplicate_id: str, kind: str, message: str | None = None) -> None:
        self.duplicate_id = duplicate_id
        self.kind = kind  # "written" or "logical"
        super().__init__(message or f"Duplicate {kind} id {duplicate_id!r}.")


@dataclass(frozen=True, slots=True)
class WrittenToLogicalResult:
    """Structured result for written -> logical lookup."""

    status: str  # "resolved" | "missing" | "unmapped" | "ambiguous" | "duplicate"
    written_id: str
    logical: LogicalNoteIR | None
    candidate_logical_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SourceResolution:
    """Structured result for ScoreEvent source-id resolution.

    Distinguishes resolved written notes and rests from missing, ambiguous,
    duplicate and wrong-kind source IDs.
    ``is_complete`` is True only when every source id resolved unambiguously
    for the selected resolver contract (including wrong-kind and namespace
    collision checks).
    """

    written_notes: tuple[WrittenNoteIR, ...]
    rests: tuple[RestEventIR, ...]
    missing_ids: tuple[str, ...]
    ambiguous_ids: tuple[str, ...]
    duplicate_ids: tuple[str, ...]
    wrong_kind_ids: tuple[str, ...] = ()

    @property
    def is_complete(self) -> bool:
        return not self.missing_ids and not self.ambiguous_ids and not self.duplicate_ids and not self.wrong_kind_ids

    @property
    def resolved_written(self) -> tuple[WrittenNoteIR, ...]:
        return self.written_notes

    @property
    def unresolved_ids(self) -> tuple[str, ...]:
        return self.missing_ids


class WrongKindError(LookupError):
    """Exception type for callers that distinguish wrong-kind failures.

    The index's strict convenience methods raise UnresolvedSourceError for all
    incomplete resolutions, including wrong-kind sources; they do not raise
    this type.
    """

    def __init__(self, wrong_kind_ids: tuple[str, ...], resolution: SourceResolution, message: str | None = None) -> None:
        self.wrong_kind_ids = wrong_kind_ids
        self.resolution = resolution
        super().__init__(message or f"Wrong-kind sources: {wrong_kind_ids!r}")


class UnresolvedSourceError(LookupError):
    """Raised when ScoreEvent source ids cannot be fully resolved."""

    def __init__(self, resolution: SourceResolution, message: str | None = None) -> None:
        self.resolution = resolution
        super().__init__(
            message
            or f"Unresolved sources: missing={resolution.missing_ids!r} ambiguous={resolution.ambiguous_ids!r} duplicate={resolution.duplicate_ids!r} wrong_kind={resolution.wrong_kind_ids!r}"
        )


class ScoreEvidenceIndex:
    """One-per-score lookup between written tokens and logical events.

    Built once per :class:`ScoreIR`. All queries are non-mutating views over
    the original records; no partial scores are constructed to answer lookups.

    **Lookup policy**

    - *Successful* lookups (unambiguous, non-duplicate) return directly.
    - *Ambiguous* written->logical (one written token legitimately appearing as
      candidate for multiple distinct logicals) raises
      :class:`AmbiguousMappingError`; structured alternative is
      :meth:`lookup_written`. Ambiguity is distinct from duplicate identity.
    - *Duplicate* IDs raise :class:`DuplicateIdError`; also available via
      diagnostics and ``duplicate_*_ids`` properties. Duplicate identity
      propagates transitively: a unique written ID referencing a duplicated
      logical, or a unique logical referencing a duplicated written, is itself
      considered duplicate (no first-wins silent success). Reversing input
      order does not change success. Forward and reverse maps retain the *first*
      record internally for inspection but validated lookups never return those
      first-wins entries when duplicate propagation applies.
    - *Missing / unmapped* (unknown id or known written with no logical) returns
      ``None`` / empty tuple for the simple API, but is recorded in diagnostics
      (``unmapped_written_ids`` / ``unresolved_source_ids``). Callers needing
      structured distinction should use :meth:`lookup_written` or
      :meth:`resolve_sources` which expose the status directly.
    - Diagnostics are recorded on the index *and* surfaced via exceptions /
      structured results; callers need not inspect an unrelated diagnostic list
      to discover that a lookup they just performed was incomplete when using
      the structured / strict APIs.
    - ``written_by_id`` / ``logical_by_id`` / ``rest_by_id`` are raw
      inspection dictionaries retaining the first record for duplicates; they are
      *not* validated lookup results. Validated lookups must use
      :meth:`logical_for_written`, :meth:`written_notes_for_logical`,
      :meth:`lookup_written`, or :meth:`resolve_*` which enforce duplicate
      propagation and kind checks.
    """

    def __init__(self, score: ScoreIR) -> None:
        self._score = score
        # Primary indices
        self._written_by_id: dict[str, WrittenNoteIR] = {}
        self._logical_by_id: dict[str, LogicalNoteIR] = {}
        self._rest_by_id: dict[str, RestEventIR] = {}
        self._logical_to_written: dict[str, tuple[WrittenNoteIR, ...]] = {}
        self._written_to_logical: dict[str, LogicalNoteIR] = {}
        self._diagnostics: list[TieMappingDiagnostic] = []
        self._unresolved_source_ids: list[str] = []
        self._duplicate_written_ids: list[str] = []
        self._duplicate_logical_ids: list[str] = []
        self._duplicate_rest_ids: list[str] = []
        self._ambiguous_written_ids: set[str] = set()
        self._ambiguous_map: dict[str, list[str]] = {}  # written_id -> list of logical_ids
        self._unmapped_written_ids: list[str] = []

        # Build written index; detect duplicates (keep first)
        for w in score.written_notes:
            if w.note_id in self._written_by_id:
                if w.note_id not in self._duplicate_written_ids:
                    self._duplicate_written_ids.append(w.note_id)
                self._diagnostics.append(
                    TieMappingDiagnostic(
                        code="duplicate_written_id",
                        message=f"Duplicate written note id {w.note_id!r}.",
                        written_id=w.note_id,
                    )
                )
            else:
                self._written_by_id[w.note_id] = w

        for lg in score.logical_notes:
            if lg.note_id in self._logical_by_id:
                if lg.note_id not in self._duplicate_logical_ids:
                    self._duplicate_logical_ids.append(lg.note_id)
                self._diagnostics.append(
                    TieMappingDiagnostic(
                        code="duplicate_logical_id",
                        message=f"Duplicate logical note id {lg.note_id!r}.",
                        logical_id=lg.note_id,
                    )
                )
            else:
                self._logical_by_id[lg.note_id] = lg

        # Build rest index; detect duplicates
        for r in score.rests:
            if r.rest_id in self._rest_by_id:
                if r.rest_id not in self._duplicate_rest_ids:
                    self._duplicate_rest_ids.append(r.rest_id)
                self._diagnostics.append(
                    TieMappingDiagnostic(
                        code="duplicate_rest_id",
                        message=f"Duplicate rest id {r.rest_id!r}.",
                        written_id=r.rest_id,
                    )
                )
            else:
                self._rest_by_id[r.rest_id] = r

        # Build bidirectional maps; validate source_note_ids
        # Track seen_written and ambiguous
        seen_written: dict[str, str] = {}  # written_id -> first logical_id
        # Also track which logical_ids are duplicates to avoid overwriting logical_to_written inconsistently
        duplicate_logical_set = set(self._duplicate_logical_ids)
        for lg in score.logical_notes:
            # If this logical_id is duplicate (not first occurrence), skip building its chain for forward map
            # to keep first-wins consistency; still diagnose as duplicate above and don't overwrite.
            is_duplicate_logical = lg.note_id in duplicate_logical_set and self._logical_by_id.get(lg.note_id) is not lg
            chain: list[WrittenNoteIR] = []
            for wid in lg.source_note_ids:
                w = self._written_by_id.get(wid)
                if w is None:
                    self._unresolved_source_ids.append(wid)
                    self._diagnostics.append(
                        TieMappingDiagnostic(
                            code="unresolved_source_note",
                            message=f"Logical {lg.note_id!r} references unknown written {wid!r}.",
                            logical_id=lg.note_id,
                            written_id=wid,
                        )
                    )
                    continue
                chain.append(w)
                # Detect ambiguous written->logical (same written in two logics)
                if wid in seen_written and seen_written[wid] != lg.note_id:
                    # Mark ambiguous
                    if wid not in self._ambiguous_written_ids:
                        self._ambiguous_written_ids.add(wid)
                        # init list with first and current
                        self._ambiguous_map[wid] = [seen_written[wid], lg.note_id]
                    else:
                        if lg.note_id not in self._ambiguous_map[wid]:
                            self._ambiguous_map[wid].append(lg.note_id)
                    self._diagnostics.append(
                        TieMappingDiagnostic(
                            code="ambiguous_written_to_logical",
                            message=f"Written {wid!r} appears in multiple logicals: {seen_written[wid]!r} and {lg.note_id!r}.",
                            written_id=wid,
                        )
                    )
                else:
                    if wid not in seen_written:
                        seen_written[wid] = lg.note_id
                    # Only map if not ambiguous; keep first mapping
                    if wid not in self._written_to_logical and wid not in self._ambiguous_written_ids:
                        self._written_to_logical[wid] = lg
            # Store forward map only if not duplicate (first wins); duplicates retain first chain
            if lg.note_id not in self._logical_to_written:
                self._logical_to_written[lg.note_id] = tuple(chain)
            else:
                # Duplicate logical_id: don't overwrite; already diagnosed
                pass
            # If this lg contributed to ambiguity, remove its written_to_logical entry if previously stored
            # (already kept first, so just ensure ambiguous ids are not in map)
            for wid in lg.source_note_ids:
                if wid in self._ambiguous_written_ids and wid in self._written_to_logical:
                    # If wid is ambiguous, reverse map must be removed to force explicit error
                    del self._written_to_logical[wid]

        # After building, surface unmapped written notes
        for wid, w in self._written_by_id.items():
            if wid not in seen_written and wid not in self._ambiguous_written_ids:
                # Also if duplicate written id, it's already marked duplicate; still consider unmapped?
                # Unmapped means known written but no logical references it
                self._unmapped_written_ids.append(wid)
                self._diagnostics.append(
                    TieMappingDiagnostic(
                        code="unmapped_written_note",
                        message=f"Written {wid!r} has no logical mapping.",
                        written_id=wid,
                    )
                )
        # For ambiguous ids, ensure they are not in written_to_logical
        for wid in list(self._ambiguous_written_ids):
            self._written_to_logical.pop(wid, None)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------
    @property
    def score(self) -> ScoreIR:
        return self._score

    @property
    def written_by_id(self) -> dict[str, WrittenNoteIR]:
        """Raw inspection: first record per written id (diagnostic, not validated)."""
        return dict(self._written_by_id)

    @property
    def logical_by_id(self) -> dict[str, LogicalNoteIR]:
        """Raw inspection: first record per logical id (diagnostic, not validated)."""
        return dict(self._logical_by_id)

    @property
    def rest_by_id(self) -> dict[str, RestEventIR]:
        """Raw inspection: first record per rest id (diagnostic, not validated)."""
        return dict(self._rest_by_id)

    @property
    def diagnostics(self) -> tuple[TieMappingDiagnostic, ...]:
        return tuple(self._diagnostics)

    @property
    def unresolved_source_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(self._unresolved_source_ids))

    @property
    def duplicate_written_ids(self) -> tuple[str, ...]:
        return tuple(self._duplicate_written_ids)

    @property
    def duplicate_logical_ids(self) -> tuple[str, ...]:
        return tuple(self._duplicate_logical_ids)

    @property
    def duplicate_rest_ids(self) -> tuple[str, ...]:
        return tuple(self._duplicate_rest_ids)

    @property
    def ambiguous_written_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._ambiguous_written_ids))

    @property
    def unmapped_written_ids(self) -> tuple[str, ...]:
        return tuple(self._unmapped_written_ids)

    # ------------------------------------------------------------------
    # Lookup API — both directions
    # ------------------------------------------------------------------
    def written_notes_for_logical(self, logical_id: str) -> tuple[WrittenNoteIR, ...]:
        """Return contributing written notes for a logical event.

        Returns empty tuple if logical_id unknown. Raises
        :class:`DuplicateIdError` if ``logical_id`` is a duplicate or if any
        contributing written identity is duplicated (duplicate propagates
        transitively: a unique logical that references a duplicated written
        cannot be resolved successfully). Reversing input order does not change
        whether the lookup succeeds. Returned written notes preserve original
        identity, onset, and duration; they are not mutated.

        Distinct from ambiguity where one written token legitimately appears as
        candidate for multiple distinct logicals.
        """
        if logical_id in self._duplicate_logical_ids:
            raise DuplicateIdError(logical_id, "logical", f"Duplicate logical note id {logical_id!r} prevents unambiguous lookup.")
        # Propagate duplicate written identities transitively
        lg = self._logical_by_id.get(logical_id)
        if lg is not None:
            for wid in lg.source_note_ids:
                if wid in self._duplicate_written_ids:
                    raise DuplicateIdError(wid, "written", f"Logical {logical_id!r} references duplicated written id {wid!r}.")
        else:
            # Unknown logical: check if any stored chain would contain duplicate? still propagate via map key if present
            # For unknown, return empty (no leak of duplicate error for unknown id)
            if logical_id not in self._logical_to_written:
                return ()
            # Fallback: inspect stored tuple for duplicates
            for w in self._logical_to_written.get(logical_id, ()):
                if w.note_id in self._duplicate_written_ids:
                    raise DuplicateIdError(w.note_id, "written", f"Logical {logical_id!r} references duplicated written id {w.note_id!r}.")

        return self._logical_to_written.get(logical_id, ())

    def logical_for_written(self, written_id: str) -> LogicalNoteIR | None:
        """Return the logical event that a written note contributes to.

        Returns None if written_id is unknown or not tied into a logical event
        via source_note_ids. Raises :class:`AmbiguousMappingError` if the
        written token maps to multiple distinct logicals, and
        :class:`DuplicateIdError` if the written id itself is duplicated or if
        its target logical identity is duplicated (duplicate propagates
        transitively). Reversing record order does not change success.
        """
        if written_id in self._duplicate_written_ids:
            raise DuplicateIdError(written_id, "written")
        if written_id in self._ambiguous_written_ids:
            cands = tuple(sorted(self._ambiguous_map.get(written_id, [])))
            raise AmbiguousMappingError(written_id, cands)
        lg = self._written_to_logical.get(written_id)
        if lg is not None and lg.note_id in self._duplicate_logical_ids:
            raise DuplicateIdError(lg.note_id, "logical", f"Written {written_id!r} maps to duplicated logical id {lg.note_id!r}.")
        # Also need to consider case where written not in map because its logical was duplicate
        # but we kept first-wins mapping; still handle duplicate via written_to_logical missing but duplicate logical present
        # Fallback: if written known but logical mapping was suppressed due to duplicate logical propagation,
        # check via logical_by_id? Simpler: if written_id known and any logical with that written has duplicate id, raise
        # Build a quick check via scanning duplicate logical sources when needed
        if lg is None and written_id in self._written_by_id:
            # If dedup propagation suppressed mapping, search for duplicate logical that references this written
            for dup_id in self._duplicate_logical_ids:
                # Find duplicate logical records that reference this wid (need to inspect original score)
                # Use score records directly for propagation check
                for cand in self._score.logical_notes:
                    if cand.note_id == dup_id and written_id in cand.source_note_ids:
                        raise DuplicateIdError(dup_id, "logical", f"Written {written_id!r} maps to duplicated logical id {dup_id!r}.")
        return lg

    def lookup_written(self, written_id: str) -> WrittenToLogicalResult:
        """Structured lookup distinguishing resolved / missing / ambiguous / duplicate.

        Duplicate includes both direct written duplicates and transitive duplicate
        where the target logical is duplicated; candidate_logical_ids preserves
        the implicated logical id in the latter case. Ambiguous is the
        legitimate case of one written token in multiple distinct logicals
        (distinct from duplicate).
        """

        if written_id in self._duplicate_written_ids:
            return WrittenToLogicalResult(status="duplicate", written_id=written_id, logical=None, candidate_logical_ids=())
        if written_id in self._ambiguous_written_ids:
            cands = tuple(sorted(self._ambiguous_map.get(written_id, [])))
            return WrittenToLogicalResult(status="ambiguous", written_id=written_id, logical=None, candidate_logical_ids=cands)
        lg = self._written_to_logical.get(written_id)
        if lg is not None:
            if lg.note_id in self._duplicate_logical_ids:
                return WrittenToLogicalResult(status="duplicate", written_id=written_id, logical=None, candidate_logical_ids=(lg.note_id,))
            return WrittenToLogicalResult(status="resolved", written_id=written_id, logical=lg, candidate_logical_ids=(lg.note_id,))
        # Propagation: written known but mapping suppressed due to duplicate logical
        if written_id in self._written_by_id:
            for dup_id in self._duplicate_logical_ids:
                for cand in self._score.logical_notes:
                    if cand.note_id == dup_id and written_id in cand.source_note_ids:
                        return WrittenToLogicalResult(status="duplicate", written_id=written_id, logical=None, candidate_logical_ids=(dup_id,))
            return WrittenToLogicalResult(status="unmapped", written_id=written_id, logical=None)
        return WrittenToLogicalResult(status="missing", written_id=written_id, logical=None)

    def written_notes_for_logical_obj(self, logical: LogicalNoteIR) -> tuple[WrittenNoteIR, ...]:
        return self.written_notes_for_logical(logical.note_id)

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def validate(self) -> list[str]:
        """Return human-readable issues for unresolved or ambiguous refs."""
        return [d.message for d in self._diagnostics]

    def is_valid(self) -> bool:
        return not self._diagnostics

    # ------------------------------------------------------------------
    # Convenience: ScoreEvent linkage
    # ------------------------------------------------------------------
    def _resolve_sources_internal(self, source_ids: tuple[str, ...], kind: str) -> SourceResolution:
        """Internal resolver with kind in {mixed, note, rest}."""
        written_out: list[WrittenNoteIR] = []
        rests_out: list[RestEventIR] = []
        missing: list[str] = []
        ambiguous: list[str] = []
        duplicate: list[str] = []
        wrong_kind: list[str] = []
        for sid in source_ids:
            in_written = sid in self._written_by_id
            in_rest = sid in self._rest_by_id
            # Select the source namespace before validating its identities.
            # Logical IDs are not source IDs; their failures propagate only
            # through the written-to-logical mapping.
            if kind == "mixed" and in_written and in_rest:
                ambiguous.append(sid)
                continue
            if kind == "note" and not in_written and in_rest:
                wrong_kind.append(sid)
                continue
            if kind == "rest" and not in_rest and in_written:
                wrong_kind.append(sid)
                continue

            if in_written and kind in {"mixed", "note"}:
                lookup = self.lookup_written(sid)
                has_duplicate_logical = any(
                    logical.note_id in self._duplicate_logical_ids
                    and sid in logical.source_note_ids
                    for logical in self._score.logical_notes
                )
                if lookup.status == "duplicate" or has_duplicate_logical:
                    duplicate.append(sid)
                elif lookup.status == "ambiguous":
                    ambiguous.append(sid)
                else:
                    # A written source can be valid without a logical mapping.
                    written_out.append(self._written_by_id[sid])
            elif in_rest and kind in {"mixed", "rest"}:
                if sid in self._duplicate_rest_ids:
                    duplicate.append(sid)
                else:
                    rests_out.append(self._rest_by_id[sid])
            else:
                missing.append(sid)
        # Deduplicate missing/ambiguous/duplicate/wrong_kind while preserving order
        def dedup(seq: list[str]) -> tuple[str, ...]:
            return tuple(dict.fromkeys(seq))

        return SourceResolution(
            written_notes=tuple(written_out),
            rests=tuple(rests_out),
            missing_ids=dedup(missing),
            ambiguous_ids=dedup(ambiguous),
            duplicate_ids=dedup(duplicate),
            wrong_kind_ids=dedup(wrong_kind),
        )

    def resolve_sources(self, source_ids: tuple[str, ...]) -> SourceResolution:
        """Resolve ScoreEvent.source_note_ids to written notes and rests (mixed).

        Handles both note and rest provenance. ``source_ids`` for note events
        are written note ids; for rest events they are rest ids. A valid rest
        reference resolves to ``rests``, not ``written_notes``, so rest gaps are
        not misclassified as broken note links. If an ID exists in both the
        note and rest namespaces, the mixed resolver reports it as
        ``ambiguous`` rather than arbitrarily preferring one kind.

        Returns a :class:`SourceResolution` with resolved records plus
        ``missing_ids`` (unknown), ``ambiguous_ids`` (written->logicals
        ambiguous or namespace collision), ``duplicate_ids``, and
        ``wrong_kind_ids`` (empty for mixed). ``is_complete`` is False if any
        category is non-empty.
        Request-specific failures are returned on this object; resolver calls
        do not modify the diagnostics collected during index construction.
        Logical IDs are a separate namespace: duplicate logical identities
        propagate only through actual written-to-logical source relationships.
        """
        return self._resolve_sources_internal(source_ids, kind="mixed")

    def resolve_note_sources(self, source_ids: tuple[str, ...]) -> SourceResolution:
        """Note-only resolution (written notes).

        Only written notes are resolved; an ID found only among rests is reported in
        ``wrong_kind_ids`` (not ``missing_ids``) to distinguish
        wrong-kind references from unknown ids. ``rests`` will always be empty
        for this resolver; ``missing_ids`` indicates truly unknown ids.
        A shared note/rest ID selects the note namespace; rest identity failures
        do not affect this resolution.
        ``is_complete`` is False when ``wrong_kind_ids`` or any other failure
        is present. Mixed correct-kind and wrong-kind inputs expose partial
        resolution directly.
        """
        res = self._resolve_sources_internal(source_ids, kind="note")
        # Ensure no rests leak (note-only should never populate rests)
        # _resolve_sources_internal with kind=note already ensures rests empty
        return res

    def resolve_rest_sources(self, source_ids: tuple[str, ...]) -> SourceResolution:
        """Rest-only resolution (rests).

        Only rests are resolved; an ID found only among written notes is reported in
        ``wrong_kind_ids`` (not ``missing_ids``). A shared note/rest ID selects
        the rest namespace; written/logical identity failures do not affect it.
        ``written_notes`` will always
        be empty for this resolver. ``is_complete`` is False when
        ``wrong_kind_ids`` or any other failure is present.
        """
        res = self._resolve_sources_internal(source_ids, kind="rest")
        return res

    def score_event_source_note_ids(self, source_note_ids: tuple[str, ...]) -> tuple[WrittenNoteIR, ...]:
        """Resolve ScoreEvent.source_note_ids to written notes where possible (note-only).

        Note-only convenience. For partial resolution (missing/ambiguous/duplicate/
        wrong-kind ids) the result would look complete if only the resolved subset
        were returned, so this method raises :class:`UnresolvedSourceError`
        with the structured :class:`SourceResolution`
        when incomplete. Callers needing partial visibility without an exception
        should use :meth:`resolve_note_sources` or :meth:`resolve_sources`.

        An ID found only in the rest namespace is reported via
        ``wrong_kind_ids`` (not ``missing_ids``) to distinguish wrong-kind from
        unknown.
        """
        res = self.resolve_note_sources(source_note_ids)
        if not res.is_complete:
            raise UnresolvedSourceError(res)
        return res.written_notes

    def score_event_source_notes_strict(self, source_note_ids: tuple[str, ...]) -> tuple[WrittenNoteIR, ...]:
        """Alias for :meth:`score_event_source_note_ids` strict behavior (note-only)."""
        return self.score_event_source_note_ids(source_note_ids)

    def score_event_sources_partial(self, source_note_ids: tuple[str, ...]) -> SourceResolution:
        """Return partial resolution without raising; for callers needing visibility (mixed)."""
        return self.resolve_sources(source_note_ids)
