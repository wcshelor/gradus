"""Shared evidence query and index layer.

This package owns the foundational distinction between written notation
(`WrittenNoteIR`) and logical note events (`LogicalNoteIR`) and provides
reusable, non-mutating queries over :class:`gradus.normalize.schema.ScoreIR`.

Ownership: shared evidence foundation. Depends only on
``gradus.normalize.schema``. Both ``gradus.score_understanding`` and
``gradus.difficulty_analysis`` (via ``gradus.temporal.selection``) may
import from here. It does not import from either consumer.

The index is built once per :class:`ScoreIR` and exposes bidirectional
tie mappings and validated selection modes.
"""

from __future__ import annotations

from .index import (
    AmbiguousMappingError,
    DuplicateIdError,
    ScoreEvidenceIndex,
    SourceResolution,
    TieMappingDiagnostic,
    UnresolvedSourceError,
    WrongKindError,
    WrittenToLogicalResult,
)
from .selection import (
    LogicalSelectionView,
    WrittenSelectionView,
    intervals_overlap,
    overlap_interval,
    select_logical_notes,
    select_logical_notes_active,
    select_logical_notes_carried,
    select_logical_notes_starts_within,
    select_written_notes,
    select_written_notes_active,
    select_written_notes_starts_within,
    validate_interval,
)

__all__ = [
    "ScoreEvidenceIndex",
    "AmbiguousMappingError",
    "DuplicateIdError",
    "UnresolvedSourceError",
    "WrongKindError",
    "TieMappingDiagnostic",
    "SourceResolution",
    "WrittenToLogicalResult",
    "LogicalSelectionView",
    "WrittenSelectionView",
    "intervals_overlap",
    "overlap_interval",
    "select_logical_notes",
    "select_logical_notes_active",
    "select_logical_notes_carried",
    "select_logical_notes_starts_within",
    "select_written_notes",
    "select_written_notes_active",
    "select_written_notes_starts_within",
    "validate_interval",
]
