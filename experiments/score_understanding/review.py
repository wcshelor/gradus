"""Score-understanding review harness: native evidence, snippets, HTML and Markdown.

Run via `python scripts/review_score_understanding.py`. Inputs are reference
scores in data/scores; outputs are repo-local artifacts/score_understanding.
The retained legacy rendering branch can inspect historical payloads, but normal
analysis and the native UI do not construct PracticeChunks.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from gradus.io.musicxml import load_musicxml_document  # noqa: E402
from gradus.normalize.converters import build_score_ir  # noqa: E402
from gradus.score_understanding import build_semantic_bundle  # noqa: E402


# Canonical Clair de Lune practice-chunk review spans.
# Manifest source-of-truth for regeneration; also mirrored in JSON manifest
# `clair_de_lune_review_manifest.json` in this directory.
REPO_ROOT = Path(__file__).resolve().parents[2]
CLAIR_DE_LUNE_SOURCE = REPO_ROOT / "data/scores/reference/debussy_clair-de-lune.musicxml"
CLAIR_DE_LUNE_REVIEW_SPANS: list[str] = ["15-16", "21-22", "25-26", "27-28", "31-32", "58-62"]
CLAIR_DE_LUNE_REVIEW_OUTPUT_ROOT = REPO_ROOT / "artifacts/score_understanding/reviews"


# ---------------------------------------------------------------------------
# helpers for span filtering (mirror local_inspection private helpers)
# ---------------------------------------------------------------------------

def _parse_measures(s: str) -> tuple[int, int]:
    s = s.strip()
    if "-" in s:
        a, b = s.split("-", 1)
        return int(a.strip()), int(b.strip())
    if ":" in s:
        a, b = s.split(":", 1)
        return int(a.strip()), int(b.strip())
    v = int(s)
    return v, v


def _int_measures(measure_numbers: tuple[str, ...]) -> list[int]:
    out: list[int] = []
    for m in measure_numbers:
        try:
            out.append(int(str(m).strip()))
        except Exception:
            continue
    return out


def _onset_bounds_for_span(bundle, a: int, b: int) -> tuple[Fraction | None, Fraction | None]:
    evs = [e for e in bundle.events if e.measure_index is not None and a <= int(str(e.measure_number or 0)) <= b]  # fallback
    # Better: use measure_number numeric if available
    evs2: list = []
    for e in bundle.events:
        mn = e.measure_number
        if mn is not None:
            try:
                iv = int(str(mn).strip())
            except Exception:
                continue
            if a <= iv <= b:
                evs2.append(e)
        elif e.measure_index is not None:
            # estimate: measure_number may be derived from index; use onset windows
            pass
    if evs2:
        evs = evs2
    else:
        # try onset window via measure_index mapping: use any events whose onset overlaps span's events?
        # If still empty, try generic filter via measure_index range if bundle has contiguous mapping
        # fallback: take all events and try to find measure_index range matching measure_numbers via first measure start
        # simplest: just return None bounds so span fallback via numeric check still works
        if not evs:
            # last fallback: use all events whose measure_number is parsable and in range? Already tried.
            # Use onset bounds of nearest found events? Return None.
            return None, None
    if not evs:
        return None, None
    return min(e.onset for e in evs), max(e.end for e in evs)


def _span_intersects_object(obj, a: int, b: int) -> bool:
    # Generic check for objects / chunks that have measure_numbers or measure_start/end
    mnums = getattr(obj, "measure_numbers", ())
    ints = _int_measures(tuple(mnums) if mnums else ())
    if ints:
        return any(a <= x <= b for x in ints)
    ms = getattr(obj, "measure_start", None)
    me = getattr(obj, "measure_end", None)
    if ms is not None and me is not None:
        try:
            # ms/me are measure indices or measure numbers? Treat as int if numeric
            return not (int(me) < a or int(ms) > b)
        except Exception:
            return False
    if ms is not None:
        try:
            return a <= int(ms) <= b
        except Exception:
            return False
    return False


def _in_onset_window(obj, start: Fraction | None, end: Fraction | None) -> bool:
    if start is None or end is None:
        return False
    o_start = getattr(obj, "start_onset", None)
    o_end = getattr(obj, "end_onset", None)
    # ScoreEvent uses onset/end, not start_onset
    if o_start is None:
        o_start = getattr(obj, "onset", None)
    if o_end is None:
        o_end = getattr(obj, "end", None)
    if o_start is None or o_end is None:
        return False
    return not (o_end <= start or o_start >= end)


def _event_in_span(event, a: int, b: int, onset_start, onset_end) -> bool:
    # check measure_number numeric
    mn = event.measure_number
    if mn is not None:
        try:
            iv = int(str(mn).strip())
            if a <= iv <= b:
                return True
        except Exception:
            pass
    # also try measure_index mismatch guard? measure_index may be 0-based; skip numeric check
    if _in_onset_window(event, onset_start, onset_end):
        return True
    # also allow if measure_index corresponds? Not reliable.
    return False


def _escape(s: str | None) -> str:
    if s is None:
        return "—"
    return html.escape(str(s))


# ---------------------------------------------------------------------------
# MusicXML snippet helpers — visual QA for chunk evidence
# ---------------------------------------------------------------------------

_DIVISIONS = 480
_MIDI_STEP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_MIDI_STEP_FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]


def _sanitize_filename(s: str) -> str:
    # replace characters unsafe for filenames (including : /)
    return re.sub(r"[^A-Za-z0-9._-]", "_", s)


def _sanitize_chunk_id(chunk_id: str) -> str:
    # keep colons as underscores for readability
    return _sanitize_filename(chunk_id).strip("_") or "chunk"


def _midi_to_step_alter_octave(midi: int, pitch_name: str | None = None, alter_hint: int | None = None, accidental_hint: str | None = None):
    # Prefer pitch_name if available (encodes correct spelling for -5 etc)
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
            # cross-check with midi? Keep spelling
            return step, alter, octv
    # fallback: derive from midi + alter_hint/accidental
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
    # fallback to C
    return "C", 0, octave


def _fraction_to_type_and_dots(duration: Fraction) -> tuple[str, int]:
    # Map common durations to MusicXML type. Fallback to quarter with ticks.
    # durations are in quarter notes.
    d = float(duration)
    # standard types
    mapping = [
        (4.0, "whole", 0),
        (3.0, "half", 1),  # dotted half = 3 q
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
    # dotted variants not listed (quarter dotted etc already); try heuristics
    if abs(d - 2.25) < 1e-6:
        return "quarter", 2  # not standard but approximate
    # fallback: choose closest type below and let duration ticks handle length
    # Use quarter for unknown but will render with correct duration ticks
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


def _duration_to_divisions(duration: Fraction, divisions: int = _DIVISIONS) -> int:
    # duration is in quarter notes; divisions per quarter
    return int(Fraction(duration) * divisions)


def events_to_musicxml_snippet(
    events: list,
    *,
    title: str,
    single_staff: bool | None = None,
    color_by_id: dict[str, str] | None = None,
) -> str:
    """Return MusicXML string for given ScoreEvents.

    * title used in <work> / <creator> metadata
    * single_staff if None auto-detects; True -> one staff, False -> grand staff (two parts)
    * color_by_id maps event_id -> hex color like '#1a73e8' for primary/context distinction
    """
    if not events:
        # minimal empty snippet
        events = []

    # sort
    events_sorted = sorted(events, key=lambda e: (e.onset, e.pitch_midi or -1))

    # auto-detect staff handling
    if single_staff is None:
        staves = {e.staff for e in events_sorted if e.staff is not None}
        hands = {e.hand for e in events_sorted if e.hand in ("right", "left")}
        if len(staves) > 1 or len(hands) > 1:
            single_staff = False
        else:
            single_staff = True

    # Determine attributes from first event or defaults
    key_sig = None
    time_sig = None
    tempo = None
    clef_hint = None
    for e in events_sorted:
        if e.key_signature and not key_sig:
            key_sig = e.key_signature
        if e.time_signature and not time_sig:
            time_sig = e.time_signature
        if e.clef and not clef_hint:
            clef_hint = e.clef
        if e.tempo_bpm and not tempo:
            tempo = e.tempo_bpm
    if not time_sig:
        time_sig = "4/4"
    # parse fifths from key_sig if numeric like "-5" or "2 major"
    fifths = 0
    mode = None
    if key_sig:
        m = re.match(r"^\s*(-?\d+)", str(key_sig))
        if m:
            try:
                fifths = int(m.group(1))
            except Exception:
                fifths = 0
        if "minor" in str(key_sig).lower():
            mode = "minor"
        elif "major" in str(key_sig).lower():
            mode = "major"

    time_beats = 4
    time_beat_type = 4
    if time_sig and "/" in str(time_sig):
        try:
            a, b = str(time_sig).split("/", 1)
            time_beats = int(a.strip())
            time_beat_type = int(b.strip())
        except Exception:
            pass

    # Build MusicXML tree
    score = ET.Element("score-partwise", version="4.0")
    # identification
    work = ET.SubElement(score, "work")
    ET.SubElement(work, "work-title").text = title
    identification = ET.SubElement(score, "identification")
    encoding = ET.SubElement(identification, "encoding")
    ET.SubElement(encoding, "software").text = "gradus practice_chunk_review snippet"

    part_list = ET.SubElement(score, "part-list")
    if single_staff:
        score_part = ET.SubElement(part_list, "score-part", id="P1")
        ET.SubElement(score_part, "part-name").text = "Snippet"
    else:
        # grand staff as two parts (RH/LH) - simple two staves across two parts
        for pid, pname in [("P1", "RH"), ("P2", "LH")]:
            sp = ET.SubElement(part_list, "score-part", id=pid)
            ET.SubElement(sp, "part-name").text = pname

    # Helper to create note element
    divisions = _DIVISIONS

    def _add_attributes(measure_el, clef_sign: str):
        attrs = ET.SubElement(measure_el, "attributes")
        ET.SubElement(attrs, "divisions").text = str(divisions)
        key_el = ET.SubElement(attrs, "key")
        ET.SubElement(key_el, "fifths").text = str(fifths)
        if mode:
            ET.SubElement(key_el, "mode").text = mode
        time_el = ET.SubElement(attrs, "time")
        ET.SubElement(time_el, "beats").text = str(time_beats)
        ET.SubElement(time_el, "beat-type").text = str(time_beat_type)
        clef_el = ET.SubElement(attrs, "clef")
        ET.SubElement(clef_el, "sign").text = clef_sign
        ET.SubElement(clef_el, "line").text = "2" if clef_sign == "G" else "4"

    # Group by onset for chord handling
    onset_groups: dict[Fraction, list] = defaultdict(list)
    for e in events_sorted:
        onset_groups[e.onset].append(e)
    sorted_onsets = sorted(onset_groups.keys())

    # Decide clef per staff
    def _clef_for_events(ev_list):
        if not ev_list:
            return "G"
        # median midi
        mids = [e.pitch_midi for e in ev_list if e.pitch_midi is not None]
        if not mids:
            return "G"
        median = sorted(mids)[len(mids)//2]
        return "G" if median >= 60 else "F"

    if single_staff:
        # Single part P1
        part = ET.SubElement(score, "part", id="P1")
        measure = ET.SubElement(part, "measure", number="1")
        # attributes
        first_clef = clef_hint or _clef_for_events(events_sorted)
        if first_clef not in ("G", "F"):
            first_clef = "G" if first_clef.upper().startswith("G") else "F"
        _add_attributes(measure, first_clef)
        # optional direction with title/measure info
        direction = ET.SubElement(measure, "direction", placement="above")
        dir_type = ET.SubElement(direction, "direction-type")
        ET.SubElement(dir_type, "words").text = title

        # If no events, add rest covering one measure
        if not sorted_onsets:
            n = ET.SubElement(measure, "note")
            ET.SubElement(n, "rest")
            ET.SubElement(n, "duration").text = str(divisions * time_beats // time_beat_type * 4 // 4 if time_beat_type else divisions * 4)
            # use whole rest type
            ET.SubElement(n, "type").text = "whole"
        else:
            prev_onset = None
            for idx, onset in enumerate(sorted_onsets):
                group = sorted(onset_groups[onset], key=lambda e: e.pitch_midi or 0)
                # gap handling: insert rest if gap > group's max duration? Simplify gap as onset diff minus max group duration not needed if we treat notes as chord simultaneous.
                if prev_onset is not None:
                    gap = onset - prev_onset
                    # We need to determine if previous group max duration is smaller than gap; then rest needed.
                    # But we treat chord groups as single max duration; however we don't have per-group duration var easily from previous iteration.
                    # Simpler: if gap is larger than ~1/64, insert rest representing gap minus previous max duration? For monophonic runs gap == duration so no rest needed.
                    # We'll approximate: if gap > Fraction(1,64), we already advanced via previous notes' duration, but we inserted notes sequentially so next note starts immediately after previous.
                    # To reflect gap, we insert rest of duration = gap - avg_prev_duration? This is heuristic.
                    # Instead we just insert forward/rest if gap != previous group's max duration.
                    prev_group = onset_groups[prev_onset]
                    prev_max_dur = max((e.duration for e in prev_group if e.duration is not None), default=Fraction(1, 4))
                    # gap includes time from prev_onset to onset, while prev note occupied prev_max_dur
                    rest_needed = gap - prev_max_dur
                    if rest_needed > Fraction(0):
                        # insert rest
                        dur_ticks = _duration_to_divisions(rest_needed, divisions)
                        if dur_ticks > 0:
                            n = ET.SubElement(measure, "note")
                            ET.SubElement(n, "rest")
                            ET.SubElement(n, "duration").text = str(dur_ticks)
                            typ, dots = _fraction_to_type_and_dots(rest_needed)
                            ET.SubElement(n, "type").text = typ
                            for _ in range(dots):
                                ET.SubElement(n, "dot")
                # write chord notes for this onset
                for n_idx, ev in enumerate(group):
                    is_rest = bool(ev.is_rest)
                    attrs = {}
                    if color_by_id and ev.event_id in color_by_id:
                        attrs["color"] = color_by_id[ev.event_id]
                    n = ET.SubElement(measure, "note", **attrs) if attrs else ET.SubElement(measure, "note")
                    if n_idx > 0 and not is_rest:
                        ET.SubElement(n, "chord")
                    if is_rest:
                        ET.SubElement(n, "rest")
                    else:
                        pitch_el = ET.SubElement(n, "pitch")
                        step, alter, octv = _midi_to_step_alter_octave(ev.pitch_midi or 60, ev.pitch_name, ev.alter, ev.accidental)
                        ET.SubElement(pitch_el, "step").text = step
                        if alter != 0:
                            ET.SubElement(pitch_el, "alter").text = str(alter)
                        ET.SubElement(pitch_el, "octave").text = str(octv)
                    dur_frac = ev.duration if ev.duration is not None else Fraction(1, 4)
                    if dur_frac <= 0:
                        dur_frac = Fraction(1, 4)
                    dur_ticks = _duration_to_divisions(dur_frac, divisions)
                    if dur_ticks <= 0:
                        dur_ticks = divisions // 4
                    ET.SubElement(n, "duration").text = str(dur_ticks)
                    # voice
                    ET.SubElement(n, "voice").text = "1"
                    typ, dots = _fraction_to_type_and_dots(dur_frac)
                    ET.SubElement(n, "type").text = typ
                    for _ in range(dots):
                        ET.SubElement(n, "dot")
                    if not is_rest and ev.pitch_midi is not None:
                        # add lyric to show midi/pitch for QA if color not enough
                        pass
                    # store staff if grand? not needed for single
                prev_onset = onset
    else:
        # Grand staff as two parts
        # Split events by staff/hand
        right_events = [e for e in events_sorted if (e.staff == 1 or e.hand == "right")]
        left_events = [e for e in events_sorted if (e.staff == 2 or e.hand == "left")]
        # If staff/hand ambiguous, distribute by pitch median
        ambiguous = [e for e in events_sorted if e not in right_events and e not in left_events]
        if ambiguous:
            # assign by pitch: higher -> right, lower -> left
            for e in ambiguous:
                if e.pitch_midi is not None and e.pitch_midi >= 60:
                    right_events.append(e)
                else:
                    left_events.append(e)
        # Ensure both have at least some? If one empty, still create part with rest
        for pid, evs, default_clef in [("P1", right_events, "G"), ("P2", left_events, "F")]:
            part = ET.SubElement(score, "part", id=pid)
            measure = ET.SubElement(part, "measure", number="1")
            clef_sign = default_clef
            if evs:
                # try to detect from events
                cands = [e.clef for e in evs if e.clef]
                if cands:
                    clef_sign = cands[0] if cands[0] in ("G","F") else default_clef
                else:
                    clef_sign = _clef_for_events(evs)
            _add_attributes(measure, clef_sign)
            if pid == "P1":
                direction = ET.SubElement(measure, "direction", placement="above")
                dir_type = ET.SubElement(direction, "direction-type")
                ET.SubElement(dir_type, "words").text = title
            if not evs:
                n = ET.SubElement(measure, "note")
                ET.SubElement(n, "rest")
                ET.SubElement(n, "duration").text = str(divisions * 4)
                ET.SubElement(n, "type").text = "whole"
            else:
                groups: dict[Fraction, list] = defaultdict(list)
                for e in evs:
                    groups[e.onset].append(e)
                sorted_o = sorted(groups.keys())
                prev = None
                for onset in sorted_o:
                    grp = sorted(groups[onset], key=lambda e: e.pitch_midi or 0)
                    if prev is not None:
                        gap = onset - prev
                        prev_grp = groups[prev]
                        prev_max = max((e.duration for e in prev_grp if e.duration is not None), default=Fraction(1,4))
                        rest_needed = gap - prev_max
                        if rest_needed > Fraction(0):
                            dur_ticks = _duration_to_divisions(rest_needed, divisions)
                            if dur_ticks > 0:
                                n = ET.SubElement(measure, "note")
                                ET.SubElement(n, "rest")
                                ET.SubElement(n, "duration").text = str(dur_ticks)
                                typ, dots = _fraction_to_type_and_dots(rest_needed)
                                ET.SubElement(n, "type").text = typ
                                for _ in range(dots):
                                    ET.SubElement(n, "dot")
                    for n_idx, ev in enumerate(grp):
                        is_rest = bool(ev.is_rest)
                        attrs = {}
                        if color_by_id and ev.event_id in color_by_id:
                            attrs["color"] = color_by_id[ev.event_id]
                        n = ET.SubElement(measure, "note", **attrs) if attrs else ET.SubElement(measure, "note")
                        if n_idx > 0 and not is_rest:
                            ET.SubElement(n, "chord")
                        if is_rest:
                            ET.SubElement(n, "rest")
                        else:
                            pitch_el = ET.SubElement(n, "pitch")
                            step, alter, octv = _midi_to_step_alter_octave(ev.pitch_midi or 60, ev.pitch_name, ev.alter, ev.accidental)
                            ET.SubElement(pitch_el, "step").text = step
                            if alter != 0:
                                ET.SubElement(pitch_el, "alter").text = str(alter)
                            ET.SubElement(pitch_el, "octave").text = str(octv)
                        dur_frac = ev.duration if ev.duration is not None else Fraction(1,4)
                        if dur_frac <= 0:
                            dur_frac = Fraction(1,4)
                        dur_ticks = _duration_to_divisions(dur_frac, divisions)
                        if dur_ticks <=0:
                            dur_ticks = divisions //4
                        ET.SubElement(n, "duration").text = str(dur_ticks)
                        ET.SubElement(n, "voice").text = "1"
                        typ, dots = _fraction_to_type_and_dots(dur_frac)
                        ET.SubElement(n, "type").text = typ
                        for _ in range(dots):
                            ET.SubElement(n, "dot")
                    prev = onset

    # serialize
    xml_decl = '<?xml version="1.0" encoding="UTF-8"?>\n'
    doctype = '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">\n'
    raw = ET.tostring(score, encoding="unicode")
    return xml_decl + doctype + raw


def _find_mscore() -> str | None:
    for cand in [
        shutil.which("mscore"),
        shutil.which("musescore"),
        shutil.which("mscore4"),
        "/usr/local/bin/mscore",
        "/Applications/MuseScore 4.app/Contents/MacOS/mscore",
        "/Applications/MuseScore.app/Contents/MacOS/mscore",
    ]:
        if cand and Path(cand).exists():
            return cand
    return None


# Rendering is off by default for fast MD generation; enable with --render
_RENDER_ENABLED = False

def render_musicxml_to_png_or_svg(musicxml_path: Path, image_path: Path) -> tuple[bool, str | None]:
    """Try to render MusicXML to PNG via MuseScore. Returns (success, diagnostic)."""
    if not _RENDER_ENABLED:
        return False, "render disabled (default off; use --render to enable)"
    mscore = _find_mscore()
    if not mscore:
        return False, "MuseScore not found — render unavailable"
    # try mscore -> png directly, else via pdf
    image_path = Path(image_path)
    image_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_pdf = image_path.with_suffix(".pdf")
    try:
        # try direct png
        # mscore can write png via -o; try png first then pdf fallback
        cmd_png = [mscore, str(musicxml_path), "-o", str(image_path)]
        res = subprocess.run(cmd_png, capture_output=True, text=True, timeout=30)
        # mscore sometimes writes <name>-1.png for single-page scores instead of <name>.png
        candidate = None
        if image_path.is_file() and image_path.stat().st_size >= 200:
            candidate = image_path
        else:
            # check for -1 variant
            alt = image_path.with_name(image_path.stem + "-1.png")
            if alt.is_file() and alt.stat().st_size >= 200:
                try:
                    # normalize to expected name
                    alt.rename(image_path)
                    candidate = image_path
                except Exception:
                    candidate = alt
                    # update image_path reference for caller? Keep alt as candidate
                    # copy alt to expected path
                    try:
                        shutil.copy(str(alt), str(image_path))
                        candidate = image_path
                    except Exception:
                        pass
            else:
                # glob for any <stem>-*.png
                import glob as _glob2
                pattern = str(image_path.parent / (image_path.stem + "-*.png"))
                matches = sorted(_glob2.glob(pattern))
                if matches and Path(matches[0]).is_file() and Path(matches[0]).stat().st_size >= 200:
                    try:
                        shutil.copy(matches[0], image_path)
                        candidate = image_path
                    except Exception:
                        candidate = Path(matches[0])
        if candidate is not None and candidate.is_file() and candidate.stat().st_size >= 200:
            # ensure standardized path exists
            return True, None
        # fallback pdf then convert
        cmd_pdf = [mscore, str(musicxml_path), "-o", str(tmp_pdf)]
        res2 = subprocess.run(cmd_pdf, capture_output=True, text=True, timeout=30)
        if res2.returncode != 0 or not tmp_pdf.is_file() or tmp_pdf.stat().st_size < 500:
            msg = (res2.stderr or res.stdout or "")[:300]
            return False, f"MuseScore pdf export failed rc={res2.returncode}: {msg}" if msg else "MuseScore export failed"
        # pdf -> png via pdftoppm / gs / convert
        pdftoppm = shutil.which("pdftoppm")
        gs = shutil.which("gs")
        convert = shutil.which("convert")
        import glob as _glob
        import tempfile as _tmp
        import os
        from gradus.paths import scratch_directory
        tmpdir = _tmp.mkdtemp(dir=scratch_directory())
        base = os.path.join(tmpdir, "page")
        if pdftoppm:
            res3 = subprocess.run([pdftoppm, "-png", "-r", "150", str(tmp_pdf), base], capture_output=True, text=True, timeout=30)
            if res3.returncode != 0:
                return False, f"pdftoppm failed: {res3.stderr[:200]}"
            pngs = sorted(_glob.glob(base + "-*.png"))
            if not pngs and Path(base + ".png").exists():
                pngs = [base + ".png"]
            if not pngs:
                return False, "pdftoppm produced no PNGs"
            shutil.copy(pngs[0], image_path)
            if image_path.stat().st_size >= 200:
                return True, None
            return False, "rendered PNG too small"
        elif gs:
            out_tmp = os.path.join(tmpdir, "gs.png")
            res3 = subprocess.run(["gs","-dSAFER","-dBATCH","-dNOPAUSE","-r150","-sDEVICE=png16m",f"-sOutputFile={out_tmp}", str(tmp_pdf)], capture_output=True, text=True, timeout=30)
            if res3.returncode !=0 or not Path(out_tmp).exists():
                return False, f"Ghostscript failed: {res3.stderr[:200]}"
            shutil.copy(out_tmp, image_path)
            return True, None
        elif convert:
            out_tmp = os.path.join(tmpdir, "conv.png")
            res3 = subprocess.run(["convert","-density","150", f"{tmp_pdf}[0]", out_tmp], capture_output=True, text=True, timeout=30)
            if res3.returncode!=0 or not Path(out_tmp).exists():
                return False, f"convert failed: {res3.stderr[:200]}"
            shutil.copy(out_tmp, image_path)
            return True, None
        else:
            return False, "No PDF→PNG converter (pdftoppm/gs/convert) available"
    except subprocess.TimeoutExpired:
        return False, "MuseScore render timed out"
    except Exception as exc:
        return False, str(exc)[:300]
    finally:
        try:
            if tmp_pdf.exists():
                tmp_pdf.unlink()
        except Exception:
            pass


def _decide_single_staff(events: list) -> bool:
    if not events:
        return True
    staves = {e.staff for e in events if e.staff is not None}
    hands = {e.hand for e in events if e.hand in ("right","left")}
    if len(staves) > 1 or len(hands) > 1:
        return False
    return True


def write_chunk_snippets(chunk, events_by_id: dict, out_dir: Path, *, in_span_events: list | None = None) -> dict:
    """Generate MusicXML snippets for a chunk. Returns artifact dict."""
    snippets_dir = Path(out_dir) / "snippets"
    snippets_dir.mkdir(parents=True, exist_ok=True)
    cid_safe = _sanitize_chunk_id(chunk.chunk_id)
    # primary events
    primary_events = [events_by_id[eid] for eid in chunk.primary_event_ids if eid in events_by_id]
    # context events
    context_events = [events_by_id[eid] for eid in chunk.context_event_ids if eid in events_by_id]
    # combined for context-inclusive
    primary_context_events = primary_events + context_events
    # sort combined by onset
    primary_context_events = sorted(primary_context_events, key=lambda e: (e.onset, e.pitch_midi or 0))
    primary_events = sorted(primary_events, key=lambda e: (e.onset, e.pitch_midi or 0))

    artifacts: dict[str, str | None] = {}

    # decide staff handling based on primary vs combined vs full passage
    def _write_one(ev_list, suffix: str, title: str, color_map: dict | None = None):
        if not ev_list:
            return None, None, None
        single = _decide_single_staff(ev_list)
        xml = events_to_musicxml_snippet(ev_list, title=title, single_staff=single, color_by_id=color_map)
        fname = f"chunk_{cid_safe}__{suffix}.musicxml"
        fpath = snippets_dir / fname
        fpath.write_text(xml, encoding="utf-8")
        rel = f"snippets/{fname}"
        # try render
        png_fname = f"chunk_{cid_safe}__{suffix}.png"
        png_path = snippets_dir / png_fname
        ok, diag = render_musicxml_to_png_or_svg(fpath, png_path)
        rel_png = f"snippets/{png_fname}" if ok else None
        if not ok and png_path.exists():
            try:
                png_path.unlink()
            except Exception:
                pass
            rel_png = None
        return rel, rel_png, diag

    # primary
    primary_title = f"{chunk.label} — primary ({chunk.chunk_id})"
    # add measure span and kind for readability
    primary_musicxml, primary_png, primary_diag = _write_one(primary_events, "primary", primary_title)
    artifacts["primary_musicxml"] = primary_musicxml
    artifacts["primary_render"] = primary_png
    if primary_diag and not primary_png:
        artifacts["primary_render_diagnostic"] = primary_diag

    # primary_context if exists
    if context_events:
        # color primary blue, context grey
        color_map = {}
        for eid in chunk.primary_event_ids:
            color_map[eid] = "#1a73e8"
        for eid in chunk.context_event_ids:
            color_map[eid] = "#7a7a7a"
        ctx_title = f"{chunk.label} — primary+context ({chunk.chunk_id})"
        pc_musicxml, pc_png, pc_diag = _write_one(primary_context_events, "primary_context", ctx_title, color_map=color_map)
        artifacts["primary_context_musicxml"] = pc_musicxml
        artifacts["primary_context_render"] = pc_png
        if pc_diag and not pc_png:
            artifacts["primary_context_render_diagnostic"] = pc_diag
    else:
        artifacts["primary_context_musicxml"] = None
        artifacts["primary_context_render"] = None

    # full passage snippet (optional per chunk) — use measure span events if provided
    # We'll let caller handle global full passage; here also generate per-chunk full if in_span_events provided and differs
    if in_span_events is not None:
        # full passage for this chunk's measure span? Use all events whose measure_number in chunk.measure_numbers OR onset window
        # For simplicity check global in_span_events that intersect chunk span
        full_candidates = []
        # if chunk has measure_numbers, filter in_span_events by those numbers
        mnums = set(str(x) for x in chunk.measure_numbers) if chunk.measure_numbers else set()
        if mnums:
            for e in in_span_events:
                if str(e.measure_number or "") in mnums:
                    full_candidates.append(e)
                elif e.measure_number is None and str(e.measure_index or "") in mnums:
                    full_candidates.append(e)
        if not full_candidates:
            # fallback to in_span_events
            full_candidates = list(in_span_events)
        if full_candidates and len(full_candidates) > len(primary_events):
            full_candidates = sorted(full_candidates, key=lambda e: (e.onset, e.pitch_midi or 0))
            full_title = f"{chunk.label} — full passage m.{','.join(chunk.measure_numbers) or '?'}"
            full_musicxml, full_png, full_diag = _write_one(full_candidates, "full", full_title)
            artifacts["full_passage_musicxml"] = full_musicxml
            artifacts["full_passage_render"] = full_png
            if full_diag and not full_png:
                artifacts["full_passage_render_diagnostic"] = full_diag
        else:
            artifacts["full_passage_musicxml"] = None
            artifacts["full_passage_render"] = None
    else:
        artifacts["full_passage_musicxml"] = None
        artifacts["full_passage_render"] = None

    # clean None entries? Keep for explicit
    return artifacts


# ---------------------------------------------------------------------------
# HTML generation
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Helpers for semantic summary presentation (no semantic logic change)
# ---------------------------------------------------------------------------

def _is_background_fallback(chunk, a: int | None = None, b: int | None = None) -> bool:
    """True if generic fallback/background chunk — now span-aware for all fallback kinds.

    - hand_stream/passage with fallback are always background
    - any fallback chunk (incl. chordal_texture) whose measure span is much larger than
      the report span (a-b) is demoted to background, so mm.15-16 doesn't surface a
      14-26 rolled texture as high-signal.
    """
    traits = set(chunk.traits or ())
    caveats = set(chunk.caveats or ())
    is_fallback = "fallback" in traits or "fallback_chunk" in caveats or "inferred" in traits
    kind = chunk.kind
    # hand_stream / passage: always background if fallback or huge
    if kind in ("hand_stream", "passage"):
        if is_fallback:
            return True
        if len(chunk.measure_numbers) > 6:
            return True
        if a is not None and b is not None:
            ints = _int_measures(tuple(chunk.measure_numbers))
            if ints:
                outside = sum(1 for x in ints if x < a or x > b)
                if len(ints) > 0 and outside / len(ints) > 0.7:
                    return True
        return False
    # other kinds: background if fallback and span much larger than report span
    if is_fallback:
        has_source = bool(getattr(chunk, "source_object_ids", ()) or ())
        ints = _int_measures(tuple(chunk.measure_numbers))
        if ints and a is not None and b is not None:
            report_width = b - a + 1
            # phrase that is only slightly larger (e.g., 27-29 vs 27-28) stays featured
            if kind == "phrase" and len(ints) <= report_width + 2:
                return False
            # huge span relative to report => background
            if len(ints) > max(6, report_width * 3):
                # keep source-backed phrase if reasonable overlap
                overlap = sum(1 for x in ints if a <= x <= b)
                if has_source and overlap / len(ints) >= 0.4:
                    return False
                outside_ratio = (len(ints) - overlap) / len(ints) if len(ints) else 1
                if outside_ratio > 0.6:
                    return True
                if not has_source and len(ints) > 6:
                    return True
            # low overlap => background
            overlap = sum(1 for x in ints if a <= x <= b)
            if len(ints) > 4 and overlap / len(ints) < 0.3:
                return True
            # majority outside => background (e.g., 14-26 vs 15-16: 11/13 outside)
            if len(ints) > 4:
                outside = len(ints) - overlap
                if outside / len(ints) > 0.6:
                    return True
        else:
            # no span context: old heuristic for chordal_texture without source
            if kind == "chordal_texture" and len(chunk.measure_numbers) > 6 and not has_source:
                return True
    return False

def _chunk_why_line(chunk) -> str:
    """One-line pianist-readable 'why it exists' from kind/traits/payload/caveats."""
    kind = chunk.kind
    traits = list(chunk.traits or ())
    payload = chunk.payload or {}
    caveats = list(chunk.caveats or ())
    parts = []
    # primary why from payload boundary / grouped kinds / dynamics / rolled
    boundary = payload.get("boundary_reason") or payload.get("grouped_kinds") or ""
    if isinstance(boundary, (list, tuple)):
        boundary = ", ".join(str(x) for x in boundary[:3])
    if boundary and boundary != "hand_stream_fallback" and boundary != "hand_streams_parent":
        parts.append(f"Boundary: {boundary}")
    elif kind == "chordal_texture" and boundary == "repeated_chordal_simultaneities":
        parts.append("Repeated chordal simultaneities")
    # traits-derived why
    # filter out background traits
    musical_traits = [t for t in traits if t not in ("fallback","inferred","both_hands","hand_stream","passage","both","left","right","dense","chordal","hand_overlap","slur","phrase_mark","has_dynamics","chord_sequence")]
    # keep order: rolled, decrescendo, scalar etc first
    priority = ["rolled_chord","rolled_chords","decrescendo","crescendo","dynamic_shape","scalar","arpeggiated","repeated_cells","phrase"]
    ordered = sorted(musical_traits, key=lambda t: (0 if t in priority else 1, priority.index(t) if t in priority else 99))
    if ordered:
        # humanize
        human = []
        for t in ordered[:4]:
            if t == "rolled_chord" or t == "rolled_chords":
                human.append("rolled chords")
            elif t == "decrescendo":
                human.append("decrescendo")
            elif t == "crescendo":
                human.append("crescendo")
            elif t == "dynamic_shape":
                human.append("dynamic shape")
            elif t == "scalar":
                human.append("scalar motion")
            elif t == "up":
                human.append("ascending")
            elif t == "fast_run":
                human.append("fast run")
            else:
                human.append(t.replace("_"," "))
        parts.append(", ".join(human))
    # payload specifics
    specifics = []
    if payload.get("dynamics"):
        dyn = payload["dynamics"]
        if isinstance(dyn, list):
            dyn = ", ".join(str(x) for x in dyn[:4])
        specifics.append(f"dynamics: {dyn}")
    if payload.get("dynamic_shape") and payload.get("dynamic_shape") not in str(parts):
        # already covered via traits but keep if not
        pass
    if payload.get("chord_count"):
        specifics.append(f"{payload['chord_count']} chords")
    if payload.get("interval_pattern"):
        specifics.append(f"intervals {payload['interval_pattern']}")
    if payload.get("direction"):
        specifics.append(payload["direction"])
    if specifics:
        parts.append("; ".join(specifics[:2]))
    # fallback note
    if not parts:
        # generic fallback description
        if kind == "hand_stream":
            parts.append("Sustained hand texture (fallback grouping)")
        elif kind == "passage":
            parts.append("General passage grouping")
        elif kind == "phrase":
            gk = payload.get("grouped_kinds")
            if gk:
                parts.append(f"Phrase grouping {', '.join(gk[:3])}")
            else:
                parts.append("Phrase grouping")
        elif kind == "run":
            parts.append("Scalar run")
        elif kind == "chord_shape":
            parts.append("Single chord onset")
        else:
            parts.append(kind.replace("_"," "))
    why = " · ".join(parts)
    # caveat hint subdued
    if "fallback_chunk" in caveats and kind in ("hand_stream","passage"):
        why += " — fallback/inferred"
    return why

def _select_high_signal_chunks(chunks, a: int, b: int):
    """Filter to high-signal chunks for default view — now span-aware for large fallback.

    - Hide fallback background hand_stream/passage when stronger chunks exist
    - Hide any fallback chunk whose measure span is much larger than report span (e.g., chordal_texture 14-26 for mm.15-16)
    - Hide hand_stream children when stronger exist
    - De-emphasize passage unless top parent and no alternative
    Returns (featured, hidden) tuple.
    """
    if not chunks:
        return [], []
    background = {c.chunk_id for c in chunks if _is_background_fallback(c, a, b)}
    has_musical = any(c.chunk_id not in background for c in chunks)
    if has_musical:
        featured = [c for c in chunks if c.chunk_id not in background]
    else:
        # only fallbacks exist — show them (most specific fallback)
        # prefer smallest span fallback
        # sort by span length then confidence
        def span_len(c):
            try:
                ints = [int(x) for x in c.measure_numbers if str(x).strip().isdigit()]
                return len(ints) if ints else 999
            except: return 999
        featured = sorted(chunks, key=lambda c: (span_len(c), -float(c.confidence)))
        # limit to top 2 if huge
        # keep at least 1, at most 3 for fallback-only
        featured = featured[:3]
        hidden = [c for c in chunks if c not in featured]
        return featured, hidden
    # has_musical: also de-duplicate overly broad chordal_texture? keep only in-span focused
    # If still many chord_shape children, keep them but limit default to top-level + direct children in span that are not background
    # For now return as sorted by onset
    featured = sorted(featured, key=lambda c: (c.start_onset, c.kind))
    # cap featured to avoid wall of chips: allow more for longer spans (e.g., 58-62 spans 5 measures)
    # generic: longer report spans legitimately have more high-signal chunks; use span-aware limit
    try:
        report_width = int(b) - int(a) + 1 if a is not None and b is not None else 2
    except Exception:
        report_width = 2
    limit = 14 if report_width <= 3 else 18
    if len(featured) > limit:
        # prioritize non-chord_shape first, then chord_shape; within each, prefer more locally contained chunks
        def _overlap_ratio(chunk) -> float:
            try:
                ints = _int_measures(tuple(chunk.measure_numbers))
                if not ints:
                    return 0.0
                inside = sum(1 for x in ints if a <= x <= b)
                return inside / len(ints)
            except Exception:
                return 0.0
        non_chord = [c for c in featured if c.kind != "chord_shape"]
        chord_shapes = [c for c in featured if c.kind == "chord_shape"]
        # sort non_chord by overlap then confidence then start (more local first)
        try:
            non_chord = sorted(non_chord, key=lambda c: (-_overlap_ratio(c), -float(c.confidence), c.start_onset))
            chord_shapes = sorted(chord_shapes, key=lambda c: (-_overlap_ratio(c), -float(c.confidence), c.start_onset))
        except Exception:
            pass
        # keep all non_chord, add up to remaining chord_shapes within limit
        keep = non_chord[:]
        remaining = limit - len(keep)
        if remaining > 0:
            keep.extend(chord_shapes[:remaining])
            hidden_extra = chord_shapes[remaining:]
        else:
            hidden_extra = chord_shapes
            # need to trim keep if too many non_chord still
            if len(keep) > limit:
                hidden_extra = keep[limit:] + hidden_extra
                keep = keep[:limit]
        hidden = [c for c in chunks if c not in keep] + hidden_extra if 'hidden_extra' in locals() else [c for c in chunks if c not in featured]
        # ensure hidden includes original background plus excess
        background_list = [c for c in chunks if c.chunk_id in background]
        # merge
        hidden_ids = set(h.chunk_id for h in hidden) | background
        featured_ids = set(f.chunk_id for f in keep)
        hidden = [c for c in chunks if c.chunk_id in hidden_ids and c.chunk_id not in featured_ids]
        featured = keep
    else:
        hidden = [c for c in chunks if c not in featured]
    return featured, hidden


def _is_local_musical_object(obj, a: int, b: int) -> bool:
    """Local = intersects report span and not whole-piece fallback."""
    mnums = _int_measures(tuple(getattr(obj, "measure_numbers", ()) or ()))
    if mnums:
        if not any(a <= x <= b for x in mnums):
            return False
        # whole-piece = spans >6 measures
        if len(mnums) > 6:
            return False
        # also span width > 4 for narrow report => probably background
        if max(mnums) - min(mnums) > 5:
            return False
        return True
    # fallback via onset window already covered elsewhere; treat as not local by default
    return False


def _compact_payload_summary(obj) -> str:
    payload = getattr(obj, "payload", {}) or {}
    # pick 2-3 most informative keys
    keys = ["direction", "interval_pattern", "steps", "fast_run", "notes_per_quarter", "span", "chord_note_count", "target_span_semitones", "movement_semitones", "pattern_intervals", "occurrences"]
    parts = []
    for k in keys:
        if k in payload:
            v = payload[k]
            if isinstance(v, (list, tuple)):
                if len(v) > 4:
                    v = list(v[:4]) + ["…"]
                parts.append(f"{k}={v}")
            else:
                parts.append(f"{k}={v}")
            if len(parts) >= 3:
                break
    if not parts and payload:
        # fallback: show detection heuristic
        h = payload.get("detection_heuristic")
        if h:
            parts.append(f"heuristic={h}")
    return ", ".join(parts) if parts else "—"


def _parts_overview_lines(bundle, a: int, b: int, in_span_events, onset_start, onset_end) -> list[str]:
    """Corrected overview: distinct parts with exact constituent notes, ordered sequences, boundaries, relationships.

    Requirements:
    - Show distinct parts separately, with measure/beat start and end.
    - For melodic lines, print note names such as C4 → D4 → E♭4.
    - Preserve simultaneous notes/doublings visibly.
    - Place chord arrivals and other local components beneath related parts.
    - Show texture and expressive findings separately.
    - Distinguish actual occurrence boundaries from clipping to selected review span.
    - State unresolved separation or boundary ambiguity briefly.
    """
    from gradus.score_understanding.models import OBJECT_CATEGORY
    events = list(bundle.events)
    event_map = {e.event_id: e for e in events}
    in_span_ids = {e.event_id for e in in_span_events}
    # Separate by category
    parts = []
    components = []
    textures = []
    rhythmic = []
    expressive = []
    deprecated = []
    for o in getattr(bundle, "musical_objects", ()):
        cat = getattr(o, "category", None) or OBJECT_CATEGORY.get(o.object_id, "")
        if cat == "part":
            parts.append(o)
        elif cat == "component":
            components.append(o)
        elif cat == "texture":
            textures.append(o)
        elif cat == "rhythmic_trait":
            rhythmic.append(o)
        elif cat == "expressive":
            expressive.append(o)
        elif cat == "deprecated_physical":
            deprecated.append(o)
        else:
            # Fallback based on known lists: treat unknown as part if hand-specific?
            if o.object_id in ("thumb_under_scale_passage", "repeated_finger_substitution_candidate"):
                deprecated.append(o)
            else:
                parts.append(o)
    # Filter to span intersecting (for overview, show only those intersecting span, but note clipping)
    def _in_span(o):
        # check constituent or evidence overlapping span or measure overlap
        ids = set(getattr(o, "constituent_event_ids", ()) or o.evidence_event_ids)
        if ids & in_span_ids:
            return True
        return _span_intersects_object(o, a, b) or _in_onset_window(o, onset_start, onset_end)
    # Only tightly local parts should headline; whole-piece textures remain in texture section
    def _is_local(o):
        if o.payload.get("detection_heuristic") == "stream_candidate":
            return bool(set(o.constituent_event_ids) & in_span_ids)
        return _is_local_musical_object(o, a, b)
    parts_in = [o for o in parts if _in_span(o) and _is_local(o)]
    # Fallback if no local but some intersecting: show intersecting within 2 measures tolerance
    if not parts_in:
        parts_in = [o for o in parts if _in_span(o)][:3]
    comps_in = [o for o in components if _in_span(o) and _is_local(o)]
    tex_in = [o for o in textures if _in_span(o)]
    rhyt_in = [o for o in rhythmic if _in_span(o) and _is_local(o)]
    expr_in = [o for o in expressive if _in_span(o) and _is_local(o)]

    lines: list[str] = ["## Overview", ""]
    lines.append("Distinct musical parts and relationships in this excerpt (parts use exact constituent notes; textures/annotations are separate). No pianist-approved interpretations are claimed; all boundaries and roles are heuristic and expose ambiguity where unresolved.")
    lines.append("")
    if not parts_in:
        lines.append("No distinct melodic/accompaniment parts were identified with exact constituent membership in this span. The excerpt may be a transitional texture or the separation remains ambiguous.")
        lines.append("")
    else:
        # Helper to format measure/beat
        def _position(ev):
            if ev is None or ev.beat is None:
                return None
            sig = getattr(ev, "time_signature", None)
            unit = Fraction(1)
            if sig:
                try:
                    num, den = map(int, sig.split("/"))
                    comp = num >=6 and num %3==0
                    unit = Fraction(12 if comp else 4, den)
                except Exception:
                    pass
            return Fraction(str(ev.beat)) / unit + 1
        def _beat_label(b):
            if b is None:
                return "?"
            whole, rem = divmod(b.numerator, b.denominator)
            return str(whole) if not rem else f"{whole} {rem}/{b.denominator}"
        def _format_constituent(o):
            # Ordered by onset, grouping simultaneous
            cids = getattr(o, "constituent_event_ids", None) or o.evidence_event_ids
            # Preserve ordering as stored; constituent should already be ordered by onset.
            # Group by onset
            from collections import defaultdict
            groups: dict[Fraction, list] = defaultdict(list)
            for cid in cids:
                ev = event_map.get(cid)
                if ev and ev.event_id in in_span_ids:
                    groups[ev.onset].append(ev)
            ordered_onsets = sorted(groups.keys())
            seq_parts: list[str] = []
            for onset in ordered_onsets:
                evs = sorted(groups[onset], key=lambda e: e.pitch_midi or 0)
                # For melodic lines, simultaneous should be shown as "C4+G4" or "[C4, Eb4]"
                names = []
                for e in evs:
                    name = e.pitch_name or (str(e.pitch_midi) if e.pitch_midi is not None else "rest")
                    # Replace # with ♯ for readability, b with ♭ if accidental indicates flat
                    if e.accidental and "flat" in str(e.accidental).lower():
                        name = name.replace("b", "♭") if "b" in name else name
                    if "#" in name:
                        name = name.replace("#", "♯")
                    names.append(name)
                if len(names) == 1:
                    seq_parts.append(names[0])
                else:
                    # Preserve simultaneity visibly: join with + for octave doubling, or with / for chord tones
                    # Use + for doublings, / otherwise? Keep simple: bracket
                    seq_parts.append(f"[{'+'.join(names)}]")
                if len(seq_parts) >= 12:
                    seq_parts.append("…")
                    break
            return " → ".join(seq_parts) if seq_parts else "—"

        def _is_main(o):
            return o.payload.get("melodic_role") == "main_melody" or o.payload.get("detection_heuristic") == "upper_RH_line_prior"
        # Sort parts by salience: main melody first regardless of raw attack count/confidence, then local, higher confidence
        parts_in_sorted = sorted(parts_in, key=lambda o: (not _is_main(o),
                                                     o.payload.get("detection_heuristic") != "stream_candidate",
                                                     -len(set(o.constituent_event_ids) & in_span_ids),
                                                     -float(o.confidence), o.start_onset))
        # Identify embedded inner voices linked to a main to avoid duplicate top-level listing (they appear beneath their main)
        linked_inner_ids: set[str] = set()
        for p in parts_in:
            if _is_main(p):
                linked_inner_ids.update(getattr(p, "related_occurrence_ids", ()) or ())
        # Include reverse links where inner points to main
        for p in parts_in:
            if p.payload.get("melodic_role") == "embedded_inner_voice":
                for rid in getattr(p, "related_occurrence_ids", ()) or ():
                    if any(m.occurrence_id == rid and _is_main(m) for m in parts_in):
                        linked_inner_ids.add(p.occurrence_id)
        # For display, keep mains first and suppress linked inners from top-level (they render beneath mains)
        display_parts = [o for o in parts_in_sorted if not (o.payload.get("melodic_role") == "embedded_inner_voice" and o.occurrence_id in linked_inner_ids)]
        # Keep limit but ensure mains always shown even if >8
        mains_in_display = [o for o in display_parts if _is_main(o)]
        others_in_display = [o for o in display_parts if not _is_main(o)]
        # Presentation limit: show top 8 others plus all mains
        if len(display_parts) > 8:
            # Preserve all mains, limit others
            allowed_others = max(0, 8 - len(mains_in_display))
            # If mains themselves exceed 8, keep all mains and note truncation
            if len(mains_in_display) >= 8:
                truncated = others_in_display
                display_parts = mains_in_display[:8]
                lines.append(f"- Note: {len(parts_in)} local parts detected; showing 8 most salient (full list in `chunks.json`).")
            else:
                display_parts = mains_in_display + others_in_display[:allowed_others]
                truncated = others_in_display[allowed_others:]
                lines.append(f"- Note: {len(parts_in)} local parts detected; showing {len(display_parts)} most salient (full list in `chunks.json`).")
        else:
            display_parts = display_parts
        for o in display_parts:
            cids = getattr(o, "constituent_event_ids", None) or o.evidence_event_ids
            actual_start, actual_end = o.start_onset, o.end_onset
            shown_start = max(actual_start, onset_start) if onset_start is not None else actual_start
            shown_end = min(actual_end, onset_end) if onset_end is not None else actual_end

            def location_at(time):
                anchors = [e for e in events if e.beat is not None
                           and e.onset - Fraction(str(e.beat)) <= time]
                if not anchors:
                    return f"score time {time}"
                anchor = max(anchors, key=lambda e: e.onset - Fraction(str(e.beat)))
                offset = Fraction(str(anchor.beat)) + time - anchor.onset
                if anchor.time_signature:
                    try:
                        num, den = map(int, anchor.time_signature.split("/"))
                        if offset > Fraction(num * 4, den):
                            return f"score time {time}"
                    except (ValueError, ZeroDivisionError):
                        pass
                from dataclasses import replace
                beat = _position(replace(anchor, beat=offset))
                return f"m.{anchor.measure_number} beat {_beat_label(beat)}"

            s_label, e_label = location_at(shown_start), location_at(shown_end)
            clip_note = ""
            if shown_start != actual_start or shown_end != actual_end:
                clip_note = f" (excerpt; actual {location_at(actual_start)} → {location_at(actual_end)})"
            hand_label = {"right": "RH", "left": "LH"}.get(o.hand or "", o.hand or "both")
            # Note sequence
            seq_str = _format_constituent(o)
            boundary = getattr(o, "boundary_reason", None) or o.payload.get("boundary_reason") or o.payload.get("detection_heuristic") or "heuristic"
            amb = getattr(o, "separation_ambiguity", ())
            amb_str = f" — ambiguity: {', '.join(amb)}" if amb else ""
            display_label = o.label
            if o.payload.get("role") == "unresolved":
                display_label = {"stepwise_melody": "Stepwise line (candidate)", "intervallic_melody": "Intervallic line (candidate)"}.get(o.object_id, o.label + " (candidate)")
            lines.append(f"- **{hand_label}: {display_label}** (`{o.object_id}`) — {s_label} → {e_label}{clip_note}")
            lines.append(f"  - Notes: {seq_str}")
            # Role assessment (separate from intervallic shape) with supporting reasons
            melodic_role = o.payload.get("melodic_role") or ""
            role_expl = o.payload.get("role_explanation") or ""
            if melodic_role == "main_melody" or o.payload.get("detection_heuristic") == "upper_RH_line_prior":
                reasons = o.payload.get("role_reasons") or ()
                reason_str = ", ".join(reasons) if reasons else ""
                expl = role_expl or ("upper RH line; consistent octave doubling" if o.payload.get("is_octave_doubled") else "upper RH line")
                lines.append(f"  - Role: {expl}" + (f" ({reason_str})" if reason_str and reason_str not in expl else ""))
                # Brief uncertainty where applicable
                if o.caveats and any("heuristic" in c or "uncertain" in c for c in o.caveats):
                    # Show uncertainty note from separation ambiguity
                    if amb:
                        lines.append(f"  - Uncertainty: heuristic prior; {', '.join(amb)}")
                    else:
                        lines.append(f"  - Uncertainty: heuristic prior")
                elif amb:
                    lines.append(f"  - Uncertainty: {', '.join(amb)}")
            elif melodic_role == "embedded_inner_voice":
                reasons = o.payload.get("role_reasons") or ()
                lines.append(f"  - Role: embedded inner voice ({', '.join(reasons) if reasons else 'register-contained'})")
            lines.append(f"  - Boundary: {boundary}{amb_str} · Confidence {o.confidence:.2f} · Constituents {len(cids)} notes")
            # Linked embedded inner voices (explicit occurrence relationships, not renderer-only)
            linked_ids = set(getattr(o, "related_occurrence_ids", ()) or ())
            inner_parts: list = []
            for cand in parts_in:
                if cand.payload.get("melodic_role") == "embedded_inner_voice":
                    if cand.occurrence_id in linked_ids or o.occurrence_id in set(getattr(cand, "related_occurrence_ids", ()) or ()):
                        inner_parts.append(cand)
            for inner in inner_parts[:3]:
                inner_cids = getattr(inner, "constituent_event_ids", None) or inner.evidence_event_ids
                inner_seq = _format_constituent(inner)
                inner_start, inner_end = inner.start_onset, inner.end_onset
                inner_shown_start = max(inner_start, onset_start) if onset_start is not None else inner_start
                inner_shown_end = min(inner_end, onset_end) if onset_end is not None else inner_end
                inner_s_label = location_at(inner_shown_start)
                inner_e_label = location_at(inner_shown_end)
                inner_hand = {"right": "RH", "left": "LH"}.get(inner.hand or "", inner.hand or "both")
                inner_boundary = getattr(inner, "boundary_reason", None) or inner.payload.get("detection_heuristic") or "heuristic"
                inner_amb = getattr(inner, "separation_ambiguity", ())
                inner_amb_str = f" — ambiguity: {', '.join(inner_amb)}" if inner_amb else ""
                lines.append(f"  - ↳ Embedded inner voice (`{inner.object_id}`, {inner_hand}) — {inner_s_label} → {inner_e_label} — notes: {inner_seq} — boundary: {inner_boundary}{inner_amb_str}")
            # Place chord arrivals and local components beneath this part (those overlapping)
            related_comps = [c for c in comps_in if set(getattr(c, "constituent_event_ids", ()) or c.evidence_event_ids) & set(cids) or set(c.evidence_event_ids) & set(cids)]
            # Also components that overlap temporally but belong to same hand
            if not related_comps:
                # fallback: temporal overlap same hand
                related_comps = [c for c in comps_in if c.hand == o.hand and not (c.end_onset <= o.start_onset or c.start_onset >= o.end_onset)][:2]
            if related_comps:
                for comp in related_comps[:3]:
                    comp_cids = getattr(comp, "constituent_event_ids", None) or comp.evidence_event_ids
                    comp_seq = _format_constituent(comp)
                    comp_start_ev = event_map.get(comp_cids[0]) if comp_cids else None
                    cs = f"m.{comp_start_ev.measure_number}" if comp_start_ev and comp_start_ev.measure_number else "?"
                    lines.append(f"  - ↳ {comp.label} (`{comp.object_id}`) — {cs} — notes: {comp_seq} — boundary: {getattr(comp,'boundary_reason',None) or comp.payload.get('detection_heuristic','')}")
            # Also mention texture that references this part (related_occurrence)
            # (will be listed in texture section)
        # Show handling of two occurrences in same measure case
        # If multiple parts same measure, note explicitly
        from collections import Counter
        m_counter = Counter()
        for o in parts_in_sorted:
            for mn in o.measure_numbers:
                m_counter[mn] += 1
        dup_measures = [m for m,cnt in m_counter.items() if cnt >=2]
        if dup_measures:
            lines.append(f"- Note: Two distinct occurrences coexist in measure(s) {', '.join(sorted(dup_measures, key=lambda x: int(x) if x.isdigit() else x))} — overlapping membership preserved, not exclusive.")

    # Texture / relationship findings separately
    lines.append("")
    lines.append("**Texture & relationship findings** (reference parts above; not substitutes for part extraction)")
    if not tex_in and not rhyt_in and not expr_in:
        lines.append("- No texture/rhythmic/expressive findings with local evidence in this span.")
    else:
        if tex_in:
            for o in sorted(tex_in, key=lambda x: (x.start_onset, x.object_id))[:6]:
                # For melody_with_accompaniment, show referenced parts
                refs = getattr(o, "related_occurrence_ids", ())
                ref_str = f" — references parts: {', '.join(refs[:3])}" if refs else ""
                # Show which parts participate
                cids = getattr(o, "constituent_event_ids", None) or o.evidence_event_ids
                # Distinguish clipping
                clip = ""
                if onset_start is not None and (o.start_onset < onset_start or o.end_onset > onset_end):
                    clip = " (clipped to span)"
                lines.append(f"- {o.label} (`{o.object_id}`, {o.hand or 'both'}) — m.{'/'.join(o.measure_numbers) or '?'} — {len(cids)} supporting events{clip}{ref_str} — {getattr(o,'boundary_reason',None) or o.payload.get('detection_heuristic','')}")
        if rhyt_in:
            lines.append("- Rhythmic traits:")
            for o in sorted(rhyt_in, key=lambda x: (x.start_onset, x.object_id))[:4]:
                lines.append(f"  - {o.label} (`{o.object_id}`, {o.hand or 'both'}) — m.{'/'.join(o.measure_numbers) or '?'}")
        if expr_in:
            lines.append("- Expressive/descriptive annotations:")
            for o in sorted(expr_in, key=lambda x: (x.start_onset, x.object_id))[:4]:
                lines.append(f"  - {o.label} (`{o.object_id}`, {o.hand or 'both'}) — m.{'/'.join(o.measure_numbers) or '?'}")
    # Unresolved separation / boundary ambiguity summary
    all_amb = set()
    for o in parts_in + comps_in + tex_in:
        for amb in getattr(o, "separation_ambiguity", ()):
            all_amb.add(amb)
    if all_amb:
        lines.append("")
        lines.append(f"Unresolved separation/boundary notes: {', '.join(sorted(all_amb))}. These indicate where voice/staff evidence was insufficient to uniquely assign a stream without claiming a melody.")
    else:
        # Check for generic line not labelled melody: ensure we didn't auto-label
        # If any part is generic stepwise without clear melody role, note it
        generic = [o for o in parts_in if o.object_id in ("stepwise_melody","intervallic_melody") and not o.caveats]
        if generic:
            lines.append("")
            lines.append("Note: Generic stepwise/intervallic lines above are printed as extracted parts; they are not automatically labelled as melody — melodic role would require additional voice/staff or textural evidence.")
    lines.append("")
    lines.append("[View notation and evidence](index.html). Detailed passages and practice selections follow below.")
    lines.append("")
    return lines

def _musical_overview_lines(objects, events, a: int, b: int) -> list[str]:
    """Summarize detected structures using only their evidence in this passage."""
    event_map = {e.event_id: e for e in events}
    groups = defaultdict(list)
    for obj in objects:
        evidence = set(obj.evidence_event_ids) & event_map.keys()
        if evidence:
            groups[(obj.object_id, obj.hand)].append((obj, evidence))
    lines = ["## Overview", "",
             "Detected structures (heuristic; may overlap). Locations mark occurrence starts "
             "or the first supporting note in the selection. Beats start at 1; compound meters "
             "use dotted beats (9/8: dotted quarter). Fractional beats mark subdivisions.", ""]
    if not groups:
        return lines + ["No musical objects with supporting notes in this passage were detected. "
                        "Passage and practice-unit groupings alone do not establish musical recognition.", ""]

    def position(event):
        # ScoreEvent.beat is a zero-based quarter-note offset, not a beat number.
        offset = getattr(event, "beat", None)
        if offset is None:
            return None
        signature = getattr(event, "time_signature", None)
        unit = Fraction(1)
        if signature:
            try:
                numerator, denominator = map(int, signature.split("/"))
                compound = numerator >= 6 and numerator % 3 == 0
                unit = Fraction(12 if compound else 4, denominator)
            except (ValueError, ZeroDivisionError):
                pass
        return Fraction(str(offset)) / unit + 1

    def beat_label(beat):
        whole, remainder = divmod(beat.numerator, beat.denominator)
        return str(whole) if not remainder else f"{whole} {remainder}/{beat.denominator}"

    def describe(key, members, context=False):
        obj = members[0][0]
        starts = defaultdict(set)
        carried = False
        for occurrence, ids in members:
            first = min((event_map[eid] for eid in ids), key=lambda e: Fraction(str(e.onset)))
            beat = position(first)
            starts[str(first.measure_number or "?")].add(beat)
            carried |= Fraction(str(occurrence.start_onset)) < Fraction(str(first.onset))
        locations = []
        for measure, beats in sorted(starts.items(), key=lambda item: (0, int(item[0])) if item[0].isdigit() else (1, item[0])):
            known = sorted(beat for beat in beats if beat is not None)
            label = ", ".join(beat_label(beat) for beat in known)
            if None in beats:
                label = (label + ", " if label else "") + "?"
            locations.append(f"m. {measure}, beat{'s' if len(beats) > 1 else ''} {label}")
        hand = {"left": "LH", "right": "RH", "both": "Both hands"}.get(key[1], "")
        label = obj.label.replace("_", " ")
        title = f"{hand}: {label}" if hand else label
        scope = " (broader context)" if context else ""
        continuation = "; continues into selection" if carried else ""
        return f"- **{title}** — {'; '.join(locations)}{continuation}{scope}."

    local, broad = [], []
    for key, members in groups.items():
        target = local if any(_is_local_musical_object(obj, a, b) for obj, _ in members) else broad
        target.append((key, members))
    rank = lambda item: (-len(set().union(*(ids for _, ids in item[1]))), item[0][0], item[0][1] or "")
    local.sort(key=rank)
    broad.sort(key=rank)
    if local:
        lines.extend(describe(key, members) for key, members in local[:8])
        if len(local) > 8:
            lines.append(f"\nAnother {len(local) - 8} local object families/hand combinations are recorded in `chunks.json`.")
    else:
        lines.append("No tightly local musical objects were detected; only broader structures overlap this passage.")
    if broad:
        lines.extend(["", "**Broader musical context**"])
        lines.extend(describe(key, members, context=True) for key, members in broad[:3])
        if len(broad) > 3:
            lines.append(f"\nAnother {len(broad) - 3} broader object families/hand combinations are recorded in `chunks.json`.")
    lines.extend(["", "[View notation and evidence](index.html). Detailed passages and practice selections follow below.", ""])
    return lines


def _generate_passage_summary_lines(featured, musical_objects_local, a: int, b: int) -> list[str]:
    """Return bullets for ## Passage Summary from high-signal chunks + local objects."""
    lines: list[str] = []
    if not featured:
        lines.append("- No high-signal local chunks in this span — fallback grouping only (see Debug Appendix).")
        return lines
    # Group by kind/hand
    # For mm27-28 we want LH up-run obvious
    # Build phrase bullet if phrase parent exists
    phrases = [c for c in featured if c.kind == "phrase"]
    runs = [c for c in featured if c.kind == "run"]
    arps = [c for c in featured if c.kind == "arpeggio_sweep"]
    chord_textures = [c for c in featured if c.kind == "chordal_texture"]
    chord_shapes = [c for c in featured if c.kind == "chord_shape"]
    # generic summary
    # Top-level observation: LH ascending runs
    if phrases and runs:
        # phrase grouping runs
        phrase = phrases[0]
        mlist = "/".join(phrase.measure_numbers) or f"{a}-{b}"
        child_ids = set(phrase.child_chunk_ids)
        phrase_runs = [r for r in runs if r.chunk_id in child_ids or r.parent_chunk_id == phrase.chunk_id]
        if phrase_runs:
            run_measures = ", ".join(f"m.{'/'.join(r.measure_numbers) or '?'}" for r in phrase_runs)
            # interval pattern from first run
            pat = (phrase_runs[0].payload or {}).get("interval_pattern")
            pat_str = f" intervals {pat}" if pat else ""
            lines.append(f"- LH phrase **{phrase.chunk_id}** groups **{len(phrase_runs)} LH up-run(s)** ({run_measures}) — ascending scalar figure{pat_str} (source `ascending_scalar_run`), m.{mlist}.")
            # add why
            why = _chunk_why_line(phrase)
            if why and "Phrase grouping" not in why:
                lines.append(f"  - Phrase why: {why}")
    # individual run bullets if not already covered
    covered_run_ids = set()
    for phrase in phrases:
        covered_run_ids.update(phrase.child_chunk_ids)
    uncovered_runs = [r for r in runs if r.chunk_id not in covered_run_ids]
    for r in uncovered_runs[:3]:
        pat = (r.payload or {}).get("interval_pattern")
        pat_str = f", intervals {pat}" if pat else ""
        lines.append(f"- {r.label} ({r.kind}, {r.hand or 'both'}) — m.{'/'.join(r.measure_numbers) or '?'} — {_chunk_why_line(r)}{pat_str}")
    for r in runs:
        # if already covered, maybe still mention if none yet
        if not lines:
            pat = (r.payload or {}).get("interval_pattern")
            pat_str = f", intervals {pat}" if pat else ""
            lines.append(f"- {r.label} ({r.kind}, {r.hand or 'both'}) — m.{'/'.join(r.measure_numbers) or '?'} — {_chunk_why_line(r)}{pat_str}")
            break
    if chord_textures:
        for ct in chord_textures[:1]:
            is_rolled = "rolled_chord" in (ct.traits or ()) or "rolled_chords" in (ct.traits or ())
            label = "Rolled chordal texture" if is_rolled else "Chordal texture"
            lines.append(f"- {label} — m.{'/'.join(ct.measure_numbers) or '?'} — {_chunk_why_line(ct)} ({len(ct.child_chunk_ids)} chord onsets)")
    if chord_shapes and not chord_textures:
        has_rolled = any("rolled_chord" in (c.traits or ()) or "rolled_chords" in (c.traits or ()) for c in chord_shapes)
        rolled_str = " with rolled chords" if has_rolled else ""
        lines.append(f"- {len(chord_shapes)} chord-shape onsets — m.{a}-{b} — chordal passage{rolled_str}.")
    # mention musical object evidence if available (ascending_scalar_run)
    local_scalars = [o for o in musical_objects_local if getattr(o, "object_id", "") in ("ascending_scalar_run", "descending_scalar_run") or "scalar" in getattr(o, "object_id", "")]
    if local_scalars:
        for o in local_scalars[:2]:
            ms = "/".join(o.measure_numbers) if o.measure_numbers else "?"
            payload_sum = _compact_payload_summary(o)
            lines.append(f"- Musical object `{o.object_id}` ({o.label}, {o.hand or 'both'}, m.{ms}, conf {o.confidence:.2f}) — {payload_sum}")
    # fallback generic if still empty: summarize featured kinds
    if not lines:
        kind_counts: dict[str, int] = {}
        for c in featured:
            kind_counts[c.kind] = kind_counts.get(c.kind, 0) + 1
        summary = ", ".join(f"{k}×{n}" for k, n in sorted(kind_counts.items()))
        lines.append(f"- High-signal chunks in span: {summary} (see High-Signal Practice Chunks).")
    return lines

# ---------------------------------------------------------------------------
# HTML generation
# ---------------------------------------------------------------------------

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Practice Chunk Review — m. {span_label}</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; margin: 24px; color:#111; line-height:1.5; max-width: 1100px; }}
  h1 {{ font-size: 22px; margin-bottom: 4px; }}
  h2 {{ font-size: 18px; margin-top: 28px; border-bottom: 1px solid #ddd; padding-bottom: 6px; }}
  h3 {{ font-size: 15px; margin-top: 18px; }}
  .badge {{ display:inline-block; padding:2px 8px; border-radius: 12px; font-size:12px; background:#eee; margin-right:6px; }}
  .badge-primary {{ background:#1a73e8; color:white; }}
  .badge-context {{ background:#9cc9ff; color:#111; }}
  .badge-grey {{ background:#e9e9e9; color:#444; }}
  .badge-kind {{ background:#eef2ff; color:#1e3a8a; border:1px solid #c7d2fe; text-transform: uppercase; font-size:10px; letter-spacing:0.04em; }}
  .muted {{ color:#666; font-size:13px; }}
  .subdued {{ color:#888; font-size:12px; }}
  .card {{ border:1px solid #ddd; border-radius:10px; padding:14px; background:white; }}
  .card.selected {{ border-color:#1a73e8; box-shadow:0 0 0 2px rgba(26,115,232,0.15); }}
  .diag {{ background:#fff3cd; border:1px solid #ffe69c; padding:10px; border-radius:8px; margin:12px 0; }}
  .diag-error {{ background:#ffe0e0; border-color:#ffb3b3; }}
  table {{ border-collapse: collapse; width:100%; font-size:13px; }}
  th, td {{ border:1px solid #ddd; padding:6px 8px; text-align:left; vertical-align:top; }}
  th {{ background:#f6f6f6; }}
  /* score-first */
  .score-stage {{ border:1px solid #d0d7de; border-radius:12px; background:#fcfcfc; padding:16px; margin:16px 0; }}
  .score-stage h2 {{ margin-top:0; }}
  .score-stage .excerpt-wrap {{ background:white; border:1px solid #ddd; border-radius:8px; padding:8px; text-align:center; }}
  .score-stage .excerpt-wrap img {{ max-width:100%; width:100%; max-width:1100px; height:auto; border:1px solid #e5e5e5; border-radius:6px; display:block; margin:0 auto; }}
  /* chunk map */
  .chunk-map {{ border:1px solid #d0d7de; border-radius:12px; background:#f8fafc; padding:16px; margin:16px 0; }}
  .chunk-map h2 {{ margin-top:0; }}
  .map-tree {{ margin:8px 0; }}
  .map-tree ul {{ margin:4px 0 4px 18px; padding:0; list-style:none; }}
  .map-tree li {{ margin:6px 0; padding:6px 10px; border-radius:8px; border:1px solid #e2e8f0; background:white; cursor:pointer; }}
  .map-tree li:hover {{ background:#eef2ff; border-color:#93c5fd; }}
  .map-tree li.selected {{ background:#1a73e8; color:white; border-color:#1a73e8; }}
  .map-tree li.selected .muted {{ color:#dbeafe; }}
  .map-tree .map-label {{ font-weight:600; }}
  .map-tree .map-meta {{ font-size:12px; }}
  /* featured cards */
  .featured {{ margin:16px 0; }}
  .featured-grid {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap:14px; margin-top:12px; }}
  .pc-card {{ border:1px solid #d0d7de; border-radius:12px; padding:14px; background:white; display:flex; flex-direction:column; gap:8px; }}
  .pc-card:hover {{ border-color:#93c5fd; box-shadow:0 1px 4px rgba(0,0,0,0.06); }}
  .pc-card.selected {{ border-color:#1a73e8; box-shadow:0 0 0 2px rgba(26,115,232,0.12); }}
  .pc-title {{ font-weight:700; font-size:15px; display:flex; flex-wrap:wrap; align-items:center; gap:6px; }}
  .pc-meta-line {{ font-size:12px; color:#444; }}
  .pc-why {{ font-size:13px; color:#1f2937; background:#f9fafb; border:1px solid #e5e7eb; border-radius:8px; padding:8px 10px; }}
  .pc-practice {{ font-size:12px; }}
  .afford-chip {{ display:inline-block; padding:2px 7px; border-radius:999px; background:#f0fdf4; color:#14532d; border:1px solid #bbf7d0; margin:2px; font-size:11px; }}
  .pc-children {{ font-size:12px; color:#334155; background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:6px 10px; }}
  .pc-subdued {{ font-size:11px; color:#888; }}
  /* pills / event grid kept for debug */
  .pill-row {{ display:flex; flex-wrap:wrap; gap:6px; }}
  .pill {{ display:inline-flex; flex-direction:column; align-items:center; border:1px solid #bbb; border-radius:8px; padding:4px 6px; min-width:62px; background:#f2f2f2; font-size:11px; line-height:1.2; }}
  .pill strong {{ font-size:12px; }}
  .pill.is-primary {{ background:#1a73e8; color:white; border-color:#165fcc; }}
  .pill.is-context {{ background:#cfe2ff; color:#111; border-color:#8ab4f8; opacity:0.92; }}
  .pill.is-other {{ background:#ededed; color:#444; }}
  .pill.is-rest {{ background:#fff; border-style:dashed; color:#777; }}
  .hand-row {{ margin-bottom:14px; }}
  .hand-label {{ font-weight:600; font-size:13px; margin-bottom:6px; }}
  .legend span {{ margin-right:8px; }}
  .snippet {{ border:1px solid #d0d7de; border-radius:8px; padding:10px; background:#fcfcfc; margin:10px 0; }}
  .snippet img {{ max-width:100%; height:auto; border:1px solid #ddd; border-radius:4px; background:white; }}
  .snippet-links a {{ margin-right:10px; font-size:13px; }}
  .render-unavailable {{ background:#fff8c5; border:1px solid #eac54d; padding:6px 10px; border-radius:6px; font-size:12px; margin:6px 0; }}
  details.debug {{ border:1px solid #e5e7eb; border-radius:10px; padding:12px 16px; background:#fcfcfc; margin:12px 0; }}
  details.debug > summary {{ cursor:pointer; font-weight:600; font-size:14px; }}
  details.debug[open] {{ background:white; }}
  .chunk-table-wrap {{ overflow:auto; }}
  .no-chunks {{ background:#f0f0f0; border:1px solid #ddd; padding:12px; border-radius:8px; margin:10px 0; }}
  a {{ color:#1a73e8; text-decoration:none; }}
  a:hover {{ text-decoration:underline; }}
  .controls {{ margin:10px 0; }}
  .detail-panel {{ border:1px solid #ddd; border-radius:10px; padding:16px; background:white; margin-top:16px; }}
  .detail-panel.selected {{ border-color:#1a73e8; box-shadow:0 0 0 2px rgba(26,115,232,0.12); }}
  .trait-badge {{ display:inline-block; padding:2px 7px; border-radius:999px; background:#eef2ff; color:#1e3a8a; font-size:11px; margin:2px; border:1px solid #c7d2fe; }}
  .afford-badge {{ background:#f0fdf4; color:#14532d; border-color:#bbf7d0; }}
  .caveat-badge {{ background:#fef3c7; color:#78350f; border-color:#fde68a; }}
  .hierarchy ul {{ margin:4px 0 4px 18px; }}
  .evidence-columns {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-top:10px; font-size:13px; }}
  @media (max-width: 700px) {{ .evidence-columns {{ grid-template-columns:1fr; }} }}
  .snippet-row {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-top:10px; }}
  @media (max-width: 700px) {{ .snippet-row {{ grid-template-columns:1fr; }} }}
  .snippet-card {{ border:1px solid #e5e7eb; border-radius:8px; padding:8px; background:#fafafa; }}
  .snippet-card img {{ width:100%; height:auto; border:1px solid #ddd; border-radius:4px; background:white; }}
  .json-details pre {{ background:#f7f7f7; padding:10px; border:1px solid #ddd; border-radius:8px; overflow:auto; font-size:11px; max-height:320px; }}
  .summary-strip {{ display:flex; flex-wrap:wrap; gap:16px; font-size:13px; color:#444; margin:8px 0; }}
  .summary-strip strong {{ color:#111; }}
</style>
</head>
<body>
<header>
<h1>Practice Chunk Review — Measures {span_label}</h1>
<div class="muted">Source: {source_label_esc} &middot; Report span {span_label} &middot; Generated via review_score_understanding.py</div>
<div class="summary-strip">
  <span><strong>Measures:</strong> {span_label} (flagged {flagged_esc})</span>
  <span><strong>Events in span:</strong> {in_span_ev_count}</span>
  <span><strong>Chunks in span:</strong> {in_span_chunk_count} &middot; featured {featured_count}</span>
  <span><strong>Bundle:</strong> {ev_count} events &middot; {chunk_count_all} chunks total</span>
</div>
{no_chunks_banner}
</header>

<section id="score" class="score-stage">
<h2>Score Excerpt</h2>
<div class="muted" style="font-size:13px; margin-bottom:10px;">Primary visual surface for measures {span_label}. Notation below is the excerpt to be understood and practiced.</div>
{score_excerpt_html}
</section>

<section id="chunk-map" class="chunk-map">
<h2>Chunk Map — Parent / Child Grouping</h2>
<div class="muted" style="font-size:13px;">Compact grouping of PracticeChunks detected for this excerpt. Click to highlight. Top-level parents group children for practice.</div>
{chunk_map_html}
<div id="selectedDetail" class="detail-panel">{selected_detail_html}</div>
</section>

<section id="featured" class="featured">
<h2>PracticeChunks — What the system detected</h2>
<div class="muted" style="font-size:13px;">High-signal chunks for this excerpt. Each card shows why it exists and how to practice it. Confidence and caveats are subdued.</div>
<div class="featured-grid" id="featuredGrid">
{featured_cards_html}
</div>
{show_all_toggle_html}
</section>

<details class="debug" id="debug-allchunks">
<summary>Debug: All Chunks Table ({in_span_chunk_count} in span) — includes fallback/background</summary>
<div class="muted" style="font-size:12px; margin:8px 0;">Full table with traits, affordances, hierarchy, evidence counts. Default view filters fallback/hand_stream background.</div>
<div class="chunk-table-wrap">
<table id="chunkTable">
<thead><tr><th>Chunk</th><th>Label / Kind / Hand</th><th>Measures / Onset</th><th>Traits / Affordances / Confidence</th><th>Hierarchy</th><th>Evidence</th></tr></thead>
<tbody>{chunk_rows}</tbody>
</table>
</div>
</details>

<details class="debug" id="debug-events">
<summary>Debug: Raw Event Table &amp; Per-Chunk Evidence</summary>
<div class="muted" style="font-size:12px; margin:8px 0;">All ScoreEvents in measures {span_label}. Selection highlights primary (blue) vs context (soft) via JS. This is forensic evidence, collapsed by default.</div>
<div class="legend" style="margin:8px 0;">
  <span class="badge badge-primary">primary</span>
  <span class="badge badge-context">context</span>
  <span class="badge badge-grey">other</span>
</div>
<div class="controls">
  <label for="chunkSelect">Highlight chunk:</label>
  <select id="chunkSelect" onchange="selectChunk(this.value)">
    <option value="">— none (all grey) —</option>
{select_options}
  </select>
</div>
<div class="event-grid" id="eventGrid">
{event_rows}
</div>
<div style="margin-top:18px;">
<h3>Per-chunk static evidence lists (no JS)</h3>
{per_chunk_event_lists}
</div>
</details>

<details class="debug" id="debug-snippets">
<summary>Debug: Per-Chunk Reconstructed Notation Snippets</summary>
<div class="muted" style="font-size:12px; margin:8px 0;">Isolated MusicXML snippets per chunk (primary / primary+context). Rendering is imperfect and kept as debug evidence.</div>
{snippet_gallery_html}
</details>

<details class="debug" id="debug-objects">
<summary>Debug: Musical Objects &amp; Derived Tokens</summary>
{musical_objects_html}
</details>

<details class="debug" id="debug-diagnostics">
<summary>Debug: Diagnostics &amp; Notation Markings Support</summary>
{diagnostics_banner}
</details>

<details class="debug" id="debug-json">
<summary>Debug: chunks.json Preview &amp; Links</summary>
<p class="muted"><code>chunks.json</code> contains full machine-readable payload. <a href="chunks.json">Open chunks.json</a> &middot; <a href="review.md">Open review.md</a></p>
<pre style="background:#f7f7f7; padding:10px; border:1px solid #ddd; border-radius:8px; overflow:auto; font-size:12px;">{chunks_json_preview}</pre>
</details>

<script>
const chunkMap = {chunk_map_json};
const chunkDetails = {chunk_details_json};

function escHtml(s) {{
  if (s === null || s === undefined) return "—";
  return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}}

function renderDetail(chunkId) {{
  const panel = document.getElementById('selectedDetail');
  if (!panel) return;
  if (!chunkId || !chunkDetails[chunkId]) {{
    panel.innerHTML = '<div class="muted">No chunk selected — click a card or map entry to inspect. Highlights affect the debug event grid (collapsed below).</div>';
    panel.classList.remove('selected');
    return;
  }}
  const d = chunkDetails[chunkId];
  const traits = (d.traits||[]).map(t=>'<span class="trait-badge">'+escHtml(t)+'</span>').join('') || '<span class="muted">—</span>';
  const afford = (d.affordances||[]).map(a=>'<span class="trait-badge afford-badge">'+escHtml(a)+'</span>').join('') || '<span class="muted">—</span>';
  const caveats = (d.caveats||[]).map(c=>'<span class="trait-badge caveat-badge">'+escHtml(c)+'</span>').join('') || '<span class="muted">—</span>';
  const parentHtml = d.parent ? '<a onclick="selectChunk(\''+escHtml(d.parent).replace(/\'/g,"\\'")+'\')">'+escHtml(d.parent)+'</a> <span class="muted">('+escHtml(d.parent_label||"")+' )</span>' : '<span class="muted">— none (top-level)</span>';
  let childrenHtml = '<span class="muted">— none</span>';
  if (d.children && d.children.length) {{
    childrenHtml = d.children.map(cid=> {{
      const lbl = (chunkDetails[cid] && chunkDetails[cid].label) ? chunkDetails[cid].label : "";
      return '<a onclick="selectChunk(\''+escHtml(cid).replace(/\'/g,"\\'")+'\')" style="margin-right:8px;">'+escHtml(cid)+ (lbl? ' <span class="muted">('+escHtml(lbl)+')</span>':'')+'</a>';
    }}).join('<br>');
  }}
  const why = escHtml(d.why || "");
  const snippetPrimary = d.snippet_primary ? '<div class="snippet-card"><div style="font-weight:600; font-size:12px;">Primary snippet</div><a href="'+escHtml(d.snippet_primary)+'" target="_blank">MusicXML</a>'+(d.snippet_primary_png? '<div style="margin-top:6px;"><img src="'+escHtml(d.snippet_primary_png)+'" alt="Primary '+escHtml(chunkId)+'" loading="lazy"></div>' : '<div class="render-unavailable">Render unavailable</div>')+'</div>' : '<div class="snippet-card muted">No primary snippet.</div>';
  const snippetContext = d.snippet_primary_context ? '<div class="snippet-card"><div style="font-weight:600; font-size:12px;">Primary + context</div><a href="'+escHtml(d.snippet_primary_context)+'" target="_blank">MusicXML</a>'+(d.snippet_primary_context_png? '<div style="margin-top:6px;"><img src="'+escHtml(d.snippet_primary_context_png)+'" alt="Primary+context '+escHtml(chunkId)+'" loading="lazy"></div>' : '<div class="render-unavailable">Render unavailable</div>')+'</div>' : '<div class="snippet-card muted">No context snippet</div>';
  const jsonStr = JSON.stringify(d.raw, null, 2);
  panel.innerHTML = ''
    + '<div style="font-weight:700; font-size:15px;">'+escHtml(d.label)+' <span class="badge badge-kind">'+escHtml(d.kind)+'</span> <span class="badge">'+escHtml(d.hand||"both")+'</span></div>'
    + '<div class="muted" style="font-size:12px; margin-top:2px;">'+escHtml(chunkId)+' &middot; m. '+escHtml((d.measures||[]).join(",")||"?")+' &middot; onset '+escHtml(d.onset_start||"?")+' → '+escHtml(d.onset_end||"?")+' &middot; Why: '+why+'</div>'
    + '<div style="margin-top:10px;"><strong>Traits:</strong> '+traits+'</div>'
    + '<div style="margin-top:6px;"><strong>Practice:</strong> '+afford+'</div>'
    + '<div style="margin-top:6px;" class="subdued"><strong>Confidence:</strong> '+escHtml(d.confidence!==undefined? Number(d.confidence).toFixed(2):"—")+' &middot; <strong>Caveats:</strong> '+caveats+'</div>'
    + '<div style="margin-top:10px;" class="hierarchy-nav"><strong>Hierarchy:</strong><br><span><strong>Parent:</strong> '+parentHtml+'</span><br><span><strong>Children ('+(d.children? d.children.length:0)+'):</strong><br>'+childrenHtml+'</span></div>'
    + '<div style="margin-top:10px;" class="muted" style="font-size:12px;">Use the debug event grid below to see primary/context highlights.</div>'
    + '<div class="snippet-row" style="margin-top:12px; display:none;">'+snippetPrimary+snippetContext+'</div>'
    + '<details class="json-details" style="margin-top:12px;"><summary style="cursor:pointer; font-weight:600;">JSON details — '+escHtml(chunkId)+'</summary><pre>'+escHtml(jsonStr)+'</pre></details>';
  panel.classList.add('selected');
}}

function selectChunk(chunkId) {{
  const pills = document.querySelectorAll('.pill[data-event-id]');
  const sel = chunkId ? (chunkMap[chunkId] || null) : null;
  const primarySet = sel ? new Set(sel.primary) : new Set();
  const contextSet = sel ? new Set(sel.context) : new Set();
  pills.forEach(p => {{
    const eid = p.getAttribute('data-event-id');
    p.classList.remove('is-primary','is-context','is-other');
    if (!sel) {{
      p.classList.add('is-other');
    }} else if (primarySet.has(eid)) {{
      p.classList.add('is-primary');
    }} else if (contextSet.has(eid)) {{
      p.classList.add('is-context');
    }} else {{
      p.classList.add('is-other');
    }}
  }});
  document.querySelectorAll('.pc-card').forEach(c => {{
    if (c.dataset.chunkId === chunkId) c.classList.add('selected');
    else c.classList.remove('selected');
  }});
  document.querySelectorAll('#chunkTable tbody tr').forEach(tr => {{
    if (tr.dataset.chunkId === chunkId) tr.style.background = '#e8f0fe';
    else tr.style.background = '';
  }});
  document.querySelectorAll('.map-tree li').forEach(li => {{
    if (li.dataset.chunkId === chunkId) li.classList.add('selected');
    else li.classList.remove('selected');
  }});
  const selEl = document.getElementById('chunkSelect');
  if (selEl && selEl.value !== chunkId) selEl.value = chunkId || '';
  renderDetail(chunkId);
}}
function cardClick(id) {{ selectChunk(id); document.getElementById('selectedDetail').scrollIntoView({{behavior:'smooth', block:'nearest'}}); }}
function mapClick(id) {{ selectChunk(id); document.getElementById('featured').scrollIntoView({{behavior:'smooth', block:'nearest'}}); }}
function toggleHidden() {{
  const el = document.getElementById('hiddenCards');
  const btn = document.getElementById('toggleBtn');
  if (!el) return;
  const isHidden = el.style.display === 'none';
  el.style.display = isHidden ? 'grid' : 'none';
  if (btn) btn.textContent = isHidden ? 'Hide fallback/background chunks' : 'Show all {total_hidden} hidden chunks';
}}
(function() {{
  const first = {first_chunk_json};
  if (first && chunkMap[first]) {{
    selectChunk(first);
  }} else {{
    renderDetail(null);
  }}
}}());</script>
</body>
</html>
"""





def _score_time_label(time, events):
    """Locate an exact boundary using known measure anchors, never note attacks."""
    time = Fraction(str(time))
    anchors = [e for e in events if e.beat is not None
               and e.onset - Fraction(str(e.beat)) <= time]
    if not anchors:
        return "measure/beat unavailable"
    anchor = max(anchors, key=lambda e: e.onset - Fraction(str(e.beat)))
    offset = time - anchor.onset + Fraction(str(anchor.beat))
    unit = Fraction(1)
    if anchor.time_signature:
        numerator, denominator = map(int, anchor.time_signature.split("/"))
        duration = Fraction(numerator * 4, denominator)
        if offset > duration:
            return "measure/beat unavailable"
        unit = Fraction(12 if numerator >= 6 and numerator % 3 == 0 else 4, denominator)
        if offset == duration:
            return f"m.{anchor.measure_number}, beat {offset / unit + 1} (end of measure)"
    beat = offset / unit + 1
    whole, remainder = divmod(beat.numerator, beat.denominator)
    label = str(whole) if not remainder else f"{whole} {remainder}/{beat.denominator}"
    return f"m.{anchor.measure_number}, beat {label}"


def _record_time_range(item, events):
    return f"{_score_time_label(item.start_onset, events)} → {_score_time_label(item.end_onset, events)}"


def _report_designation(obj):
    """Presentation taxonomy; keep serialized extraction identities unchanged."""
    from gradus.score_understanding.models import OBJECT_CATEGORY
    category = OBJECT_CATEGORY.get(obj.object_id, obj.category)
    if obj.object_id == "single_hand_multi_voice_texture":
        category = "texture"
    if category == "deprecated_physical":
        return "unsupported_physical"
    if category == "texture" or obj.object_id in {"polyrhythm", "hand_alternation", "contrary_rhythmic_layers", "articulation_contrast_between_hands", "balance_between_voices", "legato_with_detached_accompaniment"}:
        return "musical_relationship"
    if category in {"rhythmic_trait", "expressive"}:
        return "object_attribute"
    return "musical_object"


def _presentation_order(groups, individuals):
    """Groups first, largest exact note coverage first; stable span/location tie breaks."""
    entries = list(groups) + list(individuals)
    def key(entry):
        grouped = hasattr(entry, 'child_occurrence_ids')
        count = len(entry.child_occurrence_ids) if grouped else 1
        notes = len(entry.primary_event_ids) if grouped else len(entry.constituent_event_ids)
        identity = entry.group_id if grouped else entry.occurrence_id
        return (0 if grouped else 1, -notes, -(entry.end_onset-entry.start_onset),
                -count, entry.start_onset, identity)
    return sorted(entries, key=key)


def _presentation_markdown(objects, events, components=(), passages=()):
    from experiments.score_understanding.presentation import build_review_groups, root_review_groups
    unique = {o.occurrence_id: o for o in objects if _report_designation(o) == 'musical_object'}
    groups = build_review_groups(list(unique.values()), events, passages)
    by_group = {g.group_id: g for g in groups}
    grouped = {oid for g in groups for oid in g.child_occurrence_ids}
    roots = root_review_groups(groups)
    lines = ['## Musical overview — primary view', '',
             '_Largest source groups and series appear first; components are shown underneath. '
             'Source slurs are grouping evidence, not proof of phrase interpretation. Clipped spans retain their source identity._', '']
    def child_lines(obj):
        details = [f'- **{obj.label}** (`{obj.object_id}`) · {_record_time_range(obj, events)} · `{obj.occurrence_id}` · conf {float(obj.confidence):.2f}',
                   f'  - Caveats: {", ".join(obj.caveats) or "none"}']
        local_components = [c for c in components if c.parent_occurrence_id == obj.occurrence_id]
        if local_components:
            details += ['', '<details>', '<summary>Components and evidence</summary>', '']
            for c in local_components:
                details.append(f'- {c.label} · `{c.component_id}` · {len(c.evidence_event_ids)} evidence events')
            details += ['', '</details>', '']
        return details
    def group_lines(group, depth=0):
        heading = '#' * min(3+depth, 6)
        output = [f'{heading} Group: {group.label}', '',
                  f'- **Group selection** · {_record_time_range(group, events)} · `{group.group_id}`',
                  f'  - Grouping basis: {group.basis}.', '']
        if group.source_evidence.get('clipped'):
            output += [f'Clipped source span: {group.source_evidence["source_start_id"]} → {group.source_evidence["source_stop_id"]}.', '']
        output += ['#' * min(4+depth, 6) + ' Components', '']
        covered = set()
        for index, identity in enumerate(group.child_occurrence_ids, 1):
            if identity in by_group:
                child = by_group[identity]
                covered.update(child.primary_event_ids)
                output += group_lines(child, depth+1)
            elif identity in unique:
                obj = unique[identity]
                covered.update(obj.constituent_event_ids)
                output += ['#' * min(5+depth, 6) + f' Component {index}: {obj.label}', ''] + child_lines(obj) + ['']
        remaining = [eid for eid in group.primary_event_ids if eid not in covered]
        if remaining:
            output += ['- Additional source-note members: ' + ', '.join(f'`{eid}`' for eid in remaining), '']
        return output
    entries = _presentation_order(roots, [o for o in unique.values() if o.occurrence_id not in grouped])
    for entry in entries:
        if hasattr(entry, 'child_occurrence_ids'):
            lines += ['---', ''] + group_lines(entry)
        else:
            if '### Individual objects' not in lines:
                lines += ['---', '', '### Individual objects', '']
            lines += child_lines(entry) + ['']
    return lines, groups


def _presentation_html(objects, events, records, passages=()):
    from experiments.score_understanding.presentation import build_review_groups, root_review_groups
    unique = {o.occurrence_id: o for o in objects if _report_designation(o) == 'musical_object'}
    groups = build_review_groups(list(unique.values()), events, passages)
    by_group = {g.group_id: g for g in groups}
    grouped = {oid for group in groups for oid in group.child_occurrence_ids}
    def button(identity, label):
        return f'<button type="button" data-native-id="{html.escape(identity, quote=True)}">{html.escape(label)}</button>'
    for group in groups:
        records[group.group_id] = {**group.to_dict(), 'source_occurrence_ids': list(group.child_occurrence_ids),
                                  'practice_unit_ids': group.source_evidence.get('practice_unit_ids', []),
                                  'location_label': _record_time_range(group, events)}
    def group_html(group):
        output = ('<section class="presentation-series" style="border:2px solid #888;padding:1rem;margin:1.5rem 0">'
                  f'<h3>Group: {html.escape(group.label)}</h3>')
        output += button(group.group_id, 'Group selection · ' + _record_time_range(group, events))
        output += f'<p>{html.escape(group.basis)}</p><div class="series-components" style="margin-left:1.5rem"><h4>Components</h4>'
        covered = set()
        for index, identity in enumerate(group.child_occurrence_ids, 1):
            if identity in by_group:
                child = by_group[identity]
                covered.update(child.primary_event_ids)
                output += group_html(child)
            elif identity in unique:
                obj = unique[identity]
                covered.update(obj.constituent_event_ids)
                output += f'<article><h5>Component {index}: {html.escape(obj.label)}</h5>'
                output += button(identity, obj.label + ' · ' + _record_time_range(obj, events))
                output += f'<p>Confidence {float(obj.confidence):.2f}; caveats: {html.escape(", ".join(obj.caveats) or "none")}</p></article>'
        remaining = [eid for eid in group.primary_event_ids if eid not in covered]
        if remaining:
            output += '<p>Additional source-note members: ' + html.escape(', '.join(remaining)) + '</p>'
        return output + '</div></section>'
    output = '<section><h2>Musical overview — primary view</h2><p>Source groups and bounded series, largest first, with original components underneath. Clipped source spans remain labelled.</p>'
    entries = _presentation_order(root_review_groups(groups), [o for o in unique.values() if o.occurrence_id not in grouped])
    for entry in entries:
        if hasattr(entry, 'child_occurrence_ids'):
            output += group_html(entry)
        else:
            if '<h3>Individual objects</h3>' not in output:
                output += '<h3>Individual objects</h3>'
            output += button(entry.occurrence_id, entry.label + ' · ' + _record_time_range(entry, events))
    return output + '</section>'


def _build_native_html(source_label, a, b, events, passages, units, passage_snippets, unit_snippets, full_snippet, diagnostics, musical_objects=None):
    """Render passage-centered report; within each passage list objects chronologically."""
    if musical_objects is None:
        musical_objects = []
    dedup: dict[str, Any] = {}
    for o in musical_objects:
        dedup[getattr(o, "occurrence_id", getattr(o, "object_id", str(id(o))))] = o
    objects = list(dedup.values())
    # records for highlighting
    records = {}
    for o in sorted(objects, key=lambda o: (o.start_onset, o.occurrence_id)):
        oid = getattr(o, "occurrence_id", getattr(o, "object_id", ""))
        prim = list(getattr(o, "constituent_event_ids", None) or getattr(o, "evidence_event_ids", ()))
        ctx = list(getattr(o, "context_event_ids", ()) or [])
        records[oid] = {**o.to_dict(), "type": _report_designation(o), "primary_event_ids": prim, "context_event_ids": ctx, "source_occurrence_ids": [oid], "location_label": _record_time_range(o, events)}
    for collection, id_field, kind, artifacts in (
        (passages, "passage_id", "musical_passage", passage_snippets),
        (units, "unit_id", "practice_unit", unit_snippets),
    ):
        for item in collection:
            identity = getattr(item, id_field)
            records[identity] = {**item.to_dict(), "type": kind, "snippet_artifacts": artifacts.get(identity, {}), "location_label": _record_time_range(item, events)}

    overview_html = _presentation_html(objects, events, records, passages)

    # Helper to group objects by onset within a passage
    def _group_by_onset(objs):
        from collections import defaultdict
        g: dict[Any, list] = defaultdict(list)
        for o in objs:
            g[getattr(o, "start_onset", None)].append(o)
        for lst in g.values():
            lst.sort(key=lambda x: (getattr(x, "hand", None) or "zzz", getattr(x, "object_id", ""), getattr(x, "occurrence_id", "")))
        return sorted(g.items(), key=lambda kv: (kv[0] is None, kv[0] if kv[0] is not None else Fraction(9999)))

    # Build passage sections (primary view)
    passage_sections: list[str] = []
    # Keep track of assigned object ids to find unassigned
    assigned_ids: set[str] = set()
    # Also collect overlapping vs linked distinction
    for passage in sorted(passages, key=lambda p: (p.start_onset, p.passage_id)):
        pid = passage.passage_id
        loc = _record_time_range(passage, events)
        # collect linked objects (explicit source_occurrence_ids)
        linked_ids = set(getattr(passage, "source_occurrence_ids", ()) or ())
        passage_event_set = set(getattr(passage, "primary_event_ids", ()) or ())
        # overlapping: objects whose constituent overlaps passage notes but not explicitly linked -> label as overlap
        linked_objs = [o for o in objects if getattr(o, "occurrence_id", "") in linked_ids and _report_designation(o) == "musical_object"]
        overlapping_objs = [o for o in objects if getattr(o, "occurrence_id", "") not in linked_ids and _report_designation(o) == "musical_object" and set(getattr(o, "constituent_event_ids", None) or getattr(o, "evidence_event_ids", ())) & passage_event_set]
        # For this passage, combine linked + overlapping, deduplicate, preserve identities (do not duplicate underlying identities, just reference same occurrence)
        passage_objs = []
        seen = set()
        for o in linked_objs + overlapping_objs:
            oid = getattr(o, "occurrence_id", "")
            if oid not in seen:
                seen.add(oid)
                passage_objs.append(o)
                assigned_ids.add(oid)
        # Sort within passage chronologically
        passage_objs_sorted = sorted(passage_objs, key=lambda o: (o.start_onset, o.occurrence_id))
        # Group by onset
        groups = _group_by_onset(passage_objs_sorted)
        # Build HTML for this passage
        header = f'<section class="passage-group"><h2>{html.escape(passage.label)} <small>{html.escape(loc)} · {html.escape(pid)}</small></h2>'
        header += f'<p class="muted">Start/end: {html.escape(loc)} · confidence {float(passage.confidence):.2f} · linked objects {len(linked_objs)} · overlapping (constituent) {len(overlapping_objs)} (overlaps labeled, not asserted membership)</p>'
        header += f'<button type="button" data-native-id="{html.escape(pid, quote=True)}">Show passage selection <small>({len(passage.primary_event_ids)} primary, {len(passage.context_event_ids)} context)</small></button>'
        if groups:
            for onset, objs in groups:
                onset_label = _score_time_label(onset, events) if onset is not None else "measure/beat unavailable"
                header += f'<div class="onset-group"><h3>{html.escape(onset_label)} · {len(objs)} object(s)</h3>'
                if len(objs) > 1:
                    header += f'<p class="muted"><em>Simultaneous: {len(objs)} objects begin at {html.escape(onset_label)}</em></p>'
                for o in objs:
                    oid = getattr(o, "occurrence_id", "")
                    is_linked = oid in linked_ids
                    tag = "linked object" if is_linked else "overlaps passage notes"
                    label = getattr(o, "label", getattr(o, "object_id", ""))
                    hand = getattr(o, "hand", None) or "both"
                    loc_obj = _record_time_range(o, events)
                    # departure/destination for landing objects
                    extra = ""
                    if o.object_id in ("chord_landing", "leap_to_chord"):
                        dep = o.payload.get("departure_event_ids") or []
                        dest = o.payload.get("destination_event_ids") or []
                        subtype = o.payload.get("destination_subtype") or ("octave" if o.payload.get("destination_is_octave") else "other_chord")
                        dep_label = ", ".join(dep[:2]) if dep else "unresolved"
                        dest_label = ", ".join(dest[:3]) if dest else "unknown"
                        horiz = o.payload.get("horizontal_movement_semitones")
                        vert = o.payload.get("vertical_span_semitones") or o.payload.get("span_semitones")
                        extra = f'<br><span class="muted">Departure: {html.escape(dep_label)} · Destination: {html.escape(dest_label)} ({html.escape(subtype)} ) · H {html.escape(str(horiz))} · V {html.escape(str(vert))}</span>'
                        # Show destination subtype explicitly
                        if subtype:
                            extra += f' <span class="badge">{html.escape(subtype)}</span>'
                    elif o.payload.get("destination_subtype"):
                        extra = f' <span class="badge">{html.escape(str(o.payload.get("destination_subtype")))}</span>'
                    header += f'<button type="button" data-native-id="{html.escape(oid, quote=True)}">{html.escape(label)} <small>({html.escape(o.object_id)} · {html.escape(hand)} · {html.escape(loc_obj)} · {html.escape(tag)})</small>{extra}</button>'
                header += '</div>'
        else:
            header += '<p class="muted">No musical objects linked or overlapping this passage in selected span.</p>'
        header += '</section>'
        passage_sections.append(header)

    passage_html = "".join(passage_sections) if passage_sections else '<p class="muted">No musical passages in this span.</p>'
    # Unassigned objects (not linked/overlapping any passage)
    unassigned = [o for o in objects if _report_designation(o) == "musical_object" and getattr(o, "occurrence_id", "") not in assigned_ids]
    unassigned_html = ""
    if unassigned:
        # Group unassigned chronologically
        groups_un = _group_by_onset(sorted(unassigned, key=lambda o: (o.start_onset, o.occurrence_id)))
        unassigned_html = '<section class="unassigned"><h2>Unassigned musical objects</h2><p class="muted">Objects not linked to or overlapping any passage in this span — still accessible here.</p>'
        for onset, objs in groups_un:
            label = _score_time_label(onset, events) if onset is not None else "measure/beat unavailable"
            unassigned_html += f'<div class="onset-group"><h3>{html.escape(label)} · {len(objs)} object(s)</h3>'
            for o in objs:
                oid = getattr(o, "occurrence_id", "")
                unassigned_html += f'<button type="button" data-native-id="{html.escape(oid, quote=True)}">{html.escape(o.label)} <small>{html.escape(_record_time_range(o, events))}</small></button>'
            unassigned_html += '</div>'
        unassigned_html += '</section>'

    # Flat chronological secondary view (collapsed)
    from collections import defaultdict as _dd
    all_mus_objs = [o for o in objects if _report_designation(o) == "musical_object"]
    flat_groups = _group_by_onset(sorted(all_mus_objs, key=lambda o: (o.start_onset, o.occurrence_id)))
    flat_html_parts: list[str] = []
    for onset, objs in flat_groups:
        label = _score_time_label(onset, events) if onset is not None else "measure/beat unavailable"
        flat_html_parts.append(f'<div class="onset-group"><h3>{html.escape(label)} · {len(objs)} object(s)</h3>')
        if len(objs) > 1:
            flat_html_parts.append(f'<p class="muted"><em>Simultaneous</em></p>')
        for o in objs:
            flat_html_parts.append(f'<button type="button" data-native-id="{html.escape(o.occurrence_id, quote=True)}">{html.escape(o.label)} <small>{html.escape(_record_time_range(o, events))}</small></button>')
        flat_html_parts.append('</div>')
    flat_html = '<details><summary>Flat chronological object list (secondary) — ' + str(len(all_mus_objs)) + ' objects</summary>' + "".join(flat_html_parts) + '</details>' if all_mus_objs else '<p class="muted">No local musical objects in this span.</p>'

    finding_sections = []
    for designation, title in (("object_attribute", "Object attributes"), ("musical_relationship", "Musical relationships"), ("unsupported_physical", "Unsupported physical interpretations (legacy)")):
        findings = sorted((o for o in objects if _report_designation(o) == designation), key=lambda o: (o.start_onset, o.occurrence_id))
        if findings:
            buttons = ''.join(f'<button type="button" data-native-id="{html.escape(o.occurrence_id, quote=True)}">{html.escape(o.label)} <small>{html.escape(_record_time_range(o, events))}</small></button>' for o in findings)
            finding_sections.append(f'<details><summary>{title} ({len(findings)})</summary>{buttons}</details>')
    findings_html = '<h2>Analytical findings</h2><p class="muted">Attributes describe musical material; relationships describe combinations. These are not additional musical objects. Evidence overlap alone does not establish an association.</p>' + ''.join(finding_sections) if finding_sections else ''

    pills = []
    for event in sorted(events, key=lambda e: (e.onset, e.event_id)):
        label = f'{event.pitch_name or event.pitch_midi or "rest"} · {event.hand or "unassigned"} · {_score_time_label(event.onset, events)}'
        pills.append(f'<span class="note" data-native-event="{html.escape(event.event_id, quote=True)}" title="{html.escape(event.event_id, quote=True)}">{html.escape(label)}</span>')
    payload = json.dumps(records, ensure_ascii=False).replace("<", "\\u003c")
    diagnostics_html = "".join(f'<li>{html.escape(d)}</li>' for d in diagnostics)
    full = ""
    if full_snippet:
        if full_snippet.get("render"):
            full += f'<img class="score" src="{html.escape(full_snippet["render"], quote=True)}" alt="Score excerpt">'
        if full_snippet.get("musicxml"):
            full += f'<p><a href="{html.escape(full_snippet["musicxml"], quote=True)}">Full excerpt MusicXML</a></p>'
    # Build units HTML safely outside nested f-string
    units_parts = []
    for u in sorted(units, key=lambda x: (x.start_onset, x.unit_id)):
        units_parts.append(f'<button type="button" data-native-id="{html.escape(u.unit_id, quote=True)}">{html.escape(u.label)} <small>{html.escape(_record_time_range(u, events))}</small></button>')
    units_html = "".join(units_parts) if units_parts else '<p class="muted">None</p>'
    return '''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Score window: measures ''' + f'{a}–{b}' + '''</title><style>
body{font:15px system-ui;margin:24px auto;max-width:1200px;padding:0 20px;color:#172033;background:#f6f8fb}button{display:block;text-align:left;background:white;border:1px solid #ccd4e0;border-radius:6px;padding:10px;margin:6px 0;width:100%;cursor:pointer}button[aria-pressed=true]{border:2px solid #2463b4}small{color:#657084}.note{display:inline-block;border:1px solid #ccd4e0;border-radius:4px;padding:6px;margin:3px;background:white}.note.primary{background:#215cb0;color:white}.note.context{background:#dbe8f9}.columns{display:grid;grid-template-columns:1fr 1fr;gap:24px}#detail{background:white;border:1px solid #ccd4e0;padding:16px;border-radius:8px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}.score,#detail img{max-width:100%}@media(max-width:750px){.columns{grid-template-columns:1fr}}
.onset-group{background:white;border:1px solid #ccd4e0;border-radius:8px;padding:12px;margin:12px 0} .passage-group{background:#f9fbff;border:2px solid #b8d0f0;border-radius:10px;padding:16px;margin:16px 0} .muted{color:#657084;font-size:13px} .badge{background:#eef3ff;border:1px solid #b8d0f0;border-radius:10px;padding:2px 8px;font-size:11px}
</style></head><body>''' + f'<h1>Score window: measures {a}–{b}</h1><p>{html.escape(source_label)} (fixed excerpt; passages show groupings honestly where they overlap)</p>{full}{overview_html}<details><summary>Passage relationships and individual detections</summary>{passage_html}{unassigned_html}</details>{findings_html}<details><summary>Flat chronological object list (secondary)</summary>{flat_html}</details><h2>Event evidence</h2><p>Selected primary notes appear blue; context notes appear pale blue. Click any passage or object to highlight.</p><div id="evidence">{"".join(pills)}</div><div class="columns"><div></div><section><h3>Selected evidence</h3><div id="detail" aria-live="polite"></div></section></div><details><summary>Practice units (collapsed)</summary><div>' + units_html + '</div></details><details><summary>Diagnostics</summary><ul>' + diagnostics_html + '</ul></details><script id="native-records" type="application/json">' + payload + '</script>''' + '''<script>
const records=JSON.parse(document.getElementById('native-records').textContent);
function selectNative(id){
 const d=records[id]; if(!d)return;
 const primary=new Set(d.primary_event_ids), context=new Set(d.context_event_ids);
 document.querySelectorAll('[data-native-event]').forEach(el=>{el.classList.toggle('primary',primary.has(el.dataset.nativeEvent));el.classList.toggle('context',!primary.has(el.dataset.nativeEvent)&&context.has(el.dataset.nativeEvent));});
 document.querySelectorAll('[data-native-id]').forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.nativeId===id)));
 const panel=document.getElementById('detail');panel.replaceChildren();
 const title=document.createElement('h3');title.textContent=d.label;panel.append(title);
 const info=document.createElement('p');info.textContent=d.type.replaceAll('_',' ')+' · '+d.location_label+(['presentation_series','source_group'].includes(d.type)?' · presentation grouping; child confidence retained':' · confidence '+d.confidence);panel.append(info);
 const refs=document.createElement('p');refs.textContent='Source occurrences: '+(d.source_occurrence_ids.join(', ')||'None — event-based selection');panel.append(refs);
 if(['presentation_series','source_group'].includes(d.type)){
  const basis=document.createElement('p');basis.textContent='Grouping basis: '+d.basis;panel.append(basis);
  d.child_occurrence_ids.forEach(oid=>{const child=records[oid];if(!child)return;const button=document.createElement('button');button.textContent=child.label+' · '+child.location_label+' · confidence '+child.confidence;button.onclick=()=>selectNative(oid);panel.append(button);});
 }
 if(d.type==='musical_passage'){
  const heading=document.createElement('h4');heading.textContent='Musical objects in this passage';panel.append(heading);
  const linked=new Set(d.source_occurrence_ids||[]);
  const passageEvents=new Set(d.primary_event_ids||[]);
  const members=Object.entries(records).filter(([oid,obj])=>obj.type==='musical_object'&&(linked.has(oid)||(obj.primary_event_ids||[]).some(eid=>passageEvents.has(eid))));
  if(!members.length){const empty=document.createElement('p');empty.textContent='No linked or constituent-overlapping musical objects available.';panel.append(empty);}
  members.forEach(([oid,obj])=>{const button=document.createElement('button');button.textContent=obj.label+' · '+(obj.hand||'both')+' · '+obj.location_label+(linked.has(oid)?' · linked object':' · overlaps passage notes');button.onclick=()=>selectNative(oid);panel.append(button);});
 }
 if(d.type==='musical_object'){
  const related=Object.entries(records).filter(([fid,f])=>['object_attribute','musical_relationship'].includes(f.type)&&((f.related_occurrence_ids||[]).includes(id)||(d.related_occurrence_ids||[]).includes(fid)));
  const heading=document.createElement('h4');heading.textContent='Linked attributes and relationships';panel.append(heading);
  if(!related.length){const text=document.createElement('p');text.textContent='No explicit links in this analysis. Other findings remain available under Analytical findings.';panel.append(text);}
  related.forEach(([fid,f])=>{const button=document.createElement('button');button.textContent=f.label+' · '+f.location_label;button.onclick=()=>selectNative(fid);panel.append(button);});
 }
 if(['object_attribute','musical_relationship'].includes(d.type)){
  const heading=document.createElement('h4');heading.textContent='Explicitly linked musical objects';panel.append(heading);
  const linked=Object.entries(records).filter(([oid,o])=>o.type==='musical_object'&&((d.related_occurrence_ids||[]).includes(oid)||(o.related_occurrence_ids||[]).includes(id)));
  if(!linked.length){const text=document.createElement('p');text.textContent='Unresolved association: participating objects were not explicitly linked by this analysis.';panel.append(text);}
  linked.forEach(([oid,o])=>{const button=document.createElement('button');button.textContent=o.label+' · '+o.location_label;button.onclick=()=>selectNative(oid);panel.append(button);});
 }
 const caveats=document.createElement('p');caveats.textContent='Caveats: '+(d.caveats.join(', ')||'None');panel.append(caveats);
 if(d.practice_unit_ids){const links=document.createElement('div');d.practice_unit_ids.forEach(uid=>{if(!records[uid])return;const button=document.createElement('button');button.textContent=records[uid].label;button.onclick=()=>selectNative(uid);links.append(button);});panel.append(links);}
 const snippets=d.snippet_artifacts||{};
 ['primary_musicxml','primary_context_musicxml'].forEach(key=>{if(!snippets[key])return;const link=document.createElement('a');link.href=snippets[key];link.textContent=key==='primary_musicxml'?'Selection MusicXML':'Selection with context MusicXML';const row=document.createElement('p');row.append(link);panel.append(row);});
 if(snippets.primary_render){const img=document.createElement('img');img.src=snippets.primary_render;img.alt='Selected notation';panel.append(img);}
 const raw=document.createElement('pre');raw.textContent=JSON.stringify(d,null,2);panel.append(raw);
}
document.querySelectorAll('[data-native-id]').forEach(el=>el.addEventListener('click',()=>selectNative(el.dataset.nativeId)));
const first=Object.keys(records).find(id=>['presentation_series','source_group'].includes(records[id].type))||Object.keys(records).find(id=>records[id].type==='musical_object')||Object.keys(records)[0];if(first)selectNative(first);else document.getElementById('detail').textContent='No musical material in this span.';
</script></body></html>'''


def _build_html(
    source: Path,
    source_label: str,
    a: int,
    b: int,
    flagged: tuple[str, ...],
    bundle,
    in_span_events: list,
    in_span_chunks: list,
    diagnostics: tuple[str, ...],
    max_chunks: int | None,
    include_context: bool,
    chunks_json_preview: str,
    chunk_map_json: str,
    first_chunk_id: str | None,
    chunk_snippet_artifacts: dict[str, dict] | None = None,
    full_passage_snippet: dict | None = None,
) -> str:
    span_label = f"{a}-{b}" if a != b else str(a)
    flagged_str = ", ".join(flagged) if flagged else "—"
    ev_sorted = sorted(in_span_events, key=lambda e: (e.onset, e.pitch_midi or 0))
    if ev_sorted:
        onset_bounds = f"{ev_sorted[0].onset} → {ev_sorted[-1].end}"
    else:
        onset_bounds = "—"

    total_chunks = len(bundle.practice_chunks) if hasattr(bundle, "practice_chunks") else 0
    total_passages = len(getattr(bundle, "musical_passages", ()) or ())
    total_units = len(getattr(bundle, "practice_units", ()) or ())

    if diagnostics:
        has_error = any("error" in d.lower() or "practice_chunks_error" in d for d in diagnostics)
        cls = "diag diag-error" if has_error else "diag"
        diag_items = "".join(f"<li>{_escape(d)}</li>" for d in diagnostics)
        diagnostics_banner = f'<div class="{cls}"><strong>Diagnostics:</strong><ul style="margin:6px 0 0 18px;">{diag_items}</ul></div>'
        diagnostics_summary = f"{len(diagnostics)} diagnostic(s) — see debug"
    else:
        diagnostics_banner = '<div class="muted">Diagnostics: — none — (passages/units built without diagnostics)</div>'
        diagnostics_summary = "— none —"

    if not in_span_chunks:
        if total_passages or total_units:
            no_chunks_banner = f'<div class="diag" style="background:#e8ffe8; border-color:#8fd68f;"><strong>Native passages/units:</strong> {total_passages} passage(s), {total_units} unit(s) total. Legacy PracticeChunks retired — fresh analysis produces no chunks.</div>'
        else:
            no_chunks_banner = '<div class="no-chunks"><strong>No PracticeChunks or passages detected in this span.</strong> Showing event grid (debug) and musical objects.</div>'
    else:
        if total_passages or total_units:
            no_chunks_banner = f'<div class="diag" style="background:#fff8e0; border-color:#ffd66e;"><strong>Legacy + native:</strong> {len(in_span_chunks)} chunk(s) (legacy) plus {total_passages} passage(s) / {total_units} unit(s) native.</div>'
        else:
            no_chunks_banner = ""
    try:
        from gradus.score_understanding.notation_markings import marking_support_status
        _mstatus = marking_support_status()
        _mrows = "".join(f"<li><strong>{html.escape(k)}:</strong> {html.escape(v)}</li>" for k,v in _mstatus.items())
        markings_banner = f'<div class="diag" style="background:#f0f7ff; border-color:#c2d6ff;"><strong>Notation markings support (thin layer):</strong><ul style="margin:6px 0 0 18px;">{_mrows}</ul><div class="muted" style="margin-top:6px;">Markings become traits/boundary priors/context/affordances/payload on chunks.</div></div>'
    except Exception:
        markings_banner = '<div class="diag"><strong>Notation markings support:</strong> thin layer unavailable.</div>'
    combined_banner = markings_banner + diagnostics_banner if diagnostics else markings_banner
    # use combined for debug diagnostics section
    diagnostics_banner = combined_banner + diagnostics_banner if diagnostics else combined_banner

    # --- score excerpt ---
    if full_passage_snippet and full_passage_snippet.get("musicxml"):
        fp_xml = html.escape(full_passage_snippet["musicxml"])
        fp_png = full_passage_snippet.get("render")
        fp_diag = full_passage_snippet.get("render_diagnostic")
        if fp_png:
            score_excerpt_html = '<div class="excerpt-wrap"><img src="' + html.escape(fp_png) + '" alt="Full excerpt m.' + html.escape(span_label) + '" loading="lazy"><div class="muted" style="margin-top:6px; font-size:12px;">Full passage excerpt — measures ' + html.escape(span_label) + ' — <a href="' + fp_xml + '">MusicXML</a> &middot; rendered PNG</div></div>'
        elif fp_diag:
            score_excerpt_html = '<div class="excerpt-wrap"><div class="render-unavailable">Excerpt render unavailable: ' + html.escape(str(fp_diag)) + ' — <a href="' + fp_xml + '">MusicXML</a> still available.</div></div>'
        else:
            score_excerpt_html = '<div class="excerpt-wrap"><div class="muted">Excerpt available as MusicXML: <a href="' + fp_xml + '">Download</a> (PNG render unavailable)</div></div>'
    else:
        score_excerpt_html = '<div class="excerpt-wrap"><div class="muted">No full-passage excerpt available — per-chunk debug snippets below show primary/context notation.</div></div>'

    # --- Featured / hidden filtering ---
    # respect max_chunks override? If max_chunks provided, apply after semantic filtering
    featured_raw, hidden_raw = _select_high_signal_chunks(in_span_chunks, a, b)
    # If max_chunks limits total in-span, also truncate featured respecting limit
    # For debug table we always show all, but featured honors max_chunks if set
    if max_chunks is not None and len(featured_raw) > max_chunks:
        featured = featured_raw[:max_chunks]
        # move excess featured to hidden
        hidden = hidden_raw + featured_raw[max_chunks:]
    else:
        featured = featured_raw
        hidden = hidden_raw

    # Build helper maps
    by_id = {c.chunk_id: c for c in in_span_chunks}
    child_map: dict[str, list] = {c.chunk_id: [] for c in in_span_chunks}
    for c in in_span_chunks:
        if c.parent_chunk_id and c.parent_chunk_id in child_map:
            child_map[c.parent_chunk_id].append(c.chunk_id)
    top_level = [c for c in in_span_chunks if not c.parent_chunk_id or c.parent_chunk_id not in by_id]
    if not top_level and in_span_chunks:
        top_level = in_span_chunks

    # --- chunk map html (compact tree) ---
    def _map_label(ch):
        why = _chunk_why_line(ch)
        # truncate why for map
        short_why = why[:80] + ("…" if len(why)>80 else "")
        hand = ch.hand or "both"
        meas = ",".join(ch.measure_numbers) if ch.measure_numbers else "?"
        if len(meas) > 30:
            meas = meas[:27] + "…"
        return short_why, hand, meas
    def _render_map_node(node_id: str, depth: int = 0) -> str:
        ch = by_id.get(node_id)
        if not ch:
            return ""
        why, hand, meas = _map_label(ch)
        children = child_map.get(node_id, [])
        inner = ""
        if children:
            inner = "<ul>" + "".join(_render_map_node(cid, depth+1) for cid in sorted(children, key=lambda cid: by_id[cid].start_onset if cid in by_id else cid)) + "</ul>"
        kind = html.escape(ch.kind)
        label = html.escape(ch.label)
        hand_esc = html.escape(hand)
        meas_esc = html.escape(meas)
        why_esc = html.escape(why)
        is_featured = any(f.chunk_id==node_id for f in featured)
        badge = '<span class="badge badge-kind">'+kind+'</span>' + ('' if is_featured else ' <span class="muted" style="font-size:10px;">(background)</span>')
        return f'<li data-chunk-id="{html.escape(node_id)}" onclick="mapClick(\'{html.escape(node_id)}\')"><div class="map-label">{label} {badge}</div><div class="map-meta muted">{hand_esc} · m.{meas_esc} · Why: {why_esc} · children: {len(children)}</div>{inner}</li>'
    if in_span_chunks:
        # Use set of top-level that are in-span; but also include featured top-level first
        # Sort top_level by featured priority
        def top_sort_key(c):
            is_feat = 0 if any(f.chunk_id==c.chunk_id for f in featured) else 1
            return (is_feat, c.start_onset)
        sorted_tops = sorted(top_level, key=top_sort_key)
        map_items = "".join(_render_map_node(c.chunk_id) for c in sorted_tops)
        chunk_map_html = f'<div class="map-tree"><ul>{map_items}</ul><div class="muted" style="margin-top:8px;">Top-level: {len(top_level)} · Total in span: {len(in_span_chunks)} · Featured: {len(featured)} · Hidden background: {len(hidden)}</div></div>'
    else:
        chunk_map_html = '<div class="muted">No chunks in span — nothing to map.</div>'

    # --- featured cards ---
    def _render_featured_card(ch):
        cid = ch.chunk_id
        why = _chunk_why_line(ch)
        hand = ch.hand or "both"
        meas = ",".join(ch.measure_numbers) if ch.measure_numbers else "?"
        # truncate long measure list for display
        meas_display = meas
        if len(meas) > 40:
            # show range if numeric
            try:
                ints = [int(x) for x in ch.measure_numbers if x.strip().isdigit()]
                if ints:
                    meas_display = f"{min(ints)}–{max(ints)} ({len(ints)} measures)"
                else:
                    meas_display = meas[:37]+"…"
            except:
                meas_display = meas[:37]+"…"
        # affordances
        afford = list(ch.practice_affordances or ())
        afford_html = "".join(f'<span class="afford-chip">{html.escape(a)}</span>' for a in afford) if afford else '<span class="muted">—</span>'
        # children
        children = child_map.get(cid, [])
        # filter children that are in-span
        children_in_span = [by_id[cid2] for cid2 in children if cid2 in by_id]
        if children_in_span:
            child_labels = ", ".join(f"{html.escape(c.label)} ({html.escape(c.kind)})" for c in children_in_span[:4])
            if len(children_in_span) > 4:
                child_labels += f" +{len(children_in_span)-4} more"
            children_html = f'<div class="pc-children"><strong>Children ({len(children_in_span)}):</strong> {child_labels}</div>'
        else:
            # also show count from raw child_chunk_ids if any (outside span but still)
            if ch.child_chunk_ids:
                children_html = f'<div class="pc-children"><strong>Children:</strong> {len(ch.child_chunk_ids)} total (outside span or background)</div>'
            else:
                children_html = '<div class="pc-children muted">No children — leaf for focused practice</div>'
        # confidence subdued
        conf = f"{ch.confidence:.2f}"
        caveat_str = ", ".join(ch.caveats) if ch.caveats else "—"
        parent_note = ""
        if ch.parent_chunk_id and ch.parent_chunk_id in by_id:
            parent_note = f'<div class="subdued">Parent: {html.escape(by_id[ch.parent_chunk_id].label)} ({html.escape(ch.parent_chunk_id[:24])}…)</div>'
        return (
            f'<div class="pc-card" data-chunk-id="{html.escape(cid)}" onclick="cardClick(\'{html.escape(cid)}\')">'
            f'<div class="pc-title">{html.escape(ch.label)} <span class="badge badge-kind">{html.escape(ch.kind)}</span> <span class="badge">{html.escape(hand)}</span></div>'
            f'<div class="pc-meta-line">m. {html.escape(meas_display)} · {html.escape(hand)} · onset {html.escape(str(ch.start_onset))} → {html.escape(str(ch.end_onset))}</div>'
            f'<div class="pc-why"><strong>Why:</strong> {html.escape(why)}</div>'
            f'<div class="pc-practice"><strong>Practice:</strong> {afford_html}</div>'
            f'{children_html}'
            f'<div class="pc-subdued">Confidence {conf} · Caveats: {html.escape(caveat_str)}</div>'
            f'{parent_note}'
            f'</div>'
        )
    if featured:
        featured_cards_html = "".join(_render_featured_card(c) for c in featured)
    else:
        if not in_span_chunks:
            featured_cards_html = '<div class="muted">No chunks detected — see debug sections for raw evidence.</div>'
        else:
            # fallback-only case already filtered, but if hidden then show message
            featured_cards_html = '<div class="muted">All chunks are background/fallback — see "Show all" below for fallback chunks.</div>'

    # show all toggle
    if hidden:
        # render hidden cards (muted) inside collapsible
        hidden_cards_html = "".join(_render_featured_card(c) for c in sorted(hidden, key=lambda x: x.start_onset))
        show_all_toggle_html = (
            f'<div style="margin-top:12px;"><button id="toggleBtn" onclick="toggleHidden()" style="padding:8px 12px; border-radius:8px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;">Show all {len(hidden)} hidden chunks</button>'
            f'<div id="hiddenCards" class="featured-grid" style="display:none; margin-top:12px;">{hidden_cards_html}</div></div>'
        )
        total_hidden = len(hidden)
    else:
        show_all_toggle_html = '<div class="muted" style="margin-top:8px;">All chunks shown — no hidden background.</div>'
        total_hidden = 0

    # --- chunk rows for debug table (all chunks) ---
    displayed_chunks = in_span_chunks
    max_note = ""
    if max_chunks is not None and len(in_span_chunks) > max_chunks:
        # still show all in debug, but note limit
        max_note = f"Note: --max-chunks {max_chunks} applied to featured view; debug table shows all {len(in_span_chunks)}."
    chunk_rows_parts: list[str] = []
    for ch in displayed_chunks:
        cid = ch.chunk_id
        meas = ",".join(ch.measure_numbers) if ch.measure_numbers else f"{ch.measure_start or '?'}–{ch.measure_end or '?'}"
        if len(meas) > 50:
            meas = meas[:47]+"…"
        onset = f"{ch.start_onset} → {ch.end_onset}"
        traits = ", ".join(ch.traits) if ch.traits else "—"
        afford = ", ".join(ch.practice_affordances) if ch.practice_affordances else "—"
        caveats = ", ".join(ch.caveats) if ch.caveats else "—"
        parent = ch.parent_chunk_id or "—"
        children = ", ".join(ch.child_chunk_ids) if ch.child_chunk_ids else "—"
        primary_cnt = len(ch.primary_event_ids)
        context_cnt = len(ch.context_event_ids)
        conf = f"{ch.confidence:.2f}"
        chunk_rows_parts.append(
            f'<tr data-chunk-id="{_escape(cid)}" onclick="cardClick(\'{_escape(cid)}\')" style="cursor:pointer;">'
            f'<td><strong>{_escape(cid)}</strong></td>'
            f'<td>{_escape(ch.label)}<br><span class="muted">{_escape(ch.kind)} &middot; { _escape(ch.hand or "both")}</span></td>'
            f'<td>m. { _escape(meas)}<br><span class="muted">{ _escape(onset)}</span></td>'
            f'<td><span class="muted" title="{html.escape(_chunk_why_line(ch))}">Why: {html.escape(_chunk_why_line(ch))}</span><br>traits: { _escape(traits)}<br>practice: { _escape(afford)}<br>conf: { _escape(conf)} caveats: { _escape(caveats)}</td>'
            f'<td>parent: { _escape(parent)}<br>children: { _escape(children)}</td>'
            f'<td>primary: {primary_cnt}<br>context: {context_cnt}</td></tr>'
        )
    if not displayed_chunks:
        chunk_rows_parts.append('<tr><td colspan="6" class="muted">No chunks in this span — see debug event grid.</td></tr>')
    chunk_rows = "".join(chunk_rows_parts)

    # --- event rows (debug) ---
    groups: dict[str, list] = {"right": [], "left": [], "both": [], "rest": []}
    for e in sorted(in_span_events, key=lambda ev: (ev.onset, ev.pitch_midi or -1)):
        if e.is_rest:
            groups["rest"].append(e)
        elif e.hand == "right":
            groups["right"].append(e)
        elif e.hand == "left":
            groups["left"].append(e)
        else:
            groups["both"].append(e)
    label_map = {"right": "RH (right hand)", "left": "LH (left hand)", "both": "Both / unknown hand", "rest": "Rests"}
    event_rows_parts: list[str] = []
    for key in ["right", "left", "both", "rest"]:
        evs = groups[key]
        if not evs:
            continue
        pills: list[str] = []
        for e in evs:
            pitch_label = e.pitch_name or (str(e.pitch_midi) if e.pitch_midi is not None else "rest")
            beat_str = str(e.beat) if e.beat is not None else "?"
            meas = str(e.measure_number or e.measure_index or "?")
            onset_str = str(e.onset)
            title = f"{pitch_label} m.{meas} beat {beat_str} onset {onset_str} midi {e.pitch_midi or ''} staff {e.staff or ''} {'rest' if e.is_rest else ''} id {e.event_id}"
            cls = "is-rest" if e.is_rest else "is-other"
            pills.append(
                f'<div class="pill {cls}" data-event-id="{_escape(e.event_id)}" title="{_escape(title)}">'
                f'<strong>{_escape(pitch_label)}</strong>'
                f'<span>m.{_escape(meas)} b:{_escape(beat_str)}</span>'
                f'<span style="font-size:10px; color:#555;">{ _escape(e.hand or "")} &middot; { _escape(e.event_id[:8])}</span>'
                f'</div>'
            )
        event_rows_parts.append(
            f'<div class="hand-row"><div class="hand-label">{label_map[key]} — {len(evs)} events</div><div class="pill-row">{"".join(pills)}</div></div>'
        )
    if not in_span_events:
        event_rows_parts.append('<div class="muted">No events in selected span.</div>')
    event_rows = "".join(event_rows_parts)

    # per-chunk evidence lists (debug)
    per_chunk_lists: list[str] = []
    for ch in displayed_chunks:
        prim_ids = ch.primary_event_ids
        ctx_ids = ch.context_event_ids
        ev_by_id = {e.event_id: e for e in in_span_events}
        def _ev_desc(eid: str) -> str:
            ev = ev_by_id.get(eid)
            if ev is None:
                for ev2 in bundle.events:
                    if ev2.event_id == eid:
                        ev = ev2
                        break
            if ev is None:
                return f'{html.escape(eid)} (outside span)'
            pitch = ev.pitch_name or (str(ev.pitch_midi) if ev.pitch_midi is not None else "rest")
            meas = str(ev.measure_number or ev.measure_index or "?")
            beat = str(ev.beat) if ev.beat is not None else "?"
            return f'{html.escape(pitch)} m.{html.escape(meas)} b:{html.escape(beat)} onset {html.escape(str(ev.onset))} [{html.escape(eid[:12])}]'
        prim_list = "<br>".join(f"• {_ev_desc(eid)}" for eid in prim_ids) if prim_ids else "<span class='muted'>— none —</span>"
        ctx_list = "<br>".join(f"• {_ev_desc(eid)}" for eid in ctx_ids) if ctx_ids else "<span class='muted'>— none —</span>"
        per_chunk_lists.append(
            f'<div class="card" style="margin-bottom:12px;">'
            f'<div style="font-weight:600;">{html.escape(ch.chunk_id)} — {html.escape(ch.label)} ({html.escape(ch.kind)}, {html.escape(ch.hand or "both")})</div>'
            f'<div class="muted" style="font-size:12px;">m. {html.escape(",".join(ch.measure_numbers) or "?")} &middot; onset {html.escape(str(ch.start_onset))}→{html.escape(str(ch.end_onset))}</div>'
            f'<div style="margin-top:8px; display:grid; grid-template-columns:1fr 1fr; gap:12px; font-size:13px;">'
            f'<div><strong>Primary ({len(prim_ids)}):</strong><br>{prim_list}</div>'
            f'<div><strong>Context ({len(ctx_ids)}):</strong><br>{ctx_list}</div>'
            f'</div>'
            f'</div>'
        )
    if not per_chunk_lists:
        per_chunk_lists.append('<div class="muted">No chunks — no per-chunk lists.</div>')
    per_chunk_event_lists = "".join(per_chunk_lists)

    # musical objects in span (debug)
    a_val, b_val = a, b
    objs = list(getattr(bundle, "musical_objects", ()) or ())
    onset_start = None; onset_end = None
    if in_span_events:
        onset_start = min(e.onset for e in in_span_events)
        onset_end = max(e.end for e in in_span_events)
    in_span_objects = []
    for o in objs:
        if _span_intersects_object(o, a_val, b_val) or _in_onset_window(o, onset_start, onset_end):
            in_span_objects.append(o)
    if in_span_objects:
        obj_rows = []
        for o in sorted(in_span_objects, key=lambda x: (x.start_onset, x.object_id)):
            meas = ",".join(o.measure_numbers) if o.measure_numbers else f"{o.measure_start or '?'}"
            obj_rows.append(
                f'<tr><td>{html.escape(o.object_id)}<br><span class="muted">{html.escape(o.label)}</span></td>'
                f'<td>{html.escape(o.hand or "both")}</td>'
                f'<td>m. {html.escape(meas)} &middot; {html.escape(str(o.start_onset))}→{html.escape(str(o.end_onset))}</td>'
                f'<td>{len(o.evidence_event_ids)} events &middot; conf {o.confidence:.2f} &middot; caveats: {html.escape(",".join(o.caveats) or "—")}</td></tr>'
            )
        musical_objects_html = (
            f'<p class="muted">{len(in_span_objects)} musical object(s) in span.</p>'
            f'<table><thead><tr><th>Object</th><th>Hand</th><th>Span</th><th>Evidence</th></tr></thead><tbody>{"".join(obj_rows)}</tbody></table>'
        )
    else:
        musical_objects_html = '<p class="muted">No musical objects in span. Debug event grid above shows raw notes.</p>'

    # snippet gallery (debug)
    snippet_gallery_parts = []
    for ch in displayed_chunks:
        snip = (chunk_snippet_artifacts or {}).get(ch.chunk_id, {})
        primary_xml = snip.get("primary_musicxml")
        primary_png = snip.get("primary_render")
        pc_xml = snip.get("primary_context_musicxml")
        pc_png = snip.get("primary_context_render")
        full_xml = snip.get("full_passage_musicxml")
        full_png = snip.get("full_passage_render")
        if not any([primary_xml, pc_xml, full_xml]):
            continue
        card = f'<div class="card" style="margin-bottom:12px;"><div style="font-weight:600;">{html.escape(ch.chunk_id)} — {html.escape(ch.label)}</div>'
        if primary_xml:
            card += f'<div style="margin-top:8px;"><strong>Primary:</strong> <a href="{html.escape(primary_xml)}">MusicXML</a>'
            if primary_png:
                card += f'<div style="margin-top:6px;"><img src="{html.escape(primary_png)}" alt="Primary {html.escape(ch.chunk_id)}" style="max-width:100%; border:1px solid #ddd; border-radius:4px;" loading="lazy"></div>'
            card += '</div>'
        if pc_xml:
            card += f'<div style="margin-top:8px;"><strong>Primary+context:</strong> <a href="{html.escape(pc_xml)}">MusicXML</a>'
            if pc_png:
                card += f'<div style="margin-top:6px;"><img src="{html.escape(pc_png)}" alt="Primary+context {html.escape(ch.chunk_id)}" style="max-width:100%; border:1px solid #ddd; border-radius:4px;" loading="lazy"></div>'
            card += '</div>'
        if full_xml:
            card += f'<div style="margin-top:8px;"><strong>Full passage:</strong> <a href="{html.escape(full_xml)}">MusicXML</a>'
            if full_png:
                card += f'<div style="margin-top:6px;"><img src="{html.escape(full_png)}" alt="Full {html.escape(ch.chunk_id)}" style="max-width:100%; border:1px solid #ddd; border-radius:4px;" loading="lazy"></div>'
            card += '</div>'
        card += '</div>'
        snippet_gallery_parts.append(card)
    if snippet_gallery_parts:
        snippet_gallery_html = "".join(snippet_gallery_parts)
    else:
        snippet_gallery_html = '<div class="muted">No snippet artifacts for in-span chunks.</div>'

    # select options for debug dropdown
    select_options_parts = []
    for ch in displayed_chunks:
        cid = ch.chunk_id
        select_options_parts.append(f'    <option value="{_escape(cid)}">{_escape(cid)} — {_escape(ch.label)} ({_escape(ch.kind)}, {_escape(ch.hand or "both")})</option>')
    select_options = "\n".join(select_options_parts)

    # first chunk: prefer first featured if exists
    if featured:
        first_id_effective = featured[0].chunk_id
    else:
        first_id_effective = first_chunk_id

    # selected detail initial html (server-rendered)
    if featured and first_id_effective and any(c.chunk_id == first_id_effective for c in featured):
        _first_ch = next((c for c in featured if c.chunk_id == first_id_effective), featured[0])
    elif displayed_chunks and first_id_effective and any(c.chunk_id == first_id_effective for c in displayed_chunks):
        _first_ch = next((c for c in displayed_chunks if c.chunk_id == first_id_effective), displayed_chunks[0])
    elif featured:
        _first_ch = featured[0]
    elif displayed_chunks:
        _first_ch = displayed_chunks[0]
    else:
        _first_ch = None
    if _first_ch is not None:
        _cid = _first_ch.chunk_id
        why_line = _chunk_why_line(_first_ch)
        _traits_html = "".join(f'<span class="trait-badge">{html.escape(t)}</span>' for t in _first_ch.traits) or '<span class="muted">—</span>'
        _afford_html = "".join(f'<span class="trait-badge afford-badge">{html.escape(a)}</span>' for a in _first_ch.practice_affordances) or '<span class="muted">—</span>'
        _caveat_html = "".join(f'<span class="trait-badge caveat-badge">{html.escape(c)}</span>' for c in _first_ch.caveats) or '<span class="muted">—</span>'
        _parent_html = f'<a onclick="selectChunk(\'{html.escape(_first_ch.parent_chunk_id)}\')">{html.escape(_first_ch.parent_chunk_id)}</a>' if _first_ch.parent_chunk_id else '<span class="muted">— none (top-level)</span>'
        _children_html = ', '.join(f'<a onclick="selectChunk(\'{html.escape(cid)}\')">{html.escape(cid)}</a>' for cid in _first_ch.child_chunk_ids) if _first_ch.child_chunk_ids else '<span class="muted">— none</span>'
        selected_detail_html = (
            f'<div style="font-weight:700; font-size:15px;">{html.escape(_first_ch.label)} <span class="badge badge-kind">{html.escape(_first_ch.kind)}</span> <span class="badge">{html.escape(_first_ch.hand or "both")}</span></div>'
            f'<div class="muted" style="font-size:12px; margin-top:2px;">{html.escape(_cid)} &middot; m. {html.escape(",".join(_first_ch.measure_numbers) or "?")} &middot; onset {html.escape(str(_first_ch.start_onset))} → {html.escape(str(_first_ch.end_onset))}</div>'
            f'<div style="margin-top:8px; font-size:13px; background:#f9fafb; border:1px solid #e5e7eb; border-radius:8px; padding:8px 10px;"><strong>Why:</strong> {html.escape(why_line)}</div>'
            f'<div style="margin-top:8px;"><strong>Practice:</strong> {_afford_html}</div>'
            f'<div class="subdued" style="margin-top:6px;"><strong>Confidence:</strong> {_first_ch.confidence:.2f} &middot; <strong>Caveats:</strong> {_caveat_html}</div>'
            f'<div style="margin-top:8px;"><strong>Parent:</strong> {_parent_html} &middot; <strong>Children:</strong> {_children_html}</div>'
            f'<div style="margin-top:6px;"><strong>Traits:</strong> {_traits_html}</div>'
        )
    else:
        selected_detail_html = '<div class="muted">No chunk selected — click a card or map entry to inspect.</div>'

    # chunk details json for JS
    chunk_details_map = {}
    for ch in in_span_chunks:
        cid = ch.chunk_id
        snip = (chunk_snippet_artifacts or {}).get(cid, {})
        parent_label = ""
        if ch.parent_chunk_id:
            for pch in in_span_chunks:
                if pch.chunk_id == ch.parent_chunk_id:
                    parent_label = pch.label
                    break
        chunk_details_map[cid] = {
            "label": ch.label,
            "kind": ch.kind,
            "hand": ch.hand,
            "measures": list(ch.measure_numbers),
            "onset_start": str(ch.start_onset),
            "onset_end": str(ch.end_onset),
            "why": _chunk_why_line(ch),
            "traits": list(ch.traits),
            "affordances": list(ch.practice_affordances),
            "confidence": float(ch.confidence),
            "caveats": list(ch.caveats),
            "parent": ch.parent_chunk_id,
            "parent_label": parent_label,
            "children": list(ch.child_chunk_ids),
            "primary": list(ch.primary_event_ids),
            "context": list(ch.context_event_ids),
            "snippet_primary": snip.get("primary_musicxml"),
            "snippet_primary_png": snip.get("primary_render"),
            "snippet_primary_context": snip.get("primary_context_musicxml"),
            "snippet_primary_context_png": snip.get("primary_context_render"),
            "raw": ch.to_dict(),
        }
    chunk_details_json = json.dumps(chunk_details_map, ensure_ascii=False)
    first_json = json.dumps(first_id_effective) if first_id_effective else "null"

    html_out = HTML_TEMPLATE.format(
        span_label=html.escape(span_label),
        source_label_esc=html.escape(source_label),
        source_path_esc=html.escape(str(source)),
        flagged_esc=html.escape(flagged_str),
        onset_bounds_esc=html.escape(onset_bounds),
        ev_count=len(bundle.events),
        tok_count=len(bundle.derived_tokens),
        gest_count=len(bundle.gestures),
        obj_count=len(getattr(bundle, "musical_objects", ()) or ()),
        comp_count=len(getattr(bundle, "object_components", ()) or ()),
        chunk_count_all=total_chunks,
        in_span_ev_count=len(in_span_events),
        in_span_chunk_count=len(in_span_chunks),
        featured_count=len(featured),
        total_hidden=total_hidden,
        diagnostics_summary=diagnostics_summary,
        diagnostics_banner=diagnostics_banner,
        no_chunks_banner=no_chunks_banner,
        score_excerpt_html=score_excerpt_html,
        chunk_map_html=chunk_map_html,
        selected_detail_html=selected_detail_html,
        featured_cards_html=featured_cards_html,
        show_all_toggle_html=show_all_toggle_html,
        chunk_rows="".join(chunk_rows_parts),
        select_options=select_options,
        event_rows="".join(event_rows_parts),
        per_chunk_event_lists="".join(per_chunk_lists),
        snippet_gallery_html=snippet_gallery_html,
        musical_objects_html=musical_objects_html,
        chunks_json_preview=html.escape(chunks_json_preview[:3000]),
        chunk_map_json=chunk_map_json,
        chunk_details_json=chunk_details_json,
        first_chunk_json=first_json,
    )
    return html_out



# ---------------------------------------------------------------------------
# Reusable review rendering (analysis vs presentation separation)
# ---------------------------------------------------------------------------

def render_review(
    bundle,
    *,
    source: Path | str,
    source_label: str | None,
    measures: str,
    output_dir: Path | str,
    flagged: str | None = None,
    max_chunks: int | None = None,
    include_context: bool = False,
    analysis_scope: str = "whole_score_excerpt",
    measure_numbers: tuple[str, ...] | None = None,
    object_notation_inventory: dict | None = None,
) -> Path:
    """Render debug Markdown/HTML from an already-built SemanticBundle.

    Does not load a score or invoke semantic extraction. Accepts explicit
    measure bounds and preserves both measure indices (for coverage) and printed
    measure labels separately. ``analysis_scope`` is ``independent_window`` for
    windowed analysis or ``whole_score_excerpt`` for whole-score extraction
    filtered for presentation. For ``independent_window``, the bundle is treated
    as already selected and objects crossing boundaries may be truncated.
    A prebuilt ``object_notation_inventory`` embeds isolated SVGs beside the
    passage objects in Markdown without loading sources or engraving again.
    """
    src = Path(source)
    if not src.is_absolute():
        src = REPO_ROOT / src
    # source existence not required for rendering from window bundle if path is original source
    # but keep check if file exists for provenance; allow missing? Keep permissive.
    out_dir = Path(output_dir)
    if not out_dir.is_absolute():
        out_dir = REPO_ROOT / out_dir
    out_dir = out_dir.resolve()
    if not out_dir.is_relative_to(REPO_ROOT):
        raise ValueError("Review outputs must stay inside the Gradus repository (use artifacts/runs/).")
    out_dir.mkdir(parents=True, exist_ok=True)

    a, b = _parse_measures(measures)
    if a > b:
        a, b = b, a
    if flagged:
        flagged_measures = tuple(s.strip() for s in flagged.split(",") if s.strip())
    else:
        flagged_measures = tuple(str(x) for x in range(a, b + 1))
    label = source_label or str(Path(source).name)
    # Determine whether this is a window bundle already selected.
    is_window = analysis_scope == "independent_window"
    # onset bounds for span (for filtering / overview). For window bundles,
    # consider all events as in-span and derive bounds from bundle directly.
    if is_window:
        if bundle.events:
            onset_start = min(e.onset for e in bundle.events)
            onset_end = max(e.end for e in bundle.events)
        else:
            onset_start, onset_end = None, None
        in_span_events = sorted(bundle.events, key=lambda e: (e.onset, e.pitch_midi or -1, e.staff or 99))
        # For window bundles, all chunks/passages/units are already window-local.
        in_span_chunks_all = sorted(list(getattr(bundle, "practice_chunks", ()) or ()), key=lambda c: (c.start_onset, c.kind, c.hand or ""))
        in_span_passages_all = sorted(list(getattr(bundle, "musical_passages", ()) or ()), key=lambda p: (p.start_onset, p.passage_id))
        in_span_units_all = sorted(list(getattr(bundle, "practice_units", ()) or ()), key=lambda u: (u.start_onset, u.unit_id))
    else:
        onset_start, onset_end = _onset_bounds_for_span(bundle, a, b)
        in_span_events = [e for e in bundle.events if _event_in_span(e, a, b, onset_start, onset_end)]
        in_span_events = sorted(in_span_events, key=lambda e: (e.onset, e.pitch_midi or -1, e.staff or 99))
        in_span_chunks_all = [c for c in (getattr(bundle, "practice_chunks", ()) or ()) if _span_intersects_object(c, a, b) or _in_onset_window(c, onset_start, onset_end)]
        in_span_chunks_all = sorted(in_span_chunks_all, key=lambda c: (c.start_onset, c.kind, c.hand or ""))
        in_span_passages_all = [p for p in (getattr(bundle, "musical_passages", ()) or ()) if _span_intersects_object(p, a, b) or _in_onset_window(p, onset_start, onset_end)]
        in_span_passages_all = sorted(in_span_passages_all, key=lambda p: (p.start_onset, p.passage_id))
        in_span_units_all = [u for u in (getattr(bundle, "practice_units", ()) or ()) if _span_intersects_object(u, a, b) or _in_onset_window(u, onset_start, onset_end)]
        in_span_units_all = sorted(in_span_units_all, key=lambda u: (u.start_onset, u.unit_id))

    diagnostics = tuple(getattr(bundle, "diagnostics", ()) or ())

    # Build chunks.json payload (mirrors run() structure, with scope metadata)
    chunk_by_id = {c.chunk_id: c for c in in_span_chunks_all}
    practice_chunk_tree = {
        cid: {
            "label": ch.label,
            "kind": ch.kind,
            "hand": ch.hand,
            "child_chunk_ids": list(ch.child_chunk_ids),
            "parent_chunk_id": ch.parent_chunk_id,
            "primary_event_ids": list(ch.primary_event_ids),
            "context_event_ids": list(ch.context_event_ids),
            "traits": list(ch.traits),
            "practice_affordances": list(ch.practice_affordances),
            "measure_numbers": list(ch.measure_numbers),
            "start_onset": str(ch.start_onset),
            "end_onset": str(ch.end_onset),
            "confidence": float(ch.confidence),
            "caveats": list(ch.caveats),
        }
        for cid, ch in chunk_by_id.items()
    }
    top_level_ids = [cid for cid, ch in chunk_by_id.items() if not ch.parent_chunk_id or ch.parent_chunk_id not in chunk_by_id]
    chunks_payload: dict = {
        "selected_span": f"{a}-{b}" if a != b else str(a),
        "report_span": [a, b],
        "flagged_measures": list(flagged_measures),
        "source_score": label,
        "source_path": str(src),
        "analysis_scope": analysis_scope,
        "span_onset_bounds": [str(onset_start) if onset_start is not None else None, str(onset_end) if onset_end is not None else None],
        "bundle_counts": {
            "event_count": len(bundle.events),
            "derived_token_count": len(bundle.derived_tokens),
            "gesture_count": len(bundle.gestures),
            "musical_object_count": len(getattr(bundle, "musical_objects", ()) or ()),
            "object_component_count": len(getattr(bundle, "object_components", ()) or ()),
            "micro_moment_count": len(getattr(bundle, "micro_moments", ()) or ()),
            "practice_chunk_count": len(getattr(bundle, "practice_chunks", ()) or ()),
            "musical_passage_count": len(getattr(bundle, "musical_passages", ()) or ()),
            "practice_unit_count": len(getattr(bundle, "practice_units", ()) or ()),
            "in_span_event_count": len(in_span_events),
            "in_span_practice_chunk_count": len(in_span_chunks_all),
            "in_span_passage_count": len(in_span_passages_all),
            "in_span_practice_unit_count": len(in_span_units_all),
        },
        "diagnostics": list(diagnostics),
        "events": [e.to_dict() for e in in_span_events],
        "practice_chunks": [c.to_dict() for c in in_span_chunks_all],
        "practice_chunk_tree": practice_chunk_tree,
        "chunk_hierarchy": {
            "top_level_chunk_ids": top_level_ids,
            "child_map": {cid: list(ch.child_chunk_ids) for cid, ch in chunk_by_id.items()},
        },
        "musical_passages": [p.to_dict() for p in in_span_passages_all],
        "practice_units": [u.to_dict() for u in in_span_units_all],
        "passage_map": {p.passage_id: {"label": p.label, "hand": p.hand, "primary_event_ids": list(p.primary_event_ids), "context_event_ids": list(p.context_event_ids), "source_occurrence_ids": list(p.source_occurrence_ids), "source_object_ids": list(p.source_object_ids)} for p in in_span_passages_all},
        "unit_map": {u.unit_id: {"label": u.label, "hand": u.hand, "primary_event_ids": list(u.primary_event_ids), "context_event_ids": list(u.context_event_ids), "source_occurrence_ids": list(u.source_occurrence_ids)} for u in in_span_units_all},
        "events_in_span_ids": [e.event_id for e in in_span_events],
        "musical_objects_in_span": [
            o.to_dict() for o in (getattr(bundle, "musical_objects", ()) or ()) if (not is_window) and (_span_intersects_object(o, a, b) or _in_onset_window(o, onset_start, onset_end)) or (is_window)
        ],
        "analysis_scope_note": "independent_window: objects crossing window boundaries may be truncated or undetected; results not equivalent to whole-score extraction." if is_window else "whole_score_excerpt: whole-score extraction filtered for presentation.",
        "measure_numbers": list(measure_numbers) if measure_numbers is not None else None,
    }
    # For window scope, recompute musical_objects_in_span as all objects (already window-local)
    if is_window:
        chunks_payload["musical_objects_in_span"] = [o.to_dict() for o in (getattr(bundle, "musical_objects", ()) or ())]

    # Snippet generation
    events_by_id = {e.event_id: e for e in bundle.events}
    chunk_snippet_artifacts: dict[str, dict] = {}
    for ch in in_span_chunks_all:
        try:
            arts = write_chunk_snippets(ch, events_by_id, out_dir, in_span_events=in_span_events)
        except Exception as exc:
            arts = {
                "primary_musicxml": None,
                "primary_render": None,
                "primary_render_diagnostic": f"snippet generation failed: {exc}",
                "primary_context_musicxml": None,
                "primary_context_render": None,
                "full_passage_musicxml": None,
                "full_passage_render": None,
            }
        chunk_snippet_artifacts[ch.chunk_id] = arts
        if ch.chunk_id in practice_chunk_tree:
            practice_chunk_tree[ch.chunk_id]["snippet_artifacts"] = {
                "primary_musicxml": arts.get("primary_musicxml"),
                "primary_render": arts.get("primary_render"),
                "primary_context_musicxml": arts.get("primary_context_musicxml"),
                "primary_context_render": arts.get("primary_context_render"),
                "full_passage_musicxml": arts.get("full_passage_musicxml"),
                "full_passage_render": arts.get("full_passage_render"),
            }
            if arts.get("primary_render_diagnostic"):
                practice_chunk_tree[ch.chunk_id]["snippet_artifacts"]["primary_render_diagnostic"] = arts.get("primary_render_diagnostic")
            if arts.get("primary_context_render_diagnostic"):
                practice_chunk_tree[ch.chunk_id]["snippet_artifacts"]["primary_context_render_diagnostic"] = arts.get("primary_context_render_diagnostic")
            if arts.get("full_passage_render_diagnostic"):
                practice_chunk_tree[ch.chunk_id]["snippet_artifacts"]["full_passage_render_diagnostic"] = arts.get("full_passage_render_diagnostic")

    passage_snippet_artifacts: dict[str, dict] = {}
    for p in in_span_passages_all:
        try:
            pseudo = type("PseudoChunk", (), {
                "chunk_id": p.passage_id,
                "label": p.label,
                "primary_event_ids": p.primary_event_ids,
                "context_event_ids": p.context_event_ids,
                "kind": "passage",
                "hand": p.hand,
                "measure_numbers": (),
                "start_onset": p.start_onset,
                "end_onset": p.end_onset,
                "child_chunk_ids": (),
                "parent_chunk_id": None,
                "source_object_ids": p.source_object_ids,
                "source_feature_refs": (),
                "traits": (),
                "practice_affordances": (),
                "confidence": p.confidence,
                "caveats": p.caveats,
                "payload": {},
            })()
            arts = write_chunk_snippets(pseudo, events_by_id, out_dir, in_span_events=in_span_events)
        except Exception as exc:
            arts = {"primary_musicxml": None, "primary_render": None, "primary_render_diagnostic": f"passage snippet failed: {exc}"}
        passage_snippet_artifacts[p.passage_id] = arts
    unit_snippet_artifacts: dict[str, dict] = {}
    for u in in_span_units_all:
        try:
            pseudo_u = type("PseudoChunk", (), {
                "chunk_id": u.unit_id,
                "label": u.label,
                "primary_event_ids": u.primary_event_ids,
                "context_event_ids": u.context_event_ids,
                "kind": "practice_unit",
                "hand": u.hand,
                "measure_numbers": (),
                "start_onset": u.start_onset,
                "end_onset": u.end_onset,
                "child_chunk_ids": (),
                "parent_chunk_id": None,
                "source_object_ids": u.source_object_ids,
                "source_feature_refs": (),
                "traits": (),
                "practice_affordances": (),
                "confidence": u.confidence,
                "caveats": u.caveats,
                "payload": {},
            })()
            arts_u = write_chunk_snippets(pseudo_u, events_by_id, out_dir, in_span_events=in_span_events)
        except Exception as exc:
            arts_u = {"primary_musicxml": None, "primary_render": None, "primary_render_diagnostic": f"unit snippet failed: {exc}"}
        unit_snippet_artifacts[u.unit_id] = arts_u
    chunks_payload["passage_snippet_artifacts"] = passage_snippet_artifacts
    chunks_payload["unit_snippet_artifacts"] = unit_snippet_artifacts
    for p in in_span_passages_all:
        if p.passage_id in passage_snippet_artifacts:
            for d in chunks_payload["musical_passages"]:
                if d.get("passage_id") == p.passage_id:
                    d["snippet_artifacts"] = passage_snippet_artifacts[p.passage_id]
    for u in in_span_units_all:
        if u.unit_id in unit_snippet_artifacts:
            for d in chunks_payload["practice_units"]:
                if d.get("unit_id") == u.unit_id:
                    d["snippet_artifacts"] = unit_snippet_artifacts[u.unit_id]

    full_passage_snippet: dict | None = None
    if in_span_events:
        try:
            snippets_dir = out_dir / "snippets"
            snippets_dir.mkdir(parents=True, exist_ok=True)
            full_title = f"Full passage — measures {a}-{b}" if a != b else f"Full passage — measure {a}"
            single_full = _decide_single_staff(in_span_events)
            full_xml_str = events_to_musicxml_snippet(in_span_events, title=full_title, single_staff=single_full)
            full_fname = f"full_passage__m_{a}-{b}.musicxml" if a != b else f"full_passage__m_{a}.musicxml"
            full_fname = _sanitize_filename(full_fname)
            full_path = snippets_dir / full_fname
            full_path.write_text(full_xml_str, encoding="utf-8")
            rel_full = f"snippets/{full_fname}"
            png_fname = full_fname.replace(".musicxml", ".png")
            png_path = snippets_dir / png_fname
            ok, diag = render_musicxml_to_png_or_svg(full_path, png_path)
            rel_png = f"snippets/{png_fname}" if ok else None
            if not ok and png_path.exists():
                try:
                    png_path.unlink()
                except Exception:
                    pass
            full_passage_snippet = {
                "musicxml": rel_full,
                "render": rel_png,
                "render_diagnostic": diag if not ok else None,
            }
        except Exception as exc:
            full_passage_snippet = {"musicxml": None, "render": None, "render_diagnostic": str(exc)[:300]}

    chunks_payload["snippet_artifacts"] = chunk_snippet_artifacts
    if full_passage_snippet:
        chunks_payload["full_passage_snippet"] = full_passage_snippet
    for idx, pc_dict in enumerate(chunks_payload["practice_chunks"]):
        cid = pc_dict.get("chunk_id")
        if cid and cid in chunk_snippet_artifacts:
            arts = chunk_snippet_artifacts[cid]
            pc_dict["snippet_artifacts"] = {
                "primary_musicxml": arts.get("primary_musicxml"),
                "primary_render": arts.get("primary_render"),
                "primary_context_musicxml": arts.get("primary_context_musicxml"),
                "primary_context_render": arts.get("primary_context_render"),
                "full_passage_musicxml": arts.get("full_passage_musicxml"),
                "full_passage_render": arts.get("full_passage_render"),
            }
            if arts.get("primary_render_diagnostic"):
                pc_dict["snippet_artifacts"]["primary_render_diagnostic"] = arts.get("primary_render_diagnostic")
            if arts.get("primary_context_render_diagnostic"):
                pc_dict["snippet_artifacts"]["primary_context_render_diagnostic"] = arts.get("primary_context_render_diagnostic")
            if arts.get("full_passage_render_diagnostic"):
                pc_dict["snippet_artifacts"]["full_passage_render_diagnostic"] = arts.get("full_passage_render_diagnostic")

    chunks_path = out_dir / "chunks.json"
    chunks_path.write_text(json.dumps(chunks_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    chunk_map = {c.chunk_id: {"primary": list(c.primary_event_ids), "context": list(c.context_event_ids)} for c in in_span_chunks_all}
    chunk_map_json = json.dumps(chunk_map, ensure_ascii=False)
    first_id = in_span_chunks_all[0].chunk_id if in_span_chunks_all else None
    preview = json.dumps(chunks_payload, indent=2, ensure_ascii=False)
    # Compute in_span musical objects for chronological view
    _in_span_musical_objects = list(getattr(bundle, "musical_objects", ()) or ())
    if analysis_scope != "independent_window":
        # filter to span
        _in_span_musical_objects = [o for o in _in_span_musical_objects if _span_intersects_object(o, a, b) or _in_onset_window(o, onset_start, onset_end)]
    if in_span_passages_all or in_span_units_all or not in_span_chunks_all:
        html_str = _build_native_html(
            label, a, b, in_span_events, in_span_passages_all, in_span_units_all,
            passage_snippet_artifacts, unit_snippet_artifacts, full_passage_snippet, diagnostics,
            musical_objects=_in_span_musical_objects,
        )
    else:
        html_str = _build_html(
            source=src,
            source_label=label,
            a=a, b=b,
            flagged=flagged_measures,
            bundle=bundle,
            in_span_events=in_span_events,
            in_span_chunks=in_span_chunks_all,
            diagnostics=diagnostics,
            max_chunks=max_chunks,
            include_context=include_context,
            chunks_json_preview=preview,
            chunk_map_json=chunk_map_json,
            first_chunk_id=first_id,
            chunk_snippet_artifacts=chunk_snippet_artifacts,
            full_passage_snippet=full_passage_snippet,
        )
    if object_notation_inventory is not None:
        html_str = embed_object_notation_html(html_str, object_notation_inventory)
    (out_dir / "index.html").write_text(html_str, encoding="utf-8")

    # review.md generation (reuse logic from run)
    # To avoid duplicating 400 lines, we replicate the review.md block here by delegating to a helper
    # We will inline the same generation but with scope note
    # For brevity, we call the internal helper that builds review.md via same code path as run()
    # Instead of duplicating, we will generate review.md via the same logic as run() but using already computed in_span_*.
    # Build review lines similarly (copy from run()'s tail)
    # Pass through to helper to write file
    _write_review_md(
        out_dir=out_dir,
        bundle=bundle,
        label=label,
        src=src,
        a=a, b=b,
        flagged_measures=flagged_measures,
        onset_start=onset_start,
        onset_end=onset_end,
        in_span_events=in_span_events,
        in_span_chunks_all=in_span_chunks_all,
        in_span_passages_all=in_span_passages_all,
        in_span_units_all=in_span_units_all,
        diagnostics=diagnostics,
        chunk_snippet_artifacts=chunk_snippet_artifacts,
        full_passage_snippet=full_passage_snippet,
        analysis_scope=analysis_scope,
        measure_numbers=measure_numbers,
        object_notation_inventory=object_notation_inventory,
    )
    return out_dir


def embed_object_notation_html(document: str, inventory: dict) -> str:
    """Embed group and child previews in the overview, preserving collapsed details."""
    import re
    items = {item['occurrence_id']: item for item in inventory.get('objects', [])}
    boundary = '<details><summary>Passage relationships and individual detections</summary>'
    primary, separator, remainder = document.partition(boundary)
    def preview(match):
        identity = html.unescape(match.group(1))
        item = items.get(identity)
        if not item:
            return match.group(0)
        if not item.get('svg'):
            return match.group(0) + '<p>Score preview unavailable; inspect the notation manifest.</p>'
        return match.group(0) + (f'<figure><img src="{html.escape(item["svg"], quote=True)}" '
            'alt="Source-score context; selected constituent notes in red" style="max-width:100%">'
            '<figcaption>Constituent notes in red; intervening notes remain context.</figcaption></figure>')
    primary = re.sub(r'<button[^>]*data-native-id="([^"]+)"[^>]*>.*?</button>', preview, primary, flags=re.S)
    return primary + separator + remainder


def embed_object_notation_markdown(markdown: str, inventory: dict) -> str:
    """Place isolated notation beside passage objects, reusing existing artifacts.

    The inventory belongs to this exact bundle/review. No source loading,
    extraction or engraving occurs here. Secondary/debug lists remain compact.
    """
    objects = {item["occurrence_id"]: item for item in inventory.get("objects", [])}
    lines = []
    primary = True
    for line in markdown.splitlines():
        if line.startswith("## Flat chronological"):
            primary = False
        lines.append(line)
        if not primary or not line.lstrip().startswith("- "):
            continue
        item = next((item for oid, item in objects.items() if f"`{oid}`" in line), None)
        if item is None:
            continue
        indent = " " * (len(line) - len(line.lstrip()) + 4)
        lines.append("")
        if item.get("svg"):
            context_view = item.get("view_mode", "isolated") == "context"
            alt = "Score context — object notes in red" if context_view else "Isolated sheet music"
            if context_view:
                lines.extend((indent + "Object notes in red; surrounding score retained.", ""))
            lines.append(f"{indent}![{alt}]({item['svg']})")
        else:
            diagnostic = str(item.get("render_diag") or item.get("diagnostics") or item.get("status") or "not rendered")
            diagnostic = html.escape(diagnostic.replace("\n", " "))
            lines.append(f"{indent}Isolated notation unavailable: {diagnostic}")
        if item.get("validation"):
            audit_status = html.escape(str(item["validation"]["status"]))
            lines.extend(("", f"{indent}Source/export timing and voice audit: **{audit_status}**."))
        links = [f"[{label}]({item[key]})" for label, key in
                 (("MusicXML", "musicxml"), ("Evidence manifest", "manifest")) if item.get(key)]
        if links:
            lines.extend(("", indent + " · ".join(links)))
        lines.append("")
    return "\n".join(lines) + "\n"


def _write_review_md(
    *,
    out_dir: Path,
    bundle,
    label: str,
    src: Path,
    a: int,
    b: int,
    flagged_measures: tuple[str, ...],
    onset_start: Fraction | None,
    onset_end: Fraction | None,
    in_span_events: list,
    in_span_chunks_all: list,
    in_span_passages_all: list,
    in_span_units_all: list,
    diagnostics: tuple[str, ...],
    chunk_snippet_artifacts: dict,
    full_passage_snippet: dict | None,
    analysis_scope: str,
    measure_numbers: tuple[str, ...] | None,
    object_notation_inventory: dict | None = None,
) -> None:
    """Internal helper to write review.md with scope-aware header."""
    # This replicates the tail of run() that builds review_lines
    # To avoid code drift, we share the implementation via a small helper that is called by both run() and render_review()
    # Contents copied from run() tail (see that function for full logic); here we keep minimal scope-aware header and delegate to existing helpers
    # For maintainability we will build a compact review that still contains required sections
    featured_chunks, hidden_chunks = _select_high_signal_chunks(in_span_chunks_all, a, b)
    all_objects = list(getattr(bundle, "musical_objects", ()) or ())
    musical_objects_in_span_local = [o for o in all_objects if _span_intersects_object(o, a, b) or _in_onset_window(o, onset_start, onset_end)]
    # For window scope, treat all objects as local
    if analysis_scope == "independent_window":
        musical_objects_in_span_local = list(all_objects)
    local_musical_objects = [o for o in musical_objects_in_span_local if _is_local_musical_object(o, a, b)]
    if analysis_scope == "independent_window" and not local_musical_objects:
        local_musical_objects = musical_objects_in_span_local[:8]
    featured_source_ids = {sid for ch in featured_chunks for sid in (getattr(ch, "source_object_ids", ()) or ())}
    def _obj_rank(o):
        is_source = 0 if (o.object_id in featured_source_ids or o.label in featured_source_ids) else 1
        span_len = len(o.measure_numbers) if o.measure_numbers else 99
        return (is_source, -float(o.confidence), span_len, o.object_id)
    local_musical_objects = sorted(local_musical_objects, key=_obj_rank)
    supporting_objects = local_musical_objects[:8]
    if not supporting_objects and musical_objects_in_span_local:
        fallback_locals = [o for o in musical_objects_in_span_local if len(getattr(o, "measure_numbers", ()) or ()) <= 3]
        supporting_objects = sorted(fallback_locals, key=lambda o: -float(o.confidence))[:8]

    review_lines: list[str] = []
    scope_label = "independent_window" if analysis_scope == "independent_window" else "whole_score_excerpt"
    scope_note = "Analysis scope: independent_window — window extracted independently; objects crossing window boundaries may be truncated or undetected." if analysis_scope == "independent_window" else "Analysis scope: whole_score_excerpt — whole-score extraction filtered for presentation."
    # Show printed labels where they differ from indices
    printed = f" (printed labels {', '.join(measure_numbers)})" if measure_numbers and tuple(str(x) for x in measure_numbers) != tuple(str(x) for x in range(a, b+1)) else ""
    review_lines.append(f"# Score window: measures {a}–{b}{printed}")
    review_lines.append("")
    review_lines.append(f"Source: {label} (`{src}`)")
    review_lines.append(f"Span: {a}-{b}{printed}  Flagged: {', '.join(flagged_measures) if flagged_measures else '—'}  Boundaries: {_score_time_label(onset_start, bundle.events)} → {_score_time_label(onset_end, bundle.events)}")
    review_lines.append(scope_note)
    review_lines.append(f"Bundle: {len(bundle.events)} events, {len(bundle.derived_tokens)} tokens, {len(bundle.gestures)} gestures, {len(all_objects)} objects, {len(getattr(bundle,'practice_chunks',()) or ())} chunks (legacy), {len(getattr(bundle,'musical_passages',()) or ())} passages, {len(getattr(bundle,'practice_units',()) or ())} units")
    in_span_passages = [p for p in (getattr(bundle, "musical_passages", ()) or ()) if (analysis_scope == "independent_window") or _span_intersects_object(p, a, b) or _in_onset_window(p, onset_start, onset_end)]
    in_span_units = [u for u in (getattr(bundle, "practice_units", ()) or ()) if (analysis_scope == "independent_window") or _span_intersects_object(u, a, b) or _in_onset_window(u, onset_start, onset_end)]
    if analysis_scope == "independent_window":
        in_span_passages = in_span_passages_all
        in_span_units = in_span_units_all
    review_lines.append(f"In-span: {len(in_span_events)} events, {len(in_span_chunks_all)} chunks ({len(featured_chunks)} high-signal, {len(hidden_chunks)} background/fallback), {len(in_span_passages)} passages, {len(in_span_units)} units")
    review_lines.append(f"Generated via `render_review` ({analysis_scope}) · `index.html` for interactive view · `chunks.json` for machine payload")
    review_lines.append("")
    # Passage-centered primary view
    from collections import defaultdict as _dd2
    # Deduplicate objects
    dedup_objs2: dict[str, Any] = {}
    for o in (musical_objects_in_span_local if 'musical_objects_in_span_local' in locals() else []):
        dedup_objs2[getattr(o, "occurrence_id", getattr(o, "object_id", ""))] = o
    all_objs_for_passage = list(dedup_objs2.values())
    # Group objects for passage assignment (explicit occurrence references, overlap labeled as overlap)
    assigned_ids: set[str] = set()
    overview_lines, presentation_groups = _presentation_markdown(
        all_objs_for_passage, bundle.events, getattr(bundle, 'object_components', ()), in_span_passages)
    review_lines.extend(overview_lines)
    (out_dir / 'presentation_groups.json').write_text(json.dumps(
        {'version': 1, 'groups': [g.to_dict() for g in presentation_groups]}, indent=2), encoding='utf-8')
    review_lines.extend(['<details>', '<summary>Passage relationships and individual detections</summary>', ''])
    review_lines.append("## Musical passages — detail view")
    review_lines.append("")
    review_lines.append("_Each passage lists its objects chronologically, grouping simultaneous starts. Membership via explicit occurrence references; constituent overlap labeled as overlap, not asserted membership. Objects may span passage boundaries without duplication._")
    review_lines.append("")
    # Sort passages by start
    sorted_passages = sorted(in_span_passages, key=lambda p: (p.start_onset, p.passage_id))
    if sorted_passages:
        for passage in sorted_passages:
            loc = _record_time_range(passage, bundle.events)
            linked = set(getattr(passage, "source_occurrence_ids", ()) or ())
            passage_events = set(getattr(passage, "primary_event_ids", ()) or ())
            # collect linked + overlapping
            linked_objs = [o for o in all_objs_for_passage if _report_designation(o) == "musical_object" and getattr(o, "occurrence_id", "") in linked]
            overlap_objs = [o for o in all_objs_for_passage if _report_designation(o) == "musical_object" and getattr(o, "occurrence_id", "") not in linked and set(getattr(o, "constituent_event_ids", None) or getattr(o, "evidence_event_ids", ())) & passage_events]
            passage_objs = []
            seen = set()
            for o in linked_objs + overlap_objs:
                oid = getattr(o, "occurrence_id", "")
                if oid not in seen:
                    seen.add(oid)
                    passage_objs.append(o)
                    assigned_ids.add(oid)
            review_lines.append(f"### {passage.label} — {loc} (`{passage.passage_id}`)")
            review_lines.append(f"- Location: {loc} · confidence {float(passage.confidence):.2f} · linked {len(linked_objs)} · overlapping {len(overlap_objs)}")
            if not passage_objs:
                review_lines.append("- No musical objects linked or overlapping this passage in selected span.")
                review_lines.append("")
                continue
            # Group by onset within passage
            groups_pass: dict[Any, list] = _dd2(list)
            for o in passage_objs:
                groups_pass[getattr(o, "start_onset", None)].append(o)
            for lst in groups_pass.values():
                lst.sort(key=lambda x: (getattr(x, "hand", None) or "zzz", getattr(x, "object_id", ""), getattr(x, "occurrence_id", "")))
            ordered_pass_groups = sorted(groups_pass.items(), key=lambda kv: (kv[0] is None, kv[0] if kv[0] is not None else Fraction(9999)))
            for onset, objs in ordered_pass_groups:
                onset_label = _score_time_label(onset, bundle.events) if onset is not None else "measure/beat unavailable"
                if len(objs) > 1:
                    review_lines.append(f"- **{onset_label} · {len(objs)} simultaneous**")
                else:
                    review_lines.append(f"- **{onset_label}**")
                for o in objs:
                    oid = getattr(o, "occurrence_id", "")
                    is_linked = oid in linked
                    tag = "linked" if is_linked else "overlap"
                    label = getattr(o, "label", getattr(o, "object_id", ""))
                    hand = getattr(o, "hand", None) or "both"
                    loc_obj = _record_time_range(o, bundle.events)
                    extra = ""
                    if o.object_id in ("chord_landing", "leap_to_chord"):
                        dep = o.payload.get("departure_event_ids") or []
                        dest = o.payload.get("destination_event_ids") or []
                        subtype = o.payload.get("destination_subtype") or ("octave" if o.payload.get("destination_is_octave") else "other_chord")
                        dep_str = ", ".join(dep[:2]) if dep else "unresolved"
                        dest_str = ", ".join(dest[:3]) if dest else "unknown"
                        horiz = o.payload.get("horizontal_movement_semitones")
                        vert = o.payload.get("vertical_span_semitones") or o.payload.get("span_semitones")
                        extra = f" | Departure: {dep_str} | Destination: {dest_str} ({subtype}) H:{horiz} V:{vert}"
                    review_lines.append(f"  - **{label}** (`{o.object_id}`) · {hand} · {loc_obj} · {tag} · `{oid}` · conf {float(o.confidence):.2f}{extra}")
                    # evidence/uncertainty
                    prim = list(getattr(o, 'constituent_event_ids', None) or getattr(o, 'evidence_event_ids',()))[:2]
                    review_lines.append(f"    - Constituents: {', '.join(prim) if prim else '—'} · caveats: {', '.join(getattr(o,'caveats',()) or ['none'])}")
            review_lines.append("")
        # Unassigned objects
        unassigned = [o for o in all_objs_for_passage if _report_designation(o) == "musical_object" and getattr(o, "occurrence_id", "") not in assigned_ids]
        if unassigned:
            review_lines.append("### Unassigned musical objects")
            review_lines.append("_Objects not linked to or overlapping any passage in this span — still accessible here._")
            groups_un = _dd2(list)
            for o in sorted(unassigned, key=lambda o: (o.start_onset, o.occurrence_id)):
                groups_un[getattr(o, "start_onset", None)].append(o)
            for lst in groups_un.values():
                lst.sort(key=lambda x: (getattr(x, "hand", None) or "zzz", getattr(x, "object_id", "")))
            ordered_un = sorted(groups_un.items(), key=lambda kv: (kv[0] is None, kv[0] if kv[0] is not None else Fraction(9999)))
            for onset, objs in ordered_un:
                label = _score_time_label(onset, bundle.events) if onset is not None else "measure/beat unavailable"
                for o in objs:
                    review_lines.append(f"- **{o.label}** (`{o.object_id}`) · { _record_time_range(o, bundle.events)} · `{o.occurrence_id}`")
            review_lines.append("")
    else:
        review_lines.append("_No musical passages in this span._")
        review_lines.append("")
        # Still show unassigned as all objects
        unassigned_all = [o for o in all_objs_for_passage if _report_designation(o) == "musical_object"]
        if unassigned_all:
            review_lines.append("### Unassigned (all) musical objects")
            for o in sorted(unassigned_all, key=lambda o: (o.start_onset, o.occurrence_id)):
                review_lines.append(f"- {o.label} `{o.occurrence_id}`")
            review_lines.append("")

    review_lines.extend(['</details>', '', '<details>', '<summary>Flat chronological object list — secondary</summary>', ''])
    review_lines.append("## Flat chronological object list — secondary")
    review_lines.append("_Complete object list chronologically, grouping simultaneous starts; independent of passage grouping._")
    review_lines.append("")
    # Rebuild flat chronological for secondary (same as before but now secondary)
    chrono_objs2 = list(dedup_objs2.values())
    try:
        from gradus.score_understanding.local_inspection import BROAD_FAMILIES as _BROAD2
    except Exception:
        _BROAD2 = set()
    def _w2(o):
        nums = getattr(o, "measure_numbers", ()) or ()
        ints = []
        for m in nums:
            try: ints.append(int(str(m)))
            except Exception: continue
        if ints: return max(ints)-min(ints)+1
        ms = getattr(o, "measure_start", None); me = getattr(o, "measure_end", None)
        if ms is not None and me is not None:
            try: return int(me)-int(ms)+1
            except Exception: return 1
        return 1
    flat_main = [o for o in chrono_objs2 if _report_designation(o) == "musical_object"]
    flat_groups: dict[Any, list] = _dd2(list)
    for o in flat_main:
        flat_groups[getattr(o, "start_onset", None)].append(o)
    for lst in flat_groups.values():
        lst.sort(key=lambda x: (getattr(x, "hand", None) or "zzz", getattr(x, "object_id", "")))
    ordered_flat = sorted(flat_groups.items(), key=lambda kv: (kv[0] is None, kv[0] if kv[0] is not None else Fraction(9999)))
    for onset, objs in ordered_flat:
        onset_s = _score_time_label(onset, bundle.events) if onset is not None else "measure/beat unavailable"
        review_lines.append(f"- **{onset_s} · {len(objs)} object(s)**")
        for o in objs:
            review_lines.append(f"  - {o.label} (`{o.object_id}`) · { _record_time_range(o, bundle.events)}")
    review_lines.append("")
    review_lines.append("## Passages & units overview (secondary summary)")
    if not featured_chunks and in_span_passages:
        review_lines.append(f"- Passages in span: {len(in_span_passages)} — e.g., {', '.join(p.label for p in in_span_passages[:3])}")
        review_lines.append(f"- Units in span: {len(in_span_units)} — small overlapping selections")
        bridging = [u for u in in_span_units if len(getattr(u, 'source_occurrence_ids', [])) >= 2]
        if bridging:
            review_lines.append(f"- Bridging units: {len(bridging)} units span ≥2 occurrences")
        summary_bullets = []
    else:
        summary_bullets = _generate_passage_summary_lines(featured_chunks, local_musical_objects, a, b)
    for bullet in summary_bullets:
        review_lines.append(bullet)
    if full_passage_snippet and full_passage_snippet.get("musicxml"):
        review_lines.append("")
        review_lines.append(f"Full-passage notation: `{full_passage_snippet.get('musicxml')}`" + (f" · render `{full_passage_snippet.get('render')}`" if full_passage_snippet.get('render') else ""))
    review_lines.append("")
    review_lines.append("## Analytical findings")
    for designation, heading in (("object_attribute", "Object attributes"), ("musical_relationship", "Musical relationships"), ("unsupported_physical", "Unsupported physical interpretations (legacy)")):
        findings = sorted((o for o in all_objs_for_passage if _report_designation(o) == designation), key=lambda o: (o.start_onset, o.occurrence_id))
        if findings:
            review_lines.append(f"### {heading}")
            for finding in findings:
                review_lines.append(f"- **{finding.label}** — {_record_time_range(finding, bundle.events)}; linked occurrences: {', '.join(finding.related_occurrence_ids) or 'unresolved association'}; `{finding.occurrence_id}`")
    review_lines.append("")
    review_lines.append("## Musical passages (secondary, collapsed in HTML)")
    for passage in in_span_passages:
        review_lines.append(f"- **{passage.label}** `{passage.passage_id}` — {_record_time_range(passage, bundle.events)}; {len(passage.primary_event_ids)} primary events; units: {', '.join(passage.practice_unit_ids) or 'none'}")
    review_lines.append("")
    review_lines.append("## Practice units (secondary, collapsed in HTML)")
    for unit in in_span_units:
        review_lines.append(f"- **{unit.label}** `{unit.unit_id}` — {unit.kind}; boundary: {unit.boundary_reason or 'size policy'}; events: {', '.join(unit.primary_event_ids)}; occurrences: {', '.join(unit.source_occurrence_ids) or 'none'}; caveats: {', '.join(unit.caveats) or 'none'}")
    review_lines.append("")
    review_lines.append("## High-Signal Practice Chunks")
    if not featured_chunks:
        review_lines.append("")
        review_lines.append("No high-signal local chunks in this span — see Debug Appendix for fallback/background.")
    else:
        for ch in featured_chunks:
            why = _chunk_why_line(ch)
            src_ids = ", ".join(ch.source_object_ids) if getattr(ch, "source_object_ids", None) else "—"
            caveats = ", ".join(ch.caveats) if ch.caveats else "—"
            meas = "/".join(ch.measure_numbers) if ch.measure_numbers else "?"
            traits = ", ".join(ch.traits) if ch.traits else "—"
            afford = ", ".join(ch.practice_affordances) if ch.practice_affordances else "—"
            payload = ch.payload or {}
            payload_bits = []
            if payload.get("interval_pattern"):
                payload_bits.append(f"interval_pattern={payload['interval_pattern']}")
            if payload.get("direction"):
                payload_bits.append(f"direction={payload['direction']}")
            if payload.get("grouped_kinds"):
                payload_bits.append(f"grouped_kinds={payload['grouped_kinds']}")
            payload_str = (" · " + ", ".join(payload_bits)) if payload_bits else ""
            review_lines.append("")
            review_lines.append(f"### {ch.label} — `{ch.chunk_id}`")
            review_lines.append(f"- Kind/hand: `{ch.kind}` / `{ch.hand or 'both'}` · Measures: m.{meas} · Onset: {ch.start_onset} → {ch.end_onset}")
            review_lines.append(f"- Why: {why}{payload_str}")
            review_lines.append(f"- Traits: {traits}")
            review_lines.append(f"- Practice: {afford}")
            review_lines.append(f"- Confidence: {ch.confidence:.2f} · Caveats: {caveats} · Source objects: {src_ids}")
            review_lines.append(f"- Evidence: {len(ch.primary_event_ids)} primary, {len(ch.context_event_ids)} context · Parent: {ch.parent_chunk_id or '—'} · Children: {', '.join(ch.child_chunk_ids) or '—'}")
            arts = chunk_snippet_artifacts.get(ch.chunk_id, {})
            if arts.get("primary_musicxml"):
                review_lines.append(f"- Snippet: primary `{arts.get('primary_musicxml')}`" + (f" · render `{arts.get('primary_render')}`" if arts.get("primary_render") else ""))
            if arts.get("primary_context_musicxml"):
                review_lines.append(f"  - primary+context `{arts.get('primary_context_musicxml')}`")
    review_lines.append("")
    review_lines.append("## Native Musical Passages & Practice Units")
    if in_span_passages:
        review_lines.append(f"- Passages in span: {len(in_span_passages)}")
        for p in sorted(in_span_passages, key=lambda x: x.start_onset)[:6]:
            occ = ", ".join(p.source_occurrence_ids[:2]) if p.source_occurrence_ids else "—"
            review_lines.append(f"  - `{p.passage_id}` — {p.label} / {p.hand or 'both'} · {len(p.primary_event_ids)} primary, {len(p.context_event_ids)} context · occurrences: {occ} · caveats: {', '.join(p.caveats) or '—'}")
        if len(in_span_passages) > 6:
            review_lines.append(f"  - … +{len(in_span_passages)-6} more passages")
    else:
        review_lines.append("- No passages in span.")
    if in_span_units:
        review_lines.append(f"- Units in span: {len(in_span_units)} (small overlapping selections)")
        for u in sorted(in_span_units, key=lambda x: x.start_onset)[:6]:
            occ = ", ".join(u.source_occurrence_ids[:2]) if u.source_occurrence_ids else "—"
            review_lines.append(f"  - `{u.unit_id}` — {u.label} / {u.hand or 'both'} · {len(u.primary_event_ids)} primary · occurrences: {occ} · caveats: {', '.join(u.caveats) or '—'} · span {u.start_onset}→{u.end_onset}")
        if len(in_span_units) > 6:
            review_lines.append(f"  - … +{len(in_span_units)-6} more units")
        bridging = [u for u in in_span_units if len(getattr(u, 'source_occurrence_ids', [])) >= 2]
        if bridging:
            review_lines.append(f"  - Bridging example: `{bridging[0].unit_id}` spans {len(bridging[0].source_occurrence_ids)} occurrences")
    else:
        review_lines.append("- No units in span.")
    review_lines.append("")
    review_lines.append("## Supporting Musical Objects")
    if not supporting_objects:
        review_lines.append("")
        review_lines.append("No local musical objects that tightly match this span (objects are whole-piece or none). See Debug Appendix for full `musical_objects_in_span` count.")
        review_lines.append(f"  (musical_objects_in_span: {len(musical_objects_in_span_local)} total; local filtered: {len(local_musical_objects)})")
    else:
        review_lines.append("")
        review_lines.append(f"Local objects tightly overlapping m.{a}-{b} (top {len(supporting_objects)} of {len(musical_objects_in_span_local)} in-span):")
        review_lines.append("")
        review_lines.append("| Object | Label | Hand | Measures | Conf | Payload summary |")
        review_lines.append("|---|---|---|---|---|---|")
        for o in supporting_objects:
            meas = "/".join(o.measure_numbers) if o.measure_numbers else "?"
            hand = o.hand or "both"
            payload_sum = _compact_payload_summary(o)
            caveats_s = ",".join(o.caveats) if o.caveats else "—"
            object_label = o.label
            if len(object_label) > 40:
                object_label = object_label[:37] + "…"
            review_lines.append(f"| `{o.object_id}` | {object_label} | {hand} | m.{meas} | {o.confidence:.2f} | {payload_sum} (caveats: {caveats_s}) |")
    # Add chunk hierarchy etc. – reuse existing helper tails for brevity (background, diagnostics, snippets, raw events)
    review_lines.append("")
    review_lines.append("## Debug Appendix")
    review_lines.append("")
    review_lines.append("Background/fallback chunks, diagnostics, snippet inventory, and raw events are here to keep the main narrative readable.")
    review_lines.append("")
    review_lines.append("### Background / Fallback Chunks")
    if not hidden_chunks:
        review_lines.append("")
        review_lines.append("None — all in-span chunks are high-signal.")
    else:
        review_lines.append("")
        review_lines.append(f"{len(hidden_chunks)} hidden background chunk(s) (whole-piece `hand_stream` / `passage` or fallback):")
        for ch in sorted(hidden_chunks, key=lambda c: (c.kind, c.start_onset)):
            meas = "/".join(ch.measure_numbers[:6]) if ch.measure_numbers else "?"
            if len(ch.measure_numbers) > 6:
                meas += f"… ({len(ch.measure_numbers)} measures total)"
            review_lines.append(f"- `{ch.chunk_id}` ({ch.kind}, {ch.hand or 'both'}) — m.{meas} — traits: {', '.join(ch.traits) or '—'} — conf {ch.confidence:.2f} — caveats: {', '.join(ch.caveats) or '—'}")
    review_lines.append("")
    review_lines.append("### Diagnostics")
    if diagnostics:
        for d in diagnostics:
            review_lines.append(f"- {d}")
    else:
        review_lines.append("")
        review_lines.append("— none —")
    review_lines.append("")
    review_lines.append("### Snippet Inventory")
    if in_span_chunks_all:
        for ch in in_span_chunks_all:
            arts = chunk_snippet_artifacts.get(ch.chunk_id, {})
            prim = arts.get("primary_musicxml") or "—"
            prim_r = arts.get("primary_render") or (f"render diag: {arts.get('primary_render_diagnostic')}" if arts.get("primary_render_diagnostic") else "—")
            ctx = arts.get("primary_context_musicxml") or "—"
            full = arts.get("full_passage_musicxml") or "—"
            review_lines.append(f"- `{ch.chunk_id}`: primary `{prim}` (render `{prim_r}`) ; primary+context `{ctx}` ; full `{full}`")
    else:
        review_lines.append("")
        review_lines.append("No snippets (no chunks).")
    if full_passage_snippet and full_passage_snippet.get("musicxml"):
        review_lines.append(f"- Full passage: `{full_passage_snippet.get('musicxml')}`" + (f" render `{full_passage_snippet.get('render')}`" if full_passage_snippet.get('render') else f" diag {full_passage_snippet.get('render_diagnostic') or '—'}"))
    review_lines.append("")
    review_lines.append("### Raw Events (in-span, truncated)")
    if in_span_events:
        review_lines.append("")
        review_lines.append(f"{len(in_span_events)} ScoreEvents in m.{a}-{b}:")
        for e in in_span_events[:50]:
            pitch = e.pitch_name or (str(e.pitch_midi) if e.pitch_midi is not None else "rest")
            review_lines.append(f"- {pitch} m.{e.measure_number} beat {e.beat} onset {e.onset} hand {e.hand or '?'} `{e.event_id}`")
        if len(in_span_events) > 50:
            review_lines.append(f"  (+{len(in_span_events)-50} more — see `chunks.json` `events` and `index.html` debug grid)")
    else:
        review_lines.append("")
        review_lines.append("No events in span.")
    review_lines.append("")
    review_lines.append("### Payload Pointers")
    review_lines.append("")
    review_lines.append("- Machine payload: `chunks.json` (events, practice_chunks, musical_objects_in_span, snippet_artifacts, full_passage_snippet)")
    review_lines.append("- Interactive view: `index.html`")
    # For window scope add truncation note already via scope line; also ensure report mentions truncation
    review_lines.extend(['', '</details>'])
    markdown = "\n".join(review_lines)
    if object_notation_inventory is not None:
        markdown = embed_object_notation_markdown(markdown, object_notation_inventory)
    (out_dir / "review.md").write_text(markdown, encoding="utf-8")


# ---------------------------------------------------------------------------
# Main run
# ---------------------------------------------------------------------------

def run(
    source: str | Path,
    measures: str,
    output_dir: str | Path,
    flagged: str | None = None,
    source_label: str | None = None,
    max_chunks: int | None = None,
    include_context: bool = False,
) -> Path:
    src = Path(source)
    if not src.is_absolute():
        src = REPO_ROOT / src
    if not src.exists():
        raise FileNotFoundError(f"source not found: {src}")
    # Normalize and extract whole score
    doc = load_musicxml_document(src)
    score = build_score_ir(doc)
    bundle = build_semantic_bundle(score)
    # Delegate to reusable renderer (whole-score extraction filtered for presentation)
    label = source_label or str(src.name)
    return render_review(
        bundle,
        source=src,
        source_label=label,
        measures=measures,
        output_dir=output_dir,
        flagged=flagged,
        max_chunks=max_chunks,
        include_context=include_context,
        analysis_scope="whole_score_excerpt",
    )


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generate Practice Chunk review artifact")
    p.add_argument("source", nargs="?", default=None, help="Path to MusicXML/MXL (positional)")
    p.add_argument("--source", dest="source_opt", default=None, help="Path to MusicXML/MXL (flag alias for brief)")
    p.add_argument("--measures", default=None, help="Measure span A-B (e.g., 27-28 or 5)")
    p.add_argument("--output-dir", default=None, help="Output directory for artifact (index.html, chunks.json, review.md)")
    p.add_argument("--flagged", default=None, help="Flagged measures comma-separated (e.g., 27,28) — defaults to report span")
    p.add_argument("--source-label", default=None, help="Source score label for report")
    p.add_argument("--max-chunks", type=int, default=None, help="Max chunks to display in HTML/table (default all)")
    p.add_argument("--include-context", action="store_true", help="Emphasize context notes in visualization (otherwise still shown but muted)")
    p.add_argument("--manifest", default=None, help="JSON manifest with spans to generate (batch mode). If provided, --measures/--output-dir are optional.")
    p.add_argument("--all-clair", action="store_true", help="Regenerate all Clair de Lune review spans from CLAIR_DE_LUNE_REVIEW_SPANS")
    p.add_argument("--render", action="store_true", help="Render MusicXML snippets to PNG via MuseScore (default: off, MusicXML only)")
    ns = p.parse_args(argv)
    # alias handling: --source flag takes precedence if positional missing
    if ns.source_opt is not None:
        if ns.source is None:
            ns.source = ns.source_opt
        elif ns.source != ns.source_opt:
            # prefer explicit --source when both provided (brief style)
            ns.source = ns.source_opt
    # manifest / all-clair batch modes do not require single-span args
    if ns.manifest or ns.all_clair:
        return ns
    if not ns.measures:
        p.error("--measures is required (or use --manifest / --all-clair)")
    if not ns.output_dir:
        p.error("--output-dir is required (or use --manifest / --all-clair)")
    if not ns.source:
        p.error("source is required (positional or --source)")
    return ns


def _run_from_manifest(manifest_path: Path) -> int:
    manifest_path = Path(manifest_path)
    if not manifest_path.is_absolute():
        manifest_path = REPO_ROOT / manifest_path
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = data.get("spans") or data.get("entries") or []
    if not entries and isinstance(data, list):
        entries = data
    default_source = data.get("source_score") or str(CLAIR_DE_LUNE_SOURCE)
    default_label = data.get("source_label")
    rc = 0
    for ent in entries:
        measures = ent.get("measures") if isinstance(ent, dict) else str(ent)
        output_dir = ent.get("output_dir") if isinstance(ent, dict) else None
        flagged = ent.get("flagged") if isinstance(ent, dict) else None
        source = ent.get("source_score") if isinstance(ent, dict) and ent.get("source_score") else default_source
        label = ent.get("source_label") if isinstance(ent, dict) and ent.get("source_label") else default_label
        if not output_dir:
            # derive from measures
            safe = measures.replace("-", "_").replace(":", "_")
            output_dir = str(CLAIR_DE_LUNE_REVIEW_OUTPUT_ROOT / f"clair_de_lune_{safe}")
        print(f"Generating {measures} -> {output_dir} ...")
        try:
            source_path = Path(source)
            destination = Path(output_dir)
            if not source_path.is_absolute():
                source_path = REPO_ROOT / source_path
            if not destination.is_absolute():
                destination = REPO_ROOT / destination
            out = run(str(source_path), measures, str(destination), flagged=flagged, source_label=label)
            print(f"  wrote {out}")
        except Exception as exc:
            print(f"  ERROR for {measures}: {exc}", file=sys.stderr)
            import traceback

            traceback.print_exc()
            rc = 1
    return rc


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    global _RENDER_ENABLED
    _RENDER_ENABLED = bool(getattr(args, "render", False))
    # batch modes
    if getattr(args, "manifest", None):
        return _run_from_manifest(Path(args.manifest))
    if getattr(args, "all_clair", False):
        # generate from CLAIR_DE_LUNE_REVIEW_SPANS constant
        rc = 0
        for measures in CLAIR_DE_LUNE_REVIEW_SPANS:
            safe = measures.replace("-", "_").replace(":", "_")
            output_dir = CLAIR_DE_LUNE_REVIEW_OUTPUT_ROOT / f"clair_de_lune_{safe}"
            flagged = measures.replace("-", ",")
            # for 58-62 flagged should be 58,59,60,61,62
            if "-" in measures:
                a2, b2 = measures.split("-", 1)
                try:
                    flagged = ",".join(str(x) for x in range(int(a2), int(b2) + 1))
                except Exception:
                    flagged = measures.replace("-", ",")
            print(f"Generating {measures} -> {output_dir} ...")
            try:
                out = run(str(CLAIR_DE_LUNE_SOURCE), measures, str(output_dir), flagged=flagged, source_label="clair_de_lune")
                print(f"  wrote {out}")
            except Exception as exc:
                print(f"  ERROR for {measures}: {exc}", file=sys.stderr)
                import traceback

                traceback.print_exc()
                rc = 1
        return rc
    try:
        out = run(args.source, args.measures, args.output_dir, flagged=args.flagged, source_label=args.source_label, max_chunks=args.max_chunks, include_context=args.include_context)
        print(f"Wrote score-understanding review to {out}")
        print(f"  - {out / 'index.html'}")
        print(f"  - {out / 'chunks.json'}")
        print(f"  - {out / 'review.md'}")
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        import traceback

        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
