"""Engraving-only handling of distinct written voices sharing a note position.

Exported/source MusicXML stays untouched. Hidden unison duplicates are exposed
only in the engraving copy, and shared heads inherit selection visually without
adding their represented events to an object's membership.
"""
from collections import defaultdict
from fractions import Fraction
import xml.etree.ElementTree as ET

COLOR = '#D32F2F'


def note_positions(xml):
    root = ET.fromstring(xml)
    positions = defaultdict(list)
    for part in root.findall('part'):
        divisions = 1
        for index, measure in enumerate(part.findall('measure')):
            cursor = last = Fraction(0)
            for child in measure:
                if child.tag == 'attributes':
                    divisions = int(child.findtext('divisions', str(divisions)))
                elif child.tag in ('backup', 'forward'):
                    cursor += Fraction(int(child.findtext('duration', '0')), divisions) * (1 if child.tag == 'forward' else -1)
                elif child.tag == 'note':
                    onset = last if child.find('chord') is not None else cursor
                    if child.find('chord') is None:
                        last = onset
                        cursor += Fraction(int(child.findtext('duration', '0')), divisions)
                    pitch = child.find('pitch')
                    if pitch is not None and child.find('grace') is None:
                        key = (part.get('id'), index, onset, child.findtext('staff', '1'),
                               pitch.findtext('step'), pitch.findtext('alter', '0'), pitch.findtext('octave'))
                        positions[key].append(child)
    return root, positions


def prepare_engraving(xml, selected_ids):
    root, positions = note_positions(xml)
    visual_ids = set(selected_ids)
    revealed = []
    for notes in positions.values():
        voices = {n.findtext('voice', '1') for n in notes}
        if len(voices) < 2:
            continue
        visible = [n for n in notes if n.get('print-object') != 'no']
        if not visible:
            continue
        for note in notes:
            if note.get('print-object') == 'no':
                note.set('print-object', 'yes')
                revealed.append(note.get('id'))
        if any(n.get('id') in selected_ids for n in notes):
            visual_ids.update(n.get('id') for n in notes)
    return ET.tostring(root, encoding='unicode'), visual_ids, revealed


def color_shared_heads(svg, visual_ids, selected_ids, equivalents=None, revealed=()):
    root = ET.fromstring(svg)
    selected_heads = set()
    for note in root.iter():
        identity = note.get('id')
        if identity not in visual_ids:
            continue
        for head in note.iter():
            if 'notehead' not in head.get('class', '').split():
                continue
            head.set('fill', COLOR)
            head.set('color', COLOR)
            head.set('data-gradus-shared-selection', 'true')
            for glyph in head.iter():
                if glyph.tag.rsplit('}', 1)[-1] == 'use':
                    glyph.set('fill', COLOR)
                    glyph.set('color', COLOR)
            selected_heads.add(identity)
    if equivalents is not None:
        missing = [identity for identity in selected_ids
                   if not selected_heads.intersection(equivalents.get(identity, {identity}))]
        if missing:
            raise ValueError(f'selected written notes have no visible notehead: {missing}')
    root.set('data-gradus-revealed-written-notes', ' '.join(sorted(revealed)))
    # Record what was actually found, independently of MusicXML color attributes.
    root.set('data-gradus-visible-selected-heads', ' '.join(sorted(selected_heads & set(selected_ids))))
    root.set('data-gradus-visual-proxy-heads', ' '.join(sorted(selected_heads-set(selected_ids))))
    ET.register_namespace('', 'http://www.w3.org/2000/svg')
    ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink')
    return ET.tostring(root, encoding='unicode')
