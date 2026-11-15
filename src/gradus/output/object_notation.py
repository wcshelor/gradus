"""Isolated MusicalObject notation: source index and strict excerpt builder.

Implements the cohesive modules described in docs/analysis/isolated_object_notation_plan.md.
Keeps runtime independent of report paths; no import of experiments.

Provides:
- build_notation_source(document, score_ir): immutable reusable source index once.
- build_object_excerpt(source_index, bundle, occurrence_id, options): MusicXML + manifest or structured invalid/unsupported result.

Preserves Fraction timing, identities, provenance, and does not fallback to evidence_event_ids.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

from gradus.output.notation_validation import PartAudit, read_part, validate_excerpt, validate_normalized
from gradus.io.musicxml import MusicXMLDocument
from gradus.normalize.schema import ClefIR, MeasureIR, RestEventIR, ScoreIR, WrittenNoteIR

BUILDER_VERSION = "1.5.0"
MANIFEST_VERSION = "1.0.0"


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in list(element) if _local_name(c.tag) == name]


def _child(element: ET.Element | None, name: str) -> ET.Element | None:
    if element is None:
        return None
    for c in list(element):
        if _local_name(c.tag) == name:
            return c
    return None


def _text(element: ET.Element | None) -> str | None:
    if element is None or element.text is None:
        return None
    t = element.text.strip()
    return t or None


def _sanitize_filename(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", s).strip("_") or "object"


def _digest_filename(parts: list[str]) -> str:
    h = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return h[:16]


# ---------------------------------------------------------------------------
# Notation source index
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NotationSourceIndex:
    """Immutable reusable source index for isolated rendering."""

    source_path: Path | None
    source_hash: str
    source_payload_len: int | None
    selected_part_id: str | None
    selected_part_name: str | None
    measures: tuple[MeasureIR, ...]
    measure_by_index: dict[str, MeasureIR]  # string key for frozen? Use dict but frozen dataclass allows mutable dict
    written_by_id: dict[str, WrittenNoteIR]
    rest_by_id: dict[str, RestEventIR]
    written_by_xml_order: dict[int, WrittenNoteIR]
    # effective attribute maps per measure index
    divisions_by_measure: dict[int, int | None]
    key_fifths_by_measure: dict[int, int | None]
    key_mode_by_measure: dict[int, str | None]
    time_beats_by_measure: dict[int, int | None]
    time_beat_type_by_measure: dict[int, int | None]
    clefs_by_measure_staff: dict[tuple[int, int], str]
    # raw note info for fidelity (dots, type)
    raw_note_info_by_id: dict[str, dict[str, Any]]
    # diagnostics at indexing
    diagnostics: tuple[str, ...]
    source_xml: bytes = b""
    selected_part_xml: bytes = b""
    source_audit: PartAudit | None = None
    builder_version: str = BUILDER_VERSION


def _select_piano_part_for_index(root: ET.Element) -> tuple[ET.Element | None, str | None, str | None]:
    """Mirror normalize.converters._select_part logic for provenance."""
    # Extract part names
    part_names: dict[str, str] = {}
    part_list = _child(root, "part-list")
    if part_list is not None:
        for sp in _children(part_list, "score-part"):
            pid = sp.get("id")
            if pid:
                part_names[pid] = _text(_child(sp, "part-name")) or ""
    parts = _children(root, "part")
    if not parts:
        return None, None, None
    # Same token list as converters
    _PIANO_NAME_TOKENS = ("piano", "pno", "pf", "klavier")
    if len(parts) == 1:
        pid = parts[0].get("id")
        return parts[0], pid, part_names.get(pid or "", "")
    for part in parts:
        pid = part.get("id") or ""
        name = part_names.get(pid, "").lower()
        if any(token in name for token in _PIANO_NAME_TOKENS):
            return part, pid, part_names.get(pid, "")
    # fallback first
    pid = parts[0].get("id")
    return parts[0], pid, part_names.get(pid or "", "")


def _parse_raw_note_infos(selected_part: ET.Element) -> dict[str, dict[str, Any]]:
    """Parse raw <note> elements in selected part to capture dots/type/tie details for fidelity."""
    raw: dict[str, dict[str, Any]] = {}
    xml_order = 0
    for measure in _children(selected_part, "measure"):
        for child in list(measure):
            if _local_name(child.tag) != "note":
                continue
            xml_order += 1
            nid = child.get("id") or f"n{xml_order}"
            is_rest = _child(child, "rest") is not None
            duration_type = _text(_child(child, "type"))
            dots = len(_children(child, "dot"))
            # count dots inside type? Actually <dot> children of note
            # need to be robust: sometimes dots are after type
            is_grace = _child(child, "grace") is not None
            is_chord = _child(child, "chord") is not None
            tie_start = any(_local_name(c.tag) == "tie" and c.get("type") in ("start", "continue") for c in list(child))
            tie_stop = any(_local_name(c.tag) == "tie" and c.get("type") in ("stop", "continue") for c in list(child))
            notations = _child(child, "notations")
            tied_start = False
            tied_stop = False
            if notations is not None:
                for tied in _children(notations, "tied"):
                    t = tied.get("type")
                    if t == "start":
                        tied_start = True
                    elif t == "stop":
                        tied_stop = True
                    elif t == "continue":
                        tied_start = True
                        tied_stop = True
                # slur detection
                # keep minimal
            pitch = _child(child, "pitch")
            step = _text(_child(pitch, "step")) if pitch is not None else None
            octave = _text(_child(pitch, "octave")) if pitch is not None else None
            alter = _text(_child(pitch, "alter")) if pitch is not None else None
            accidental = _text(_child(child, "accidental"))
            time_mod = _child(child, "time-modification")
            tuplet_actual = None
            tuplet_normal = None
            if time_mod is not None:
                try:
                    tuplet_actual = int(_text(_child(time_mod, "actual-notes")) or "0") or None
                    tuplet_normal = int(_text(_child(time_mod, "normal-notes")) or "0") or None
                except Exception:
                    pass
            staff = _text(_child(child, "staff"))
            try:
                staff_int = int(staff) if staff is not None else None
            except Exception:
                staff_int = None
            voice = _text(_child(child, "voice"))
            # Duplicate detection: if same nid already, mark ambiguous later (keep first)
            if nid not in raw:
                raw[nid] = {
                    "dots": dots,
                    "stem": _text(_child(child, "stem")),
                    "duration_type": duration_type,
                    "is_grace": is_grace,
                    "is_chord": is_chord,
                    "tie_start": tie_start or tied_start,
                    "tie_stop": tie_stop or tied_stop,
                    "step": step,
                    "octave": octave,
                    "alter": alter,
                    "accidental": accidental,
                    "tuplet_actual": tuplet_actual,
                    "tuplet_normal": tuplet_normal,
                    "staff": staff_int,
                    "voice": voice,
                    "is_rest": is_rest,
                    "xml_order": xml_order,
                }
            else:
                # duplicate id – keep diagnostic
                raw[nid]["duplicate"] = True
    return raw


def build_notation_source(document: MusicXMLDocument, score_ir: ScoreIR) -> NotationSourceIndex:
    """Build immutable source index once, reusable for all objects.

    Retains source hash, selected part, raw written-note elements, written/rest indexes,
    measure timing and effective notation attributes.
    """
    payload = document.xml_payload or b""
    source_hash = hashlib.sha256(payload).hexdigest() if payload else hashlib.sha256(str(document.source_path).encode()).hexdigest()
    source_len = len(payload) if payload else None
    root = document.root
    # Determine selected part id
    selected_part_id = score_ir.selected_part_id
    selected_part_name = score_ir.selected_part_name
    selected_part_el: ET.Element | None = None
    diagnostics: list[str] = []
    if selected_part_id is not None:
        # Find part element by id
        for p in _children(root, "part"):
            if p.get("id") == selected_part_id:
                selected_part_el = p
                break
        if selected_part_el is None:
            diagnostics.append(f"selected_part_id {selected_part_id!r} not found in source; falling back to piano selection")
            selected_part_el, selected_part_id, selected_part_name = _select_piano_part_for_index(root)
    else:
        selected_part_el, selected_part_id, selected_part_name = _select_piano_part_for_index(root)
        if selected_part_el is None:
            diagnostics.append("no part found in source; index incomplete")
    # Build measures mapping
    measure_by_index: dict[str, MeasureIR] = {}
    for m in score_ir.measures:
        measure_by_index[str(m.measure_index)] = m
        # also int key via dict separate but use int keys in other map
    int_measure_by_index: dict[int, MeasureIR] = {m.measure_index: m for m in score_ir.measures}
    # written indexes
    written_by_id: dict[str, WrittenNoteIR] = {n.note_id: n for n in score_ir.written_notes}
    rest_by_id: dict[str, RestEventIR] = {r.rest_id: r for r in score_ir.rests}
    written_by_xml_order: dict[int, WrittenNoteIR] = {}
    for n in score_ir.written_notes:
        if n.xml_order is not None:
            if n.xml_order in written_by_xml_order:
                diagnostics.append(f"duplicate xml_order {n.xml_order} for notes {written_by_xml_order[n.xml_order].note_id} and {n.note_id}")
            written_by_xml_order[n.xml_order] = n
    # effective divisions etc per measure
    divisions_by_measure: dict[int, int | None] = {m.measure_index: m.divisions for m in score_ir.measures}
    key_fifths_by_measure: dict[int, int | None] = {m.measure_index: m.key_fifths for m in score_ir.measures}
    key_mode_by_measure: dict[int, str | None] = {m.measure_index: m.key_mode for m in score_ir.measures}
    time_beats_by_measure: dict[int, int | None] = {m.measure_index: m.time_beats for m in score_ir.measures}
    time_beat_type_by_measure: dict[int, int | None] = {m.measure_index: m.time_beat_type for m in score_ir.measures}
    clefs_by_measure_staff: dict[tuple[int, int | None], str] = {}
    for c in score_ir.clefs:
        if c.measure_index is not None:
            clefs_by_measure_staff[(c.measure_index, c.staff)] = c.sign
    # raw note infos
    raw_note_info_by_id: dict[str, dict[str, Any]] = {}
    if selected_part_el is not None:
        raw_note_info_by_id = _parse_raw_note_infos(selected_part_el)
        # check duplicate raw ids ambiguity
        dup_ids = [nid for nid, info in raw_note_info_by_id.items() if info.get("duplicate")]
        if dup_ids:
            diagnostics.append(f"duplicate note ids in source: {dup_ids[:5]}")
    # time/size diagnostics missing state
    # If no measures, diagnostic
    if not score_ir.measures:
        diagnostics.append("source ScoreIR has no measures")
    try:
        source_audit = read_part(selected_part_el) if selected_part_el is not None else None
    except (ValueError, TypeError, ET.ParseError, IndexError) as exc:
        source_audit = PartAudit((), (), (f"raw source audit failed: {exc}",))
    return NotationSourceIndex(
        source_path=document.source_path,
        source_hash=source_hash,
        source_payload_len=source_len,
        selected_part_id=selected_part_id,
        selected_part_name=selected_part_name,
        measures=tuple(score_ir.measures),
        measure_by_index=int_measure_by_index,  # type: ignore[arg-type]
        written_by_id=written_by_id,
        rest_by_id=rest_by_id,
        written_by_xml_order=written_by_xml_order,
        divisions_by_measure=divisions_by_measure,
        key_fifths_by_measure=key_fifths_by_measure,
        key_mode_by_measure=key_mode_by_measure,
        time_beats_by_measure=time_beats_by_measure,
        time_beat_type_by_measure=time_beat_type_by_measure,
        clefs_by_measure_staff=clefs_by_measure_staff,
        raw_note_info_by_id=raw_note_info_by_id,
        diagnostics=tuple(diagnostics),
        source_xml=ET.tostring(root),
        selected_part_xml=ET.tostring(selected_part_el) if selected_part_el is not None else b"",
        source_audit=source_audit,
        builder_version=BUILDER_VERSION,
    )


# ---------------------------------------------------------------------------
# Excerpt builder
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExcerptResult:
    occurrence_id: str
    status: str  # "success" | "invalid" | "unsupported"
    musicxml: str | None
    manifest: dict[str, Any]
    diagnostics: tuple[str, ...]
    timings: dict[str, float]


def _occurrence_from_bundle(bundle, occurrence_id: str):
    for o in bundle.musical_objects:
        if o.occurrence_id == occurrence_id:
            return o
    # also allow catalog_id:hand:onset hash? No strict
    return None


def _collect_source_ids_for_event(event, source_index: NotationSourceIndex) -> tuple[str, ...]:
    # ScoreEvent already has source_note_ids, but LogicalNoteIR may have tuple; ScoreEvent source_note_ids includes tie chain
    return tuple(event.source_note_ids)


def _fraction_to_type_and_dots(duration: Fraction) -> tuple[str, int]:
    d = float(duration)
    mapping = [
        (4.0, "whole", 0),
        (3.0, "half", 1),
        (2.0, "half", 0),
        (1.5, "quarter", 1),
        (1.0, "quarter", 0),
        (0.75, "eighth", 1),
        (0.5, "eighth", 0),
        (0.375, "16th", 1),
        (0.25, "16th", 0),
        (0.1875, "32nd", 1),
        (0.125, "32nd", 0),
        (0.0625, "64th", 0),
    ]
    for val, typ, dots in mapping:
        if abs(d - val) < 1e-6:
            return typ, dots
    if abs(d - 2.25) < 1e-6:
        return "quarter", 2
    if d >= 4:
        return "whole", 0
    if d >= 2:
        return "half", 0
    if d >= 1:
        return "quarter", 0
    if d >= 0.5:
        return "eighth", 0
    if d >= 0.25:
        return "16th", 0
    if d >= 0.125:
        return "32nd", 0
    return "64th", 0


def _duration_to_divisions(duration: Fraction, divisions: int) -> int:
    ticks = Fraction(duration) * divisions
    if ticks.denominator != 1:
        raise ValueError(f"duration {duration} is not representable with divisions={divisions}")
    return ticks.numerator


def _midi_to_step_alter_octave(midi: int, pitch_name: str | None = None, alter_hint: int | None = None, accidental_hint: str | None = None):
    # Simplified duplication from review.py but keep correct spelling via pitch_name
    import re
    _MIDI_STEP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    _MIDI_STEP_FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
    if pitch_name:
        m = re.match(r"^([A-G])([#b]?)(-?\d+)$", str(pitch_name).strip())
        if m:
            step, acc, oct_s = m.groups()
            octv = int(oct_s)
            alter = 0
            if acc == "#":
                alter = 1
            elif acc == "b":
                alter = -1
            return step, alter, octv
    pc = midi % 12
    octave = (midi // 12) - 1
    if alter_hint == -1 or (isinstance(accidental_hint, str) and "flat" in accidental_hint.lower()):
        name = _MIDI_STEP_FLAT[pc]
    else:
        name = _MIDI_STEP_NAMES[pc]
    m2 = re.match(r"^([A-G])([#b]?)", name)
    if m2:
        step = m2.group(1)
        acc = m2.group(2)
        alter = 1 if acc == "#" else -1 if acc == "b" else 0
        return step, alter, octave
    return "C", 0, octave


def _compute_excerpt_divisions(selected_notes: list[WrittenNoteIR], selected_rests: list[RestEventIR], measures: list[MeasureIR]) -> int:
    # Include positions as well as lengths: removing a tuplet can leave a gap
    # whose denominator is absent from the remaining note durations.
    import math

    values = [value for note in (*selected_notes, *selected_rests)
              for value in (note.onset, note.duration)]
    values.extend(value for measure in measures for value in (measure.start, measure.end))
    divisions = 480
    for value in values:
        divisions = math.lcm(divisions, Fraction(value).denominator)
    return divisions


def _effective_clef_for_measure(source_index: NotationSourceIndex, measure_index: int, staff: int) -> str | None:
    # Find clef for this measure/staff, else carry from earlier
    # Search descending; None-staff entry applies to staff 1 only
    for idx in range(measure_index, 0, -1):
        key = (idx, staff)
        if key in source_index.clefs_by_measure_staff:
            return source_index.clefs_by_measure_staff[key]
        if staff == 1:
            key_none = (idx, None)  # type: ignore
            if key_none in source_index.clefs_by_measure_staff:
                return source_index.clefs_by_measure_staff[key_none]  # type: ignore
    return None


def build_object_excerpt(
    source_index: NotationSourceIndex,
    bundle,
    occurrence_id: str,
    options: dict[str, Any] | None = None,
) -> ExcerptResult:
    """Return MusicXML plus manifest, or structured unsupported/invalid result.

    Strict: constituent_event_ids determines object/highlight membership.
    Default context mode copies whole source measures; mode="isolated" removes
    other sounding notes. No fallback to evidence_event_ids.
    Uses full source_index, not window-selected ScoreIR.
    """
    import time

    timings: dict[str, float] = {}
    t0 = time.monotonic()
    diagnostics: list[str] = list(source_index.diagnostics)
    options = options or {}
    # Locate occurrence
    occurrence = _occurrence_from_bundle(bundle, occurrence_id)
    if occurrence is None:
        diag = f"occurrence_id {occurrence_id!r} not found in bundle (available {len(bundle.musical_objects)} objects)"
        return ExcerptResult(
            occurrence_id=occurrence_id,
            status="invalid",
            musicxml=None,
            manifest={
                "occurrence_id": occurrence_id,
                "status": "invalid",
                "diagnostic": diag,
                "source_hash": source_index.source_hash,
                "selected_part_id": source_index.selected_part_id,
                "builder_version": BUILDER_VERSION,
            },
            diagnostics=tuple([diag]),
            timings={"total": time.monotonic() - t0},
        )
    # Check constituent
    constituent = tuple(occurrence.constituent_event_ids or ())
    context_ids = tuple(occurrence.context_event_ids or ())
    raw_evidence = tuple(occurrence.evidence_event_ids or ())
    # Detect legacy compat where constituent was synthesized from evidence
    is_legacy_membership = False
    if constituent == raw_evidence and not occurrence.payload.get("detection_heuristic") and len(constituent) > 0:
        # Heuristic: if bundle was loaded from legacy payload without explicit constituent, from_dict synthesized constituent=evidence
        # We expose provenance but still render; add diagnostic
        # Check if bundle has diagnostics indicating legacy? For now treat as suspicious if context empty and category fallback
        pass  # Keep as is, but we will add provenance note
    # Empty constituent -> invalid (do not fallback)
    if not constituent:
        diag = f"occurrence {occurrence_id!r} has empty constituent_event_ids; no fallback to evidence_event_ids"
        diagnostics.append(diag)
        return ExcerptResult(
            occurrence_id=occurrence_id,
            status="invalid",
            musicxml=None,
            manifest={
                "occurrence_id": occurrence_id,
                "requested_constituent_ids": list(constituent),
                "resolved_constituent_ids": [],
                "context_ids_excluded": list(context_ids),
                "evidence_ids": list(raw_evidence),
                "source_hash": source_index.source_hash,
                "selected_part_id": source_index.selected_part_id,
                "status": "invalid",
                "diagnostic": diag,
                "builder_version": BUILDER_VERSION,
                "is_legacy_membership": is_legacy_membership,
            },
            diagnostics=tuple(diagnostics),
            timings={"total": time.monotonic() - t0},
        )
    # Build event map for lookup
    event_by_id: dict[str, Any] = {e.event_id: e for e in bundle.events}
    requested_ids = list(constituent)
    resolved_event_ids: list[str] = []
    resolved_written_ids: list[str] = []
    missing_events: list[str] = []
    missing_written: list[str] = []
    seen_written: set[str] = set()
    for eid in constituent:
        ev = event_by_id.get(eid)
        if ev is None:
            missing_events.append(eid)
            continue
        # IDs alone are insufficient: generated IDs recur in unrelated scores.
        chain = [source_index.rest_by_id.get(sid) if ev.is_rest
                 else source_index.written_by_id.get(sid) for sid in ev.source_note_ids]
        if chain and all(note is not None for note in chain):
            first = min(chain, key=lambda note: (note.onset, note.xml_order or 0))
            matches = (
                first.onset == ev.onset
                and sum((note.duration for note in chain), Fraction(0)) == ev.duration
                and max(note.onset + note.duration for note in chain) == ev.end
                and first.measure_index == ev.measure_index
                and all(note.staff == ev.staff and note.voice == ev.voice for note in chain)
                and (ev.is_rest or all(note.pitch_midi == ev.pitch_midi for note in chain))
            )
            if not matches:
                diag = f"source mismatch for event {eid!r}: pitch, timing, staff or voice differs"
                return ExcerptResult(
                    occurrence_id=occurrence_id, status="invalid", musicxml=None,
                    manifest={"occurrence_id": occurrence_id, "status": "invalid",
                              "diagnostic": diag, "source_hash": source_index.source_hash,
                              "builder_version": BUILDER_VERSION},
                    diagnostics=tuple(diagnostics + [diag]),
                    timings={"total": time.monotonic() - t0},
                )
        elif not chain:
            missing_written.append(f"{eid}: empty source_note_ids")
        resolved_event_ids.append(eid)
        for sid in ev.source_note_ids:
            if sid in seen_written:
                continue
            # Check source existence: written or rest
            if sid not in source_index.written_by_id and sid not in source_index.rest_by_id:
                missing_written.append(sid)
                continue
            # Duplicate ambiguous check: raw info duplicate
            info = source_index.raw_note_info_by_id.get(sid)
            if info and info.get("duplicate"):
                diagnostics.append(f"ambiguous duplicate source id {sid!r}")
                return ExcerptResult(
                    occurrence_id=occurrence_id,
                    status="invalid",
                    musicxml=None,
                    manifest={
                        "occurrence_id": occurrence_id,
                        "requested_constituent_ids": requested_ids,
                        "resolved_event_ids": resolved_event_ids,
                        "resolved_written_ids": resolved_written_ids,
                        "context_ids_excluded": list(context_ids),
                        "source_hash": source_index.source_hash,
                        "selected_part_id": source_index.selected_part_id,
                        "status": "invalid",
                        "diagnostic": f"duplicate source id {sid!r}",
                        "builder_version": BUILDER_VERSION,
                    },
                    diagnostics=tuple(diagnostics),
                    timings={"total": time.monotonic() - t0},
                )
            seen_written.add(sid)
            resolved_written_ids.append(sid)
    if missing_events:
        diag = f"missing events for constituent ids {missing_events}"
        diagnostics.append(diag)
        return ExcerptResult(
            occurrence_id=occurrence_id,
            status="invalid",
            musicxml=None,
            manifest={
                "occurrence_id": occurrence_id,
                "requested_constituent_ids": requested_ids,
                "resolved_event_ids": resolved_event_ids,
                "resolved_written_ids": resolved_written_ids,
                "missing_events": missing_events,
                "source_hash": source_index.source_hash,
                "selected_part_id": source_index.selected_part_id,
                "status": "invalid",
                "diagnostic": diag,
                "builder_version": BUILDER_VERSION,
            },
            diagnostics=tuple(diagnostics),
            timings={"total": time.monotonic() - t0},
        )
    if missing_written:
        diag = f"missing written source ids {missing_written} (source mismatch)"
        diagnostics.append(diag)
        return ExcerptResult(
            occurrence_id=occurrence_id,
            status="invalid",
            musicxml=None,
            manifest={
                "occurrence_id": occurrence_id,
                "requested_constituent_ids": requested_ids,
                "resolved_constituent_ids": resolved_event_ids,
                "resolved_written_ids": resolved_written_ids,
                "missing_written_ids": missing_written,
                "source_hash": source_index.source_hash,
                "selected_part_id": source_index.selected_part_id,
                "status": "invalid",
                "diagnostic": diag,
                "builder_version": BUILDER_VERSION,
            },
            diagnostics=tuple(diagnostics),
            timings={"total": time.monotonic() - t0},
        )
    if not resolved_written_ids:
        diag = "resolved written_ids empty after expansion"
        diagnostics.append(diag)
        return ExcerptResult(
            occurrence_id=occurrence_id,
            status="invalid",
            musicxml=None,
            manifest={
                "occurrence_id": occurrence_id,
                "requested_constituent_ids": requested_ids,
                "status": "invalid",
                "diagnostic": diag,
                "source_hash": source_index.source_hash,
                "builder_version": BUILDER_VERSION,
            },
            diagnostics=tuple(diagnostics),
            timings={"total": time.monotonic() - t0},
        )
    # Collect written notes/rests for rendering, preserve original order by xml_order/onset
    selected_written_notes: list[WrittenNoteIR] = []
    selected_rests: list[RestEventIR] = []
    for sid in resolved_written_ids:
        if sid in source_index.written_by_id:
            selected_written_notes.append(source_index.written_by_id[sid])
        elif sid in source_index.rest_by_id:
            selected_rests.append(source_index.rest_by_id[sid])
    # Sort by onset for bound determination but preserve deduplicated order for manifest? Use onset order for rendering.
    # For bounds, use measure_index
    measure_indices = [n.measure_index for n in selected_written_notes if n.measure_index is not None] + [r.measure_index for r in selected_rests if r.measure_index is not None]
    if not measure_indices:
        diag = "selected notes have no measure_index"
        diagnostics.append(diag)
        return ExcerptResult(
            occurrence_id=occurrence_id,
            status="invalid",
            musicxml=None,
            manifest={
                "occurrence_id": occurrence_id,
                "requested_constituent_ids": requested_ids,
                "resolved_written_ids": resolved_written_ids,
                "status": "invalid",
                "diagnostic": diag,
                "builder_version": BUILDER_VERSION,
            },
            diagnostics=tuple(diagnostics),
            timings={"total": time.monotonic() - t0},
        )
    min_idx = min(measure_indices)
    max_idx = max(measure_indices)
    # Display bounds: inclusive range
    display_measures: list[MeasureIR] = []
    for idx in range(min_idx, max_idx + 1):
        m = source_index.measure_by_index.get(idx)
        if m is not None:
            display_measures.append(m)
        else:
            diagnostics.append(f"measure_index {idx} not in source but in display range")
    if not display_measures:
        diag = "display measures empty"
        diagnostics.append(diag)
        return ExcerptResult(
            occurrence_id=occurrence_id,
            status="invalid",
            musicxml=None,
            manifest={
                "occurrence_id": occurrence_id,
                "status": "invalid",
                "diagnostic": diag,
                "builder_version": BUILDER_VERSION,
            },
            diagnostics=tuple(diagnostics),
            timings={"total": time.monotonic() - t0},
        )
    # Window expansion detection: compare against bundle's event measure range
    bundle_measure_indices = [e.measure_index for e in bundle.events if e.measure_index is not None]
    if bundle_measure_indices:
        bundle_min = min(bundle_measure_indices)
        bundle_max = max(bundle_measure_indices)
        expanded = (min_idx < bundle_min or max_idx > bundle_max)
        if expanded:
            diagnostics.append(f"display bounds {min_idx}-{max_idx} expand beyond bundle window {bundle_min}-{bundle_max} to include tie segments")
    else:
        expanded = False
    # Determine divisions
    divisions = _compute_excerpt_divisions(selected_written_notes, selected_rests, display_measures)
    # Build MusicXML string
    t_build_start = time.monotonic()
    try:
        mode = options.get("mode", "context")
        if mode == "context":
            from .context_notation import build_context_musicxml
            musicxml_str, output_mapping, rendered_ids = build_context_musicxml(
                source_index, resolved_written_ids, [m.measure_index for m in display_measures])
            build_diagnostics = []
        elif mode == "isolated":
            musicxml_str, build_diagnostics, output_mapping = _build_isolated_musicxml(
                source_index=source_index,
                selected_written_notes=selected_written_notes,
                selected_rests=selected_rests,
                display_measures=display_measures,
                divisions=divisions,
                occurrence_id=occurrence_id,
            )
            rendered_ids = resolved_written_ids
        else:
            raise ValueError(f"unknown notation mode {mode!r}; expected context or isolated")

    except Exception as exc:
        diag = f"MusicXML construction failed: {type(exc).__name__}: {exc}"
        diagnostics.append(diag)
        return ExcerptResult(
            occurrence_id=occurrence_id,
            status="unsupported",
            musicxml=None,
            manifest={
                "occurrence_id": occurrence_id,
                "requested_constituent_ids": requested_ids,
                "resolved_written_ids": resolved_written_ids,
                "display_measure_indices": [m.measure_index for m in display_measures],
                "display_measure_numbers": [m.measure_number for m in display_measures],
                "source_hash": source_index.source_hash,
                "selected_part_id": source_index.selected_part_id,
                "status": "unsupported",
                "diagnostic": diag,
                "builder_version": BUILDER_VERSION,
            },
            diagnostics=tuple(diagnostics),
            timings={"total": time.monotonic() - t0},
        )
    timings["build_musicxml"] = time.monotonic() - t_build_start
    diagnostics.extend(build_diagnostics)
    if source_index.source_audit is None:
        validation = {"status": "failed", "errors": ["raw source audit unavailable"]}
    elif mode == "context":
        from .context_notation import validate_context_musicxml
        validation = validate_context_musicxml(musicxml_str, source_index,
                          resolved_written_ids, [m.measure_index for m in display_measures])
    else:
        validation = validate_excerpt(musicxml_str, source_index.source_audit,
                          resolved_written_ids, [m.measure_index for m in display_measures])
    if source_index.source_audit is not None:
        normalized_validation = validate_normalized(source_index.source_audit,
            selected_written_notes, selected_rests, list(source_index.measures))
        validation["source_to_normalized"] = normalized_validation
        validation["errors"].extend(normalized_validation["errors"])
        if normalized_validation["status"] != "passed":
            validation["status"] = "failed"
    diagnostics.extend(validation["errors"])
    status = "success" if validation["status"] == "passed" else "invalid"
    # Cache key components
    cache_key_parts = [
        source_index.source_hash,
        source_index.selected_part_id or "",
        ",".join(sorted(resolved_written_ids)),
        f"{min_idx}-{max_idx}",
        str(divisions),
        BUILDER_VERSION, mode,
    ]
    cache_key = hashlib.sha256("|".join(cache_key_parts).encode()).hexdigest()[:16]
    # Build manifest
    bundle_measure_numbers = [str(m.measure_number) for m in display_measures]
    original_measure_labels = [source_index.measure_by_index[i].measure_number for i in range(min_idx, max_idx + 1) if i in source_index.measure_by_index]
    manifest: dict[str, Any] = {
        "view_mode": mode,
        "highlight_color": "#D32F2F" if mode == "context" else None,
        "rendered_written_ids": rendered_ids,
        "displayed_context_written_ids": [sid for sid in rendered_ids if sid not in set(resolved_written_ids)],
        "context_ids_excluded_from_highlight": list(context_ids),
        "manifest_version": MANIFEST_VERSION,
        "builder_version": BUILDER_VERSION,
        "occurrence_id": occurrence_id,
        "requested_constituent_ids": requested_ids,
        "resolved_constituent_ids": resolved_event_ids,
        "context_ids_excluded": list(context_ids) if mode == "isolated" else [],
        "evidence_ids": list(raw_evidence),
        "resolved_written_ids": resolved_written_ids,
        "source_hash": source_index.source_hash,
        "source_path": str(source_index.source_path) if source_index.source_path else None,
        "selected_part_id": source_index.selected_part_id,
        "selected_part_name": source_index.selected_part_name,
        "display_measure_indices": [m.measure_index for m in display_measures],
        "display_measure_numbers": bundle_measure_numbers,
        "original_measure_labels": original_measure_labels,
        "display_bounds": {"min_measure_index": min_idx, "max_measure_index": max_idx},
        "divisions": divisions if mode == "isolated" else None,
        "divisions_policy": "reconstructed exact ticks" if mode == "isolated" else "original source declarations",
        "output_to_source_note_mapping": output_mapping,
        "validation": validation,
        "cache_key": cache_key,
        "status": status,
        "diagnostics": diagnostics,
        "timings": dict(timings),
        "is_legacy_membership": is_legacy_membership,
        "expanded_beyond_window": expanded if 'expanded' in locals() else False,
    }
    timings["total"] = time.monotonic() - t0
    manifest["timings"] = dict(timings)
    return ExcerptResult(
        occurrence_id=occurrence_id,
        status=status,
        musicxml=musicxml_str,
        manifest=manifest,
        diagnostics=tuple(diagnostics),
        timings=timings,
    )


def _build_isolated_musicxml(
    *,
    source_index: NotationSourceIndex,
    selected_written_notes: list[WrittenNoteIR],
    selected_rests: list[RestEventIR],
    display_measures: list[MeasureIR],
    divisions: int,
    occurrence_id: str,
) -> tuple[str, list[str], list[dict[str, Any]]]:
    """Construct isolated MusicXML string preserving source spelling.

    Returns (xml_string, diagnostics, output_mapping)
    """
    diagnostics: list[str] = []
    # reset prev clefs tracker
    _build_isolated_musicxml._prev_clefs = {}  # type: ignore[attr-defined]
    # Determine staves: number of staves in source (clef map or staff values)
    staves_set = set()
    for n in source_index.written_by_id.values():
        if n.staff is not None:
            staves_set.add(n.staff)
    for r in source_index.rest_by_id.values():
        if r.staff is not None:
            staves_set.add(r.staff)
    # Also include selected
    for n in selected_written_notes:
        if n.staff is not None:
            staves_set.add(n.staff)
    num_staves = max(staves_set) if staves_set else 1
    if num_staves < 1:
        num_staves = 1
    # Use 2 for piano if any staff 2 present else 1
    if 2 in staves_set:
        num_staves = 2
    elif num_staves == 1 and any(staff == 2 for (_, staff) in source_index.clefs_by_measure_staff.keys()):
        num_staves = 2
    # Build score tree
    score = ET.Element("score-partwise", version="4.0")
    work = ET.SubElement(score, "work")
    ET.SubElement(work, "work-title").text = "Isolated musical excerpt"
    ident = ET.SubElement(score, "identification")
    encoding = ET.SubElement(ident, "encoding")
    ET.SubElement(encoding, "software").text = "gradus object_notation"
    part_list = ET.SubElement(score, "part-list")
    score_part = ET.SubElement(part_list, "score-part", id=source_index.selected_part_id or "P1")
    ET.SubElement(score_part, "part-name").text = source_index.selected_part_name or "Piano"
    # For grand staff, we keep single part with staves attribute; do not create two parts
    part = ET.SubElement(score, "part", id=source_index.selected_part_id or "P1")
    # Prepare per-measure note grouping
    # Map (measure_index, staff, voice) -> list of notes/rests selected
    # For rests, treat as RestEventIR with is_rest True
    # Combine notes and rests into unified timeline per staff-voice
    per_measure_staff_voice: dict[tuple[int, int, str], list[Any]] = defaultdict(list)
    for n in selected_written_notes:
        key = (n.measure_index or 0, n.staff or 1, n.voice or "1")
        per_measure_staff_voice[key].append(n)
    for r in selected_rests:
        key = (r.measure_index or 0, r.staff or 1, r.voice or "1")
        per_measure_staff_voice[key].append(r)
    # Also need to know distinct staff-voice combos per measure for backup handling
    # Sort notes per group by onset, grace handling: grace before principal
    for k, lst in per_measure_staff_voice.items():
        # Sort grace notes before sustained: is_grace True first at same onset? Keep stable
        lst.sort(key=lambda x: (x.onset, 0 if getattr(x, "is_grace", False) else 1, getattr(x, "xml_order", 0) or 0))
    # Prepare output mapping entries
    output_mapping: list[dict[str, Any]] = []
    output_counter = 0
    # Keep effective attributes for first measure
    # Determine effective key/time/clef at display start by carrying from source
    # For first display measure, we emit attributes with effective state
    # Build measures sequentially
    # Track previous effective values for change detection
    prev_key_fifths: int | None = None
    prev_key_mode: str | None = None
    prev_time_beats: int | None = None
    prev_time_beat_type: int | None = None
    prev_divisions: int | None = None
    # Need to emit divisions = excerpt divisions (single)
    # For each measure index, determine effective attributes before building measure
    for mi, measure_ir in enumerate(display_measures):
        m_idx = measure_ir.measure_index
        measure_el = ET.SubElement(part, "measure", number=str(measure_ir.measure_number))
        # Attributes
        attrs_needed = False
        attr_el = None
        # Decide if this is first measure or attributes changed
        cur_div = divisions if mi == 0 else None  # only first needs divisions
        # But if source divisions changed and we normalized, we still emit once
        cur_key_fifths = measure_ir.key_fifths
        cur_key_mode = measure_ir.key_mode
        cur_time_beats = measure_ir.time_beats
        cur_time_beat_type = measure_ir.time_beat_type
        # Also consider clefs for this measure
        clefs_this_measure: dict[int, str] = {}
        for staff in range(1, num_staves + 1):
            clef = _effective_clef_for_measure(source_index, m_idx, staff)
            if clef:
                clefs_this_measure[staff] = clef
        # Determine if attributes need emission
        if mi == 0:
            attrs_needed = True
        else:
            if cur_key_fifths != prev_key_fifths or cur_key_mode != prev_key_mode:
                attrs_needed = True
            if cur_time_beats != prev_time_beats or cur_time_beat_type != prev_time_beat_type:
                attrs_needed = True
            # clef change detection: if clef for any staff differs from previous effective
            # Compare with previous measure's clefs (carry forward)
            # Simplify: emit clef if this measure's clef differs from previous measure's effective (we need to track prev clefs)
            # For now emit clef if present and differs from previous
            # We'll track prev clefs dict
            pass  # handled below
        # We'll maintain prev clefs
        if not hasattr(_build_isolated_musicxml, "_prev_clefs"):
            _build_isolated_musicxml._prev_clefs = {}  # type: ignore
        # Actually use closure variable
        # Instead we track outside loop: keep dict
        # For simplicity, emit clef at first measure for each staff if available
        need_clef = {}
        if mi == 0:
            for staff, clef_sign in clefs_this_measure.items():
                need_clef[staff] = clef_sign
            attrs_needed = True
        else:
            # check if any staff's clef changed from previous effective
            # previous effective is _prev_clefs dict
            for staff, clef_sign in clefs_this_measure.items():
                if _build_isolated_musicxml._prev_clefs.get(staff) != clef_sign:  # type: ignore
                    need_clef[staff] = clef_sign
                    attrs_needed = True
        if attrs_needed:
            attr_el = ET.SubElement(measure_el, "attributes")
            if mi == 0:
                ET.SubElement(attr_el, "divisions").text = str(divisions)
                if num_staves > 1:
                    ET.SubElement(attr_el, "staves").text = str(num_staves)
            # key
            if mi == 0 or cur_key_fifths != prev_key_fifths or cur_key_mode != prev_key_mode:
                if cur_key_fifths is not None:
                    key_el = ET.SubElement(attr_el, "key")
                    ET.SubElement(key_el, "fifths").text = str(cur_key_fifths)
                    if cur_key_mode:
                        ET.SubElement(key_el, "mode").text = cur_key_mode
                # If None but first measure and source had no key, assume 0?
            # time
            if mi == 0 or cur_time_beats != prev_time_beats or cur_time_beat_type != prev_time_beat_type:
                if cur_time_beats is not None and cur_time_beat_type is not None:
                    time_el = ET.SubElement(attr_el, "time")
                    ET.SubElement(time_el, "beats").text = str(cur_time_beats)
                    ET.SubElement(time_el, "beat-type").text = str(cur_time_beat_type)
                elif mi == 0:
                    diagnostics.append(f"missing time signature at measure {measure_ir.measure_number}; assuming 4/4")
                    time_el = ET.SubElement(attr_el, "time")
                    ET.SubElement(time_el, "beats").text = "4"
                    ET.SubElement(time_el, "beat-type").text = "4"
            # clefs
            for staff, clef_sign in need_clef.items():
                clef_el = ET.SubElement(attr_el, "clef")
                if num_staves > 1:
                    clef_el.set("number", str(staff))
                ET.SubElement(clef_el, "sign").text = clef_sign
                ET.SubElement(clef_el, "line").text = "2" if clef_sign == "G" else "4" if clef_sign == "F" else "3"
        # Update prev trackers
        prev_key_fifths, prev_key_mode = cur_key_fifths, cur_key_mode
        prev_time_beats, prev_time_beat_type = cur_time_beats, cur_time_beat_type
        # store clefs
        for staff, s in clefs_this_measure.items():
            _build_isolated_musicxml._prev_clefs[staff] = s  # type: ignore
        # Voice identity spans staves; split by voice, never by staff. This keeps
        # source cross-staff chords and melodic voice changes on one timeline.
        measure_duration = measure_ir.end - measure_ir.start
        measure_ticks = _duration_to_divisions(measure_duration, divisions)
        by_voice = defaultdict(list)
        for (measure_index, _, voice), selected in per_measure_staff_voice.items():
            if measure_index == m_idx:
                by_voice[voice].extend(selected)
        timelines = []
        for voice, selected in sorted(by_voice.items()):
            selected.sort(key=lambda note: (note.onset, note.xml_order or 0))
            timelines.append((selected[0].staff or 1, voice, selected))
        if not timelines:
            timelines.append((1, "1", []))
        # Now emit timelines in order, with backup between each except last
        # Need to compute measure_ticks for backup (full measure)
        for t_idx, (staff, voice, notes) in enumerate(timelines):
            # Build onset groups for this timeline
            # notes sorted already
            # Use Fraction cursor
            cursor = Fraction(0)
            # Group by onset
            # For empty timeline (no notes), we just emit a filler rest of measure_duration
            if not notes:
                # Create filler rest
                # Decide if this filler is for empty staff vs empty voice in otherwise occupied measure
                # Emit a single rest covering whole measure
                # But if measure is otherwise populated on other staff, this filler ensures staves synchronized?
                # MusicXML: when using single part with multiple staves, a rest on staff 2 with duration filling measure is valid.
                # We should emit filler rest
                n_el = ET.SubElement(measure_el, "note", {"print-object": "no"})
                ET.SubElement(n_el, "rest")
                # Use divisions ticks
                ET.SubElement(n_el, "duration").text = str(measure_ticks)
                ET.SubElement(n_el, "voice").text = voice
                ET.SubElement(n_el, "staff").text = str(staff)
                # type: choose appropriate based on measure_duration
                typ, dots = _fraction_to_type_and_dots(measure_duration)
                ET.SubElement(n_el, "type").text = typ
                for _ in range(dots):
                    ET.SubElement(n_el, "dot")
                # Do not add to output mapping (filler)
                # Advance cursor not needed as timeline ends
                # Handle backup for non-last timeline
                if t_idx != len(timelines) - 1:
                    backup_el = ET.SubElement(measure_el, "backup")
                    ET.SubElement(backup_el, "duration").text = str(measure_ticks)
                continue
            # Group by the original chord anchor, not merely simultaneous onset.
            raw_facts = {fact.identity: fact for fact in source_index.source_audit.notes}
            onset_groups = defaultdict(list)
            for nn in notes:
                identity = nn.note_id if isinstance(nn, WrittenNoteIR) else nn.rest_id
                fact = raw_facts[identity]
                onset_groups[(nn.onset, fact.chord_anchor)].append(nn)
            groups = sorted(onset_groups.values(), key=lambda group: (
                group[0].onset, min(note.xml_order or 0 for note in group)))
            for group in groups:
                onset = group[0].onset
                # Compute gap from current cursor to this onset
                # onset is absolute Fraction (global), measure_ir.start is global start
                expected_cursor_time = onset - measure_ir.start
                gap = expected_cursor_time - cursor
                if gap < Fraction(0):
                    # Overlap due to grace notes (0 duration) or chord notes? For chord group overlapping same onset, gap 0, okay. For overlapping voices, gap negative indicates simultaneous within same voice? That would be error; but we can diagnose.
                    raise ValueError(f"unsupported overlap in measure {measure_ir.measure_number} staff {staff} voice {voice}: gap {gap}")
                if gap > Fraction(0):
                    # Insert filler rest for gap
                    dur_ticks = _duration_to_divisions(gap, divisions)
                    if dur_ticks > 0:
                        r_el = ET.SubElement(measure_el, "note", {"print-object": "no"})
                        ET.SubElement(r_el, "rest")
                        ET.SubElement(r_el, "duration").text = str(dur_ticks)
                        ET.SubElement(r_el, "voice").text = voice
                        ET.SubElement(r_el, "staff").text = str(staff)
                        typ, dots = _fraction_to_type_and_dots(gap)
                        ET.SubElement(r_el, "type").text = typ
                        for _ in range(dots):
                            ET.SubElement(r_el, "dot")
                    cursor += gap
                # Now emit group notes
                # Sort group: rests vs notes, pitch order
                # For chord handling: notes sharing onset and same staff/voice with is_chord_continuation or pitch grouping should be chord
                # But our group already is same onset; we treat first as anchor, rest as chord
                # However if group contains both notes and rests at same onset (should not), prioritize notes
                # Separate rests and notes in group
                notes_part = [x for x in group if isinstance(x, WrittenNoteIR)]
                rests_part = [x for x in group if isinstance(x, RestEventIR)]
                # Emit rests first? Usually not combined. If group has rests, emit them as isolated (should be at same onset but rests are not chord)
                # For simplicity, emit notes as chord group, then rests separately? But they share same onset, so they'd be simultaneous which is not valid. We'll emit notes first, then rests with gap 0 would be after? Better to emit notes, rests already accounted as filler but true constituent rests at same onset as notes would be overlapping; we treat rests as separate onset group? Actually rest onset equals note onset would be simultaneous rest and note on same staff/voice invalid; but our grouping lumps them. We'll handle by emitting notes, then if rests_part, they will be emitted as chord? That is wrong.
                # Assume groups are homogeneous (all notes or single rest). For mixed, prioritize notes and treat rests as filler afterwards (diagnostic)
                if notes_part and rests_part:
                    diagnostics.append(f"mixed notes and rests at same onset in measure {measure_ir.measure_number}")
                # Emit notes
                # Need to decide duration for gap advance: use max duration of group (for notes)
                max_dur = Fraction(0)
                # Preserve written grace order. Only source chord continuations
                # may join a grace anchor; metrical notes have their own anchor.
                ordered_notes = sorted(notes_part, key=lambda note: (
                    not note.is_grace, note.xml_order or 0))
                metrical_anchor = False
                grace_anchor = False
                for nn in ordered_notes:
                    n_el = ET.SubElement(measure_el, "note", id=nn.note_id)
                    if nn.is_grace:
                        if nn.is_chord_continuation and grace_anchor:
                            ET.SubElement(n_el, "chord")
                        else:
                            grace_anchor = True
                    else:
                        if metrical_anchor:
                            ET.SubElement(n_el, "chord")
                        metrical_anchor = True
                    # Grace handling
                    if nn.is_grace:
                        ET.SubElement(n_el, "grace")
                        # grace notes usually have slash? Not needed
                    # Pitch
                    step, alter, octv = _midi_to_step_alter_octave(nn.pitch_midi, None, nn.alter, nn.accidental)
                    # Prefer stored step/octave if available
                    if nn.pitch_step:
                        step = nn.pitch_step
                    if nn.pitch_octave is not None:
                        octv = nn.pitch_octave
                    if nn.alter is not None:
                        alter = nn.alter
                    pitch_el = ET.SubElement(n_el, "pitch")
                    ET.SubElement(pitch_el, "step").text = step
                    if alter != 0:
                        ET.SubElement(pitch_el, "alter").text = str(alter)
                    ET.SubElement(pitch_el, "octave").text = str(octv)
                    # Duration: for grace nodes, no duration element? But MusicXML grace may have no duration; we emit 0? Let's emit without duration for grace
                    if not nn.is_grace:
                        dur_ticks = _duration_to_divisions(nn.duration, divisions)
                        ET.SubElement(n_el, "duration").text = str(dur_ticks)
                        # Track max duration for cursor advance
                        if nn.duration > max_dur:
                            max_dur = nn.duration
                    else:
                        # grace has no metrical duration
                        # Optionally add duration 0? Keep no duration
                        pass
                    # Tie
                    if nn.tie_start or nn.tie_stop:
                        if nn.tie_start:
                            ET.SubElement(n_el, "tie", type="start")
                        if nn.tie_stop:
                            ET.SubElement(n_el, "tie", type="stop")
                    ET.SubElement(n_el, "voice").text = voice
                    # Type
                    raw_info = source_index.raw_note_info_by_id.get(nn.note_id, {})
                    dots = raw_info.get("dots", 0) if raw_info else 0
                    typ = raw_info.get("duration_type") if raw_info and raw_info.get("duration_type") else nn.duration_type
                    if typ:
                        ET.SubElement(n_el, "type").text = typ
                        for _ in range(dots):
                            ET.SubElement(n_el, "dot")
                    else:
                        typ_inf, dots_inf = _fraction_to_type_and_dots(nn.duration)
                        ET.SubElement(n_el, "type").text = typ_inf
                        for _ in range(dots_inf):
                            ET.SubElement(n_el, "dot")
                    # Accidental
                    if nn.accidental:
                        ET.SubElement(n_el, "accidental").text = nn.accidental
                    # Time modification for tuplets
                    if nn.tuplet_actual is not None and nn.tuplet_normal is not None:
                        time_mod_el = ET.SubElement(n_el, "time-modification")
                        ET.SubElement(time_mod_el, "actual-notes").text = str(nn.tuplet_actual)
                        ET.SubElement(time_mod_el, "normal-notes").text = str(nn.tuplet_normal)
                    if raw_info.get("stem"):
                        ET.SubElement(n_el, "stem").text = raw_info["stem"]
                    ET.SubElement(n_el, "staff").text = str(nn.staff or 1)
                    # Notations: slur, tuplet, arpeggiate, articulations
                    has_notations = nn.has_slur_start or nn.has_slur_stop or nn.arpeggiate or nn.articulations or nn.phrase_start or nn.phrase_stop or (nn.tie_start or nn.tie_stop)
                    if has_notations:
                        not_el = ET.SubElement(n_el, "notations")
                        if nn.tie_start:
                            ET.SubElement(not_el, "tied", type="start")
                        if nn.tie_stop:
                            ET.SubElement(not_el, "tied", type="stop")
                        # Slur: check if both endpoints within selection? For isolated, we need to decide to keep or drop dangling
                        # We'll keep if both start and stop within selection group across measures: need global check not per-measure
                        # For now emit as stored but add diagnostic if dangling (start without stop or vice versa in selection)
                        # Determine dangling: count start/stop in selection
                        # We'll do global check after building (diagnostic already added)
                        if nn.has_slur_start:
                            for num in (nn.slur_start_numbers or ("1",)):
                                ET.SubElement(not_el, "slur", type="start", number=str(num))
                        if nn.has_slur_stop:
                            for num in (nn.slur_stop_numbers or ("1",)):
                                ET.SubElement(not_el, "slur", type="stop", number=str(num))
                        if nn.phrase_start:
                            for num in (nn.phrase_start_numbers or ("1",)):
                                ET.SubElement(not_el, "phrase", type="start", number=str(num))
                        if nn.phrase_stop:
                            for num in (nn.phrase_stop_numbers or ("1",)):
                                ET.SubElement(not_el, "phrase", type="stop", number=str(num))
                        if nn.arpeggiate:
                            ET.SubElement(not_el, "arpeggiate")
                        if nn.articulations:
                            art_el = ET.SubElement(not_el, "articulations")
                            for art in nn.articulations:
                                ET.SubElement(art_el, art)
                    # Note mapping
                    output_mapping.append({
                        "output_index": output_counter,
                        "source_note_id": nn.note_id,
                        "staff": nn.staff or 1,
                        "voice": voice,
                        "measure_index": m_idx,
                        "measure_number": measure_ir.measure_number,
                        "filler": False,
                    })
                    output_counter += 1
                # Emit rests in group (constituent rests) if any
                for r_idx, rr in enumerate(rests_part):
                    # For rests, chord not applicable
                    n_el = ET.SubElement(measure_el, "note", id=rr.rest_id)
                    ET.SubElement(n_el, "rest")
                    dur_ticks = _duration_to_divisions(rr.duration, divisions)
                    ET.SubElement(n_el, "duration").text = str(dur_ticks)
                    ET.SubElement(n_el, "voice").text = voice
                    typ = rr.duration_type or _fraction_to_type_and_dots(rr.duration)[0]
                    ET.SubElement(n_el, "type").text = typ
                    # dots for rests? if duration dotted need dots. Infer from duration vs type
                    # For simplicity add dots if needed via fraction mapping
                    _, dots = _fraction_to_type_and_dots(rr.duration)
                    # add dots
                    for _ in range(dots):
                        ET.SubElement(n_el, "dot")
                    ET.SubElement(n_el, "staff").text = str(rr.staff or 1)
                    output_mapping.append({
                        "output_index": output_counter,
                        "source_note_id": rr.rest_id,
                        "staff": rr.staff or 1,
                        "voice": voice,
                        "measure_index": m_idx,
                        "measure_number": measure_ir.measure_number,
                        "is_rest": True,
                        "filler": False,
                    })
                    output_counter += 1
                    if rr.duration > max_dur:
                        max_dur = rr.duration
                metrical = [n for n in ordered_notes if not n.is_grace]
                cursor += metrical[0].duration if metrical else (rests_part[0].duration if rests_part else Fraction(0))
            # After groups, fill trailing gap to measure end
            remaining = measure_ir.end - (measure_ir.start + cursor)
            if remaining > Fraction(0):
                dur_ticks = _duration_to_divisions(remaining, divisions)
                if dur_ticks > 0:
                    r_el = ET.SubElement(measure_el, "note", {"print-object": "no"})
                    ET.SubElement(r_el, "rest")
                    ET.SubElement(r_el, "duration").text = str(dur_ticks)
                    ET.SubElement(r_el, "voice").text = voice
                    ET.SubElement(r_el, "staff").text = str(staff)
                    typ, dots = _fraction_to_type_and_dots(remaining)
                    ET.SubElement(r_el, "type").text = typ
                    for _ in range(dots):
                        ET.SubElement(r_el, "dot")
                    # Mark as filler but not in mapping? We can choose to not map.
                    # But for completeness, we include filler diagnostics
                    diagnostics.append(f"filler rest {remaining} at end of measure {measure_ir.measure_number} staff {staff} voice {voice}")
            # Emit backup if not last timeline
            if t_idx != len(timelines) - 1:
                backup_el = ET.SubElement(measure_el, "backup")
                ET.SubElement(backup_el, "duration").text = str(measure_ticks)
    # Serialize
    xml_decl = '<?xml version="1.0" encoding="UTF-8"?>\n'
    doctype = '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">\n'
    raw = ET.tostring(score, encoding="unicode")
    return xml_decl + doctype + raw, diagnostics, output_mapping


def cache_key_for_excerpt(manifest: dict[str, Any]) -> str:
    parts = [
        manifest.get("source_hash", ""),
        manifest.get("selected_part_id", "") or "",
        ",".join(sorted(manifest.get("resolved_written_ids", []))),
        f"{manifest.get('display_bounds', {}).get('min_measure_index')}-{manifest.get('display_bounds', {}).get('max_measure_index')}",
        str(manifest.get("divisions", "")),
        manifest.get("builder_version", ""),
        manifest.get("view_mode", "isolated"),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]
