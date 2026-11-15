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


def test_passage_boundaries_and_object_members_are_available_to_selected_evidence():
    from fractions import Fraction
    from experiments.score_understanding import review as module
    bundle = bundle_with_run()
    events = tuple(replace(e, beat=e.onset, time_signature="9/8", measure_number="1")
                   for e in bundle.events)
    passages, units = build_practice_structure(bundle)
    # Broad objects must remain selectable even when excluded from the main list.
    obj = replace(bundle.musical_objects[0],
                  measure_numbers=tuple(str(i) for i in range(1, 20)))
    rendered = module._build_native_html(
        "Example", 1, 2, events, passages, units, {}, {}, None, (),
        musical_objects=(obj,),
    )
    records = json.loads(re.search(
        r'<script id="native-records" type="application/json">(.*?)</script>',
        rendered, re.S).group(1))
    assert records[obj.occurrence_id]["type"] == "musical_object"
    assert "m.1, beat 1" in records[passages[0].passage_id]["location_label"]
    assert "Musical objects in this passage" in rendered
    assert "linked.has(oid)" in rendered
    assert "passageEvents.has(eid)" in rendered
    assert "button.onclick=()=>selectNative(oid)" in rendered
    assert module._score_time_label(Fraction(3, 2), events) == "m.1, beat 2"
    assert module._score_time_label(Fraction(1, 2), events) == "m.1, beat 1 1/3"
    assert module._score_time_label(Fraction(9, 2), events) == "m.1, beat 4 (end of measure)"
    assert "unavailable" in module._score_time_label(Fraction(5), events)
    next_event = replace(events[0], onset=Fraction(9, 2), beat=Fraction(0), measure_number="2")
    assert module._score_time_label(Fraction(9, 2), (*events, next_event)) == "m.2, beat 1"


def test_native_headings_and_event_labels_use_measure_beat_locations():
    from fractions import Fraction
    from experiments.score_understanding import review as module
    bundle = bundle_with_run()
    events = tuple(replace(e, onset=e.onset + Fraction(201, 2), beat=e.onset,
                           time_signature="9/8", measure_number="23")
                   for e in bundle.events)
    obj = replace(bundle.musical_objects[0], start_onset=Fraction(201, 2),
                  end_onset=Fraction(102), measure_numbers=("23",))
    rendered = module._build_native_html(
        "Example", 23, 24, events, (), (), {}, {}, None, (), musical_objects=(obj,))
    assert "<h3>m.23, beat 1 · 1 object(s)</h3>" in rendered
    assert "Onset 201/2" not in rendered
    assert "rest · right · 201/2" not in rendered
    assert "· m.23, beat 1</span>" in rendered


def test_report_separates_attributes_relationships_and_real_objects():
    from experiments.score_understanding import review as module
    bundle = bundle_with_run()
    obj = bundle.musical_objects[0]
    dotted = replace(obj, object_id="dotted_rhythm", occurrence_id="dotted", label="Dotted rhythm", related_occurrence_ids=(obj.occurrence_id,))
    contrary = replace(obj, object_id="contrary_rhythmic_layers", occurrence_id="contrary", label="Contrary rhythmic layers")
    rendered = module._build_native_html("Example", 1, 2, bundle.events, (), (), {}, {}, None, (), musical_objects=(obj, dotted, contrary))
    records = json.loads(re.search(r'<script id="native-records" type="application/json">(.*?)</script>', rendered, re.S).group(1))
    assert records["dotted"]["type"] == "object_attribute"
    assert records["contrary"]["type"] == "musical_relationship"
    assert records[obj.occurrence_id]["type"] == "musical_object"
    main = rendered.split('<h2>Analytical findings</h2>')[0]
    assert 'data-native-id="dotted"' not in main
    assert 'data-native-id="contrary"' not in main
    assert 'Object attributes (1)' in rendered
    assert 'Musical relationships (1)' in rendered
    assert records["dotted"]["related_occurrence_ids"] == [obj.occurrence_id]
    only_findings = module._build_native_html("Example", 1, 2, bundle.events, (), (), {}, {}, None, (), musical_objects=(dotted, contrary))
    assert 'No local musical objects' in only_findings
    assert 'data-native-id="dotted"' in only_findings


def test_markdown_embeds_notation_with_passage_objects(tmp_path):
    from experiments.score_understanding.review import render_review
    bundle = bundle_with_run()
    passages, units = build_practice_structure(bundle)
    bundle = replace(bundle, musical_passages=passages, practice_units=units)
    obj = bundle.musical_objects[0]
    inventory = {'objects': [{'occurrence_id': obj.occurrence_id, 'status': 'success',
                             'validation': {'status': 'passed'},
                             'svg': 'notation/object.svg', 'musicxml': 'notation/object.musicxml',
                             'manifest': 'notation/object.json'}]}
    render_review(bundle, source='data/scores/reference/debussy_clair-de-lune.musicxml',
                  source_label='test', measures='1-2', output_dir=tmp_path,
                  analysis_scope='independent_window', object_notation_inventory=inventory)
    text = (tmp_path / 'review.md').read_text()
    primary, secondary = text.split('## Flat chronological object list', 1)
    assert obj.label in primary
    assert '![Isolated sheet music](notation/object.svg)' in primary
    assert '[MusicXML](notation/object.musicxml)' in primary
    assert '[Evidence manifest](notation/object.json)' in primary
    assert 'Source/export timing and voice audit: **passed**' in primary
    assert '![Isolated sheet music]' not in secondary


def test_markdown_notation_failure_and_repeated_passage_references():
    from experiments.score_understanding.review import embed_object_notation_markdown
    text = ('## Musical passages\n### Passage one\n- Object `one`\n'
            '### Passage two\n- Object `one`\n- Object `two`\n'
            '## Flat chronological object list — secondary\n- Object `one`\n')
    inventory = {'objects': [
        {'occurrence_id': 'one', 'status': 'success', 'svg': 'notation/one.svg'},
        {'occurrence_id': 'two', 'status': 'invalid', 'render_diag': '<unsafe>\nmissing notes'},
    ]}
    enriched = embed_object_notation_markdown(text, inventory)
    assert enriched.count('![Isolated sheet music](notation/one.svg)') == 2
    assert 'Isolated notation unavailable: &lt;unsafe&gt; missing notes' in enriched
    assert '(None)' not in enriched
