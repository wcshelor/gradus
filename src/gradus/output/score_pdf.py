"""Deterministic MusicXML/MXL -> PDF rendering with canonical measure geometry.

Verovio is the Gradus-supported renderer (``pip install gradus[notation]``). It
is used here for *both* the engraved pages and the layout metadata, so the
measure geometry always describes the exact PDF that was produced. Page breaks
encoded in the source are honoured, the XML id seed is fixed, and every content
that affects the result is part of the render identity. Cached files are named
by that identity; a failed or mismatched render never falls back to an older
PDF. The source score is read only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from gradus.assistant.score_registry import ScoreRegistry
from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.normalize.schema import MeasureIR, ScoreIR
from gradus.paths import repository_root, scratch_directory

SCHEMA_VERSION = "gradus.score_pdf.v1"
GEOMETRY_SCHEMA = "gradus.measure_geometry.v1"
DEFAULT_XML_ID_SEED = 20261130

# Keep the clickable slice a little taller than the two staves so ledger lines,
# accidentals and expression marks remain inside the measure's vertical bounds.
STAFF_PADDING_SPACES = 2.0

_SVG_NS = "http://www.w3.org/2000/svg"
_S = f"{{{_SVG_NS}}}"
_LINE_RE = re.compile(
    r"^\s*M\s*(-?[\d.]+)\s+(-?[\d.]+)\s+L\s*(-?[\d.]+)\s+(-?[\d.]+)\s*$"
)


@dataclass(frozen=True, slots=True)
class RenderIdentity:
    """Everything that must match before a cached PDF may be reused."""

    source_sha256: str
    score_revision: str
    renderer_version: str
    geometry_schema: str = GEOMETRY_SCHEMA
    render_schema: str = SCHEMA_VERSION
    render_options: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def key(self) -> str:
        payload = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


@dataclass(slots=True)
class ScorePdfResult:
    status: str  # success | cache_hit | render_failed | invalid_path
    pdf_path: Path | None = None
    geometry_path: Path | None = None
    manifest_path: Path | None = None
    page_svg_paths: tuple[Path, ...] = ()
    identity: RenderIdentity | None = None
    geometry: dict[str, Any] | None = None
    diagnostics: tuple[str, ...] = ()
    timings: dict[str, float] | None = None


@dataclass(slots=True)
class _Paths:
    pdf: Path
    geometry: Path
    manifest: Path


def _ensure_inside_artifacts(path: Path) -> Path:
    artifacts = (repository_root() / "artifacts").resolve()
    resolved = path.resolve()
    try:
        resolved.relative_to(artifacts)
    except ValueError as exc:
        raise ValueError(
            f"Path escapes repository artifacts: {path} (resolved {resolved})"
        ) from exc
    return resolved


def _slug(path: Path) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", path.stem.lower()).strip("_")
    return slug or "score"


def _atomic_write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    if isinstance(data, bytes):
        tmp.write_bytes(data)
    else:
        tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, path)


@contextmanager
def _quiet_verovio():
    """Silence Verovio's C++ warnings; failures are detected from return values.

    The engine writes hundreds of non-fatal engraving warnings directly to file
    descriptor 2, which Python's redirect_stderr cannot intercept. This keeps
    the command readable without hiding converter errors (those are captured
    from subprocess output) or load failures (checked via ``getLog()``).
    """
    sys.stderr.flush()
    saved = os.dup(2)
    null_fd = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(null_fd, 2)
        yield
    finally:
        sys.stderr.flush()
        os.dup2(saved, 2)
        os.close(saved)
        os.close(null_fd)


def _tool_version(command: str) -> str | None:
    found = shutil.which(command)
    if found is None:
        return None
    try:
        proc = subprocess.run(
            [found, "--version"], capture_output=True, text=True, timeout=15
        )
        line = (proc.stdout or proc.stderr).strip().splitlines()
        return line[0] if line else found
    except Exception:
        return found


def _require_tool(command: str, install_hint: str) -> str:
    found = shutil.which(command)
    if found is None:
        raise RuntimeError(
            f"Required renderer tool '{command}' not found on PATH. {install_hint}"
        )
    return found


def _load_verovio():
    try:
        import verovio  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Verovio is required; install with `pip install gradus[notation]` "
            "(verovio>=6,<7)."
        ) from exc
    return verovio


def _has_encoded_breaks(root: ET.Element) -> bool:
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] != "print":
            continue
        if node.get("new-page") == "yes" or node.get("new-system") == "yes":
            return True
    return False


def _decode_payload(payload: bytes) -> str:
    try:
        return payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        # MusicXML is UTF-8 by contract; keep a deterministic fallback so a
        # legacy latin-1 file still reaches Verovio rather than crashing.
        return payload.decode("latin-1")


def _verovio_payload(payload: bytes) -> str:
    """Remove unsupported MuseScore PUA text glyphs from the render copy.

    Clair de lune's MusicXML includes duplicated dynamic text encoded with the
    MuseScore Text font (U+E520). Verovio/librsvg do not have that font mapping
    and draw the glyph codes as enormous stray characters. Structured dynamics
    and ordinary text directions are retained; only private-use words from
    that font are removed from the renderer input. The original source bytes
    remain untouched and are still used for provenance.
    """
    text = _decode_payload(payload)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return text
    parents = {child: parent for parent in root.iter() for child in parent}
    removed = False
    for words in list(root.iter()):
        if words.tag.rsplit("}", 1)[-1] != "words":
            continue
        font = (words.get("font-family") or "").casefold()
        content = words.text or ""
        if "mscore text" not in font or not content.strip():
            continue
        if all(0xE000 <= ord(char) <= 0xF8FF or char.isspace() for char in content):
            parent = parents.get(words)
            if parent is not None:
                parent.remove(words)
                removed = True
    if not removed:
        return text
    return ET.tostring(root, encoding="unicode")


def canonical_measure_id(measure: MeasureIR, counts: dict[str, int]) -> str:
    """Stable key for a measure; disambiguate repeated printed labels."""
    if counts.get(measure.measure_number, 0) > 1:
        return f"{measure.measure_number}#{measure.measure_index}"
    return measure.measure_number


def _svg_page_dimensions(root: ET.Element) -> tuple[float, float, float]:
    """Return (viewBox width, viewBox height, SVG px width).

    Verovio emits an outer ``<svg width="1190px" ...>`` and an inner
    ``<svg class="definition-scale" viewBox="0 0 11900 16830">``. Geometry is
    expressed in the inner user units; the outer width in CSS px determines the
    PDF page size produced by rsvg-convert at --dpi=96.
    """
    scaled = root.find(f".//{_S}svg[@class='definition-scale']")
    if scaled is not None and scaled.get("viewBox"):
        parts = [float(v) for v in scaled.get("viewBox", "").replace(",", " ").split()]
        if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
            px_match = re.match(r"^\s*([\d.]+)px\s*$", root.get("width", ""))
            px_width = float(px_match.group(1)) if px_match else parts[2]
            return parts[2], parts[3], px_width
    width_match = re.match(r"^\s*([\d.]+)px\s*$", root.get("width", ""))
    height_match = re.match(r"^\s*([\d.]+)px\s*$", root.get("height", ""))
    if width_match and height_match:
        return float(width_match.group(1)), float(height_match.group(1)), float(
            width_match.group(1)
        )
    raise RuntimeError("Verovio SVG has no usable viewBox or pixel dimensions")


def _staff_line_boxes(staff_group: ET.Element) -> dict[str, float] | None:
    lines: list[tuple[float, float, float, float]] = []
    for path in staff_group.iter(f"{_S}path"):
        match = _LINE_RE.match(path.get("d") or "")
        if match is None:
            continue
        lines.append(tuple(float(v) for v in match.groups()))  # type: ignore[arg-type]
    if not lines:
        return None
    xs = [v for line in lines for v in (line[0], line[2])]
    ys = [v for line in lines for v in (line[1], line[3])]
    top, bottom = min(ys), max(ys)
    spacing = (bottom - top) / (len(lines) - 1) if len(lines) > 1 else 1.0
    return {
        "x": min(xs),
        "width": max(xs) - min(xs),
        "top": top,
        "bottom": bottom,
        "staff_space": spacing,
    }


def _ancestor_with_class(
    element: ET.Element, parents: dict[ET.Element, ET.Element], class_name: str
) -> ET.Element | None:
    current = parents.get(element)
    while current is not None:
        if class_name in (current.get("class") or "").split():
            return current
        current = parents.get(current)
    return None


def _round(value: float) -> float:
    return round(float(value), 3)


def _measure_geometry(
    svg_pages: list[str],
    toolkit: Any,
    score: ScoreIR,
    identity: RenderIdentity,
    pdf_name: str,
) -> dict[str, Any]:
    """Derive per-measure page/system/vertical bounds from engraved SVG."""
    namespace = {"s": _SVG_NS}
    counts: dict[str, int] = {}
    for measure in score.measures:
        counts[measure.measure_number] = counts.get(measure.measure_number, 0) + 1
    # Engraved measures carry only the printed number, so map each nth
    # occurrence to the canonical id of that exact score measure.
    canonical_by_occurrence: dict[str, list[str]] = {}
    for measure in score.measures:
        canonical_by_occurrence.setdefault(measure.measure_number, []).append(
            canonical_measure_id(measure, counts)
        )
    occurrence_index: dict[str, int] = {}

    pages: list[dict[str, Any]] = []
    systems: list[dict[str, Any]] = []
    placements: dict[str, list[dict[str, Any]]] = {
        canonical_measure_id(m, counts): [] for m in score.measures
    }
    engraved_numbers: list[str] = []
    for page_index, svg_text in enumerate(svg_pages, start=1):
        root = ET.fromstring(svg_text)
        page_width, page_height, px_width = _svg_page_dimensions(root)
        # rsvg-convert at 96 dpi: 1 CSS px = 0.75 pt.
        units_to_points = 0.75 * px_width / page_width
        parents = {child: parent for parent in root.iter() for child in parent}
        system_nodes = root.findall(".//s:g[@class='system']", namespace)
        system_positions = {node: index for index, node in enumerate(system_nodes, start=1)}
        page_systems: list[int] = []
        for system_index, system_node in enumerate(system_nodes, start=1):
            system_id = f"p{page_index}s{system_index}"
            systems.append(
                {
                    "system_id": system_id,
                    "page": page_index,
                    "system": system_index,
                    "verovio_id": system_node.get("id"),
                }
            )
            page_systems.append(system_index)
        pages.append(
            {
                "page": page_index,
                "svg_width": _round(page_width),
                "svg_height": _round(page_height),
                "pdf_width_pt": _round(page_width * units_to_points),
                "pdf_height_pt": _round(page_height * units_to_points),
                "units_to_points": _round(units_to_points),
                "systems": page_systems,
            }
        )
        for measure_node in root.findall(".//s:g[@class='measure']", namespace):
            verovio_id = measure_node.get("id")
            attrs = toolkit.getElementAttr(verovio_id) if verovio_id else {}
            number = str(attrs.get("n", "")) if attrs else ""
            engraved_numbers.append(number)
            if not number:
                raise RuntimeError(
                    f"Engraved measure on page {page_index} has no measure number"
                )
            seen = occurrence_index.get(number, 0)
            candidates = canonical_by_occurrence.get(number, [])
            if seen >= len(candidates):
                raise RuntimeError(
                    f"Engraved measure {number!r} has more occurrences than the "
                    "normalized score"
                )
            canonical = candidates[seen]
            occurrence_index[number] = seen + 1
            system_node = _ancestor_with_class(measure_node, parents, "system")
            system_index = system_positions.get(system_node, 1)
            staff_boxes: list[dict[str, Any]] = []
            for staff_group in measure_node.findall(".//s:g[@class='staff']", namespace):
                box = _staff_line_boxes(staff_group)
                if box is not None:
                    staff_boxes.append(box)
            if not staff_boxes:
                raise RuntimeError(
                    f"Measure {number!r} on page {page_index} has no engraved staff lines"
                )
            staves_sorted = sorted(staff_boxes, key=lambda box: box["top"])
            spacing = max(box["staff_space"] for box in staves_sorted)
            x = min(box["x"] for box in staves_sorted)
            x_end = max(box["x"] + box["width"] for box in staves_sorted)
            # The clickable slice covers both staves of the grand staff.
            y_top = staves_sorted[0]["top"] - STAFF_PADDING_SPACES * spacing
            y_bottom = staves_sorted[-1]["bottom"] + STAFF_PADDING_SPACES * spacing
            # Padding is cosmetic; clamp it to the page so a measure near the
            # margin never advertises an unclickable region outside the PDF.
            x = max(0.0, min(x, page_width))
            x_end = max(0.0, min(x_end, page_width))
            y_top = max(0.0, min(y_top, page_height))
            y_bottom = max(0.0, min(y_bottom, page_height))
            bounds = {
                "x": _round(x),
                "y": _round(y_top),
                "width": _round(x_end - x),
                "height": _round(y_bottom - y_top),
            }
            if (
                bounds["x"] < -1
                or bounds["y"] < -1
                or bounds["x"] + bounds["width"] > page_width + 1
                or bounds["y"] + bounds["height"] > page_height + 1
            ):
                raise RuntimeError(
                    f"Measure {number!r} on page {page_index} lies outside the "
                    "engraved page; refusing to emit geometry for clipped notation"
                )
            placement = {
                "page": page_index,
                "system": system_index,
                "system_id": f"p{page_index}s{system_index}",
                "verovio_measure_id": verovio_id,
                "bounds_svg": bounds,
                "bounds_pdf_points": {
                    key: _round(value * units_to_points) for key, value in bounds.items()
                },
                "bounds_normalized": {
                    "x": _round(bounds["x"] / page_width),
                    "y": _round(bounds["y"] / page_height),
                    "width": _round(bounds["width"] / page_width),
                    "height": _round(bounds["height"] / page_height),
                },
                "staves": [
                    {
                        "staff": index,
                        "top": _round(box["top"]),
                        "bottom": _round(box["bottom"]),
                        "staff_space": _round(box["staff_space"]),
                        "x": _round(box["x"]),
                        "width": _round(box["width"]),
                    }
                    for index, box in enumerate(staves_sorted, start=1)
                ],
            }
            placements[canonical].append(placement)

    # Verify the engraving order matches the normalized score exactly. Repeated
    # labels are mapped by their nth occurrence, so compare the raw numbers.
    if engraved_numbers != [m.measure_number for m in score.measures]:
        raise RuntimeError(
            "Verovio engraved measure sequence does not match the normalized "
            f"score (engraved {len(engraved_numbers)}, score {len(score.measures)})"
        )

    measures: list[dict[str, Any]] = []
    by_label: dict[str, list[str]] = {}
    for measure in score.measures:
        canonical = canonical_measure_id(measure, counts)
        if not placements[canonical]:
            raise RuntimeError(f"Measure {canonical!r} has no engraved placement")
        by_label.setdefault(measure.measure_number, []).append(canonical)
        measures.append(
            {
                "canonical_measure_id": canonical,
                "measure_number": measure.measure_number,
                "measure_index": measure.measure_index,
                "start": str(measure.start),
                "end": str(measure.end),
                "placements": placements[canonical],
            }
        )
    for system in systems:
        members = [
            placement
            for record in measures
            for placement in record["placements"]
            if placement["system_id"] == system["system_id"]
        ]
        system["measure_ids"] = [
            record["canonical_measure_id"]
            for record in measures
            if any(
                placement["system_id"] == system["system_id"]
                for placement in record["placements"]
            )
        ]
        if members:
            system["bounds_svg"] = {
                "x": _round(min(p["bounds_svg"]["x"] for p in members)),
                "y": _round(min(p["bounds_svg"]["y"] for p in members)),
                "width": _round(
                    max(
                        p["bounds_svg"]["x"] + p["bounds_svg"]["width"]
                        for p in members
                    )
                    - min(p["bounds_svg"]["x"] for p in members)
                ),
                "height": _round(
                    max(
                        p["bounds_svg"]["y"] + p["bounds_svg"]["height"]
                        for p in members
                    )
                    - min(p["bounds_svg"]["y"] for p in members)
                ),
            }
    return {
        "schema": GEOMETRY_SCHEMA,
        "identity": identity.as_dict(),
        "render_key": identity.key,
        "pdf_file": pdf_name,
        "page_count": len(pages),
        "pages": pages,
        "systems": systems,
        "measures": measures,
        "by_label": by_label,
    }


def _pdf_is_readable(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-" and path.stat().st_size > 1000
    except OSError:
        return False


def _cache_valid(paths: _Paths, identity: RenderIdentity) -> tuple[bool, str]:
    if not all(path.is_file() for path in (paths.pdf, paths.geometry, paths.manifest)):
        return False, "cache files missing"
    if not _pdf_is_readable(paths.pdf):
        return False, "cached PDF is unreadable"
    try:
        manifest = json.loads(paths.manifest.read_text(encoding="utf-8"))
        geometry = json.loads(paths.geometry.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, f"cache metadata unreadable: {exc}"
    if manifest.get("schema") != SCHEMA_VERSION:
        return False, "cache schema mismatch"
    if manifest.get("identity") != identity.as_dict():
        return False, "render identity mismatch"
    if geometry.get("schema") != GEOMETRY_SCHEMA:
        return False, "geometry schema mismatch"
    if geometry.get("identity") != identity.as_dict():
        return False, "geometry identity mismatch"
    if geometry.get("pdf_file") != paths.pdf.name:
        return False, "geometry refers to a different PDF"
    if not geometry.get("pages") or not geometry.get("measures"):
        return False, "geometry index is empty"
    svg_files = manifest.get("svg_files")
    if not isinstance(svg_files, list) or len(svg_files) != len(geometry["pages"]):
        return False, "cached page SVG list is missing or incomplete"
    if not all((paths.pdf.parent / str(name)).is_file() for name in svg_files):
        return False, "cached page SVG is missing"
    return True, ""


def render_score_pdf(
    source: str | Path,
    out_dir: str | Path | None = None,
    *,
    force: bool = False,
    render_options: dict[str, Any] | None = None,
    xml_id_seed: int = DEFAULT_XML_ID_SEED,
) -> ScorePdfResult:
    """Render a source score to PDF and a canonical measure geometry index.

    Outputs are written to ``artifacts/runs/score_pdf/<slug>/`` by default and
    named by render identity. On any renderer/converter error the result has no
    paths: an old cached PDF is never substituted for a failed render.
    """
    started = time.monotonic()
    diagnostics: list[str] = []
    source_path = Path(source).expanduser().resolve()
    try:
        if out_dir is None:
            out_dir = repository_root() / "artifacts" / "runs" / "score_pdf" / _slug(
                source_path
            )
        destination = _ensure_inside_artifacts(Path(out_dir).resolve())
    except Exception as exc:
        return ScorePdfResult(
            status="invalid_path", diagnostics=(f"invalid output path: {exc}",)
        )

    try:
        raw_bytes = source_path.read_bytes()
        document = load_musicxml_document(source_path)
        score = build_score_ir(document)
        if not score.measures:
            raise RuntimeError("score has no measures")
        revision = ScoreRegistry().register(score).revision
    except Exception as exc:
        return ScorePdfResult(
            status="render_failed",
            diagnostics=(f"cannot read source score: {type(exc).__name__}: {exc}",),
            timings={"total": time.monotonic() - started},
        )

    try:
        verovio = _load_verovio()
        toolkit = verovio.toolkit()
        renderer_version = str(toolkit.getVersion())
    except Exception as exc:
        return ScorePdfResult(
            status="render_failed",
            diagnostics=(f"Verovio unavailable: {exc}",),
            timings={"total": time.monotonic() - started},
        )

    options: dict[str, Any] = {
        "inputFrom": "xml",
        "breaks": "encoded" if _has_encoded_breaks(document.root) else "auto",
        "scale": 100,
        "xmlIdSeed": xml_id_seed,
    }
    # Verovio's engraving coordinate scale differs from the page dimensions
    # declared in the source ``<page-layout>``. Using the source numbers makes
    # encoded systems overflow the page, so keep Verovio's A4 default and rely
    # on ``breaks=encoded`` to preserve the source's page/system structure.
    if render_options:
        options.update(render_options)
    identity_options = {
        **options,
        "gradusTextWorkaround": "remove_mscore_text_private_use.v1",
    }
    identity = RenderIdentity(
        source_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        score_revision=revision,
        renderer_version=renderer_version,
        render_options=identity_options,
    )
    key = identity.key
    paths = _Paths(
        pdf=destination / f"{key}.pdf",
        geometry=destination / f"{key}.geometry.json",
        manifest=destination / f"{key}.render.json",
    )

    if not force:
        valid, reason = _cache_valid(paths, identity)
        if valid:
            manifest = json.loads(paths.manifest.read_text(encoding="utf-8"))
            return ScorePdfResult(
                status="cache_hit",
                pdf_path=paths.pdf,
                geometry_path=paths.geometry,
                manifest_path=paths.manifest,
                page_svg_paths=tuple(
                    paths.pdf.parent / name for name in manifest.get("svg_files", [])
                ),
                identity=identity,
                geometry=json.loads(paths.geometry.read_text(encoding="utf-8")),
                diagnostics=(),
                timings={"lookup": time.monotonic() - started},
            )
        if reason:
            diagnostics.append(f"cached render ignored: {reason}")

    try:
        rsvg = _require_tool(
            "rsvg-convert", "Install librsvg (macOS: `brew install librsvg`)."
        )
    except Exception as exc:
        return ScorePdfResult(
            status="render_failed",
            diagnostics=tuple(diagnostics + [str(exc)]),
            identity=identity,
            timings={"total": time.monotonic() - started},
        )

    try:
        with tempfile.TemporaryDirectory(
            prefix="gradus-score-pdf-", dir=scratch_directory()
        ) as temp_name:
            tmp = Path(temp_name)
            try:
                toolkit.setOptions(options)
            except Exception as exc:
                raise RuntimeError(f"Verovio rejected render options: {exc}") from exc
            with _quiet_verovio():
                if not toolkit.loadData(_verovio_payload(document.xml_payload)):
                    log = str(toolkit.getLog() if hasattr(toolkit, "getLog") else "")
                    raise RuntimeError(
                        "Verovio could not load the MusicXML source"
                        + (f": {log[:600]}" if log else "")
                    )
            page_count = toolkit.getPageCount()
            if page_count < 1:
                raise RuntimeError("Verovio produced no pages")
            svg_pages: list[str] = []
            page_pdfs: list[Path] = []
            for page in range(1, page_count + 1):
                with _quiet_verovio():
                    svg = toolkit.renderToSVG(page)
                if not svg or "<svg" not in svg:
                    raise RuntimeError(f"Verovio produced no SVG for page {page}")
                svg_pages.append(svg)
                svg_path = tmp / f"page_{page:04d}.svg"
                pdf_path = tmp / f"page_{page:04d}.pdf"
                svg_path.write_text(svg, encoding="utf-8")
                command = [
                    rsvg,
                    "--format=pdf",
                    "--dpi-x=96",
                    "--dpi-y=96",
                    "--background-color=white",
                    "-o",
                    str(pdf_path),
                    str(svg_path),
                ]
                proc = subprocess.run(
                    command, capture_output=True, text=True, timeout=180
                )
                if proc.returncode != 0 or not pdf_path.is_file():
                    raise RuntimeError(
                        f"rsvg-convert failed for page {page}: "
                        f"{(proc.stderr or proc.stdout).strip()[:600]}"
                    )
                page_pdfs.append(pdf_path)

            geometry = _measure_geometry(svg_pages, toolkit, score, identity, paths.pdf.name)

            if len(page_pdfs) == 1:
                pdf_bytes = page_pdfs[0].read_bytes()
            else:
                pdfunite = _require_tool(
                    "pdfunite", "Install poppler-utils (macOS: `brew install poppler`)."
                )
                merged = tmp / "merged.pdf"
                proc = subprocess.run(
                    [pdfunite, *[str(p) for p in page_pdfs], str(merged)],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                if proc.returncode != 0 or not merged.is_file():
                    raise RuntimeError(
                        "pdfunite failed to merge pages: "
                        f"{(proc.stderr or proc.stdout).strip()[:600]}"
                    )
                pdf_bytes = merged.read_bytes()
            if not pdf_bytes.startswith(b"%PDF-") or len(pdf_bytes) < 1000:
                raise RuntimeError("PDF converter produced an empty or invalid PDF")
    except Exception as exc:
        return ScorePdfResult(
            status="render_failed",
            diagnostics=tuple(diagnostics + [f"render failed: {type(exc).__name__}: {exc}"]),
            identity=identity,
            timings={"total": time.monotonic() - started},
        )

    manifest: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "identity": identity.as_dict(),
        "render_key": key,
        "source": {
            "path": str(source_path),
            "sha256": identity.source_sha256,
            "bytes": len(raw_bytes),
            "compressed": document.compressed,
            "rootfile": document.rootfile_path,
        },
        "score_revision": revision,
        "renderer": {
            "name": "verovio",
            "version": renderer_version,
            "pdf_converter": _tool_version("rsvg-convert"),
            "pdf_merger": _tool_version("pdfunite") if page_count > 1 else None,
        },
        "pdf_file": paths.pdf.name,
        "svg_files": [
            f"{key}.page-{page:04d}.svg" for page in range(1, page_count + 1)
        ],
        "geometry_file": paths.geometry.name,
        "page_count": geometry["page_count"],
        "measure_count": len(geometry["measures"]),
    }
    try:
        _atomic_write(paths.pdf, pdf_bytes)
        for svg_text, svg_name in zip(svg_pages, manifest["svg_files"]):
            _atomic_write(destination / svg_name, svg_text)
        _atomic_write(paths.geometry, json.dumps(geometry, indent=2, sort_keys=True))
        _atomic_write(paths.manifest, json.dumps(manifest, indent=2, sort_keys=True))
    except Exception as exc:
        return ScorePdfResult(
            status="render_failed",
            diagnostics=tuple(diagnostics + [f"artifact write failed: {exc}"]),
            identity=identity,
            timings={"total": time.monotonic() - started},
        )
    return ScorePdfResult(
        status="success",
        pdf_path=paths.pdf,
        geometry_path=paths.geometry,
        manifest_path=paths.manifest,
        page_svg_paths=tuple(destination / name for name in manifest["svg_files"]),
        identity=identity,
        geometry=geometry,
        diagnostics=tuple(diagnostics),
        timings={"total": time.monotonic() - started},
    )
