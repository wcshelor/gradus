"""Windowed semantic extraction benchmark orchestration.

Loads MusicXML/MXL once, normalizes once, creates non-overlapping two-measure
windows (size=2, step=2, include partial final), selects each window, and calls
``build_semantic_bundle`` independently on each selection. Uses the complete
existing semantic pipeline as endpoint; excludes narration/inspection/difficulty/HTML.

Limitation: independent windows have limited musical context and may differ from
whole-score extraction. Cross-window objects are not preserved and window results
are not claimed to equal whole-score results.

Selection policy: logical_mode=starts_within, written_mode=starts_within
(attack-based). Do not silently turn carried-in sustains into new attacks.
Written notes use their own onset/duration rule. Rests are notated gaps
selected via attack semantics. Inherited staff/voice via chord continuation
is preserved because selection operates after normalization. Tie-collapsed
logical notes retain source identities; selection leaves source ScoreIR unchanged.

Measurements: monotonic wall-clock (time.monotonic) and process CPU
(time.process_time). Stages (events, tokens, gestures, objects, marking_spans,
components, micro_moments, practice_structure, evidence_validation) are nested
within per-window extraction totals and must not be summed twice.

Profiling: optional cProfile runs are separate from normal timing samples;
profiles add overhead and cumulative times overlap.

Memory: process peak RSS is process-lifetime scope with platform-specific units;
not labeled per-window or energy.

"""

from __future__ import annotations

import csv
import datetime
import hashlib
import json
import platform
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

# Repository paths
try:
    from gradus.paths import repository_root
except Exception:
    repository_root = lambda: Path(__file__).resolve().parents[2]  # type: ignore

BENCHMARK_VERSION = "1.0.0"
SELECTION_POLICY = {
    "logical_mode": "starts_within",
    "written_mode": "starts_within",
    "rest_policy": "starts_within_via_logical_mode",
    "hand_filter": None,
    "description": "Attack-based (starts_within) selection; carried-in sustains are not new attacks; written continuations independent; rests via attack semantics; inherited voice/staff preserved post-normalization.",
    "limitation": "Independent windows have limited musical context and may differ from whole-score extraction; cross-window objects not preserved; not equivalent to whole-score results.",
}

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()

def _git_info(repo_root: Path) -> dict[str, Any]:
    rev = None
    dirty = None
    try:
        rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(repo_root), text=True).strip()
    except Exception:
        rev = None
    try:
        out = subprocess.check_output(["git", "status", "--porcelain"], cwd=str(repo_root), text=True).strip()
        dirty = bool(out)
    except Exception:
        dirty = None
    return {"revision": rev, "dirty": dirty}

def _system_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "python_version": sys.version,
        "platform": platform.platform(),
        "processor": platform.processor() or None,
        "cpu_count": None,
        "machine": platform.machine(),
        "system": platform.system(),
    }
    try:
        import os
        info["cpu_count"] = os.cpu_count()
    except Exception:
        pass
    return info

def _peak_rss() -> dict[str, Any]:
    """Return peak RSS with units and scope.

    Uses resource.getrusage if available; otherwise optionally psutil, else unavailable.
    """
    scope = "process lifetime (getrusage RUSAGE_SELF)"
    # try resource
    try:
        import resource
        usage = resource.getrusage(resource.RUSAGE_SELF)
        val = usage.ru_maxrss
        # Platform units: on Linux ru_maxrss is kilobytes, on macOS bytes
        # Detect Darwin vs Linux
        system = platform.system()
        if system == "Darwin":
            units = "bytes"
        elif system == "Linux":
            units = "kilobytes"
        else:
            units = "unknown (platform-specific)"
        return {"peak_rss": int(val), "units": units, "scope": scope, "source": "resource.getrusage"}
    except Exception:
        pass
    try:
        import psutil, os
        proc = psutil.Process(os.getpid())
        mem = proc.memory_info()
        # rss in bytes
        return {"peak_rss": int(mem.rss), "units": "bytes", "scope": "current RSS (psutil Process.memory_info.rss) - not peak, process lifetime approximation", "source": "psutil"}
    except Exception:
        return {"peak_rss": None, "units": None, "scope": scope, "source": None, "note": "peak RSS unavailable on this platform"}

def _median(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return float(s[mid])
    return float((s[mid - 1] + s[mid]) / 2)

def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    # nearest-rank method
    import math
    k = math.ceil(0.95 * len(s)) - 1
    k = max(0, min(k, len(s) - 1))
    return float(s[k])

def _quantile_stats(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0, "median": None, "p95": None, "max": None, "min": None, "mean": None}
    return {
        "count": len(values),
        "median": _median(values),
        "p95": _p95(values),
        "max": float(max(values)),
        "min": float(min(values)),
        "mean": float(sum(values) / len(values)),
    }

def _classify_status(diagnostics: tuple[str, ...] | list[str], had_exception: bool) -> str:
    if had_exception:
        return "failure"
    # degraded if any diagnostic contains error marker
    # musical_objects_error, object_components_error, practice_structure_error indicate degraded
    # marking diagnostics like unmatched are okay but still count as diagnostics -> degraded? Spec: distinguish degraded from successful complete.
    # We treat any diagnostics non-empty as degraded if contains error substring, else still degraded? Spec says Extraction catches some internal errors and returns diagnostics. Preserve and distinguish degraded from successful.
    # So any diagnostics -> degraded unless empty -> success.
    # But marking_unmatched diagnostics are also diagnostics; treat as degraded per spec? We'll treat any non-empty as degraded.
    if diagnostics:
        # check if any is error-like
        has_error = any("error" in d.lower() for d in diagnostics)
        # Even without error substring, having marking diagnostics still indicates incomplete context; treat as degraded?
        # Spec says diagnostics, failures, profiled runs are distinguishable. So degraded = has diagnostics.
        return "degraded"
    return "success"

def _ensure_unique_run_dir(base: Path, timestamp: str) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    # timestamp like 2026-10-23T12_34_56
    clean = timestamp.replace(":", "-").replace(".", "-")
    candidate = base / clean
    counter = 0
    while candidate.exists():
        counter += 1
        candidate = base / f"{clean}_{counter:02d}"
    candidate.mkdir(parents=True)
    return candidate

@dataclass
class BenchmarkConfig:
    input_path: Path
    output_root: Path | None = None
    window_size: int = 2
    window_step: int = 2
    repetitions: int = 1
    warmup: int = 0
    profile: bool = False
    include_partial_final: bool = True

def run_single_repetition(
    score_path: Path,
    run_dir: Path,
    rep_index: int,
    *,
    window_size: int = 2,
    window_step: int = 2,
    include_partial_final: bool = True,
    enable_stage_timing: bool = True,
    profile: bool = False,
) -> dict[str, Any]:
    """Run one benchmark repetition; write per-window artifacts into run_dir/rep_{idx} or directly.

    Returns dict with timings and per-window records.
    """
    import time as _time

    from gradus.io.musicxml import load_musicxml_document
    from gradus.normalize.converters import build_score_ir
    from gradus.temporal.windows import MeasureWindowSpec, build_measure_regions
    from gradus.temporal.selection import select_region
    from gradus.score_understanding import build_semantic_bundle

    # Timers
    wall_total_start = _time.monotonic()
    cpu_total_start = _time.process_time()

    # -- Input loading --
    t_wall = _time.monotonic()
    t_cpu = _time.process_time()
    load_wall_start = t_wall
    load_cpu_start = t_cpu
    document = load_musicxml_document(score_path)
    load_wall = _time.monotonic() - load_wall_start
    load_cpu = _time.process_time() - load_cpu_start

    # Determine format/size
    suffix = score_path.suffix.lower()
    try:
        fsize = score_path.stat().st_size
    except Exception:
        fsize = None
    compressed = document.compressed
    input_format = suffix.lstrip(".")
    if compressed:
        input_format += "+compressed_mxl"

    # -- Normalization --
    norm_wall_start = _time.monotonic()
    norm_cpu_start = _time.process_time()
    score_ir = build_score_ir(document)
    norm_wall = _time.monotonic() - norm_wall_start
    norm_cpu = _time.process_time() - norm_cpu_start

    # Preserve original measure count for verification
    original_measures = list(score_ir.measures)

    # -- Region construction --
    region_wall_start = _time.monotonic()
    region_cpu_start = _time.process_time()
    spec = MeasureWindowSpec(
        size=window_size,
        step=window_step,
        final_window_behavior="include" if include_partial_final else "drop",
    )
    regions = build_measure_regions(score_ir, spec)
    region_wall = _time.monotonic() - region_wall_start
    region_cpu = _time.process_time() - region_cpu_start

    # -- Per-window selection and semantic extraction --
    per_window: list[dict[str, Any]] = []
    # For profiling: optionally profile the whole per-window loop
    profiler = None
    if profile:
        import cProfile
        profiler = cProfile.Profile()
        profiler.enable()

    # Ensure source ScoreIR unchanged: snapshot note ids and diagnostics
    source_note_ids_before = tuple(n.note_id for n in score_ir.written_notes)
    source_logical_ids_before = tuple(n.note_id for n in score_ir.logical_notes)

    selection_total_wall = 0.0
    extraction_total_wall = 0.0
    selection_total_cpu = 0.0
    extraction_total_cpu = 0.0

    # Prepare bundles dir
    # rep-specific subdir if repetitions >1 else directly in run_dir
    rep_dir = run_dir
    # Caller may handle rep separation; for simplicity, write bundles under run_dir/bundles_rep{N}
    bundles_dir = run_dir / f"bundles_rep{rep_index}" if rep_index > 0 or True else run_dir / "bundles"
    # Actually always use rep suffix to keep clarity; but single rep also uses bundles
    # To avoid confusion, use bundles/ and bundles_rep0 naming unify
    # We'll use bundles/ for rep 0 and bundles_rep{idx} for others; easier to keep one bundles/ per rep index suffix always
    # For simplicity: use run_dir / "bundles" for single-rep, and run_dir / f"bundles_rep{rep_index}" for multi
    # But to keep consistent for tests, use run_dir / "bundles"
    # We'll decide based on repetitions flag at higher level; here just use run_dir / "bundles"
    # Override: if caller passes run_dir already rep-specific, then just use bundles/
    bundles_dir = run_dir / "bundles"
    bundles_dir.mkdir(parents=True, exist_ok=True)

    per_window_stage_timings: list[dict[str, float]] = []

    any_failure = False
    for region in regions:
        sel_wall_start = _time.monotonic()
        sel_cpu_start = _time.process_time()
        selected = None
        sel_wall = 0.0
        sel_cpu = 0.0
        ext_wall = 0.0
        ext_cpu = 0.0
        stage_timings: dict[str, float] = {}
        bundle = None
        diagnostics: tuple[str, ...] = ()
        status = "success"
        had_exception = False
        error_msg: str | None = None
        try:
            selected = select_region(
                score_ir,
                region,
                logical_mode=SELECTION_POLICY["logical_mode"],
                written_mode=SELECTION_POLICY["written_mode"],
            )
            sel_wall = _time.monotonic() - sel_wall_start
            sel_cpu = _time.process_time() - sel_cpu_start
            selection_total_wall += sel_wall
            selection_total_cpu += sel_cpu

            # Extraction
            ext_wall_start = _time.monotonic()
            ext_cpu_start = _time.process_time()
            if enable_stage_timing:
                bundle = build_semantic_bundle(selected, stage_timings=stage_timings)
            else:
                bundle = build_semantic_bundle(selected)
            ext_wall = _time.monotonic() - ext_wall_start
            ext_cpu = _time.process_time() - ext_cpu_start
            extraction_total_wall += ext_wall
            extraction_total_cpu += ext_cpu
            diagnostics = tuple(bundle.diagnostics) if bundle is not None else ()
            status = _classify_status(diagnostics, False)
            if status == "failure":
                any_failure = True
        except Exception as exc:
            # Capture timings up to failure
            try:
                sel_wall = _time.monotonic() - sel_wall_start
            except Exception:
                sel_wall = 0.0
            try:
                sel_cpu = _time.process_time() - sel_cpu_start
            except Exception:
                sel_cpu = 0.0
            # If selection succeeded but extraction failed, attempt to account
            if selected is not None and bundle is None:
                # extraction failure
                try:
                    ext_wall = _time.monotonic() - ext_wall_start  # type: ignore
                except Exception:
                    ext_wall = 0.0
                try:
                    ext_cpu = _time.process_time() - ext_cpu_start  # type: ignore
                except Exception:
                    ext_cpu = 0.0
            had_exception = True
            error_msg = f"{type(exc).__name__}: {exc}"
            status = "failure"
            any_failure = True
            diagnostics = (error_msg,)
            # Ensure bundle is None or degraded
            bundle = None

        # Verify source unchanged after each iteration
        assert tuple(n.note_id for n in score_ir.written_notes) == source_note_ids_before, "source ScoreIR mutated"
        assert tuple(n.note_id for n in score_ir.logical_notes) == source_logical_ids_before, "source ScoreIR mutated"

        # Serialize bundle if available
        bundle_path: str | None = None
        if bundle is not None:
            try:
                bundle_dict = bundle.to_dict()
                # Add stage timings into serialized payload for traceability (optional)
                if enable_stage_timing:
                    bundle_dict["_stage_timings"] = dict(stage_timings)
                fname = f"window_{region.window_index:03d}_m{region.measure_start:03d}-{region.measure_end:03d}.json"
                fpath = bundles_dir / fname
                fpath.write_text(json.dumps(bundle_dict, indent=2), encoding="utf-8")
                bundle_path = str(fpath.relative_to(run_dir))
            except Exception as exc2:
                error_msg = (error_msg + f" | serialization_error: {exc2}") if error_msg else f"serialization_error: {exc2}"
                status = "failure"
                any_failure = True

        # Per-window counts
        event_count = len(bundle.events) if bundle is not None else 0
        derived_token_count = len(bundle.derived_tokens) if bundle is not None else 0
        gesture_count = len(bundle.gestures) if bundle is not None else 0
        musical_object_count = len(bundle.musical_objects) if bundle is not None else 0
        object_component_count = len(bundle.object_components) if bundle is not None else 0
        micro_moment_count = len(bundle.micro_moments) if bundle is not None else 0
        musical_passage_count = len(bundle.musical_passages) if bundle is not None else 0
        practice_unit_count = len(bundle.practice_units) if bundle is not None else 0

        rec: dict[str, Any] = {
            "window_index": region.window_index,
            "measure_start": region.measure_start,
            "measure_end": region.measure_end,
            "measure_numbers": list(region.measure_numbers),
            "start_offset": str(region.start_offset) if region.start_offset is not None else None,
            "end_offset": str(region.end_offset) if region.end_offset is not None else None,
            "start_offset_float": float(region.start_offset) if region.start_offset is not None else None,
            "end_offset_float": float(region.end_offset) if region.end_offset is not None else None,
            "selection_policy": SELECTION_POLICY,
            "selection_wall_s": sel_wall,
            "selection_cpu_s": sel_cpu,
            "extraction_wall_s": ext_wall,
            "extraction_cpu_s": ext_cpu,
            "total_window_wall_s": sel_wall + ext_wall,
            "total_window_cpu_s": sel_cpu + ext_cpu,
            "event_count": event_count,
            "derived_token_count": derived_token_count,
            "gesture_count": gesture_count,
            "musical_object_count": musical_object_count,
            "object_component_count": object_component_count,
            "micro_moment_count": micro_moment_count,
            "musical_passage_count": musical_passage_count,
            "practice_unit_count": practice_unit_count,
            "diagnostics": list(diagnostics),
            "status": status,
            "error": error_msg,
            "bundle_path": bundle_path,
            "label": region.label,
        }
        if enable_stage_timing and stage_timings:
            rec["stage_timings_wall_s"] = dict(stage_timings)
            # Also ensure sum not double counted: store total stages for documentation
        per_window.append(rec)
        per_window_stage_timings.append(dict(stage_timings))

    if profiler is not None:
        profiler.disable()

    # -- Serialization and writing overall (CSV/JSONL) timing --
    ser_wall_start = _time.monotonic()
    ser_cpu_start = _time.process_time()

    # Write per-window CSV and JSONL
    # CSV columns: window_index, measure_start, measure_end, measure_numbers, start_offset, end_offset, selection_wall_s, extraction_wall_s, total_window_wall_s, etc.
    csv_path = run_dir / "per_window_timings.csv"
    jsonl_path = run_dir / "per_window_timings.jsonl"
    # Only write if not already written? For single repetition we write; for multi we will merge later.
    # Here we write per-rep files if multiple reps; but for single we write main files.
    # For multi-rep case, caller will handle aggregated; we still write rep-specific files to avoid overwrite.
    # So we check if repetitions >1 scenario: use rep-specific naming
    # We don't have that info here; write generically and caller may rename.
    # Write files:
    fieldnames = [
        "window_index", "measure_start", "measure_end", "measure_numbers",
        "start_offset", "end_offset",
        "selection_wall_s", "selection_cpu_s", "extraction_wall_s", "extraction_cpu_s",
        "total_window_wall_s", "total_window_cpu_s",
        "event_count", "derived_token_count", "gesture_count", "musical_object_count",
        "object_component_count", "micro_moment_count", "musical_passage_count", "practice_unit_count",
        "status", "diagnostics", "bundle_path", "label",
    ]
    # If stage timings present, add columns for each stage?
    # We'll keep stage timings in JSONL only.
    try:
        with csv_path.open("w", newline="", encoding="utf-8") as cf:
            writer = csv.DictWriter(cf, fieldnames=fieldnames)
            writer.writeheader()
            for rec in per_window:
                row = {k: rec.get(k) for k in fieldnames}
                # Convert measure_numbers list to string
                if isinstance(row["measure_numbers"], list):
                    row["measure_numbers"] = "-".join(row["measure_numbers"])
                if isinstance(row["diagnostics"], list):
                    row["diagnostics"] = ";".join(row["diagnostics"])
                writer.writerow(row)
        with jsonl_path.open("w", encoding="utf-8") as jf:
            for rec in per_window:
                jf.write(json.dumps(rec) + "\n")
    except Exception:
        pass

    ser_wall = _time.monotonic() - ser_wall_start
    ser_cpu = _time.process_time() - ser_cpu_start

    # -- Total --
    total_wall = _time.monotonic() - wall_total_start
    total_cpu = _time.process_time() - cpu_total_start

    # Peak RSS
    peak = _peak_rss()

    # Build summary
    summary: dict[str, Any] = {
        "rep_index": rep_index,
        "input_path": str(score_path),
        "input_format": input_format,
        "input_size_bytes": fsize,
        "source_sha256": _sha256(score_path),
        "load_wall_s": load_wall,
        "load_cpu_s": load_cpu,
        "normalization_wall_s": norm_wall,
        "normalization_cpu_s": norm_cpu,
        "region_construction_wall_s": region_wall,
        "region_construction_cpu_s": region_cpu,
        "selection_total_wall_s": selection_total_wall,
        "selection_total_cpu_s": selection_total_cpu,
        "extraction_total_wall_s": extraction_total_wall,
        "extraction_total_cpu_s": extraction_total_cpu,
        "serialization_wall_s": ser_wall,
        "serialization_cpu_s": ser_cpu,
        "total_wall_s": total_wall,
        "total_cpu_s": total_cpu,
        "window_count": len(regions),
        "measures_total": len(original_measures),
        "measure_indices_covered": sorted({r.measure_start for r in regions} | {r.measure_end for r in regions}) if regions else [],
        "per_window": per_window,
        "peak_rss": peak,
        "selection_policy": SELECTION_POLICY,
        "benchmark_version": BENCHMARK_VERSION,
        "any_failure": any_failure,
        "stage_timings_note": "Stage timings are nested within extraction totals and must not be summed twice; profiling adds overhead and cumulative times overlap.",
    }

    # If profiling, save artifacts
    profile_info: dict[str, Any] | None = None
    if profiler is not None:
        import pstats, io
        prof_path = run_dir / "profile.prof"
        try:
            profiler.dump_stats(str(prof_path))
        except Exception:
            prof_path = None
        # Build stats JSON
        s = io.StringIO()
        try:
            ps = pstats.Stats(profiler, stream=s)
            ps.sort_stats("cumulative")
            ps.print_stats(30)
            text_stats = s.getvalue()
        except Exception as exc:
            text_stats = f"pstats error: {exc}"
        # Machine-readable stats: call counts, self time, cumulative time per function
        func_stats: list[dict[str, Any]] = []
        try:
            ps2 = pstats.Stats(profiler)
            for func, (cc, nc, tt, ct, callers) in ps2.stats.items():
                # func is (filename, lineno, funcname)
                func_stats.append({
                    "file": func[0],
                    "line": func[1],
                    "function": func[2],
                    "primitive_calls": cc,
                    "total_calls": nc,
                    "tottime": tt,
                    "cumtime": ct,
                })
            # Sort by cumtime descending
            func_stats.sort(key=lambda x: x["cumtime"], reverse=True)
        except Exception as exc:
            func_stats = [{"error": str(exc)}]
        stats_json_path = run_dir / "profile_stats.json"
        try:
            stats_json_path.write_text(json.dumps({"text": text_stats, "functions": func_stats[:200]}, indent=2), encoding="utf-8")
        except Exception:
            pass
        # Also write pstats text
        pstats_txt_path = run_dir / "profile_pstats.txt"
        try:
            pstats_txt_path.write_text(text_stats, encoding="utf-8")
        except Exception:
            pass
        profile_info = {
            "prof_path": str(prof_path.relative_to(run_dir)) if prof_path and prof_path.exists() else None,
            "stats_json": str(stats_json_path.relative_to(run_dir)) if stats_json_path.exists() else None,
            "pstats_txt": str(pstats_txt_path.relative_to(run_dir)) if pstats_txt_path.exists() else None,
            "note": "cProfile adds overhead; cumulative times overlap; separate from normal timing samples.",
        }
        summary["profile"] = profile_info
        summary["profile_note"] = "Profiling run separate from normal timing samples; do not mix for performance comparison."

    return summary

def run_benchmark(
    input_path: str | Path,
    output_root: str | Path | None = None,
    *,
    window_size: int = 2,
    window_step: int = 2,
    repetitions: int = 1,
    warmup: int = 0,
    profile: bool = False,
    include_partial_final: bool = True,
) -> tuple[Path, dict[str, Any], int]:
    """Orchestrate reproducible benchmark.

    Returns (run_dir, summary, exit_code). Exit code nonzero if any window failed.
    """
    input_path = Path(input_path).expanduser().resolve()
    if not input_path.is_file():
        raise FileNotFoundError(input_path)
    repo_root = repository_root()
    if output_root is None:
        output_root = repo_root / "artifacts" / "runs" / "semantic_extraction"
    else:
        output_root = Path(output_root).expanduser().resolve()
    output_root.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    run_dir = _ensure_unique_run_dir(output_root, timestamp)
    # Also create timestamped name with human-readable? Use _ensure_unique_run_dir already.

    # Collect system/git info once
    system_info = _system_info()
    git_info = _git_info(repo_root)
    command = " ".join(sys.argv)
    fsize = input_path.stat().st_size if input_path.exists() else None
    sha = _sha256(input_path)

    # Run repetitions
    all_reps: list[dict[str, Any]] = []
    warmup_samples: list[dict[str, Any]] = []
    measured_samples: list[dict[str, Any]] = []
    exit_code = 0

    # For repetition timing stats: collect total_wall_s per rep
    total_walls: list[float] = []
    total_walls_all: list[float] = []

    # Determine if we need to do profile as separate run after normal repetitions
    # Normal runs first (without profiling overhead)
    for rep in range(repetitions + warmup):
        is_warmup = rep < warmup
        # For warmup, we still write into run_dir but mark as warmup; use rep index
        # Use temporary subdir for warmup? Simpler to run and not retain bundles for warmup? But spec says retain every sample and label warm_up exclusion explicitly. So retain.
        rep_summary = run_single_repetition(
            input_path,
            run_dir / f"rep_{rep:02d}" if (repetitions + warmup) > 1 else run_dir,
            rep_index=rep,
            window_size=window_size,
            window_step=window_step,
            include_partial_final=include_partial_final,
            enable_stage_timing=True,
            profile=False,
        )
        all_reps.append(rep_summary)
        total_walls_all.append(rep_summary["total_wall_s"])
        if is_warmup:
            warmup_samples.append(rep_summary)
        else:
            measured_samples.append(rep_summary)
            total_walls.append(rep_summary["total_wall_s"])
        if rep_summary.get("any_failure"):
            exit_code = 2  # extraction failure

    # Profiling run separate (if requested) — do not include in normal timing stats
    profile_summary: dict[str, Any] | None = None
    if profile:
        # Run one additional profiled repetition in separate dir
        prof_dir = run_dir / "profile_run"
        prof_dir.mkdir(parents=True, exist_ok=True)
        profile_summary = run_single_repetition(
            input_path,
            prof_dir,
            rep_index=0,
            window_size=window_size,
            window_step=window_step,
            include_partial_final=include_partial_final,
            enable_stage_timing=True,
            profile=True,
        )
        # Move profile artifacts to top-level run_dir for visibility?
        # Copy profile files to run_dir
        for fname in ["profile.prof", "profile_stats.json", "profile_pstats.txt"]:
            src = prof_dir / fname
            if src.exists():
                try:
                    dst = run_dir / fname
                    dst.write_bytes(src.read_bytes())
                except Exception:
                    pass
        # Also copy per_window csv/jsonl?
        # Not needed.

    # Build aggregated summary
    agg: dict[str, Any] = {
        "benchmark_version": BENCHMARK_VERSION,
        "timestamp_utc": timestamp,
        "command": command,
        "configuration": {
            "input_path": str(input_path),
            "window_size": window_size,
            "window_step": window_step,
            "include_partial_final": include_partial_final,
            "repetitions": repetitions,
            "warmup": warmup,
            "profile": profile,
            "selection_policy": SELECTION_POLICY,
        },
        "source": {
            "path": str(input_path),
            "sha256": sha,
            "size_bytes": fsize,
            "format": input_path.suffix.lower().lstrip("."),
        },
        "system": system_info,
        "git": git_info,
        "run_dir": str(run_dir),
        "repetitions": {
            "total_requested": repetitions,
            "warmup_excluded": warmup,
            "measured_count": len(measured_samples),
            "warmup_count": len(warmup_samples),
            "note": "Warm-up repetitions are excluded from aggregated timing statistics; a fresh process is not an OS-cold-cache measurement.",
        },
        "timing_aggregates": {
            "total_wall_s": _quantile_stats(total_walls),
            "total_wall_s_all_including_warmup": _quantile_stats(total_walls_all),
        },
        "per_repetition": all_reps,
        "profile_run": profile_summary,
        "peak_rss": all_reps[-1].get("peak_rss") if all_reps else _peak_rss(),
        "selection_policy": SELECTION_POLICY,
        "limitation": SELECTION_POLICY["limitation"],
        "stage_timings_note": "Stage timings are nested within extraction totals and must not be summed twice.",
        "profile_note": "If profiling was requested, cProfile run is separate from normal timing samples; cumulative times overlap and profiling adds overhead." if profile else None,
        "exit_code": exit_code,
    }

    # Also compute per-window slowest across measured reps (median? but report observed)
    if measured_samples:
        # For each window index, collect extraction wall times
        window_indices = {rec["window_index"] for rep in measured_samples for rec in rep["per_window"]}
        slowest: list[dict[str, Any]] = []
        for wi in sorted(window_indices):
            vals: list[float] = []
            for rep in measured_samples:
                for rec in rep["per_window"]:
                    if rec["window_index"] == wi:
                        vals.append(rec["total_window_wall_s"])
            if vals:
                slowest.append({"window_index": wi, "timings": _quantile_stats(vals), "samples": vals})
        # Sort by median descending
        slowest_sorted = sorted(slowest, key=lambda x: (x["timings"]["median"] or 0), reverse=True)
        agg["slowest_windows_by_median"] = slowest_sorted[:5]

        # Coverage verification: every measure covered exactly once with default settings
        # Check using first measured rep
        first_rep = measured_samples[0]
        measures_covered = []
        for rec in first_rep["per_window"]:
            measures_covered.extend(range(rec["measure_start"], rec["measure_end"] + 1))
        # Count occurrences
        from collections import Counter
        cnt = Counter(measures_covered)
        coverage_ok = all(v == 1 for v in cnt.values())
        # Also check that covered set equals total measures
        total_measures = first_rep["measures_total"]
        expected_indices = list(range(1, total_measures + 1))
        covered_sorted = sorted(cnt.keys())
        agg["coverage_check"] = {
            "every_measure_covered_exactly_once": coverage_ok and covered_sorted == expected_indices,
            "total_measures": total_measures,
            "window_count": len(first_rep["per_window"]),
            "covered_measure_indices": covered_sorted,
            "duplicates": {k: v for k, v in cnt.items() if v != 1},
        }

    # Write run metadata and summary JSON
    metadata_path = run_dir / "run_metadata.json"
    summary_path = run_dir / "summary.json"
    try:
        metadata_path.write_text(json.dumps({k: v for k, v in agg.items() if k != "per_repetition"}, indent=2, default=str), encoding="utf-8")
    except Exception:
        pass
    try:
        summary_path.write_text(json.dumps(agg, indent=2, default=str), encoding="utf-8")
    except Exception:
        pass

    # Also write per-window aggregated CSV for measured reps? Already per-rep files exist; create top-level aggregated JSONL for first measured rep
    if measured_samples:
        # Copy first measured rep's per_window files to top level for convenience
        first_rep_dir = run_dir / f"rep_{warmup:02d}" if (repetitions + warmup) > 1 else run_dir
        for fname in ["per_window_timings.csv", "per_window_timings.jsonl"]:
            src = first_rep_dir / fname
            if src.exists():
                dst = run_dir / fname
                if not dst.exists():
                    try:
                        dst.write_bytes(src.read_bytes())
                    except Exception:
                        pass
        # Also ensure bundles are at run_dir/bundles for single rep case
        if (repetitions + warmup) == 1:
            # bundles already at run_dir/bundles
            pass
        else:
            # For multi-rep, ensure top-level bundles points to first measured rep's bundles for convenience? Copy not needed.
            pass

    return run_dir, agg, exit_code

