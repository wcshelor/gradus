from scripts.generate_clair_de_lune_measure_review import build_review_rows


def test_review_export_separates_values_signals_and_reviewer_notes():
    audit = {
        "rows": [
            {
                "measure_number": "7",
                "composite_normalized": 0.25,
                "attack_count_primary": 9,
                "time_signature": "9/8",
                "dims_raw": {"finger_dexterity": 0.4},
                "dims_normalized": {"finger_dexterity": 0.5},
                "feature_contributors": {
                    "finger_dexterity": [
                        {"feature_id": "rhythm.tuplet_count", "raw_value": 3}
                    ]
                },
            }
        ]
    }

    row = build_review_rows(audit)[0]
    assert row["measure"] == "7"
    assert row["finger_dexterity_raw"] == "0.4000"
    assert row["finger_dexterity_normalized"] == "0.5000"
    assert row["finger_dexterity_top_signals"] == "rhythm.tuplet_count=3.0000"
    assert row["camp_observation"] == ""
    assert row["review_status"] == "unreviewed"
