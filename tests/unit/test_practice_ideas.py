from gradus.assistant.practice_ideas import select_practice_ideas


def _obj(oid, catalog, category="part", events=("e1", "e2"), conf=0.7):
    return {
        "occurrence_id": oid,
        "catalog_id": catalog,
        "label": catalog.replace("_", " "),
        "category": category,
        "constituent_event_ids": list(events),
        "confidence": conf,
        "measure_numbers": ["1", "2"],
    }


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
