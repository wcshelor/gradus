"""Generate a compact whole-piece Clair de lune difficulty review CSV.

The table is intended for human, measure-by-measure review. It exposes the
current one-measure graph values without the large event/object identity fields
of the forensic measure-audit export. Blank reviewer columns keep observations
distinct from calculated values.
"""
from __future__ import annotations

import csv
from pathlib import Path

try:
    from scripts._bootstrap import add_repo_root_to_sys_path
except ModuleNotFoundError:
    from _bootstrap import add_repo_root_to_sys_path  # type: ignore

add_repo_root_to_sys_path()

from gradus.difficulty_analysis.measure_audit import (  # noqa: E402
    GRAPH_DIMENSION_IDS,
    build_measure_audit,
)
from gradus.io.musicxml import load_musicxml_document  # noqa: E402
from gradus.normalize.converters import build_score_ir  # noqa: E402


SCORE = Path("data/scores/reference/debussy_clair-de-lune.musicxml")
OUTPUT = Path("artifacts/runs/clair_de_lune_difficulty_by_measure.csv")


def _number(value: object) -> str:
    if value is None:
        return ""
    return f"{float(value):.4f}"


def _contributors(row: dict, dimension: str) -> str:
    items = (row.get("feature_contributors", {}) or {}).get(dimension, []) or []
    return " | ".join(
        f"{item.get('feature_id')}={_number(item.get('raw_value'))}"
        for item in items[:3]
    )


def build_review_rows(audit: dict) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for source in audit["rows"]:
        raw = source.get("dims_raw", {}) or {}
        normalized = source.get("dims_normalized", {}) or {}
        row: dict[str, str] = {
            "measure": str(source["measure_number"]),
            "overall_normalized": _number(source.get("composite_normalized")),
            "attacks": str(source.get("attack_count_primary", "")),
            "time_signature": str(source.get("time_signature", "")),
        }
        for dimension in GRAPH_DIMENSION_IDS:
            row[f"{dimension}_raw"] = _number(raw.get(dimension))
            row[f"{dimension}_normalized"] = _number(normalized.get(dimension))
            row[f"{dimension}_top_signals"] = _contributors(source, dimension)
        row.update(
            {
                "camp_observation": "",
                "expected_higher_lower_or_same": "",
                "suspected_reason": "",
                "review_status": "unreviewed",
            }
        )
        rows.append(row)
    return rows


def main() -> None:
    score = build_score_ir(load_musicxml_document(SCORE))
    audit = build_measure_audit(score)
    rows = build_review_rows(audit)
    fieldnames = list(rows[0])
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {OUTPUT} ({len(rows)} measures)")


if __name__ == "__main__":
    main()
