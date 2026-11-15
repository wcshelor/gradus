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


def _write_run_index(run_dir: Path, agg: dict, first_measured: dict, warmup_rep: int) -> None:
    """Write run-level Markdown index linking window bundles and reviews."""
    # Determine reviews base dir for first measured rep
    if first_measured is None:
        return
    # reviews are in run_dir/reviews or run_dir/rep_XX/reviews
    # Try to locate reviews base for that rep
    rep_idx = first_measured.get("rep_index", warmup_rep)
    # For multi-rep case, reviews are in run_dir/rep_XX/reviews
    candidate_dirs = [
        run_dir / f"rep_{rep_idx:02d}" / "reviews",
        run_dir / "reviews",
    ]
    reviews_base = None
    for cand in candidate_dirs:
        if cand.exists():
            reviews_base = cand
            break
    # Build index content
    lines: list[str] = []
    lines.append(f"# Run Index — {run_dir.name}")
    lines.append("")
    lines.append(f"Source: `{agg['source']['path']}` (SHA {agg['source']['sha256'][:12]}…, {agg['source']['size_bytes']} bytes, format {agg['source']['format']})")
    lines.append(f"Configuration: window size={agg['configuration']['window_size']}, step={agg['configuration']['window_step']}, partial={'keep' if agg['configuration']['include_partial_final'] else 'drop'}")
    lines.append(f"Analysis scope: {agg.get('analysis_scope', 'independent_window')} — {agg.get('limitation', '')}")
    lines.append(f"Data path: {agg.get('data_path', '')}")
    lines.append(f"Scope note: {agg.get('review_note', '')}")
    lines.append(f"Reviews generated for rep {agg.get('reviews_generated_for_rep')} (first measured); warmups/profiling not duplicated.")
    lines.append("")
    lines.append(f"Repetitions: {agg['repetitions']['measured_count']} measured, {agg['repetitions']['warmup_count']} warmup excluded. {agg['repetitions']['note']}")
    tw = agg.get("timing_aggregates", {}).get("total_wall_s", {})
    lines.append(f"Total wall median/p95/max over {tw.get('count',0)} reps: {tw.get('median')} / {tw.get('p95')} / {tw.get('max')} s")
    # Per-rep timing breakdown from first measured
    fm = first_measured
    lines.append(f"First measured rep timings: load {fm.get('load_wall_s',0):.4f}s, norm {fm.get('normalization_wall_s',0):.4f}s, region {fm.get('region_construction_wall_s',0):.4f}s, selection {fm.get('selection_total_wall_s',0):.4f}s, extraction {fm.get('extraction_total_wall_s',0):.4f}s, bundle serialization {fm.get('bundle_serialization_wall_s',0):.4f}s, csv {fm.get('csv_serialization_wall_s',0):.4f}s, review {fm.get('review_generation_wall_s',0):.4f}s, total {fm.get('total_wall_s',0):.4f}s")
    lines.append("")
    lines.append(f"Coverage: {agg.get('coverage_check', {}).get('every_measure_covered_exactly_once', '?')} — {agg.get('coverage_check', {}).get('window_count', '?')} windows, {agg.get('coverage_check', {}).get('total_measures', '?')} measures")
    lines.append("")
    lines.append("## Windows")
    lines.append("")
    lines.append("| Window | Indices | Printed labels | Bundle | Review | Status | Extraction (s) | Bundle ser (s) | Review (s) | Events | Objects |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for rec in fm.get("per_window", []):
        wi = rec["window_index"]
        indices = f"{rec['measure_start']}-{rec['measure_end']}" if rec["measure_start"] != rec["measure_end"] else str(rec["measure_start"])
        printed = "-".join(rec["measure_numbers"]) if rec["measure_numbers"] else "?"
        # Show both where they differ
        printed_disp = printed
        if printed != indices:
            printed_disp = f"{printed} (indices {indices})"
            indices_disp = indices
        else:
            indices_disp = indices
            printed_disp = printed
        bundle_link = f"[{rec['bundle_path']}]({rec['bundle_path']})" if rec.get("bundle_path") else "—"
        # Determine review link: look for reviews_base
        review_link = "—"
        if rec.get("review_path"):
            # rec review_path is relative to run_dir (e.g., reviews/window_000_.../review.md)
            # Need to make relative to index location (run_dir)
            # If multi-rep, rec review_path may be relative to rep dir, not run_dir. Adjust.
            rp = rec["review_path"]
            # If first measured is in rep_XX, its review_path is relative to that rep dir; we need to prefix rep dir
            if (len(agg["per_repetition"]) > 1):
                # rep dir prefix
                rep_dir_name = f"rep_{fm.get('rep_index',0):02d}"
                # If reviews are in rep dir, link should include that prefix
                if not rp.startswith(rep_dir_name):
                    rp = f"{rep_dir_name}/{rp}"
            review_link = f"[{rp}]({rp})"
        elif reviews_base and (reviews_base / f"window_{wi:03d}_" ).exists():
            # Fallback try to find
            review_link = "—"
        status = rec.get("status", "?")
        if rec.get("serialization_status") == "failure":
            status += "/serialization_failure"
        review_status = rec.get("review_status", "?")
        combined_status = f"{status}/{review_status}" if review_status not in ("skipped_disabled","skipped") else status
        extraction = f"{rec.get('extraction_wall_s',0):.4f}"
        bundle_ser = f"{rec.get('bundle_serialization_wall_s',0):.4f}"
        review = f"{rec.get('review_generation_wall_s',0):.4f}"
        events = rec.get("event_count", "?")
        objs = rec.get("musical_object_count", "?")
        lines.append(f"| {wi} | {indices_disp} | {printed_disp} | {bundle_link} | {review_link} | {combined_status} | {extraction} | {bundle_ser} | {review} | {events} | {objs} |")
    lines.append("")
    lines.append("Notes: Extraction and review timings are separate; stage timings are nested within extraction and must not be summed twice. Objects crossing window boundaries may be truncated or undetected. Uses measure indices for coverage; printed labels shown separately.")
    # Write index.md
    idx_path = run_dir / "index.md"
    idx_path.write_text("\n".join(lines), encoding="utf-8")
    # Also add to agg for metadata
    agg["index_path"] = str(idx_path.relative_to(run_dir))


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
    generate_reviews: bool = False,
    reviews_base_dir: Path | None = None,
    source_label: str | None = None,
    analysis_scope: str = "independent_window",
    verbose: bool = False,
    generate_object_notation: bool = False,
    notation_occurrence_ids: tuple[str, ...] | None = None,
    notation_view: str = "context",
) -> dict[str, Any]:
    """Run one benchmark repetition; write per-window artifacts into run_dir.

    Returns dict with timings and per-window records. When ``generate_reviews``
    is True, also renders debug reviews from the exact extracted bundles
    (without re-extraction) into ``reviews_base_dir`` or ``run_dir/reviews``.
    """
    import time as _time

    if notation_view not in ("context", "isolated"):
        raise ValueError("notation_view must be context or isolated")

    from gradus.io.musicxml import load_musicxml_document
    from gradus.normalize.converters import build_score_ir
    from gradus.temporal.windows import MeasureWindowSpec, build_measure_regions
    from gradus.temporal.selection import select_region
    from gradus.score_understanding import build_semantic_bundle

    if verbose:
        print(f"Repetition {rep_index + 1}: loading {score_path}", flush=True)
        print(f"Output: {run_dir}", flush=True)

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
    if verbose:
        print(f"Ready: {len(regions)} windows (size={window_size}, step={window_step})", flush=True)

    # -- Notation source index (reuse once per repetition) --
    notation_source_index = None
    notation_index_wall = 0.0
    notation_index_cpu = 0.0
    if generate_object_notation:
        idx_start = _time.monotonic()
        idx_cpu_start = _time.process_time()
        try:
            from gradus.output.object_notation import build_notation_source as _build_notation_source

            notation_source_index = _build_notation_source(document, score_ir)
        except Exception as exc:
            # Notation indexing failure: report but keep ordinary analysis usable
            if verbose:
                print(f"warning: notation source index failed: {exc}", flush=True)
            notation_source_index = None
        notation_index_wall = _time.monotonic() - idx_start
        notation_index_cpu = _time.process_time() - idx_cpu_start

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
    bundle_serialization_total_wall = 0.0
    bundle_serialization_total_cpu = 0.0
    review_generation_total_wall = 0.0
    review_generation_total_cpu = 0.0
    notation_total_wall = 0.0
    notation_total_cpu = 0.0

    bundles_dir = run_dir / "bundles"
    bundles_dir.mkdir(parents=True, exist_ok=True)
    # Reviews base dir
    if generate_reviews:
        if reviews_base_dir is None:
            reviews_base_dir = run_dir / "reviews"
        reviews_base_dir.mkdir(parents=True, exist_ok=True)
    else:
        reviews_base_dir = None

    per_window_stage_timings: list[dict[str, float]] = []

    any_failure = False
    any_review_failure = False
    any_serialization_failure = False
    any_notation_failure = False
    for region in regions:
        sel_wall_start = _time.monotonic()
        sel_cpu_start = _time.process_time()
        selected = None
        sel_wall = 0.0
        sel_cpu = 0.0
        ext_wall = 0.0
        ext_cpu = 0.0
        bundle_ser_wall = 0.0
        bundle_ser_cpu = 0.0
        review_wall = 0.0
        review_cpu = 0.0
        stage_timings: dict[str, float] = {}
        bundle = None
        diagnostics: tuple[str, ...] = ()
        status = "success"
        review_status = "skipped"
        review_path: str | None = None
        bundle_path: str | None = None
        fpath: Path | None = None
        had_exception = False
        error_msg: str | None = None
        review_error: str | None = None
        serialization_status = "skipped_extraction_failed"
        serialization_error: str | None = None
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

            # Extraction (only bundle building, no serialization)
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
            try:
                sel_wall = _time.monotonic() - sel_wall_start
            except Exception:
                sel_wall = 0.0
            try:
                sel_cpu = _time.process_time() - sel_cpu_start
            except Exception:
                sel_cpu = 0.0
            if selected is not None and bundle is None:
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
            bundle = None

        # Verify source unchanged after each iteration
        assert tuple(n.note_id for n in score_ir.written_notes) == source_note_ids_before, "source ScoreIR mutated"
        assert tuple(n.note_id for n in score_ir.logical_notes) == source_logical_ids_before, "source ScoreIR mutated"

        # Serialize bundle if available (timed separately, not inflating extraction)
        if bundle is not None:
            ser_start = _time.monotonic()
            ser_cpu_start = _time.process_time()
            try:
                bundle_dict = bundle.to_dict()
                if enable_stage_timing:
                    bundle_dict["_stage_timings"] = dict(stage_timings)
                bundle_dict["_analysis_scope"] = analysis_scope
                fname = f"window_{region.window_index:03d}_m{region.measure_start:03d}-{region.measure_end:03d}.json"
                fpath = bundles_dir / fname
                fpath.write_text(json.dumps(bundle_dict, indent=2), encoding="utf-8")
                bundle_path = str(fpath.relative_to(run_dir))
                serialization_status = "success"
            except Exception as exc2:
                serialization_status = "failure"
                serialization_error = f"{type(exc2).__name__}: {exc2}"
                any_serialization_failure = True
                # Preserve successful extraction and allow its review to render.
                # Remove an incomplete JSON file rather than advertise it as a bundle.
                if fpath is not None:
                    try:
                        fpath.unlink(missing_ok=True)
                    except OSError:
                        pass
            bundle_ser_wall = _time.monotonic() - ser_start
            bundle_ser_cpu = _time.process_time() - ser_cpu_start
            bundle_serialization_total_wall += bundle_ser_wall
            bundle_serialization_total_cpu += bundle_ser_cpu

        # Review generation from exact bundle (no re-extraction)
        if generate_reviews and bundle is not None and status != "failure":
            rev_start = _time.monotonic()
            rev_cpu_start = _time.process_time()
            try:
                from experiments.score_understanding.review import render_review as _render_review
                # Use generic source-derived label
                label = source_label or score_path.stem
                # Target bounds: measure indices as "a-b" string; also pass printed numbers for display
                measures_str = f"{region.measure_start}-{region.measure_end}" if region.measure_start != region.measure_end else str(region.measure_start)
                # Output folder per window, generic name
                window_review_dir = (reviews_base_dir / f"window_{region.window_index:03d}_m{'-'.join(region.measure_numbers) or str(region.measure_start)}") if reviews_base_dir is not None else None
                if window_review_dir is not None:
                    window_review_dir.mkdir(parents=True, exist_ok=True)
                    _render_review(
                        bundle,
                        source=score_path,
                        source_label=label,
                        measures=measures_str,
                        output_dir=window_review_dir,
                        flagged=None,
                        analysis_scope=analysis_scope,
                        measure_numbers=tuple(region.measure_numbers),
                    )
                    # Record relative path to review.md / index.html
                    review_path = str((window_review_dir / "review.md").relative_to(run_dir))
                    # Also consider index.html
                    review_status = "success"
                else:
                    review_status = "skipped"
            except Exception as exc3:
                review_error = f"{type(exc3).__name__}: {exc3}"
                review_status = "failure"
                any_review_failure = True
                # Do not erase bundle; keep bundle_path
            review_wall = _time.monotonic() - rev_start
            review_cpu = _time.process_time() - rev_cpu_start
            review_generation_total_wall += review_wall
            review_generation_total_cpu += review_cpu
        elif generate_reviews and bundle is None:
            review_status = "skipped_bundle_failed"
        elif not generate_reviews:
            review_status = "skipped_disabled"

        # Object notation generation (reuse source_index, no reload per window/object)
        notation_wall = 0.0
        notation_cpu = 0.0
        notation_status = "skipped_disabled"
        notation_error: str | None = None
        notation_artifact_dir: str | None = None
        notation_object_count = 0
        notation_cache_hits = 0
        if generate_object_notation and bundle is not None and status != "failure":
            if not generate_reviews:
                notation_status = "skipped_no_reviews"
                notation_error = "object notation requires reviews"
            elif notation_source_index is None:
                notation_status = "failure"
                notation_error = "notation source index unavailable"
                any_notation_failure = True
            else:
                not_start = _time.monotonic()
                not_cpu_start = _time.process_time()
                try:
                    from gradus.output.object_notation import build_object_excerpt as _build_excerpt
                    from gradus.output.notation_renderer import render_excerpt as _render_excerpt

                    # Determine target occurrence IDs (bundle-scoped)
                    from experiments.score_understanding.presentation import build_review_groups, presentation_notation_bundle
                    presentation_groups = build_review_groups(bundle.musical_objects, bundle.events, bundle.musical_passages)
                    notation_bundle = presentation_notation_bundle(bundle, presentation_groups)
                    available_ids = [o.occurrence_id for o in notation_bundle.musical_objects]
                    if notation_occurrence_ids is not None:
                        requested = list(notation_occurrence_ids)
                        unknown = [oid for oid in requested if oid not in available_ids]
                        if unknown:
                            notation_status = "failure"
                            notation_error = f"unknown occurrence_ids {unknown} (available {available_ids[:3]} ...)"
                            any_notation_failure = True
                        else:
                            target_ids = requested
                    else:
                        target_ids = available_ids
                    if notation_status != "failure":
                        # window_review_dir already defined if reviews were generated
                        window_review_dir = None
                        if generate_reviews and reviews_base_dir is not None:
                            window_review_dir = reviews_base_dir / f"window_{region.window_index:03d}_m{'-'.join(region.measure_numbers) or str(region.measure_start)}"
                        notation_dir = None
                        if window_review_dir is not None and window_review_dir.exists():
                            notation_dir = window_review_dir / "notation"
                            notation_dir.mkdir(parents=True, exist_ok=True)
                        # Try to instantiate Verovio renderer once per repetition (lazy); reuse via closure
                        # For now instantiate per window but Verovio toolkit reuses internally per render_excerpt; we keep one per window for simplicity
                        # Use injected renderer if available; otherwise lazy Verovio
                        renderer = None  # let render_excerpt lazy create Verovio
                        # However we should reuse one toolkit per serial rendering session for speed
                        # We'll create a single renderer for this window's objects
                        if notation_dir is not None:
                            try:
                                from gradus.output.notation_renderer import VerovioRenderer

                                renderer = VerovioRenderer()
                                # trigger init once to measure first setup
                                _ = renderer.version
                            except Exception:
                                renderer = None
                        inventory: dict[str, Any] = {
                            "source_hash": notation_source_index.source_hash if notation_source_index else None,
                            "selected_part_id": notation_source_index.selected_part_id if notation_source_index else None,
                            "builder_version": notation_source_index.builder_version if notation_source_index else None,
                            "window_index": region.window_index,
                            "measure_numbers": list(region.measure_numbers),
                            "objects": [],
                        }
                        had_notation_error = False
                        for oid in target_ids:
                            excerpt = _build_excerpt(notation_source_index, notation_bundle, oid, options={"mode": notation_view})
                            # Write MusicXML + manifest regardless of render success
                            safe_oid = __import__("hashlib").sha256(oid.encode()).hexdigest()[:12]
                            if notation_dir is not None:
                                mxml_path = notation_dir / f"object_{safe_oid}.musicxml"
                                manifest_path = notation_dir / f"object_{safe_oid}.json"
                                if excerpt.musicxml:
                                    mxml_path.write_text(excerpt.musicxml, encoding="utf-8")
                                    manifest_path.write_text(json.dumps(excerpt.manifest, indent=2), encoding="utf-8")
                                else:
                                    # still write manifest for invalid
                                    manifest_path.write_text(json.dumps(excerpt.manifest, indent=2), encoding="utf-8")
                                    had_notation_error = True
                            # Render SVG if possible and excerpt success
                            svg_rel = None
                            render_diag = None
                            cache_hit = False
                            if excerpt.status == "success" and notation_dir is not None:
                                try:
                                    result = _render_excerpt(excerpt, output_dir=notation_dir, renderer=renderer)
                                    if result.status in ("success", "cache_hit"):
                                        svg_rel = str(result.svg_path.relative_to(window_review_dir)) if result.svg_path and window_review_dir else None
                                        cache_hit = result.cache_hit
                                        if result.cache_hit:
                                            notation_cache_hits += 1
                                    else:
                                        render_diag = ";".join(result.diagnostics)
                                        had_notation_error = True
                                except Exception as rex:
                                    render_diag = f"{type(rex).__name__}: {rex}"
                                    had_notation_error = True
                            elif excerpt.status != "success":
                                had_notation_error = True
                                render_diag = ";".join(excerpt.diagnostics)
                            inventory["objects"].append({
                                "occurrence_id": oid,
                                "status": excerpt.status,
                                "view_mode": excerpt.manifest.get("view_mode", notation_view),
                                "validation": excerpt.manifest.get("validation"),
                                "render_diag": render_diag,
                                "cache_hit": cache_hit,
                                "svg": svg_rel,
                                "manifest": f"notation/object_{safe_oid}.json" if notation_dir else None,
                                "musicxml": f"notation/object_{safe_oid}.musicxml" if notation_dir and excerpt.musicxml else None,
                            })
                            notation_object_count += 1
                        if notation_dir is not None:
                            (notation_dir / "object_notation.json").write_text(json.dumps(inventory, indent=2), encoding="utf-8")
                            notation_artifact_dir = str(notation_dir.relative_to(run_dir)) if notation_dir else None
                            # Patch review.md to embed notation links (relative SVG image links)
                            try:
                                if window_review_dir is not None and (window_review_dir / "review.md").exists():
                                    review_md = window_review_dir / "review.md"
                                    text = review_md.read_text(encoding="utf-8")
                                    from experiments.score_understanding.review import embed_object_notation_markdown
                                    review_md.write_text(embed_object_notation_markdown(text, inventory), encoding="utf-8")
                                # Also patch HTML to include notation section (simple insertion before </body>)
                                if window_review_dir is not None and (window_review_dir / "index.html").exists():
                                    html_path = window_review_dir / "index.html"
                                    html_text = html_path.read_text(encoding="utf-8")
                                    from experiments.score_understanding.review import embed_object_notation_html
                                    html_text = embed_object_notation_html(html_text, inventory)
                                    notation_html = "<details><summary>All score-context notation assets</summary><p>Generated once per occurrence or presentation union; SVG links reuse cache.</p><ul>"
                                    for obj in inventory["objects"]:
                                        oid = obj["occurrence_id"]
                                        svg = obj.get("svg")
                                        mxml = obj.get("musicxml")
                                        manifest = obj.get("manifest")
                                        # escape
                                        import html as _html
                                        oid_esc = _html.escape(oid, quote=True)
                                        label_esc = _html.escape(oid, quote=False)
                                        if svg:
                                            notation_html += f'<li><code>{oid_esc}</code> ({_html.escape(obj["status"])})<br><img src="{_html.escape(svg, quote=True)}" alt="Notation for {label_esc}" style="max-width:100%"><br><a href="{_html.escape(mxml or "", quote=True)}">MusicXML</a> <a href="{_html.escape(manifest or "", quote=True)}">manifest</a></li>'
                                        else:
                                            diag = _html.escape(obj.get("render_diag") or obj.get("status") or "", quote=False)
                                            notation_html += f'<li><code>{oid_esc}</code> ({_html.escape(obj["status"])}) — no SVG: {diag} <a href="{_html.escape(mxml or "", quote=True)}">MusicXML</a></li>'
                                    notation_html += "</ul></details>"
                                    if "</body>" in html_text:
                                        html_text = html_text.replace("</body>", notation_html + "</body>")
                                    else:
                                        html_text += notation_html
                                    html_path.write_text(html_text, encoding="utf-8")
                            except Exception as e:
                                # Do not fail whole window on patch error; diagnostic
                                if verbose:
                                    print(f"warning: failed to patch review with notation: {e}", flush=True)
                        if had_notation_error:
                            notation_status = "degraded"
                            any_notation_failure = True
                        else:
                            notation_status = "success"
                        # If no objects (empty target) treat as success with 0
                        if not target_ids:
                            notation_status = "success"
                except Exception as excn:
                    notation_status = "failure"
                    notation_error = f"{type(excn).__name__}: {excn}"
                    any_notation_failure = True
                notation_wall = _time.monotonic() - not_start
                notation_cpu = _time.process_time() - not_cpu_start
                notation_total_wall += notation_wall
                notation_total_cpu += notation_cpu
        else:
            # No notation requested or bundle failed
            if generate_object_notation and bundle is not None and status == "failure":
                notation_status = "skipped_bundle_failed"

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
            "analysis_scope": analysis_scope,
            "selection_wall_s": sel_wall,
            "selection_cpu_s": sel_cpu,
            "extraction_wall_s": ext_wall,
            "extraction_cpu_s": ext_cpu,
            "bundle_serialization_wall_s": bundle_ser_wall,
            "bundle_serialization_cpu_s": bundle_ser_cpu,
            "review_generation_wall_s": review_wall,
            "review_generation_cpu_s": review_cpu,
            "serialization_status": serialization_status,
            "serialization_error": serialization_error,
            "review_status": review_status,
            "review_error": review_error,
            "review_path": review_path,
            "total_window_wall_s": sel_wall + ext_wall,
            "total_window_cpu_s": sel_cpu + ext_cpu,
            "total_window_with_serialization_wall_s": sel_wall + ext_wall + bundle_ser_wall,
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
            "notation_wall_s": notation_wall,
            "notation_cpu_s": notation_cpu,
            "notation_status": notation_status,
            "notation_error": notation_error,
            "notation_artifact_dir": notation_artifact_dir,
            "notation_object_count": notation_object_count,
            "notation_cache_hits": notation_cache_hits,
        }
        if enable_stage_timing and stage_timings:
            rec["stage_timings_wall_s"] = dict(stage_timings)
        per_window.append(rec)
        per_window_stage_timings.append(dict(stage_timings))
        if verbose:
            printed_labels = ", ".join(region.measure_numbers)
            elapsed = sel_wall + ext_wall + bundle_ser_wall + review_wall + notation_wall
            notation_extra = f", notation={notation_status}" if generate_object_notation else ""
            print(
                f"[{len(per_window)}/{len(regions)}] Finished window {region.window_index + 1} "
                f"(measures {printed_labels}): analysis={status}, "
                f"JSON={serialization_status}, review={review_status}{notation_extra}; "
                f"{elapsed:.3f}s (extraction {ext_wall:.3f}s, review {review_wall:.3f}s, notation {notation_wall:.3f}s)",
                flush=True,
            )
            if review_path:
                print(f"  Markdown: {run_dir / review_path}", flush=True)
            for stage, detail in (("analysis", error_msg), ("JSON", serialization_error), ("review", review_error), ("notation", notation_error)):
                if detail:
                    print(f"  {stage} error: {detail}", flush=True)
            if diagnostics:
                print(f"  Diagnostics: {len(diagnostics)} (details in bundle/report)", flush=True)

    if profiler is not None:
        profiler.disable()

    # -- CSV/JSONL serialization timing (separate from bundle JSON) --
    csv_ser_wall_start = _time.monotonic()
    csv_ser_cpu_start = _time.process_time()

    csv_path = run_dir / "per_window_timings.csv"
    jsonl_path = run_dir / "per_window_timings.jsonl"
    fieldnames = [
        "window_index", "measure_start", "measure_end", "measure_numbers",
        "start_offset", "end_offset",
        "selection_wall_s", "selection_cpu_s", "extraction_wall_s", "extraction_cpu_s",
        "bundle_serialization_wall_s", "review_generation_wall_s", "notation_wall_s",
        "total_window_wall_s", "total_window_cpu_s",
        "event_count", "derived_token_count", "gesture_count", "musical_object_count",
        "object_component_count", "micro_moment_count", "musical_passage_count", "practice_unit_count",
        "status", "serialization_status", "serialization_error", "review_status", "notation_status", "diagnostics", "bundle_path", "review_path", "label",
    ]
    try:
        with csv_path.open("w", newline="", encoding="utf-8") as cf:
            writer = csv.DictWriter(cf, fieldnames=fieldnames)
            writer.writeheader()
            for rec in per_window:
                row = {k: rec.get(k) for k in fieldnames}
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

    csv_ser_wall = _time.monotonic() - csv_ser_wall_start
    csv_ser_cpu = _time.process_time() - csv_ser_cpu_start

    # Overall serialization = bundle + csv
    serialization_wall = bundle_serialization_total_wall + csv_ser_wall
    serialization_cpu = bundle_serialization_total_cpu + csv_ser_cpu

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
        "notation_index_wall_s": notation_index_wall,
        "notation_index_cpu_s": notation_index_cpu,
        "selection_total_wall_s": selection_total_wall,
        "selection_total_cpu_s": selection_total_cpu,
        "extraction_total_wall_s": extraction_total_wall,
        "extraction_total_cpu_s": extraction_total_cpu,
        "bundle_serialization_wall_s": bundle_serialization_total_wall,
        "bundle_serialization_cpu_s": bundle_serialization_total_cpu,
        "csv_serialization_wall_s": csv_ser_wall,
        "csv_serialization_cpu_s": csv_ser_cpu,
        "serialization_wall_s": serialization_wall,
        "serialization_cpu_s": serialization_cpu,
        "review_generation_wall_s": review_generation_total_wall,
        "review_generation_cpu_s": review_generation_total_cpu,
        "notation_total_wall_s": notation_total_wall,
        "notation_total_cpu_s": notation_total_cpu,
        "total_wall_s": total_wall,
        "total_cpu_s": total_cpu,
        "window_count": len(regions),
        "measures_total": len(original_measures),
        "measure_indices_covered": sorted({r.measure_start for r in regions} | {r.measure_end for r in regions}) if regions else [],
        "per_window": per_window,
        "peak_rss": peak,
        "selection_policy": SELECTION_POLICY,
        "analysis_scope": analysis_scope,
        "benchmark_version": BENCHMARK_VERSION,
        "any_failure": any_failure,
        "any_review_failure": any_review_failure,
        "any_serialization_failure": any_serialization_failure,
        "any_notation_failure": any_notation_failure,
        "stage_timings_note": "Stage timings are nested within extraction totals and must not be summed twice; profiling adds overhead and cumulative times overlap.",
        "serialization_note": "serialization_wall_s now includes bundle JSON writing plus CSV/JSONL; previously bundle writes were untimed. Review generation is separate.",
        "review_note": "Review generation uses exact bundles without re-extraction; failures do not erase bundles.",
        "notation_note": "Notation rendering is separate from extraction; warm cache hits invoke no engraving; source/options change invalidates cache.",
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
        s = io.StringIO()
        try:
            ps = pstats.Stats(profiler, stream=s)
            ps.sort_stats("cumulative")
            ps.print_stats(30)
            text_stats = s.getvalue()
        except Exception as exc:
            text_stats = f"pstats error: {exc}"
        func_stats: list[dict[str, Any]] = []
        try:
            ps2 = pstats.Stats(profiler)
            for func, (cc, nc, tt, ct, callers) in ps2.stats.items():
                func_stats.append({
                    "file": func[0],
                    "line": func[1],
                    "function": func[2],
                    "primitive_calls": cc,
                    "total_calls": nc,
                    "tottime": tt,
                    "cumtime": ct,
                })
            func_stats.sort(key=lambda x: x["cumtime"], reverse=True)
        except Exception as exc:
            func_stats = [{"error": str(exc)}]
        stats_json_path = run_dir / "profile_stats.json"
        try:
            stats_json_path.write_text(json.dumps({"text": text_stats, "functions": func_stats[:200]}, indent=2), encoding="utf-8")
        except Exception:
            pass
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
    window_step: int | None = None,
    repetitions: int = 1,
    warmup: int = 0,
    profile: bool = False,
    include_partial_final: bool = True,
    generate_reviews: bool = False,
    generate_object_notation: bool = False,
    notation_occurrence_ids: tuple[str, ...] | None = None,
    notation_view: str = "context",
    analysis_scope: str = "independent_window",
    verbose: bool = False,
) -> tuple[Path, dict[str, Any], int]:
    """Orchestrate reproducible benchmark.

    Returns (run_dir, summary, exit_code). Exit code nonzero if any window failed.
    """
    if notation_view not in ("context", "isolated"):
        raise ValueError("notation_view must be context or isolated")
    input_path = Path(input_path).expanduser().resolve()
    if not input_path.is_file():
        raise FileNotFoundError(input_path)
    repo_root = repository_root()
    if output_root is None:
        output_root = repo_root / "artifacts" / "runs" / "semantic_extraction"
    else:
        output_root = Path(output_root).expanduser().resolve()
    artifacts_root = (repo_root / "artifacts").resolve()
    if not output_root.resolve().is_relative_to(artifacts_root):
        raise ValueError("Analysis outputs must stay under repository artifacts/.")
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
    if window_step is None:
        window_step = window_size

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
        should_generate_reviews = generate_reviews and (not is_warmup) and (rep == warmup)
        should_generate_notation = generate_object_notation and should_generate_reviews
        rep_summary = run_single_repetition(
            input_path,
            run_dir / f"rep_{rep:02d}" if (repetitions + warmup) > 1 else run_dir,
            rep_index=rep,
            window_size=window_size,
            window_step=window_step,
            include_partial_final=include_partial_final,
            enable_stage_timing=True,
            profile=False,
            generate_reviews=should_generate_reviews,
            reviews_base_dir=(run_dir / f"rep_{rep:02d}" / "reviews") if (repetitions + warmup) > 1 and should_generate_reviews else (run_dir / "reviews") if should_generate_reviews else None,
            source_label=input_path.stem,
            analysis_scope=analysis_scope,
            verbose=verbose,
            generate_object_notation=should_generate_notation,
            notation_occurrence_ids=notation_occurrence_ids,
            notation_view=notation_view,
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
        if rep_summary.get("any_serialization_failure") and exit_code != 2:
            exit_code = 4
        if rep_summary.get("any_review_failure"):
            if exit_code == 0:
                exit_code = 3
        if rep_summary.get("any_notation_failure"):
            if exit_code == 0:
                exit_code = 5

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
            generate_reviews=False,
            analysis_scope=analysis_scope,
            verbose=verbose,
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
            "generate_reviews": generate_reviews,
            "generate_object_notation": generate_object_notation,
            "notation_occurrence_ids": list(notation_occurrence_ids) if notation_occurrence_ids else None,
            "notation_view": notation_view,
            "analysis_scope": analysis_scope,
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
        "analysis_scope": analysis_scope,
        "limitation": SELECTION_POLICY["limitation"],
        "stage_timings_note": "Stage timings are nested within extraction totals and must not be summed twice.",
        "serialization_note": "serialization_wall_s includes bundle JSON plus CSV/JSONL; bundle writes previously untimed, now included. Review generation is separate.",
        "review_note": "Review generation uses exact bundles without re-extraction; only first measured repetition generates reviews; failures do not erase bundles. Reviews for warmups/profiling are not duplicated.",
        "profile_note": "If profiling was requested, cProfile run is separate from normal timing samples; cumulative times overlap and profiling adds overhead." if profile else None,
        "exit_code": exit_code,
        "reviews_generated_for_rep": warmup if generate_reviews and measured_samples else None,
        "data_path": "MusicXML/MXL -> normalized ScoreIR -> measure-region selection -> selected ScoreIR -> build_semantic_bundle -> saved bundle JSON and debug review",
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

    # Generate run-level index if reviews enabled
    if generate_reviews and measured_samples:
        try:
            _write_run_index(run_dir, agg, measured_samples[0], warmup)
        except Exception as exc:
            agg["index_error"] = f"{type(exc).__name__}: {exc}"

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

