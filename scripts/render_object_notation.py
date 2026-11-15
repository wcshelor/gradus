"""Thin saved-bundle workflow for isolated object notation.

Loads/normalizes source once, deserializes saved bundle without semantic re-extraction,
validates source hash when available, and renders one or more object excerpts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

try:
    from scripts._bootstrap import add_repo_root_to_sys_path
except ModuleNotFoundError:
    from _bootstrap import add_repo_root_to_sys_path  # type: ignore

add_repo_root_to_sys_path()

from gradus.io.musicxml import load_musicxml_document  # noqa: E402
from gradus.normalize.converters import build_score_ir  # noqa: E402
from gradus.output.object_notation import build_notation_source, build_object_excerpt  # noqa: E402
from gradus.output.notation_renderer import FakeRenderer, VerovioRenderer, render_excerpt, verovio_available  # noqa: E402
from gradus.paths import repository_root  # noqa: E402
from gradus.score_understanding.models import SemanticBundle  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Render musical objects in score context with red notes, or isolated, from a saved bundle (no re-extraction).",
        epilog="Data path: MusicXML/MXL + saved bundle JSON -> context/highlight MusicXML + SVG via Verovio (optional) + manifest under output-root/notation/. Source hash validated when available.",
    )
    p.add_argument("--input", required=True, type=str, help="Input MusicXML/MXL path (source score)")
    p.add_argument("--bundle", required=True, type=str, help="Saved bundle JSON path (from analyze_score / benchmark)")
    p.add_argument("--occurrence-id", type=str, default=None, help="Specific occurrence_id to render (repeatable via multiple flags alias); if omitted, renders all objects in bundle)")
    p.add_argument("--notation-occurrence-id", type=str, action="append", dest="occurrence_ids", default=None, help="Repeatable selector to limit work (alias for --occurrence-id, supports multiple)")
    p.add_argument("--output-root", required=True, type=str, help="Output root directory (must be inside repository artifacts/)")
    p.add_argument("--view", choices=("context", "isolated"), default="context", help="Full source measures with object notes in red (default), or object notes alone")
    p.add_argument("--force", action="store_true", help="Force re-render even if cached")
    p.add_argument("--no-svg", action="store_true", help="Skip SVG rendering, only generate MusicXML + manifest")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    # Resolve input and bundle paths
    input_path = Path(args.input)
    if not input_path.is_absolute():
        repo = repository_root()
        cand = repo / args.input
        if cand.exists():
            input_path = cand
        else:
            input_path = Path(args.input).resolve()
    bundle_path = Path(args.bundle)
    if not bundle_path.is_absolute():
        repo = repository_root()
        cand = repo / args.bundle
        if cand.exists():
            bundle_path = cand
        else:
            bundle_path = Path(args.bundle).resolve()
    output_root = Path(args.output_root)
    if not output_root.is_absolute():
        output_root = repository_root() / output_root
    artifacts = (repository_root() / "artifacts").resolve()
    try:
        output_root.resolve().relative_to(artifacts)
    except ValueError:
        print(f"error: --output-root must be inside repository artifacts/ (got {output_root})")
        return 2
    if not input_path.is_file():
        print(f"error: input not found: {input_path}")
        return 2
    if not bundle_path.is_file():
        print(f"error: bundle not found: {bundle_path}")
        return 2
    # Determine occurrence ids
    occurrence_ids: list[str] | None = None
    # support both --occurrence-id and --notation-occurrence-id
    ids: list[str] = []
    if args.occurrence_id:
        ids.append(args.occurrence_id)
    if args.occurrence_ids:
        for x in args.occurrence_ids:
            if x not in ids:
                ids.append(x)
    if ids:
        occurrence_ids = ids
    # Load and normalize source once
    print(f"Loading source {input_path} ...")
    doc = load_musicxml_document(input_path)
    score_ir = build_score_ir(doc)
    source_index = build_notation_source(doc, score_ir)
    print(f"Source hash {source_index.source_hash[:12]}... selected part {source_index.selected_part_id}")
    # Deserialize bundle without re-extraction
    data = json.loads(bundle_path.read_text(encoding="utf-8"))
    # Bundle dict may contain source hash? Check for _stage_timings etc; otherwise treat as legacy
    # Try to extract bundle source hash if present (e.g., from benchmark metadata)
    bundle_source_hash = data.get("source_hash") or data.get("source_sha256")
    if bundle_source_hash:
        if bundle_source_hash != source_index.source_hash:
            print(f"error: bundle source hash {bundle_source_hash[:12]} != current source {source_index.source_hash[:12]}")
            return 2
        else:
            print("Source hash validated")
    else:
        print("warning: bundle has no source hash (legacy payload); source identity unverified but structural mapping required")
        # For older bundles, require successful structural mapping (handled below)
    # Build SemanticBundle
    # data may have events as dicts with Fraction strings
    try:
        # SemanticBundle.from_dict not exists; use manual construction via events etc
        # Instead, use SemanticBundle's dict format: need to handle via models
        # Simple approach: if data contains "events" list, construct via helper that mimics to_dict/from_dict?
        # We'll attempt to use private helper: build bundle via deserialization functions
        from gradus.score_understanding.models import ScoreEvent, DerivedToken, Gesture, MusicalObject, ObjectComponent, MicroMoment, MusicalPassage, PracticeUnit  # noqa

        def _frac(v):
            from fractions import Fraction
            return Fraction(str(v)) if v is not None else None

        events = []
        for e in data.get("events", []):
            # ScoreEvent.from_dict not exists, use to_dict invert: construct directly
            # need to map fields
            # Use ScoreEvent(**) with appropriate conversions
            events.append(
                ScoreEvent(
                    event_id=str(e["event_id"]),
                    score_id=e.get("score_id"),
                    measure_index=e.get("measure_index"),
                    measure_number=e.get("measure_number"),
                    staff=e.get("staff"),
                    voice=e.get("voice"),
                    hand=e.get("hand"),
                    hand_confidence=e.get("hand_confidence"),
                    beat=_frac(e.get("beat")),
                    offset_quarter=e.get("offset_quarter"),
                    duration_quarter=e.get("duration_quarter"),
                    onset=_frac(e["onset"]),
                    end=_frac(e["end"]),
                    duration=_frac(e["duration"]),
                    is_rest=bool(e["is_rest"]),
                    is_chord_tone=bool(e.get("is_chord_tone")),
                    chord_id=e.get("chord_id"),
                    pitch_midi=e.get("pitch_midi"),
                    pitch_name=e.get("pitch_name"),
                    pitch_class=e.get("pitch_class"),
                    octave=e.get("octave"),
                    accidental=e.get("accidental"),
                    alter=e.get("alter"),
                    tie_merged=bool(e.get("tie_merged")),
                    source_note_ids=tuple(str(x) for x in e.get("source_note_ids", [])),
                    xml_order=e.get("xml_order"),
                    measure_staff_order=e.get("measure_staff_order"),
                    is_grace=bool(e.get("is_grace")),
                    duration_type=e.get("duration_type"),
                    key_signature=e.get("key_signature"),
                    time_signature=e.get("time_signature"),
                    clef=e.get("clef"),
                    tempo_bpm=e.get("tempo_bpm"),
                    dynamics=e.get("dynamics"),
                    articulation=tuple(e.get("articulation", [])),
                    tuplet=e.get("tuplet"),
                    is_arpeggiated=bool(e.get("is_arpeggiated")),
                    has_slur_start=bool(e.get("has_slur_start")),
                    has_slur_stop=bool(e.get("has_slur_stop")),
                    phrase_start=bool(e.get("phrase_start")),
                    phrase_stop=bool(e.get("phrase_stop")),
                    slur_start_numbers=tuple(e.get("slur_start_numbers", [])),
                    slur_stop_numbers=tuple(e.get("slur_stop_numbers", [])),
                    slur_continuation=bool(e.get("slur_continuation")),
                    phrase_start_numbers=tuple(e.get("phrase_start_numbers", [])),
                    phrase_stop_numbers=tuple(e.get("phrase_stop_numbers", [])),
                    extra=dict(e.get("extra", {})),
                )
            )
        # Derive other structures via from_dict helpers where available
        musical_objects = tuple(MusicalObject.from_dict(o) for o in data.get("musical_objects", []))
        bundle = SemanticBundle(
            events=tuple(events),
            derived_tokens=tuple(),
            gestures=tuple(),
            musical_objects=musical_objects,
            score_id=data.get("score_id"),
            diagnostics=tuple(data.get("diagnostics", [])),
        )
        # Fill other counts for diagnostics
        # Keep derived tokens etc if needed but not required for notation
        # For simplicity ignore rest of bundle; notation only needs events and musical_objects
    except Exception as exc:
        print(f"error: failed to deserialize bundle: {exc}")
        return 2
    if not bundle.musical_objects:
        print("warning: bundle has no musical_objects")
    # Determine which occurrence_ids to render
    if occurrence_ids is None:
        occurrence_ids = [o.occurrence_id for o in bundle.musical_objects]
        if not occurrence_ids:
            print("no occurrence ids found")
            return 0
    else:
        # Validate selectors
        available = {o.occurrence_id for o in bundle.musical_objects}
        unknown = [oid for oid in occurrence_ids if oid not in available]
        if unknown:
            print(f"error: unknown occurrence ids: {unknown} (available {sorted(available)[:5]} ...)")
            return 2
    # Prepare output
    output_root.mkdir(parents=True, exist_ok=True)
    notation_dir = output_root / "notation"
    notation_dir.mkdir(parents=True, exist_ok=True)
    inventory_path = notation_dir / "object_notation.json"
    inventory: dict = {
        "source_path": str(input_path),
        "source_hash": source_index.source_hash,
        "selected_part_id": source_index.selected_part_id,
        "builder_version": source_index.builder_version,
        "bundle_path": str(bundle_path),
        "objects": [],
    }
    exit_code = 0
    ver_ok, ver, ver_err = verovio_available()
    renderer = None
    if not args.no_svg:
        if ver_ok:
            renderer = VerovioRenderer()
        else:
            print(f"warning: Verovio not available ({ver_err}); SVG rendering will fail but MusicXML will be generated. Install with pip install gradus[notation]")
            renderer = None
    total_start = __import__("time").monotonic()
    for oid in occurrence_ids:
        print(f"Rendering object {oid}...")
        excerpt = build_object_excerpt(source_index, bundle, oid, options={"mode": args.view})
        # Save MusicXML and manifest
        safe_oid = hashlib.sha256(oid.encode()).hexdigest()[:12]
        # Use digest-based filenames; never raw occurrence_id as path
        musicxml_path = notation_dir / f"object_{safe_oid}.musicxml"
        manifest_path = notation_dir / f"object_{safe_oid}.json"
        if excerpt.musicxml:
            musicxml_path.write_text(excerpt.musicxml, encoding="utf-8")
            manifest_path.write_text(json.dumps(excerpt.manifest, indent=2), encoding="utf-8")
            print(f"  MusicXML: {musicxml_path} (status {excerpt.status})")
        else:
            print(f"  MusicXML failed: {excerpt.diagnostics}")
            # still write manifest
            manifest_path.write_text(json.dumps(excerpt.manifest, indent=2), encoding="utf-8")
            inventory["objects"].append({
                "occurrence_id": oid,
                "status": excerpt.status,
                "view_mode": excerpt.manifest.get("view_mode", args.view),
                "validation": excerpt.manifest.get("validation"),
                "diagnostics": list(excerpt.diagnostics),
                "musicxml": None,
                "svg": None,
                "manifest": str(manifest_path.relative_to(output_root)),
                "cache_key": excerpt.manifest.get("cache_key") if excerpt.manifest else None,
            })
            if excerpt.status == "invalid":
                exit_code = 2
            else:
                exit_code = max(exit_code, 1)
            continue
        svg_rel = None
        svg_status = "skipped_no_svg"
        if not args.no_svg:
            # Render via Verovio or fake if not available - but we already decided renderer None gives error
            # Use output dir as cache as well
            result = render_excerpt(excerpt, output_dir=notation_dir, renderer=renderer, force=args.force)
            if result.status in ("success", "cache_hit"):
                svg_rel = str(result.svg_path.relative_to(output_root)) if result.svg_path else None
                svg_status = result.status
                print(f"  SVG: {result.svg_path} ({result.status}, cache_hit={result.cache_hit})")
            else:
                print(f"  SVG failed: {result.diagnostics}")
                svg_status = result.status
                if result.status == "render_failed":
                    # keep MusicXML valid but report nonzero workflow result using documented precedence
                    exit_code = max(exit_code, 3)
                inventory["objects"].append({
                    "occurrence_id": oid,
                    "status": excerpt.status,
                "view_mode": excerpt.manifest.get("view_mode", args.view),
                "validation": excerpt.manifest.get("validation"),
                    "render_status": svg_status,
                    "diagnostics": list(excerpt.diagnostics) + list(result.diagnostics),
                    "musicxml": str(musicxml_path.relative_to(output_root)),
                    "svg": svg_rel,
                    "manifest": str(manifest_path.relative_to(output_root)),
                    "cache_key": excerpt.manifest.get("cache_key"),
                })
                continue
        inventory["objects"].append({
            "occurrence_id": oid,
            "status": excerpt.status,
                "view_mode": excerpt.manifest.get("view_mode", args.view),
                "validation": excerpt.manifest.get("validation"),
            "render_status": svg_status,
            "diagnostics": list(excerpt.diagnostics),
            "musicxml": str(musicxml_path.relative_to(output_root)) if musicxml_path.exists() else None,
            "svg": svg_rel,
            "manifest": str(manifest_path.relative_to(output_root)),
            "cache_key": excerpt.manifest.get("cache_key"),
        })
        if excerpt.status != "success":
            exit_code = max(exit_code, 1)
    inventory_path.write_text(json.dumps(inventory, indent=2), encoding="utf-8")
    print(f"Inventory: {inventory_path}")
    print(f"Total time {(__import__('time').monotonic()-total_start):.3f}s")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
