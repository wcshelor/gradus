"""Render a MusicXML/MXL score to a readable PDF plus measure geometry index.

Outputs are retained under ``artifacts/runs/score_pdf/`` and named by render
identity. See ``docs/analysis/score_pdf_rendering.md`` for requirements.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _candidate in (_ROOT, _ROOT / "src"):
    _path = str(_candidate)
    if _path not in sys.path:
        sys.path.insert(0, _path)

from scripts._bootstrap import add_repo_root_to_sys_path  # noqa: E402

add_repo_root_to_sys_path()

from gradus.output.score_pdf import DEFAULT_XML_ID_SEED, render_score_pdf  # noqa: E402

_REPO_ROOT = _ROOT
_DEFAULT_SOURCE = _REPO_ROOT / "data" / "scores" / "reference" / "debussy_clair-de-lune.musicxml"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=_DEFAULT_SOURCE,
        help="MusicXML (.musicxml/.xml) or compressed MXL (.mxl) source score.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Destination inside artifacts/ (default: artifacts/runs/score_pdf/<piece>).",
    )
    parser.add_argument(
        "--force", action="store_true", help="Re-render even when a matching cache exists."
    )
    parser.add_argument(
        "--xml-id-seed",
        type=int,
        default=DEFAULT_XML_ID_SEED,
        help=f"Deterministic Verovio XML id seed (default: {DEFAULT_XML_ID_SEED}).",
    )
    parser.add_argument(
        "--json", action="store_true", help="Print the full render summary as JSON."
    )
    args = parser.parse_args(argv)

    result = render_score_pdf(
        args.source,
        out_dir=args.output_dir,
        force=args.force,
        xml_id_seed=args.xml_id_seed,
    )
    summary = {
        "status": result.status,
        "render_key": result.identity.key if result.identity else None,
        "pdf": str(result.pdf_path) if result.pdf_path else None,
        "geometry": str(result.geometry_path) if result.geometry_path else None,
        "manifest": str(result.manifest_path) if result.manifest_path else None,
        "page_count": result.geometry.get("page_count") if result.geometry else None,
        "measure_count": (
            len(result.geometry["measures"]) if result.geometry else None
        ),
        "diagnostics": list(result.diagnostics),
        "timings": result.timings or {},
    }
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(f"status: {result.status}")
        if result.pdf_path:
            print(f"pdf: {result.pdf_path}")
        if result.geometry_path:
            print(f"geometry: {result.geometry_path}")
        if result.identity:
            print(f"render_key: {result.identity.key}")
        if result.geometry:
            print(
                "pages: "
                f"{result.geometry['page_count']}, "
                f"measures: {len(result.geometry['measures'])}"
            )
        for diagnostic in result.diagnostics:
            print(f"diagnostic: {diagnostic}")
    return 0 if result.status in {"success", "cache_hit"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
