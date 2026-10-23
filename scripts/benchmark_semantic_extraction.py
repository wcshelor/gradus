"""Thin CLI for windowed semantic extraction benchmark.

Uses scripts._bootstrap for checkout imports; orchestration lives in
experiments.score_understanding.benchmark.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    from scripts._bootstrap import add_repo_root_to_sys_path
except ModuleNotFoundError:
    from _bootstrap import add_repo_root_to_sys_path  # type: ignore

add_repo_root_to_sys_path()

from experiments.score_understanding.benchmark import run_benchmark  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Windowed semantic extraction benchmark: non-overlapping 2-measure windows over Clair de lune (or any MusicXML/MXL).",
        epilog="Independent windows have limited musical context and may differ from whole-score extraction; cross-window objects not preserved.",
    )
    p.add_argument(
        "--input",
        type=str,
        default="data/scores/reference/debussy_clair-de-lune.musicxml",
        help="Input MusicXML/MXL path (default: reference Clair de lune)",
    )
    p.add_argument(
        "--output-root",
        type=str,
        default=None,
        help="Output root (default: artifacts/runs/semantic_extraction)",
    )
    p.add_argument("--window-size", type=int, default=2, help="Window size in measures (default 2)")
    p.add_argument("--window-step", type=int, default=2, help="Window step in measures (default 2)")
    p.add_argument("--repetitions", type=int, default=1, help="Number of measured repetitions (default 1)")
    p.add_argument("--warmup", type=int, default=0, help="Number of warm-up repetitions excluded from aggregates (default 0)")
    p.add_argument("--profile", action="store_true", help="Also run a separate cProfile run (profile artifacts saved, not mixed with normal timings)")
    p.add_argument("--no-partial", action="store_true", help="Drop final partial window (default keeps partial)")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    input_path = Path(args.input)
    # Resolve relative to repo root if not absolute
    if not input_path.is_absolute():
        from gradus.paths import repository_root
        repo = repository_root()
        candidate = repo / args.input
        if candidate.exists():
            input_path = candidate
        else:
            # also try absolute from cwd
            input_path = Path(args.input).resolve()

    output_root = Path(args.output_root) if args.output_root else None

    run_dir, summary, exit_code = run_benchmark(
        input_path,
        output_root,
        window_size=args.window_size,
        window_step=args.window_step,
        repetitions=args.repetitions,
        warmup=args.warmup,
        profile=args.profile,
        include_partial_final=not args.no_partial,
    )

    # Human-readable report
    print(f"Run dir: {run_dir}")
    print(f"Input: {input_path} (sha256 {summary['source']['sha256'][:12]}...)")
    print(f"Windows: {summary.get('per_repetition', [{}])[0].get('window_count', '?')} (size={args.window_size}, step={args.window_step}, partial={'keep' if not args.no_partial else 'drop'})")
    tw = summary.get("timing_aggregates", {}).get("total_wall_s", {})
    print(f"Total wall s (median / p95 / max over {tw.get('count', 0)} measured reps): {tw.get('median')} / {tw.get('p95')} / {tw.get('max')}")
    # Per-rep totals
    for rep in summary.get("per_repetition", []):
        # only measured reps summary already; but print each
        pass
    # Show slowest windows from first measured rep
    agg = summary
    if "slowest_windows_by_median" in agg:
        print("Slowest windows by median total_window_wall_s:")
        for entry in agg["slowest_windows_by_median"][:5]:
            print(f"  window {entry['window_index']}: median {entry['timings']['median']:.4f}s (p95 {entry['timings']['p95']:.4f}s, max {entry['timings']['max']:.4f}s)")
    # Per-window details from first measured rep
    measured = [r for r in summary.get("per_repetition", []) if r["rep_index"] >= args.warmup]
    if measured:
        first = measured[0]
        print(f"First measured rep total_wall_s: {first['total_wall_s']:.4f}s (load {first['load_wall_s']:.4f}s, norm {first['normalization_wall_s']:.4f}s, region {first['region_construction_wall_s']:.4f}s, selection+extraction {first['selection_total_wall_s']+first['extraction_total_wall_s']:.4f}s, ser {first['serialization_wall_s']:.4f}s)")
        # Show per-window counts for first few windows
        for rec in first["per_window"][:3]:
            print(f"  window {rec['window_index']} m{rec['measure_start']}-{rec['measure_end']} events {rec['event_count']} objects {rec['musical_object_count']} status {rec['status']}")
    if summary.get("coverage_check"):
        cc = summary["coverage_check"]
        print(f"Coverage every_measure_exactly_once: {cc['every_measure_covered_exactly_once'] if 'every_measure_covered_exactly_once' in cc else cc.get('every_measure_covered_exactly_once', cc.get('every_measure_covered_exactly_once'))} {cc}")
    # Peak RSS
    peak = summary.get("peak_rss", {})
    if peak:
        print(f"Peak RSS: {peak.get('peak_rss')} {peak.get('units')} ({peak.get('scope')})")
    if summary.get("profile_note"):
        print(summary["profile_note"])
    print(f"Selection policy: {summary.get('selection_policy')}")
    print(f"Limitation: {summary.get('limitation')}")
    if args.profile:
        print("Profile artifacts: profile.prof, profile_stats.json, profile_pstats.txt (cumulative times overlap, profiling adds overhead)")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
