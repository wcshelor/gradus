"""Extract resumable MusicXML features for embedded score passages in selected bundles.

Leaves embeddings and source scores untouched. Reuses :mod:`gradus.features`
and :mod:`gradus.temporal.selection` for cropping. Saves each completed
extraction atomically so restart skips verified work. Records unsupported
sources and failures explicitly and never silently treats MIDI-derived
notation as original MusicXML.

Usage:
    python scripts/extract_embedding_features.py --bundles <bundle_dir> ... \\
        --output-dir artifacts/runs/embedding_features/run1 \\
        [--sample 5] [--retry-failures]

Bundles are explicitly selected directories containing an embedding table
(``*.csv`` / ``*.parquet``) with a valid ``embedding_row`` column. The
table is the sole selection source; rows without a valid embedding are
skipped but do not count as failures.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from scripts._bootstrap import add_repo_root_to_sys_path
except ModuleNotFoundError:
    from _bootstrap import add_repo_root_to_sys_path

add_repo_root_to_sys_path()

# Gradus runtime imports (reuse existing definitions)
from gradus.features import extract_all  # reuse existing feature definitions
from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.output.json_export import CORE_FEATURE_SCHEMA_VERSION
from gradus.temporal.selection import select_region
from gradus.temporal.windows import ScoreRegion

try:
    from gradus.features.registry import REGISTRY_VERSION
except ImportError:
    REGISTRY_VERSION = "unknown"

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SUPPORTED_SCORE_SUFFIXES = {".musicxml", ".xml", ".mxl"}
MIDI_SUFFIXES = {".mid", ".midi", ".mids", ".kar"}
FAILURE_REASONS = {
    "missing_source",
    "unsupported_source_midi",
    "unsupported_source_suffix",
    "unsupported_source_type",
    "missing_window",
    "window_out_of_range",
    "extraction_error",
    "prepared_cache_invalid",
}

# Valid embedding_row is non-null, non-NaN, non-empty.
# Treat 0 as valid if explicitly present (some tables use 0-index).


# ---------------------------------------------------------------------------
# Version / cache identity
# ---------------------------------------------------------------------------

def _extractor_version() -> str:
    """Cache identity version including source content, window coords and extractor version.

    Passage ID alone is insufficient per spec; we include extractor version
    so changed sources or extractor code invalidate stale entries.
    """
    base = f"{CORE_FEATURE_SCHEMA_VERSION}:{REGISTRY_VERSION}"
    hasher = hashlib.sha256()
    hasher.update(base.encode("utf-8"))
    try:
        import gradus.features as feat_pkg

        pkg_dir = Path(feat_pkg.__file__).parent  # type: ignore[attr-defined]
        for p in sorted(pkg_dir.glob("*.py")):
            hasher.update(p.read_bytes())
    except Exception:
        pass
    digest = hasher.hexdigest()[:16]
    return f"{base}:{digest}"


EXTRACTOR_VERSION = _extractor_version()


def _file_content_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _cache_key(source_hash: str, bar_start: Any, bar_end: Any, window_size: Any, extractor_version: str) -> str:
    """Deduplicate identical extraction inputs by content+coords+version."""
    token = f"{source_hash}|{bar_start}|{bar_end}|{window_size}|{extractor_version}"
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:20]


# ---------------------------------------------------------------------------
# Helpers: atomic writes
# ---------------------------------------------------------------------------

def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    # Use same directory for atomic rename
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _atomic_write_json(path: Path, payload: dict) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True))


def _atomic_write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})
    tmp.replace(path)


# ---------------------------------------------------------------------------
# Source / MIDI detection
# ---------------------------------------------------------------------------

_MIDI_RE = re.compile(r"\.midi?$", re.IGNORECASE)


def _is_midi_path(source: str | Path | None) -> bool:
    if source is None:
        return False
    s = str(source).strip()
    if not s:
        return False
    suffix = Path(s).suffix.lower()
    if suffix in MIDI_SUFFIXES:
        return True
    # Also catch names like "something_midi.musicxml" that are derived
    # from MIDI – rely on explicit source_type column elsewhere.
    return False


def _is_unsupported_source(source_path: str | Path | None, row: dict[str, Any]) -> tuple[bool, str]:
    """Do not silently treat MIDI-derived notation as original MusicXML."""
    # Explicit source_type / provenance columns take precedence
    for key in ("source_type", "provenance", "origin", "dataset", "source_kind"):
        val = str(row.get(key, "") or "").strip().lower()
        if val in {"midi", "midi-derived", "midi_derived", "from_midi"}:
            return True, "unsupported_source_midi"
        if "midi" in val:
            # Be conservative: any mention of midi is treated as unsupported
            # unless it is explicitly musicxml
            if "musicxml" not in val and "mxl" not in val:
                return True, "unsupported_source_type"
    if _is_midi_path(source_path):
        return True, "unsupported_source_midi"
    if source_path is not None:
        suffix = Path(str(source_path)).suffix.lower()
        if suffix and suffix not in SUPPORTED_SCORE_SUFFIXES:
            # Unknown suffix is unsupported unless it is empty (resolved later)
            if suffix in MIDI_SUFFIXES:
                return True, "unsupported_source_midi"
            return True, "unsupported_source_suffix"
    return False, ""


# ---------------------------------------------------------------------------
# Embedding table discovery
# ---------------------------------------------------------------------------

_EMBEDDING_ROW_COLUMNS = {"embedding_row", "embedding", "embedding_id", "embedding_index", "embedding_vector"}


def _find_embedding_files(bundle: Path) -> list[Path]:
    # Look for csv/parquet files that likely contain embeddings
    candidates: list[Path] = []
    for pattern in ("*.csv", "*.parquet", "*.feather", "*.arrow"):
        candidates.extend(bundle.glob(pattern))
        candidates.extend(bundle.glob(f"**/{pattern}"))
    # Deduplicate
    seen: dict[str, Path] = {}
    for p in candidates:
        if p.is_file():
            seen[str(p.resolve())] = p
    # Also check .resume location?
    return sorted(seen.values(), key=lambda p: p.as_posix().lower())


def _load_embedding_rows(bundle: Path) -> list[dict[str, Any]]:
    """Load embedding table rows, filtering to valid embedding_row."""
    files = _find_embedding_files(bundle)
    # Prefer files with 'embedding' in name
    ranked = sorted(files, key=lambda p: (0 if "embedding" in p.name.lower() else 1, p.as_posix()))
    last_error: Exception | None = None
    for f in ranked:
        try:
            rows = _load_single_embedding_file(f)
            if rows is not None:
                # Tag bundle
                for r in rows:
                    r["_bundle_path"] = str(bundle.resolve())
                    r["_bundle_name"] = bundle.name
                    r["_embedding_file"] = str(f.resolve())
                return rows
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue
    if last_error is not None:
        raise last_error
    # No embedding file found
    return []


def _load_single_embedding_file(path: Path) -> list[dict[str, Any]] | None:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return _load_csv_embedding(path)
    if suffix in {".parquet", ".feather", ".arrow"}:
        return _load_parquet_embedding(path)
    return None


def _load_csv_embedding(path: Path) -> list[dict[str, Any]] | None:
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                return None
            lower_fields = {f.lower(): f for f in reader.fieldnames}
            # Need an embedding_row-like column
            embed_col = None
            for cand in _EMBEDDING_ROW_COLUMNS:
                if cand in lower_fields:
                    embed_col = lower_fields[cand]
                    break
            if embed_col is None:
                # Not an embedding table
                return None
            rows: list[dict[str, Any]] = []
            for raw in reader:
                val = raw.get(embed_col)
                if not _is_valid_embedding_row(val):
                    continue
                # Normalize keys to lower? Keep original but also add lower
                norm: dict[str, Any] = dict(raw)
                # Add lower-cased alias keys for convenient lookup
                for k, v in list(raw.items()):
                    if k is None:
                        continue
                    norm[k.strip()] = v
                    norm[k.strip().lower()] = v
                rows.append(norm)
            return rows
    except Exception:
        raise
    return None


def _load_parquet_embedding(path: Path) -> list[dict[str, Any]] | None:
    try:
        import pandas as pd  # type: ignore
    except ImportError:
        return None
    try:
        df = pd.read_parquet(path)  # type: ignore
    except Exception:
        return None
    # Find embedding column
    lower_cols = {str(c).lower(): c for c in df.columns}
    embed_col = None
    for cand in _EMBEDDING_ROW_COLUMNS:
        if cand in lower_cols:
            embed_col = lower_cols[cand]
            break
    if embed_col is None:
        return None
    # Filter valid
    mask = df[embed_col].notna()
    # Also filter empty strings
    def _valid(v: Any) -> bool:
        return _is_valid_embedding_row(v)

    valid_mask = df[embed_col].apply(_valid)
    filtered = df[valid_mask]
    rows: list[dict[str, Any]] = []
    for _, rec in filtered.iterrows():
        d: dict[str, Any] = {}
        for col in df.columns:
            d[str(col)] = rec[col]
            d[str(col).lower()] = rec[col]
        rows.append(d)
    return rows


def _is_valid_embedding_row(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, float) and (value != value):  # NaN
        return False
    s = str(value).strip()
    if not s:
        return False
    if s.lower() in {"nan", "none", "null", "na"}:
        return False
    return True


# ---------------------------------------------------------------------------
# Passage metadata helpers
# ---------------------------------------------------------------------------

def _get_row_field(row: dict[str, Any], *candidates: str, default: Any = "") -> Any:
    for c in candidates:
        if c in row and row[c] not in (None, ""):
            return row[c]
        lc = c.lower()
        if lc in row and row[lc] not in (None, ""):
            return row[lc]
    return default


def _extract_passage_meta(row: dict[str, Any], bundle: Path) -> dict[str, Any]:
    passage_id = _get_row_field(row, "passage_id", "passageId", "id", "window_id", "chunk_id")
    composer = _get_row_field(row, "composer")
    work = _get_row_field(row, "work", "piece", "title", "piece_title", "work_title")
    source = _get_row_field(row, "source", "source_path", "score_path", "file", "path", "dataset_relative_path")
    # Bar coordinates: bar_start/bar_end, measure_start/end, start_bar/end_bar, etc.
    bar_start = _get_row_field(row, "bar_start", "measure_start", "start_bar", "start_measure", "measure_start_index", "bar_start_index", default=None)
    bar_end = _get_row_field(row, "bar_end", "measure_end", "end_bar", "end_measure", "measure_end_index", "bar_end_index", default=None)
    # Alternative: single measure_numbers string "5-6"
    if bar_start is None or bar_end is None:
        mn = _get_row_field(row, "measure_numbers", "bars", "measure_range", default=None)
        if mn is not None:
            try:
                parts = str(mn).replace("–", "-").split("-")
                if len(parts) == 2:
                    bar_start = parts[0].strip()
                    bar_end = parts[1].strip()
                elif len(parts) == 1:
                    bar_start = bar_end = parts[0].strip()
            except Exception:
                pass
    # window_size
    window_size = _get_row_field(row, "window_size", "window", "bars_count", default=None)
    if window_size is None and bar_start is not None and bar_end is not None:
        try:
            window_size = int(str(bar_end).strip()) - int(str(bar_start).strip()) + 1
        except Exception:
            window_size = ""
    return {
        "bundle": bundle.name,
        "bundle_path": str(bundle.resolve()),
        "passage_id": str(passage_id).strip() if passage_id != "" else "",
        "composer": str(composer).strip(),
        "work": str(work).strip(),
        "source": str(source).strip(),
        "bar_start": str(bar_start).strip() if bar_start is not None and str(bar_start).strip() != "" else "",
        "bar_end": str(bar_end).strip() if bar_end is not None and str(bar_end).strip() != "" else "",
        "window_size": str(window_size).strip() if window_size is not None else "",
        "_raw": row,
    }


def _resolve_source_path(meta: dict[str, Any], bundle: Path) -> Path | None:
    raw = meta["source"]
    if not raw:
        return None
    p = Path(raw).expanduser()
    if p.is_absolute() and p.exists():
        return p
    # Try as repo-relative (cwd may be repo root)
    try:
        repo_root = Path(__file__).resolve().parents[1]
        cand_repo = (repo_root / raw).resolve()
        if cand_repo.exists():
            return cand_repo
    except Exception:
        pass
    # Try relative to current working directory
    try:
        cand_cwd = (Path.cwd() / raw).resolve()
        if cand_cwd.exists():
            return cand_cwd
    except Exception:
        pass
    # Try relative to bundle
    cand = (bundle / raw).resolve()
    if cand.exists():
        return cand
    # Try relative to bundle parent
    cand2 = (bundle.parent / raw).resolve()
    if cand2.exists():
        return cand2
    # Try dataset roots via env vars / .local/datasets.toml
    for env in ("GRADUS_DATASET_ROOT", "GRADUS_OKTAV_ROOT", "GRADUS_CIPI_ROOT", "GRADUS_DATASETS_ROOT"):
        root = os.environ.get(env)
        if root:
            rp = Path(root).expanduser()
            for try_suffix in (raw, Path(raw).name):
                cand3 = (rp / try_suffix).resolve()
                if cand3.exists():
                    return cand3
                cand4 = (rp / "pieces" / try_suffix).resolve()
                if cand4.exists():
                    return cand4
    # Try .local/datasets.toml if exists (simple parse)
    try:
        from pathlib import Path as P

        cfg = P(__file__).resolve().parents[1] / ".local" / "datasets.toml"
        if cfg.is_file():
            text = cfg.read_text(encoding="utf-8", errors="ignore")
            for line in text.splitlines():
                line = line.strip()
                if line.startswith("root"):
                    # crude: root = "/path"
                    m = re.search(r'"([^"]+)"|\'([^\']+)\'', line)
                    if m:
                        root_str = m.group(1) or m.group(2)
                        rp = Path(root_str).expanduser()
                        cand3 = (rp / raw).resolve()
                        if cand3.exists():
                            return cand3
    except Exception:
        pass
    # Fallback: return expanded path even if missing (for coverage)
    if p.is_absolute():
        return p
    return (bundle / raw).resolve()


# ---------------------------------------------------------------------------
# Window cropping (reuse existing passage cropping)
# ---------------------------------------------------------------------------

def _build_region_for_window(score, bar_start: str, bar_end: str) -> ScoreRegion:
    """Reproduce embedding pipeline's crop from original score.

    Uses exact measure numbers/indices to build a ScoreRegion covering
    [bar_start, bar_end] inclusive.
    """
    if not bar_start or not bar_end:
        raise ValueError(f"Missing bar coordinates: {bar_start!r}-{bar_end!r}")
    try:
        s_int = int(str(bar_start).strip())
        e_int = int(str(bar_end).strip())
    except ValueError as exc:
        raise ValueError(f"Non-integer bar coordinates: {bar_start!r}-{bar_end!r}") from exc
    measures = sorted(score.measures, key=lambda m: m.measure_index)
    if not measures:
        raise ValueError("Score has no measures")
    # Try printed measure_number first (preserves exact notation)
    def find_by_number(num: int) -> Any | None:
        for m in measures:
            try:
                if int(str(m.measure_number).strip()) == num:
                    return m
            except ValueError:
                if str(m.measure_number).strip() == str(num):
                    return m
        return None

    start_m = find_by_number(s_int)
    end_m = find_by_number(e_int)
    # Fallback to measure_index
    if start_m is None:
        for m in measures:
            if m.measure_index == s_int:
                start_m = m
                break
    if end_m is None:
        for m in measures:
            if m.measure_index == e_int:
                end_m = m
                break
    if start_m is None or end_m is None:
        raise ValueError(f"Window {s_int}-{e_int} out of range (score has {len(measures)} measures)")
    if start_m.measure_index > end_m.measure_index:
        start_m, end_m = end_m, start_m
    # Collect measures in window inclusive
    window_measures = [m for m in measures if start_m.measure_index <= m.measure_index <= end_m.measure_index]
    if not window_measures:
        raise ValueError(f"No measures found for window {s_int}-{e_int}")
    score_id = str(score.source_path) if score.source_path else (score.title or "")
    return ScoreRegion(
        score_id=score_id,
        window_index=0,
        measure_start=window_measures[0].measure_index,
        measure_end=window_measures[-1].measure_index,
        measure_numbers=tuple(m.measure_number for m in window_measures),
        start_offset=window_measures[0].start,
        end_offset=window_measures[-1].end,
        start_beat=window_measures[0].start,
        end_beat=window_measures[-1].end,
        position=float((window_measures[0].start + window_measures[-1].end) / 2) if window_measures[0].start is not None else None,
        hand=None,
        label=f"measures {s_int}-{e_int}",
    )


def _try_prepared_window(bundle: Path, meta: dict[str, Any], source_hash: str, extractor_version: str) -> Path | None:
    """Prefer existing prepared MusicXML windows from .resume/prepared cache when provenance verified."""
    prepared_root = bundle / ".resume" / "prepared"
    if not prepared_root.is_dir():
        # Also try alternative locations
        for alt in (bundle / ".resume", bundle / "prepared", bundle / ".cache" / "prepared"):
            if alt.is_dir():
                prepared_root = alt
                break
        else:
            return None
    passage_id = meta["passage_id"]
    bar_start = meta["bar_start"]
    bar_end = meta["bar_end"]
    window_size = meta["window_size"]
    # Candidate files: match passage_id or bar range
    candidates: list[Path] = []
    for p in prepared_root.rglob("*.musicxml"):
        candidates.append(p)
    for p in prepared_root.rglob("*.xml"):
        if p.suffix.lower() == ".xml":
            candidates.append(p)
    for p in prepared_root.rglob("*.mxl"):
        candidates.append(p)
    # Sort to make deterministic
    candidates.sort(key=lambda p: p.as_posix().lower())
    chosen: Path | None = None
    for cand in candidates:
        name = cand.name
        # Match passage_id
        if passage_id and passage_id in name:
            chosen = cand
            break
        # Match bar range token e.g. window_...__measures_5-6
        if bar_start and bar_end and f"{bar_start}-{bar_end}" in name:
            chosen = cand
            break
        if bar_start and bar_end and f"{bar_start}_{bar_end}" in name:
            chosen = cand
            break
    # Also try exact prepared file per window_size
    if chosen is None:
        for cand in candidates:
            if window_size and window_size in cand.name:
                chosen = cand
                break
    if chosen is None:
        return None
    # Verify provenance if sidecar exists
    sidecar_json = chosen.with_suffix(".json")
    sidecar_alt = Path(str(chosen) + ".json")
    prov_path = None
    for cand in (sidecar_json, sidecar_alt, chosen.parent / f"{chosen.stem}.provenance.json"):
        if cand.is_file():
            prov_path = cand
            break
    if prov_path is not None:
        try:
            prov = json.loads(prov_path.read_text(encoding="utf-8"))
            # Must include source content hash, window coords, extractor version
            if prov.get("source_hash") != source_hash:
                return None
            if str(prov.get("bar_start", "")) != str(bar_start) or str(prov.get("bar_end", "")) != str(bar_end):
                return None
            if prov.get("extractor_version") != extractor_version:
                return None
            # Also verify window_size if present
            if window_size and prov.get("window_size") and str(prov.get("window_size")) != str(window_size):
                return None
        except Exception:
            # Invalid provenance => do not use prepared cache
            return None
    else:
        # No provenance sidecar: we cannot verify. Per spec, verification is required.
        # Fall back to reproducing crop rather than using unverified cache.
        return None
    return chosen


# ---------------------------------------------------------------------------
# Feature extraction
# ---------------------------------------------------------------------------

def _extract_features_for_scoreir(score_ir) -> dict[str, Any]:
    """Run existing feature definitions on a ScoreIR."""
    records = extract_all(score_ir)
    out: dict[str, Any] = {}
    for rec in records:
        # Analysis-compatible wide columns: feature_id__scope__scope_ref
        col = f"{rec.feature_id}__{rec.scope}__{rec.scope_ref}"
        # Also add simpler column without scope_ref when scope_ref is 'all'?
        out[col] = rec.value
    return out


def _extract_from_prepared_file(prepared_path: Path) -> dict[str, Any]:
    doc = load_musicxml_document(prepared_path)
    score = build_score_ir(doc)
    return _extract_features_for_scoreir(score)


def _extract_from_cropped_window(source_path: Path, bar_start: str, bar_end: str) -> dict[str, Any]:
    doc = load_musicxml_document(source_path)
    score = build_score_ir(doc)
    region = _build_region_for_window(score, bar_start, bar_end)
    window_score = select_region(score, region)
    return _extract_features_for_scoreir(window_score)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class PassageEntry:
    bundle: Path
    meta: dict[str, Any]
    source_path: Path | None
    bar_start: str
    bar_end: str
    window_size: str
    source_hash: str | None
    cache_key: str | None
    is_unsupported: bool
    unsupported_reason: str


def _validate_bundles(bundle_paths: list[Path], require_env: list[str]) -> None:
    for b in bundle_paths:
        if not b.exists():
            raise SystemExit(f"Bundle not found: {b}")
        if not b.is_dir():
            raise SystemExit(f"Bundle is not a directory: {b}")
    for env in require_env:
        if not os.environ.get(env):
            raise SystemExit(f"Required environment variable not set: {env}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Extract resumable MusicXML features for embedded passages.")
    p.add_argument("--bundles", nargs="+", required=True, help="Explicitly selected bundle directories")
    p.add_argument("--output-dir", type=str, default=None, help="Output directory (default: artifacts/runs/embedding_features/<timestamp>)")
    p.add_argument("--sample", type=int, default=None, help="Process only N passages (small sample before full extraction)")
    p.add_argument("--require-env", nargs="*", default=[], help="Required environment variables to validate before writing")
    p.add_argument("--retry-failures", action="store_true", help="Retry previously failed passages instead of skipping")
    p.add_argument("--overwrite", action="store_true", help="Overwrite existing outputs (still atomic)")
    p.add_argument("--dataset-root", type=str, default=None, help="Override dataset root for source resolution")
    p.add_argument("--dry-run", action="store_true", help="Validate only; do not write outputs")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    bundles = [Path(b).expanduser().resolve() for b in args.bundles]
    # Validate before writing outputs per spec
    _validate_bundles(bundles, args.require_env or [])

    if args.dataset_root:
        os.environ["GRADUS_DATASET_ROOT"] = str(Path(args.dataset_root).expanduser().resolve())

    # Collect embedding rows from all bundles
    all_metas: list[dict[str, Any]] = []
    bundle_row_counts: dict[str, int] = {}
    for bundle in bundles:
        try:
            raw_rows = _load_embedding_rows(bundle)
        except Exception as exc:  # noqa: BLE001
            print(f"[error] Failed to load embedding table for bundle {bundle}: {exc}", file=sys.stderr)
            return 2
        if not raw_rows:
            # No embedding table found is a validation error for explicitly selected bundle
            print(f"[error] No embedding table with valid embedding_row found in bundle: {bundle}", file=sys.stderr)
            print(f"  Searched: {bundle}/*.csv, *.parquet", file=sys.stderr)
            return 2
        for raw in raw_rows:
            meta = _extract_passage_meta(raw, bundle)
            # Skip rows without passage_id? Keep but will fail explicitly
            if not meta["passage_id"]:
                # Try to synthesize an ID
                src = meta["source"] or "unknown"
                meta["passage_id"] = f"{bundle.name}__{src}__{meta['bar_start']}-{meta['bar_end']}__{len(all_metas)}"
            all_metas.append(meta)
        bundle_row_counts[bundle.name] = len(raw_rows)

    # Apply sample before full extraction per spec
    sample_n = args.sample
    if sample_n is not None and sample_n > 0:
        # Keep deterministic order
        all_metas = all_metas[: int(sample_n)]
        print(f"[info] Sample mode: processing {len(all_metas)} of {sum(bundle_row_counts.values())} total passages")

    total_selected = len(all_metas)
    if total_selected == 0:
        print("[error] No selected embedded passages found (no valid embedding_row)", file=sys.stderr)
        return 2

    # Determine output dir
    if args.output_dir:
        out_dir = Path(args.output_dir).expanduser().resolve()
    else:
        ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        out_dir = Path(__file__).resolve().parents[1] / "artifacts" / "runs" / "embedding_features" / f"{ts}__extract"
    cache_dir = out_dir / ".cache"
    features_path = out_dir / "features.csv"
    failures_path = out_dir / "failures.csv"
    coverage_path = out_dir / "coverage.csv"
    manifest_path = out_dir / "manifest.json"

    # If dry-run, just validate and report coverage without writing
    # Load existing state for resume support
    existing_features: dict[str, dict[str, Any]] = {}
    existing_failures: dict[str, dict[str, Any]] = {}
    existing_feature_fieldnames: list[str] | None = None
    if features_path.is_file():
        try:
            with features_path.open(newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                existing_feature_fieldnames = list(reader.fieldnames or [])
                for row in reader:
                    key = f"{row.get('bundle','')}::{row.get('passage_id','')}"
                    existing_features[key] = row
        except Exception:
            pass
    if failures_path.is_file() and not args.retry_failures:
        try:
            with failures_path.open(newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    key = f"{row.get('bundle','')}::{row.get('passage_id','')}"
                    existing_failures[key] = row
        except Exception:
            pass

    # Build PassageEntry list with source resolution and cache keys
    entries: list[PassageEntry] = []
    for meta in all_metas:
        bundle_path = Path(meta["bundle_path"])
        source_path = _resolve_source_path(meta, bundle_path)
        # Check unsupported first (MIDI-derived) before missing check
        is_unsup, reason = _is_unsupported_source(source_path or meta["source"], meta["_raw"])
        bar_start = meta["bar_start"]
        bar_end = meta["bar_end"]
        window_size = meta["window_size"]
        source_hash: str | None = None
        cache_key: str | None = None
        if not is_unsup and source_path is not None and source_path.is_file():
            try:
                source_hash = _file_content_hash(source_path)
                cache_key = _cache_key(source_hash, bar_start, bar_end, window_size, EXTRACTOR_VERSION)
            except Exception:
                source_hash = None
                cache_key = None
        elif not is_unsup and source_path is not None and not source_path.is_file():
            # Missing source will be failure; keep cache_key None
            pass
        entries.append(PassageEntry(
            bundle=bundle_path,
            meta=meta,
            source_path=source_path,
            bar_start=bar_start,
            bar_end=bar_end,
            window_size=window_size,
            source_hash=source_hash,
            cache_key=cache_key,
            is_unsupported=is_unsup,
            unsupported_reason=reason,
        ))

    if args.dry_run:
        print(f"[dry-run] Selected {total_selected} passages across {len(bundles)} bundles")
        for e in entries:
            status = "unsupported" if e.is_unsupported else ("missing_source" if e.source_path is None or not e.source_path.is_file() else "ok")
            print(f"  {e.meta['passage_id']} | {e.meta['composer']} | {e.bar_start}-{e.bar_end} | {status}")
        return 0

    # Before writing outputs, we have validated bundles/env/source availability.
    # Missing individual scores should appear in coverage report (handled below).
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    # Deduplicate identical extraction inputs while retaining a feature row per passage ID
    # Map cache_key -> list of entries
    dedup_map: dict[str, list[PassageEntry]] = {}
    nondedup_entries: list[PassageEntry] = []  # entries without cache_key (failures/unsupported/missing)
    for e in entries:
        if e.cache_key:
            dedup_map.setdefault(e.cache_key, []).append(e)
        else:
            nondedup_entries.append(e)

    # Load existing cache files for resume
    cached_features: dict[str, dict[str, Any]] = {}
    for ck in list(dedup_map.keys()):
        cache_file = cache_dir / f"{ck}.json"
        if cache_file.is_file():
            try:
                payload = json.loads(cache_file.read_text(encoding="utf-8"))
                # Verify stale cache invalidation
                if payload.get("extractor_version") != EXTRACTOR_VERSION:
                    cache_file.unlink(missing_ok=True)
                    continue
                if payload.get("source_hash") not in {e.source_hash for e in dedup_map[ck]}:
                    # Source changed -> invalidate
                    cache_file.unlink(missing_ok=True)
                    continue
                # Verified completed extraction -> reuse
                cached_features[ck] = payload
            except Exception:
                # Corrupt cache -> invalidate
                try:
                    cache_file.unlink(missing_ok=True)
                except Exception:
                    pass

    # Prepare output rows (load existing for atomic incremental writes)
    # We will rebuild features/failures from existing plus new results atomically after each dedup group
    # Collect all feature rows and failure rows including existing (for resume)
    all_feature_rows: list[dict[str, Any]] = list(existing_features.values())
    all_failure_rows: list[dict[str, Any]] = list(existing_failures.values()) if not args.retry_failures else []
    # If retry_failures, we cleared existing_failures dict, but we still need to keep failures that are not being retried? For now clear all and recompute.
    if args.retry_failures:
        all_failure_rows = []

    # Track which passage_ids already have a successful feature row (skip)
    successful_keys = {f"{r.get('bundle','')}::{r.get('passage_id','')}" for r in all_feature_rows}

    # For deduplication, we need to know feature column set to write wide CSV
    # Discover feature columns from cached features or from first extraction
    discovered_feature_cols: set[str] = set()
    for payload in cached_features.values():
        for k in payload.get("features", {}):
            discovered_feature_cols.add(k)
    if existing_feature_fieldnames:
        for col in existing_feature_fieldnames:
            if "__" in col:  # heuristic for feature cols
                discovered_feature_cols.add(col)

    # Process nondedup entries first (failures / unsupported) -> explicit failure reason
    for e in nondedup_entries:
        key = f"{e.meta['bundle']}::{e.meta['passage_id']}"
        if key in successful_keys:
            continue
        if not args.retry_failures and key in existing_failures:
            continue
        if e.is_unsupported:
            all_failure_rows.append({
                "bundle": e.meta["bundle"],
                "passage_id": e.meta["passage_id"],
                "composer": e.meta["composer"],
                "work": e.meta["work"],
                "source": e.meta["source"],
                "source_path": str(e.source_path) if e.source_path else "",
                "bar_start": e.bar_start,
                "bar_end": e.bar_end,
                "window_size": e.window_size,
                "failure_reason": e.unsupported_reason,
                "detail": "MIDI-derived notation must not be treated as original MusicXML; source flagged as MIDI-derived",
                "source_hash": "",
                "extractor_version": EXTRACTOR_VERSION,
                "cache_key": "",
            })
        elif e.source_path is None or not e.source_path.is_file():
            all_failure_rows.append({
                "bundle": e.meta["bundle"],
                "passage_id": e.meta["passage_id"],
                "composer": e.meta["composer"],
                "work": e.meta["work"],
                "source": e.meta["source"],
                "source_path": str(e.source_path) if e.source_path else "",
                "bar_start": e.bar_start,
                "bar_end": e.bar_end,
                "window_size": e.window_size,
                "failure_reason": "missing_source",
                "detail": f"Source score not found: {e.source_path or e.meta['source']}",
                "source_hash": "",
                "extractor_version": EXTRACTOR_VERSION,
                "cache_key": "",
            })
        else:
            # Missing bar coordinates etc.
            all_failure_rows.append({
                "bundle": e.meta["bundle"],
                "passage_id": e.meta["passage_id"],
                "composer": e.meta["composer"],
                "work": e.meta["work"],
                "source": e.meta["source"],
                "source_path": str(e.source_path) if e.source_path else "",
                "bar_start": e.bar_start,
                "bar_end": e.bar_end,
                "window_size": e.window_size,
                "failure_reason": "missing_window",
                "detail": "Missing or invalid bar coordinates",
                "source_hash": e.source_hash or "",
                "extractor_version": EXTRACTOR_VERSION,
                "cache_key": e.cache_key or "",
            })

    # Process each dedup group (one extraction per identical input)
    for ck, group in dedup_map.items():
        # Check if all passages in group already have success rows with matching provenance
        group_keys = {f"{e.meta['bundle']}::{e.meta['passage_id']}" for e in group}
        if group_keys.issubset(successful_keys) and ck in cached_features:
            # Verify existing rows match current cache_key and source_hash (invalidate stale)
            all_match = True
            for e in group:
                existing = next((r for r in all_feature_rows if r.get("bundle") == e.meta["bundle"] and r.get("passage_id") == e.meta["passage_id"]), None)
                if existing is None or existing.get("cache_key") != ck or existing.get("source_hash") != (e.source_hash or ""):
                    all_match = False
                    break
                if existing.get("extractor_version") != EXTRACTOR_VERSION:
                    all_match = False
                    break
            if all_match:
                continue
        # If any failure exists for these keys and we are not retrying, skip those that already failed
        # But per acceptance, every passage must have either features or explicit failure,
        # and restart should support retrying failures when requested.
        # If not retrying, keep existing failures.

        # If cached and verified, use it
        if ck in cached_features:
            feature_dict = cached_features[ck].get("features", {})
            # Expand to each passage_id (dedup retain row per ID), overwriting stale entries
            for e in group:
                key = f"{e.meta['bundle']}::{e.meta['passage_id']}"
                # Remove stale feature row if present (source/Extractor change)
                all_feature_rows = [r for r in all_feature_rows if not (r.get("bundle") == e.meta["bundle"] and r.get("passage_id") == e.meta["passage_id"])]
                row: dict[str, Any] = {
                    "bundle": e.meta["bundle"],
                    "passage_id": e.meta["passage_id"],
                    "composer": e.meta["composer"],
                    "work": e.meta["work"],
                    "source": e.meta["source"],
                    "source_path": str(e.source_path) if e.source_path else "",
                    "bar_start": e.bar_start,
                    "bar_end": e.bar_end,
                    "window_size": e.window_size,
                    "cache_key": ck,
                    "source_hash": e.source_hash or "",
                    "extractor_version": EXTRACTOR_VERSION,
                }
                row.update(feature_dict)
                all_feature_rows.append(row)
                for k in feature_dict:
                    discovered_feature_cols.add(k)
                # Remove any prior failure for this passage
                all_failure_rows = [r for r in all_failure_rows if not (r.get("bundle") == e.meta["bundle"] and r.get("passage_id") == e.meta["passage_id"])]
            successful_keys.update(group_keys)
            continue

        # Need to extract (one extraction for the group)
        representative = group[0]
        # Check for unsupported already? Those would be in nondedup, so not here
        # Attempt extraction
        failure_recorded = False
        try:
            # Prefer prepared window if provenance verified
            prepared = None
            if representative.source_hash:
                prepared = _try_prepared_window(representative.bundle, representative.meta, representative.source_hash, EXTRACTOR_VERSION)
            if prepared is not None and prepared.is_file():
                # Use prepared MusicXML window
                try:
                    feature_dict = _extract_from_prepared_file(prepared)
                except Exception as exc2:  # noqa: BLE001
                    # Prepared cache invalid or extraction failed -> fallback to crop
                    feature_dict = _extract_from_cropped_window(representative.source_path, representative.bar_start, representative.bar_end)  # type: ignore[arg-type]
            else:
                # Reproduce embedding pipeline's crop from original score
                feature_dict = _extract_from_cropped_window(representative.source_path, representative.bar_start, representative.bar_end)  # type: ignore[arg-type]

            # Save cache entry atomically (one per identical input)
            cache_payload = {
                "cache_key": ck,
                "source_hash": representative.source_hash,
                "bar_start": representative.bar_start,
                "bar_end": representative.bar_end,
                "window_size": representative.window_size,
                "extractor_version": EXTRACTOR_VERSION,
                "features": feature_dict,
                "prepared_used": str(prepared) if prepared else None,
            }
            cache_file = cache_dir / f"{ck}.json"
            _atomic_write_json(cache_file, cache_payload)
            cached_features[ck] = cache_payload

            # Expand to each passage_id, overwriting stale entries
            for e in group:
                # Remove stale row if present
                all_feature_rows = [r for r in all_feature_rows if not (r.get("bundle") == e.meta["bundle"] and r.get("passage_id") == e.meta["passage_id"])]
                row = {
                    "bundle": e.meta["bundle"],
                    "passage_id": e.meta["passage_id"],
                    "composer": e.meta["composer"],
                    "work": e.meta["work"],
                    "source": e.meta["source"],
                    "source_path": str(e.source_path) if e.source_path else "",
                    "bar_start": e.bar_start,
                    "bar_end": e.bar_end,
                    "window_size": e.window_size,
                    "cache_key": ck,
                    "source_hash": e.source_hash or "",
                    "extractor_version": EXTRACTOR_VERSION,
                }
                row.update(feature_dict)
                all_feature_rows.append(row)
                for k in feature_dict:
                    discovered_feature_cols.add(k)
                all_failure_rows = [r for r in all_failure_rows if not (r.get("bundle") == e.meta["bundle"] and r.get("passage_id") == e.meta["passage_id"])]
            successful_keys.update(group_keys)

            # Atomically save progress after each group (resume without repeating)
            _write_outputs(
                out_dir, features_path, failures_path, coverage_path, manifest_path,
                all_feature_rows, all_failure_rows, discovered_feature_cols,
                bundles, total_selected, entries, bundle_row_counts,
            )

        except Exception as exc:  # noqa: BLE001
            # Record explicit failure for each passage in group
            detail = str(exc).strip().replace("\n", " ")[:500]
            # Heuristic for window errors
            if "out of range" in detail.lower() or "no measures found" in detail.lower():
                reason = "window_out_of_range"
            elif "missing bar" in detail.lower() or "missing window" in detail.lower():
                reason = "missing_window"
            elif "malformed" in detail.lower() or "unsupported" in detail.lower():
                reason = "extraction_error"
            else:
                reason = "extraction_error"
            for e in group:
                key = f"{e.meta['bundle']}::{e.meta['passage_id']}"
                if not args.retry_failures and any(r.get("bundle") == e.meta["bundle"] and r.get("passage_id") == e.meta["passage_id"] for r in all_failure_rows):
                    continue
                all_failure_rows.append({
                    "bundle": e.meta["bundle"],
                    "passage_id": e.meta["passage_id"],
                    "composer": e.meta["composer"],
                    "work": e.meta["work"],
                    "source": e.meta["source"],
                    "source_path": str(e.source_path) if e.source_path else "",
                    "bar_start": e.bar_start,
                    "bar_end": e.bar_end,
                    "window_size": e.window_size,
                    "failure_reason": reason,
                    "detail": detail or type(exc).__name__,
                    "source_hash": e.source_hash or "",
                    "extractor_version": EXTRACTOR_VERSION,
                    "cache_key": ck,
                })
            # Save failures atomically as well
            _write_outputs(
                out_dir, features_path, failures_path, coverage_path, manifest_path,
                all_feature_rows, all_failure_rows, discovered_feature_cols,
                bundles, total_selected, entries, bundle_row_counts,
            )
            failure_recorded = True
            continue

    # Final write (if loop above already wrote incrementally, this is final consolidation)
    _write_outputs(
        out_dir, features_path, failures_path, coverage_path, manifest_path,
        all_feature_rows, all_failure_rows, discovered_feature_cols,
        bundles, total_selected, entries, bundle_row_counts,
    )

    # Every selected embedded passage has either features or explicit failure reason
    accounted = len(all_feature_rows) + len({f"{r.get('bundle')}::{r.get('passage_id')}" for r in all_failure_rows})
    # Count unique passage_ids
    unique_ids = {f"{e.meta['bundle']}::{e.meta['passage_id']}" for e in entries}
    if accounted < len(unique_ids):
        missing = unique_ids - {f"{r.get('bundle')}::{r.get('passage_id')}" for r in all_feature_rows} - {f"{r.get('bundle')}::{r.get('passage_id')}" for r in all_failure_rows}
        print(f"[warning] {len(missing)} passages without features or failure (should not happen): {sorted(list(missing))[:5]}", file=sys.stderr)

    print(f"[done] Bundles: {len(bundles)} | Selected embedded passages: {total_selected}")
    print(f"[done] Features: {len(all_feature_rows)} | Failures: {len(all_failure_rows)}")
    print(f"[done] Outputs: {out_dir}")
    print(f"  features: {features_path}")
    print(f"  failures: {failures_path}")
    print(f"  coverage: {coverage_path}")
    print(f"  manifest: {manifest_path}")
    # Validate coverage completeness
    coverage_ok = (len(all_feature_rows) + len(all_failure_rows) >= total_selected)
    if not coverage_ok:
        print("[warning] Not every selected passage accounted for", file=sys.stderr)
        return 1
    return 0


def _write_outputs(
    out_dir: Path,
    features_path: Path,
    failures_path: Path,
    coverage_path: Path,
    manifest_path: Path,
    feature_rows: list[dict[str, Any]],
    failure_rows: list[dict[str, Any]],
    feature_cols: set[str],
    bundles: list[Path],
    total_selected: int,
    entries: list[PassageEntry],
    bundle_row_counts: dict[str, int],
) -> None:
    # Features CSV: analysis-compatible wide format
    base_cols = ["bundle", "passage_id", "composer", "work", "source", "source_path", "bar_start", "bar_end", "window_size", "cache_key", "source_hash", "extractor_version"]
    feature_col_list = sorted(feature_cols)
    feature_fieldnames = base_cols + feature_col_list
    # Deduplicate rows by passage_id for writing (keep last)
    seen: dict[str, dict[str, Any]] = {}
    for r in feature_rows:
        key = f"{r.get('bundle')}::{r.get('passage_id')}"
        seen[key] = r
    deduped_feature_rows = list(seen.values())
    # Sort for deterministic output
    deduped_feature_rows.sort(key=lambda r: (r.get("bundle", ""), r.get("passage_id", "")))
    _atomic_write_csv(features_path, deduped_feature_rows, feature_fieldnames)

    # Failures CSV
    failure_fieldnames = ["bundle", "passage_id", "composer", "work", "source", "source_path", "bar_start", "bar_end", "window_size", "failure_reason", "detail", "source_hash", "extractor_version", "cache_key"]
    # Deduplicate failures similarly
    seen_f: dict[str, dict[str, Any]] = {}
    for r in failure_rows:
        key = f"{r.get('bundle')}::{r.get('passage_id')}"
        seen_f[key] = r
    deduped_failure_rows = list(seen_f.values())
    deduped_failure_rows.sort(key=lambda r: (r.get("bundle", ""), r.get("passage_id", "")))
    # Ensure at least header even if no failures
    _atomic_write_csv(failures_path, deduped_failure_rows, failure_fieldnames)

    # Coverage by composer and window size
    # Include missing individual scores explicitly
    from collections import Counter, defaultdict

    composer_counts: Counter = Counter()
    window_size_counts: Counter = Counter()
    composer_success: Counter = Counter()
    window_success: Counter = Counter()
    composer_failure: Counter = Counter()
    window_failure: Counter = Counter()
    for e in entries:
        comp = e.meta["composer"] or "(unknown)"
        ws = e.window_size or "(unknown)"
        composer_counts[comp] += 1
        window_size_counts[ws] += 1
    for r in deduped_feature_rows:
        comp = r.get("composer") or "(unknown)"
        ws = r.get("window_size") or "(unknown)"
        composer_success[comp] += 1
        window_success[ws] += 1
    for r in deduped_failure_rows:
        comp = r.get("composer") or "(unknown)"
        ws = r.get("window_size") or "(unknown)"
        composer_failure[comp] += 1
        window_failure[ws] += 1

    coverage_rows: list[dict[str, Any]] = []
    # By composer
    for comp in sorted(set(list(composer_counts.keys()) + list(composer_success.keys()) + list(composer_failure.keys()))):
        total = composer_counts.get(comp, 0)
        succ = composer_success.get(comp, 0)
        fail = composer_failure.get(comp, 0)
        coverage_rows.append({
            "group": "composer",
            "key": comp,
            "total_selected": total,
            "successful": succ,
            "failed": fail,
            "missing_source": sum(1 for r in deduped_failure_rows if (r.get("composer") or "(unknown)") == comp and r.get("failure_reason") == "missing_source"),
            "unsupported": sum(1 for r in deduped_failure_rows if (r.get("composer") or "(unknown)") == comp and r.get("failure_reason", "").startswith("unsupported")),
        })
    for ws in sorted(set(list(window_size_counts.keys()) + list(window_success.keys()) + list(window_failure.keys())), key=lambda x: (str(x))):
        total = window_size_counts.get(ws, 0)
        succ = window_success.get(ws, 0)
        fail = window_failure.get(ws, 0)
        coverage_rows.append({
            "group": "window_size",
            "key": str(ws),
            "total_selected": total,
            "successful": succ,
            "failed": fail,
            "missing_source": sum(1 for r in deduped_failure_rows if str(r.get("window_size") or "(unknown)") == str(ws) and r.get("failure_reason") == "missing_source"),
            "unsupported": sum(1 for r in deduped_failure_rows if str(r.get("window_size") or "(unknown)") == str(ws) and r.get("failure_reason", "").startswith("unsupported")),
        })
    # Overall
    coverage_rows.insert(0, {
        "group": "overall",
        "key": "all",
        "total_selected": total_selected,
        "successful": len(deduped_feature_rows),
        "failed": len(deduped_failure_rows),
        "missing_source": sum(1 for r in deduped_failure_rows if r.get("failure_reason") == "missing_source"),
        "unsupported": sum(1 for r in deduped_failure_rows if r.get("failure_reason", "").startswith("unsupported")),
    })
    coverage_fieldnames = ["group", "key", "total_selected", "successful", "failed", "missing_source", "unsupported"]
    _atomic_write_csv(coverage_path, coverage_rows, coverage_fieldnames)

    # Manifest
    manifest = {
        "extractor_version": EXTRACTOR_VERSION,
        "core_feature_schema_version": CORE_FEATURE_SCHEMA_VERSION,
        "registry_version": REGISTRY_VERSION,
        "bundles": [str(b) for b in bundles],
        "bundle_row_counts": bundle_row_counts,
        "total_selected": total_selected,
        "feature_rows": len(deduped_feature_rows),
        "failure_rows": len(deduped_failure_rows),
        "feature_columns": feature_col_list,
        "output_dir": str(out_dir),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    _atomic_write_json(manifest_path, manifest)


if __name__ == "__main__":
    raise SystemExit(main())
