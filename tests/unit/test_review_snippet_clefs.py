"""Grand-staff review snippets use standard piano clefs."""
import xml.etree.ElementTree as ET
from dataclasses import replace
from fractions import Fraction

from experiments.score_understanding.review import events_to_musicxml_snippet
from test_chord_landing_octave_fix import _ev


def _snippet_clefs(events):
    xml = events_to_musicxml_snippet(events, title="clef test", single_staff=False)
    root = ET.fromstring(xml)
    return {
        part.get("id"): part.findtext("./measure/attributes/clef/sign")
        for part in root.findall("part")
    }


def test_review_snippet_keeps_left_hand_in_bass_clef():
    right = [_ev(f"r{i}", Fraction(i), 76, hand="right", staff=1) for i in range(3)]
    # A treble clef hint and high pitches must not move the LH onto a treble staff.
    left = [
        replace(_ev(f"l{i}", Fraction(i), 72, hand="left", staff=2), clef="G")
        for i in range(3)
    ]
    assert _snippet_clefs(right + left) == {"P1": "G", "P2": "F"}
