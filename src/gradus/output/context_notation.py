"""Complete source measures with object notes highlighted, without rebuilding notes."""
from copy import deepcopy
import xml.etree.ElementTree as ET

from .notation_validation import validate_excerpt

HIGHLIGHT_COLOR = '#D32F2F'


def _name(element):
    return element.tag.rsplit('}', 1)[-1]


def _plain(element):
    element = deepcopy(element)
    for child in element.iter():
        child.tag = _name(child)
    return element


def build_context_musicxml(source_index, selected_ids, measure_indices):
    """Copy entire measures, including cursor commands, stems, beams and marks.

    The input index contains the selected piano part (both staves), rather than
    assuming that hand labels determine which surrounding music should be kept.
    """
    root = _plain(ET.fromstring(source_index.source_xml))
    part = _plain(ET.fromstring(source_index.selected_part_xml))
    original_measures = list(part.findall('measure'))
    state = {}
    for measure in original_measures[:min(measure_indices)-1]:
        for attributes in measure.findall('attributes'):
            for child in attributes:
                state[(child.tag, child.get('number', ''))] = deepcopy(child)
    # Remove unrelated parts/credits, retain source defaults and the piano's
    # score-part definition. The measure content itself is copied unchanged.
    for child in list(root):
        if child.tag in ('part', 'credit', 'work', 'movement-title'):
            root.remove(child)
    # Leave the work title unset: Verovio otherwise prints an internal
    # renderer label above the excerpt, which looks like a technical heading.
    part_list = root.find('part-list')
    definition = next((deepcopy(child) for child in part_list if child.tag == 'score-part'
                       and child.get('id') == source_index.selected_part_id), None) if part_list is not None else None
    if definition is None:
        raise ValueError('selected source part definition is unavailable')
    part_list.clear()
    part_list.append(definition)
    for child in list(part):
        part.remove(child)
    root.append(part)
    order = 0
    mapping = []
    rendered_ids = []
    chosen = set(selected_ids)
    for index, measure in enumerate(original_measures, 1):
        for note in measure.findall('note'):
            order += 1
            identity = note.get('id') or f'{"r" if note.find("rest") is not None else "n"}{order}'
            if index in measure_indices:
                note.set('id', identity)
                highlighted = identity in chosen
                if highlighted:
                    note.set('color', HIGHLIGHT_COLOR)
                    # Existing explicit notehead colors override parent note color.
                    for head in note.findall('notehead'):
                        head.set('color', HIGHLIGHT_COLOR)
                rendered_ids.append(identity)
                mapping.append({'source_note_id': identity, 'measure_index': index,
                                'highlighted': highlighted, 'filler': False})
        if index in measure_indices:
            part.append(measure)
    if state:
        attributes = ET.Element('attributes')
        ordering = {tag: i for i, tag in enumerate(('divisions', 'key', 'time', 'staves',
                    'part-symbol', 'instruments', 'clef', 'staff-details', 'transpose',
                    'directive', 'measure-style'))}
        for key, child in sorted(state.items(), key=lambda item: (ordering.get(item[0][0], 99), item[0][1])):
            attributes.append(child)
        # Original attributes remain at their exact positions and override this
        # inherited state, including changes within the first displayed measure.
        part.find('measure').insert(0, attributes)
    return ET.tostring(root, encoding='unicode', xml_declaration=True), mapping, rendered_ids


def validate_context_musicxml(xml, source_index, highlighted_ids, measure_indices):
    """Audit all context notes, highlighting and unmodified source note notation."""
    source_part = _plain(ET.fromstring(source_index.selected_part_xml))
    original = {}
    order = 0
    for index, measure in enumerate(source_part.findall('measure'), 1):
        for note in measure.findall('note'):
            order += 1
            identity = note.get('id') or f'{"r" if note.find("rest") is not None else "n"}{order}'
            if index in measure_indices:
                original[identity] = note
    report = validate_excerpt(xml, source_index.source_audit, list(original), measure_indices)
    actual = {note.get('id'): note for note in ET.fromstring(xml).findall('./part/measure/note')}
    highlighted = set(highlighted_ids)
    def notation(note):
        copy = deepcopy(note)
        copy.attrib.pop('id', None)
        copy.attrib.pop('color', None)
        for head in copy.findall('notehead'):
            head.attrib.pop('color', None)
        return ET.tostring(copy, encoding='unicode')
    for identity, note in original.items():
        exported = actual.get(identity)
        if exported is None:
            continue  # Membership error already reported by the cursor audit.
        expected_color = HIGHLIGHT_COLOR if identity in highlighted else note.get('color')
        if exported.get('color') != expected_color:
            report['errors'].append(f'{identity}: highlight color expected {expected_color}, actual {exported.get("color")}')
        if identity in highlighted and any(head.get('color') != HIGHLIGHT_COLOR for head in exported.findall('notehead')):
            report['errors'].append(f'{identity}: explicit notehead overrides highlight')
        if notation(note) != notation(exported):
            report['errors'].append(f'{identity}: source stem/beam/notation content changed')
    # Apart from the initial inherited-state block and note highlighting, the
    # entire source measure body must survive: directions, layout hints, cursor
    # commands and notation endpoints as well as note children.
    source_measures = source_part.findall('measure')
    actual_measures = ET.fromstring(xml).findall('./part/measure')
    inherited = any(m.findall('attributes') for m in source_measures[:min(measure_indices)-1])
    # Independently audit the inherited declarations that are excluded from
    # the unchanged-measure comparison below. Never infer clefs from hand labels.
    expected_clefs = {}
    for preceding in source_measures[:min(measure_indices)-1]:
        for declaration in preceding.findall('./attributes/clef'):
            expected_clefs[declaration.get('number', '1')] = declaration
    if inherited and actual_measures:
        first_block = actual_measures[0].find('attributes')
        actual_clefs = list(first_block.findall('clef')) if first_block is not None else []
        def clef_signature(clef):
            return (clef.get('number', '1'), clef.findtext('sign'),
                    clef.findtext('line'), clef.findtext('clef-octave-change', '0'))
        expected = sorted(clef_signature(c) for c in expected_clefs.values())
        actual_signatures = sorted(clef_signature(c) for c in actual_clefs)
        if expected != actual_signatures:
            report['errors'].append(
                f'inherited source clefs changed: expected {expected}, actual {actual_signatures}')
    report['clef_validation'] = {
        'inherited_staff_count': len(expected_clefs),
        'basis': 'source declarations per staff; in-measure changes checked in original measure bodies',
    }
    def measure_signature(measure):
        copy = deepcopy(measure)
        for note in copy.findall('note'):
            note.attrib.pop('id', None)
            note.attrib.pop('color', None)
            for head in note.findall('notehead'):
                head.attrib.pop('color', None)
        return ET.tostring(copy, encoding='unicode')
    for position, index in enumerate(measure_indices):
        if position >= len(actual_measures):
            break
        exported = deepcopy(actual_measures[position])
        if position == 0 and inherited and len(exported) and exported[0].tag == 'attributes':
            exported.remove(exported[0])
        if measure_signature(source_measures[index-1]) != measure_signature(exported):
            report['errors'].append(f'measure {index}: original source measure content changed')
    if not highlighted <= set(original):
        report['errors'].append('highlighted object notes are outside the displayed measures')
    report['status'] = 'failed' if report['errors'] else 'passed'
    report['highlighted_notes'] = len(highlighted)
    report['context_notes'] = len(original)-len(highlighted)
    report['scope'] += ', full source note notation and object highlighting'
    return report
