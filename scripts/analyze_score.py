"""Generic piece analysis: windowed semantic extraction + debug reviews.

Thin CLI reusing experiments.score_understanding.benchmark orchestration.
Load/normalize once per repetition, split into configurable measure windows,
analyze each window independently via existing extractor, save bundle JSON and
generate debug Markdown from exact bundle (no re-extraction).

Default: two-measure non-overlapping windows over Clair de Lune reference.
Supports any MusicXML/MXL input; uses generic source-derived labels;
keeps target-window selection explicit for future context padding (not implemented).
"""
from __future__ import annotations

import argparse
from pathlib import Path

try:
    from scripts._bootstrap import add_repo_root_to_sys_path
except ModuleNotFoundError:
    from _bootstrap import add_repo_root_to_sys_path  # type: ignore

add_repo_root_to_sys_path()

from experiments.score_understanding.benchmark import run_benchmark  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Generic piece analysis: windowed semantic extraction with debug reviews.",
        epilog="Data path: MusicXML/MXL -> normalized ScoreIR -> measure-region selection -> selected ScoreIR -> build_semantic_bundle -> saved bundle JSON and debug review. Independent-window scope; objects crossing window boundaries may be truncated or undetected.",
    )
    p.add_argument("--input", type=str, default="data/scores/reference/debussy_clair-de-lune.musicxml", help="Input MusicXML/MXL path (default: repository Clair de Lune reference)")
    p.add_argument("--output-root", type=str, default=None, help="Output root (default: artifacts/runs/score_analysis)")
    p.add_argument("--window-size", type=int, default=2, help="Window size in measures (default 2)")
    p.add_argument("--window-step", type=int, default=None, help="Window step in measures (default: window size, non-overlapping)")
    p.add_argument("--no-partial", action="store_true", help="Drop final partial window (default keeps partial)")
    p.add_argument("--repetitions", type=int, default=1, help="Number of measured repetitions (default 1)")
    p.add_argument("--warmup", type=int, default=0, help="Warm-up repetitions excluded from aggregates (default 0)")
    p.add_argument("--profile", action="store_true", help="Also run separate cProfile run (profile artifacts saved, not mixed with normal timings)")
    p.add_argument("--timing-only", action="store_true", help="Disable debug reviews, timing only (reviews enabled by default)")
    p.add_argument("--no-reviews", action="store_true", help="Alias for --timing-only")
    p.add_argument("--notation-view", choices=("context", "isolated"), default="context", help="Notation view: source measures with red object notes (default), or object alone")
    p.add_argument("--object-notation", action="store_true", help="Opt-in isolated object notation: render SVG for requested occurrences (uses Verovio if available; off by default)")
    p.add_argument("--notation-occurrence-id", action="append", dest="notation_occurrence_ids", default=None, help="Repeatable selector to limit object notation render to specific occurrence_id(s) (bundle-scoped, per-window); if omitted with --object-notation, renders every object in generated reviews")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    input_path = Path(args.input)
    if not input_path.is_absolute():
        from gradus.paths import repository_root
        repo = repository_root()
        candidate = repo / args.input
        if candidate.exists():
            input_path = candidate
        else:
            input_path = Path(args.input).resolve()

    output_root = Path(args.output_root) if args.output_root else None
    # Default for generic analysis is score_analysis, not semantic_extraction (benchmark)
    if output_root is None:
        from gradus.paths import repository_root
        output_root = repository_root() / "artifacts" / "runs" / "score_analysis"

    window_step = args.window_step if args.window_step is not None else args.window_size
    generate_reviews = not (args.timing_only or args.no_reviews)

    if args.object_notation and not generate_reviews:
        parser.error("--object-notation requires reviews (remove --timing-only/--no-reviews)")

    run_dir, summary, exit_code = run_benchmark(
        input_path,
        output_root,
        window_size=args.window_size,
        window_step=window_step,
        repetitions=args.repetitions,
        warmup=args.warmup,
        profile=args.profile,
        include_partial_final=not args.no_partial,
        generate_reviews=generate_reviews,
        analysis_scope="independent_window",
        verbose=True,
        generate_object_notation=bool(args.object_notation),
        notation_view=args.notation_view,
        notation_occurrence_ids=tuple(args.notation_occurrence_ids) if args.notation_occurrence_ids else None,
    )

    # Human-readable report
    print(f"Run dir: {run_dir}")
    print(f"Input: {input_path} (sha256 {summary['source']['sha256'][:12]}...)")
    print(f"Windows: {summary.get('per_repetition', [{}])[0].get('window_count', '?')} (size={args.window_size}, step={window_step}, partial={'keep' if not args.no_partial else 'drop'})")
    print(f"Analysis scope: {summary.get('analysis_scope', 'independent_window')} — {summary.get('limitation', '')}")
    print(f"Data path: {summary.get('data_path', '')}")
    tw = summary.get("timing_aggregates", {}).get("total_wall_s", {})
    print(f"Total wall median/p95/max over {tw.get('count',0)} reps: {tw.get('median')} / {tw.get('p95')} / {tw.get('max')} s")
    if summary.get("coverage_check"):
        cc = summary["coverage_check"]
        print(f"Coverage every_measure_exactly_once: {cc['every_measure_covered_exactly_once']} ({cc['window_count']} windows, {cc['total_measures']} measures)")
    # Per-rep timing breakdown
    measured = [r for r in summary.get("per_repetition", []) if r["rep_index"] >= args.warmup]
    if measured:
        first = measured[0]
        print(f"First measured rep: load {first['load_wall_s']:.4f}s, norm {first['normalization_wall_s']:.4f}s, region {first['region_construction_wall_s']:.4f}s, selection {first['selection_total_wall_s']:.4f}s, extraction {first['extraction_total_wall_s']:.4f}s, bundle ser {first['bundle_serialization_wall_s']:.4f}s, csv {first['csv_serialization_wall_s']:.4f}s, review {first['review_generation_wall_s']:.4f}s, total {first['total_wall_s']:.4f}s")
        print(f"Reviews generated for rep {summary.get('reviews_generated_for_rep')} -> {run_dir / 'index.md' if generate_reviews else 'disabled'}")
    if summary.get("index_path"):
        print(f"Index: {run_dir / summary['index_path']}")
        # List first three window review links
        if measured:
            for rec in measured[0]["per_window"][:3]:
                rp = rec.get("review_path")
                if rp:
                    # Adjust for rep prefix if multi-rep
                    if len(summary["per_repetition"]) > 1:
                        rp = f"rep_{args.warmup:02d}/{rp}"
                    print(f"  window {rec['window_index']} m{rec['measure_start']}-{rec['measure_end']} review: {rp}")

    if args.profile:
        print("Profile artifacts separate; cumulative times overlap.")
    if summary.get("review_note"):
        print(summary["review_note"])
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
