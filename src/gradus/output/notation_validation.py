"""Independent MusicXML cursor audit for isolated notation.

Does not call the normalizer or excerpt builder. Fraction positions are quarter-note
units within each written measure; source voices are not inferred musical lines.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import xml.etree.ElementTree as ET


@dataclass(frozen=True)
class WrittenFact:
    identity: str
    measure_index: int
    onset: Fraction
    duration: Fraction
    staff: int | None
    voice: str | None
    pitch: tuple[str, Fraction, int] | None
    grace: bool
    chord_anchor: str
    ties: tuple[str, ...]
    order: int
    stem: str | None = None
    filler: bool = False


@dataclass(frozen=True)
class PartAudit:
    notes: tuple[WrittenFact, ...]
    measures: tuple[tuple[str, Fraction], ...]
    errors: tuple[str, ...]
    meters: tuple[tuple[tuple[str, str], ...] | None, ...] = ()


def read_part(part: ET.Element, measure_indices: list[int] | None = None) -> PartAudit:
    """Interpret document order, divisions, chord anchors, backups and forwards."""
    # Work on a copy so namespace handling cannot mutate the source tree.
    part = ET.fromstring(ET.tostring(part))
    for element in part.iter():
        element.tag = element.tag.rsplit('}', 1)[-1]
    notes, measures, errors, meters = [], [], [], []
    meter = None
    divisions = 1
    order = 0
    for position, measure in enumerate(part.findall('measure')):
        index = measure_indices[position] if measure_indices is not None else position + 1
        cursor = high_water = Fraction(0)
        anchor = None
        for element in measure:
            if element.tag == 'attributes':
                time = element.find('time')
                if time is not None:
                    pairs = list(zip(time.findall('beats'), time.findall('beat-type')))
                    meter = tuple((beats.text, unit.text) for beats, unit in pairs)
                    if not pairs:
                        meter = None
                value = element.findtext('divisions')
                if value is not None:
                    divisions = int(value)
                    if divisions <= 0:
                        raise ValueError('non-positive MusicXML divisions')
            elif element.tag in ('backup', 'forward'):
                movement = Fraction(element.findtext('duration', '0')) / divisions
                if movement < 0:
                    errors.append(f'measure {index}: negative cursor movement')
                cursor += movement * (-1 if element.tag == 'backup' else 1)
                high_water = max(high_water, cursor)
                anchor = None
                if cursor < 0:
                    errors.append(f'measure {index}: backup before measure start ({cursor})')
            elif element.tag == 'note':
                order += 1
                rest = element.find('rest') is not None
                identity = element.get('id') or f'{"r" if rest else "n"}{order}'
                grace = element.find('grace') is not None
                duration = Fraction(0) if grace else Fraction(element.findtext('duration', '0')) / divisions
                if duration < 0:
                    errors.append(f'{identity}: negative duration')
                chord = element.find('chord') is not None
                if chord and anchor is None:
                    errors.append(f'{identity}: orphan chord continuation')
                onset = anchor.onset if chord and anchor is not None else cursor
                staff_text, voice = element.findtext('staff'), element.findtext('voice')
                staff = int(staff_text) if staff_text is not None else None
                if chord and anchor is not None:
                    staff = anchor.staff if staff is None else staff
                    voice = anchor.voice if voice is None else voice
                    if grace != anchor.grace or voice != anchor.voice:
                        errors.append(f'{identity}: chord changes grace/voice identity')
                pitch_element = element.find('pitch')
                pitch = None
                if not rest and pitch_element is not None:
                    pitch = (pitch_element.findtext('step'),
                             Fraction(pitch_element.findtext('alter', '0')),
                             int(pitch_element.findtext('octave')))
                if not rest and pitch is None:
                    errors.append(f'{identity}: unsupported unpitched note')
                ties = set()
                for tie in [*element.findall('tie'), *element.findall('notations/tied')]:
                    kind = tie.get('type')
                    ties.update(('start', 'stop') if kind == 'continue' else (kind,) if kind in ('start', 'stop') else ())
                fact = WrittenFact(identity, index, onset, duration, staff, voice, pitch,
                                   grace, anchor.chord_anchor if chord and anchor else identity,
                                   tuple(sorted(ties)), order, stem=element.findtext('stem'),
                                   filler=rest and element.get('print-object') == 'no' and element.get('id') is None)
                notes.append(fact)
                high_water = max(high_water, onset + duration)
                if not chord:
                    anchor = fact
                    cursor += duration
        measures.append((measure.get('number', str(index)), high_water))
        meters.append(meter)
    ids = [note.identity for note in notes if not note.filler]
    if len(ids) != len(set(ids)):
        errors.append('duplicate written note identities')
    return PartAudit(tuple(notes), tuple(measures), tuple(errors), tuple(meters))


def validate_excerpt(musicxml: str, source: PartAudit, selected_ids: list[str],
                     measure_indices: list[int]) -> dict:
    """Audit actual output, using source facts rather than builder mapping claims."""
    errors = list(source.errors)
    if any(index < 1 or index > len(source.measures) for index in measure_indices):
        return {'status': 'failed', 'checked_notes': 0,
                'errors': errors + ['display measure indices are outside the source']}
    try:
        root = ET.fromstring(musicxml)
        parts = [e for e in root if e.tag.rsplit('}', 1)[-1] == 'part']
        if len(parts) != 1:
            raise ValueError('expected one output part')
        if len([e for e in parts[0] if e.tag.rsplit('}', 1)[-1] == 'measure']) != len(measure_indices):
            raise ValueError('output measure count differs from display bounds')
        actual = read_part(parts[0], measure_indices)
        errors.extend(actual.errors)
    except (ValueError, TypeError, ET.ParseError, IndexError) as exc:
        return {'status': 'failed', 'checked_notes': 0, 'errors': errors + [f'output parse failed: {exc}']}
    expected_by_id = {n.identity: n for n in source.notes}
    exported = [n for n in actual.notes if not n.filler]
    actual_by_id = {n.identity: n for n in exported}
    wanted = set(selected_ids)
    if set(actual_by_id) != wanted or len(exported) != len(wanted):
        errors.append(f'membership mismatch: missing {sorted(wanted-set(actual_by_id))}, '
                      f'extra {sorted(set(actual_by_id)-wanted)}; {len(exported)} exported/{len(wanted)} selected')
    for source_id in selected_ids:
        expected, got = expected_by_id.get(source_id), actual_by_id.get(source_id)
        if expected is None:
            errors.append(f'{source_id}: missing raw source note')
            continue
        if got is None:
            continue
        for field in ('measure_index', 'onset', 'duration', 'staff', 'voice', 'pitch', 'grace', 'ties', 'stem'):
            before, after = getattr(expected, field), getattr(got, field)
            # Unlabelled single-staff/voice sources acquire explicit defaults.
            if field == 'staff' and before is None:
                before = 1
            if field == 'voice' and before is None:
                before = '1'
            if before != after:
                errors.append(f'{source_id}: {field} expected {before}, actual {after} '
                              f'(source measure {expected.measure_index}, quarter offset {expected.onset})')
    # Compare selected chord groups and grace order, allowing removed chord anchors.
    def chord_groups(notes):
        groups = {}
        for n in notes:
            if n.identity in wanted:
                groups.setdefault(n.chord_anchor, set()).add(n.identity)
        return {frozenset(group) for group in groups.values()}
    if chord_groups(source.notes) != chord_groups(exported):
        errors.append('selected chord relationships differ from source')
    for index in measure_indices:
        expected_grace = [n.identity for n in source.notes if n.measure_index == index and n.grace and n.identity in wanted]
        actual_grace = [n.identity for n in exported if n.measure_index == index and n.grace]
        # Voice serialization may change; compare written order within each voice.
        for voice in {expected_by_id[sid].voice for sid in expected_grace}:
            if [sid for sid in expected_grace if expected_by_id[sid].voice == voice] != [sid for sid in actual_grace if expected_by_id.get(sid) and expected_by_id[sid].voice == voice]:
                errors.append(f'measure {index}: grace order changed in voice {voice}')
    for position, (index, got) in enumerate(zip(measure_indices, actual.measures)):
        expected = source.measures[index-1]
        expected_meter = source.meters[index-1] if source.meters else None
        if expected_meter != actual.meters[position]:
            errors.append(f'measure {index}: meter expected {expected_meter}, actual {actual.meters[position]}')
        if expected != got:
            errors.append(f'measure {index}: label/length expected {expected}, actual {got}')
    return {'status': 'passed' if not errors else 'failed', 'checked_notes': len(wanted),
            'errors': errors, 'scope': 'written membership, timing, staff, voice, pitch, ties, chords, grace, stems, meter and measure extent'}


def validate_normalized(source: PartAudit, notes: list, rests: list, measures: list) -> dict:
    """Check selected normalized written records against independently read XML."""
    expected = {note.identity: note for note in source.notes}
    measure_by_index = {measure.measure_index: measure for measure in measures}
    errors = []
    for note in [*notes, *rests]:
        identity = getattr(note, 'note_id', None) or note.rest_id
        raw = expected.get(identity)
        measure = measure_by_index.get(note.measure_index)
        if raw is None or measure is None:
            errors.append(f'{identity}: normalized record has no raw source note/measure')
            continue
        values = {'measure_index': note.measure_index, 'onset': note.onset-measure.start,
                  'duration': note.duration, 'staff': note.staff, 'voice': note.voice,
                  'grace': getattr(note, 'is_grace', False)}
        if hasattr(note, 'pitch_step'):
            values['pitch'] = (note.pitch_step, Fraction(note.alter or 0), note.pitch_octave)
            values['ties'] = tuple(sorted(kind for kind, active in (
                ('start', note.tie_start), ('stop', note.tie_stop)) if active))
        else:
            values['pitch'] = None
        for field, actual in values.items():
            if actual != getattr(raw, field):
                errors.append(f'{identity}: normalized {field} expected {getattr(raw, field)}, actual {actual}')
    return {'status': 'passed' if not errors else 'failed', 'checked_notes': len(notes)+len(rests), 'errors': errors}
