from gradus.assistant.practice_ideas import select_practice_ideas


def _obj(oid, catalog, category="part", events=("e1", "e2"), conf=0.7,
         caveats=(), measures=("1", "2"), payload=None):
    out = {
        "occurrence_id": oid,
        "catalog_id": catalog,
        "label": catalog.replace("_", " "),
        "category": category,
        "constituent_event_ids": list(events),
        "confidence": conf,
        "measure_numbers": list(measures),
        "caveats": list(caveats),
    }
    if payload is not None:
        out["payload"] = payload
    return out


def test_excludes_broad_labels():
    objs = [_obj("a", "melody_with_accompaniment", "texture"), _obj("b", "leap_to_chord", "component")]
    res = select_practice_ideas(objs)
    assert len(res["ideas"]) == 1
    assert res["ideas"][0]["catalog_id"] == "leap_to_chord"


def test_caps_at_five_and_reports_omitted():
    objs = [_obj(f"o{i}", "leap_to_chord", "component", events=(f"e{i}",)) for i in range(7)]
    res = select_practice_ideas(objs, max_ideas=5)
    assert len(res["ideas"]) == 5
    assert res["omitted_count"] == 2


def test_no_supported_ideas_message():
    objs = [_obj("a", "melody_with_accompaniment", "texture")]
    res = select_practice_ideas(objs)
    assert res["ideas"] == []
    assert "could be identified confidently" in res["message"]


def test_stable_mapping():
    objs = [_obj("a", "arpeggiated_accompaniment", "part", events=("e1", "e2"))]
    res = select_practice_ideas(objs)
    idea = res["ideas"][0]
    assert idea["occurrence_ids"] == ["a"]
    assert idea["event_ids"] == ["e1", "e2"]
    assert idea["color"]


def test_unresolved_recurring_sonority_is_evidence_not_an_idea():
    # A distant recurring pitch set with an unresolved role must not displace a
    # genuine local accompaniment, even though it carries more events.
    recurring = _obj(
        "remote", "repeated_chord_accompaniment", events=tuple(f"r{i}" for i in range(16)),
        conf=0.62, caveats=("accompaniment_role_unresolved",),
        measures=("1", "9", "35", "59"),
    )
    local = _obj("local", "arpeggiated_accompaniment", events=("e1", "e2", "e3"),
                 conf=0.78, measures=("27",))
    res = select_practice_ideas([recurring, local])
    assert [i["catalog_id"] for i in res["ideas"]] == ["arpeggiated_accompaniment"]
    assert "repeating" not in res["ideas"][0]["label"].lower()


def test_recurrence_is_a_modifier_not_the_object_label():
    objs = [
        _obj("a", "arpeggiated_accompaniment", events=("e1", "e2"), measures=("27",)),
        _obj("b", "arpeggiated_accompaniment", events=("e3", "e4"), measures=("28",)),
    ]
    ideas = select_practice_ideas(objs)["ideas"]
    assert len(ideas) == 2
    for idea in ideas:
        assert idea["label"] == "arpeggiated accompaniment"
        assert idea["recurrence_note"].startswith("recurring ×2")
        assert "m. 28" in idea["recurrence_note"] or "m. 27" in idea["recurrence_note"]


def test_instances_of_one_figure_share_a_single_idea():
    shape = {"interval_pattern": [7, 5, 4, 3, 5]}
    objs = [
        _obj("a", "arpeggiated_accompaniment", events=("e1", "e2"),
             measures=("35",), payload=shape),
        _obj("b", "arpeggiated_accompaniment", events=("e3", "e4"),
             measures=("36",), payload=shape),
    ]
    ideas = select_practice_ideas(objs)["ideas"]
    assert len(ideas) == 1
    idea = ideas[0]
    assert set(idea["occurrence_ids"]) == {"a", "b"}
    assert len(idea["instances"]) == 2
    assert set(idea["event_ids"]) == {"e1", "e2", "e3", "e4"}
    assert idea["recurrence_note"].startswith("2 instances")
    assert "m. 35, 36" in idea["recurrence_note"]


def test_contained_component_does_not_become_a_separate_idea():
    arp = _obj("arp", "arpeggiated_accompaniment", events=("e1", "e2", "e3"),
               conf=0.78, measures=("35",), payload={"interval_pattern": [7, 5, 4, 3, 5]})
    wbc = _obj("wbc", "wide_broken_chord", events=("e1", "e2"),
               conf=0.62, measures=("35",), payload={"span": 16})
    res = select_practice_ideas([wbc, arp])
    assert [i["catalog_id"] for i in res["ideas"]] == ["arpeggiated_accompaniment"]
