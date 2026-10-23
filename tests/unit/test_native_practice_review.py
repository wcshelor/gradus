"""The review surface uses native records and evidence, not empty legacy chunks."""
import importlib.util
import json
import re
from dataclasses import replace
from pathlib import Path

from test_practice_structure import bundle_with_run
from gradus.score_understanding import build_practice_structure


def test_native_review_exposes_selectable_passages_units_and_evidence():
    from experiments.score_understanding import review as module
    bundle = bundle_with_run()
    passages, units = build_practice_structure(bundle)
    passages = (replace(passages[0], label='Passage </script><b>unsafe</b>'), *passages[1:])
    rendered = module._build_native_html(
        "Example", 1, 2, bundle.events, passages, units,
        {passages[0].passage_id: {"primary_musicxml": "snippets/passage.musicxml"}},
        {units[0].unit_id: {"primary_musicxml": "snippets/unit.musicxml"}}, None, (),
    )
    payload = re.search(r'<script id="native-records" type="application/json">(.*?)</script>', rendered, re.S).group(1)
    records = json.loads(payload)
    assert set(records) == {p.passage_id for p in passages} | {u.unit_id for u in units}
    assert records[units[0].unit_id]["snippet_artifacts"]["primary_musicxml"] == "snippets/unit.musicxml"
    assert records[passages[0].passage_id]["practice_unit_ids"]
    assert all(f'data-native-event="{e.event_id}"' in rendered for e in bundle.events)
    assert all(f'data-native-id="{uid}"' in rendered for uid in records)
    assert "selectNative(el.dataset.nativeId)" in rendered
    assert "classList.toggle('primary'" in rendered
    assert "Source occurrences:" in rendered
    assert "</script><b>unsafe" not in rendered
    assert "PracticeChunks" not in rendered


def test_overview_groups_occurrences_and_uses_only_selected_evidence():
    from experiments.score_understanding import review as module
    bundle = bundle_with_run()
    obj = replace(bundle.musical_objects[0], label="Ascending scalar run")
    repeated = replace(obj, occurrence_id="another-occurrence")
    broad = replace(obj, object_id="two_voice_counterpoint", label="Two voice counterpoint",
                    occurrence_id="broad", measure_numbers=tuple(str(i) for i in range(1, 20)))
    lines = module._musical_overview_lines((obj, repeated, broad), bundle.events[:2], 1, 1)
    text = "\n".join(lines)
    assert text.startswith("## Overview")
    assert text.count("**RH: Ascending scalar run**") == 1
    assert "m. 1, beat ?" in text
    assert "selected note/rest events" not in text
    assert "Broader musical context" in text
    assert "broader context" in text
    assert "heuristic" in text
    assert obj.occurrence_id not in text


def test_overview_does_not_claim_recognition_without_local_evidence():
    from experiments.score_understanding import review as module
    bundle = bundle_with_run()
    obj = replace(bundle.musical_objects[0], evidence_event_ids=("outside-selection",))
    text = "\n".join(module._musical_overview_lines((obj,), bundle.events, 1, 2))
    assert "No musical objects with supporting notes" in text
    assert "do not establish musical recognition" in text


def test_overview_numbers_compound_beats_and_preserves_subdivisions():
    from fractions import Fraction
    from experiments.score_understanding import review as module
    bundle = bundle_with_run()
    events = tuple(replace(e, beat=Fraction(i, 2), time_signature="9/8")
                   for i, e in enumerate(bundle.events[:4]))
    obj = replace(bundle.musical_objects[0], evidence_event_ids=(events[0].event_id,))
    second = replace(obj, occurrence_id="second", start_onset=events[1].onset,
                     evidence_event_ids=(events[1].event_id,))
    third = replace(obj, occurrence_id="third", start_onset=events[3].onset,
                    evidence_event_ids=(events[3].event_id,))
    text = "\n".join(module._musical_overview_lines((third, second, obj), events, 1, 1))
    assert "m. 1, beats 1, 1 1/3, 2" in text
    assert "continues into selection" not in text
