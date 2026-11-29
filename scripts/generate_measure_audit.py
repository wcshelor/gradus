"""Generate the Clair de lune measure audit (printed measures 20-50).

Writes artifacts/runs/clair_de_lune_measure_audit_20_50.csv plus a companion
Markdown report in the same directory. Uses full-score extraction once, then
one-measure primary attribution with two-beat context and overlap-based
score-understanding links.
"""
from __future__ import annotations

from pathlib import Path

try:
    from scripts._bootstrap import add_repo_root_to_sys_path
except ModuleNotFoundError:
    from _bootstrap import add_repo_root_to_sys_path  # type: ignore

add_repo_root_to_sys_path()

SCORE = "data/scores/reference/debussy_clair-de-lune.musicxml"
OUT_DIR = Path("artifacts/runs")
CSV_NAME = "clair_de_lune_measure_audit_20_50.csv"
MD_NAME = "clair_de_lune_measure_audit_20_50.md"


def main() -> None:
    from gradus.difficulty_analysis.measure_audit import (
        build_measure_audit,
        write_audit_csv,
    )
    from gradus.io.musicxml import load_musicxml_document
    from gradus.normalize.converters import build_score_ir
    from gradus.score_understanding import build_semantic_bundle

    import importlib.util as _ilu

    _spec = _ilu.spec_from_file_location(
        "measure_audit_report",
        str(Path(__file__).with_name("measure_audit_report.py")),
    )
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    build_report_markdown = _mod.build_report_markdown

    doc = load_musicxml_document(SCORE)
    score = build_score_ir(doc)
    bundle = build_semantic_bundle(score)
    wanted = tuple(str(i) for i in range(20, 51))
    audit = build_measure_audit(score, bundle, measure_numbers=wanted)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = write_audit_csv(audit, OUT_DIR / CSV_NAME)
    md_text = build_report_markdown(audit, score, bundle)
    md_path = OUT_DIR / MD_NAME
    md_path.write_text(md_text, encoding="utf-8")
    print(f"wrote {csv_path}")
    print(f"wrote {md_path}")
    disagreements = sum(1 for r in audit["rows"] if r.get("two_measure_disagreement") is True)
    print(f"rows={len(audit['rows'])} disagreements={disagreements}")


if __name__ == "__main__":
    main()
