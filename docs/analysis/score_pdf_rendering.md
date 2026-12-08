# Deterministic score PDF and measure geometry

`gradus.output.score_pdf` renders a MusicXML/MXL score to a readable PDF, keeps
the corresponding vector SVG for each page, and writes a machine-readable index
from canonical measure identity to page, system and clickable bounds spanning
both staves. Verovio is used for the engraved pages and layout metadata, so the
geometry describes the exact PDF and SVG pages. The source score is read only;
no score in `data/scores/` is modified.

## Environment requirements

- Python 3.12 (repository `.venv` is preferred).
- Gradus with the notation extra: `pip install -e '.[notation]'` (installs
  `verovio>=6,<7`). Verified with Verovio 6.3.0.
- `rsvg-convert` (librsvg) to turn each engraved SVG page into a vector PDF.
  On macOS: `brew install librsvg`.
- `pdfunite` (poppler-utils) to merge multi-page scores. On macOS:
  `brew install poppler`.
- Optional `pdfinfo` for inspecting the resulting PDF; not required by the
  renderer.

The CLI reports a clear error and exits non-zero when Verovio, `rsvg-convert`
or `pdfunite` is missing, or when the engine cannot load or lay out the score.
It never substitutes an older cached PDF for a failed render.

## Reproducible command

From the repository root:

```bash
python scripts/render_score_pdf.py \
  --source data/scores/reference/debussy_clair-de-lune.musicxml
```

For a compressed source or an explicit destination:

```bash
python scripts/render_score_pdf.py \
  --source tests/fixtures/real_mxl_basic_grand_staff.mxl \
  --output-dir artifacts/runs/score_pdf/mxl_check --json
```

Useful options: `--force` re-renders even when a matching cache exists,
`--xml-id-seed` overrides the fixed Verovio id seed, and `--json` prints a
machine-readable summary. The default source is the Clair de lune reference
score; default output is `artifacts/runs/score_pdf/<piece-slug>/`.

For the current reference score this produces 6 pages and 72 measures. The
output directory contains the PDF, geometry and manifest per render key, plus
one SVG file per page:

- `<key>.pdf` — the readable engraved PDF;
- `<key>.page-0001.svg` … — the exact vector pages used to create the PDF and
  displayed by the score-first demo in a horizontal scroller;
- `<key>.geometry.json` — the measure geometry index;
- `<key>.render.json` — provenance and identity manifest.

Files are named by render identity, so old revisions remain as historical
evidence. Consumers must resolve the current key from a fresh
`render_score_pdf(...)` result or the manifest; they must not pick an arbitrary
PDF with a glob.

## Identity, provenance and cache safety

The render key is a SHA-256 of:

- `source_sha256` — hash of the **exact source file bytes** (for MXL, the
  archive bytes, not the extracted payload);
- `score_revision` — the Gradus `ScoreRegistry` revision of the normalized
  score, the same revision the demo catalog uses;
- `renderer_version` — `verovio.toolkit().getVersion()`;
- `render_schema` / `geometry_schema` versions;
- the full renderer option set.

A cached render is reused only when the PDF, geometry, manifest and every page
SVG exist, the PDF starts with `%PDF-` and is non-trivial in size, both JSON
files parse, their identities match byte-for-byte, and the geometry refers to
that same PDF filename. Any
mismatch, corruption, `--force`, or renderer failure triggers a fresh render;
if that render fails the result has **no** PDF path, so a stale file can never
be served in its place.

Verovio options are fixed: `inputFrom=xml`, `breaks=encoded` when the source
declares page/system breaks (`auto` otherwise), `scale=100`, and a fixed
`xmlIdSeed`. Repeated renders therefore produce identical SVG geometry,
measure identities and layout mapping. Verovio's engraving coordinate scale is
not the same as the page dimensions declared in the source `<page-layout>`;
using the declared numbers makes encoded systems overflow the page, so the
renderer keeps Verovio's A4 default page size and preserves the source's
encoded breaks. The PDF page sizes actually used are recorded in the index. The
render copy removes private-use `MScore Text` words because Verovio does not map
that source font; these can otherwise appear as oversized stray glyphs.
Structured dynamics and ordinary text are retained. The source file and its
hash are unchanged.

The manifest records the source path, byte count, hash, whether it was a
compressed MXL, and its rootfile path. Verovio's non-fatal engraving warnings
are silenced (the engine writes them directly to stderr); load failures are
still detected from the engine log and surfaced in diagnostics.

## Geometry index

`gradus.measure_geometry.v1` contains:

- `identity`, `render_key`, `pdf_file`, `page_count`;
- `pages[]` — page number, SVG viewBox size, PDF size in points, and system
  indices on the page;
- `systems[]` — page/system identity and the measures on that system;
- `measures[]` — one record per canonical measure with `canonical_measure_id`,
  printed `measure_number`, 1-based `measure_index`, exact `start`/`end`
  fractions, and a list of `placements`;
- `by_label` — printed measure label to canonical ids (for repeated labels).

`canonical_measure_id` is the printed measure number, or `<number>#<index>`
when a label repeats. This matches the canonical identity used by the demo's
selection resolver. A placement carries:

- `page` (1-based) and `system` (1-based within that page);
- `bounds_svg` in Verovio viewBox units;
- `bounds_pdf_points` in PDF points (viewBox units × `units_to_points`);
- `bounds_normalized` as fractions of page width/height — use these for
  clickable overlays in a PDF viewer at any zoom or page size;
- `staves[]` — per-staff top/bottom and staff spacing, ordered top to bottom.

Vertical bounds are the upper staff's top line minus two staff spaces through
the lower staff's bottom line plus two staff spaces, clamped to the page. They
therefore cover both staves of the grand staff, including ledger-line space.
`placements` is a list so a measure split across systems or pages can be
represented more than once; the current reference score has one placement per
measure.

librsvg does not emit PDF link annotations from SVG `<a>` elements, so the PDF
itself has no embedded measure links. The geometry JSON is the authoritative
mapping for clickable regions.

## Verification

```bash
python -m pytest tests/unit/test_score_pdf_renderer.py -q
```

The checks cover MXL input, PDF output, geometry coverage of every measure and
both staves, the real 72-measure reference score, repeated-render stability,
cache invalidation on source revision change, and failure reporting.
