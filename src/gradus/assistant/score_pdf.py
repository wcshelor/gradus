"""Thin adapter between the demo server and the gradus-ad2.1 PDF contract.

ad2.1 owns PDF rendering and measure geometry (:mod:`gradus.output.score_pdf`).
This module only resolves a catalog piece to that renderer's PDF and passes its
geometry through untouched. It deliberately defines no second PDF or geometry
format: when ad2.1 changes its renderer, the demo follows automatically.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gradus.output.score_pdf import render_score_pdf

_ALLOWED_SOURCE_SUFFIXES = frozenset({".musicxml", ".xml", ".mxl"})


class ScorePdfError(RuntimeError):
    """A score could not be resolved to a readable PDF.

    Messages are shown to the demo user, so they say what failed and what to do.
    """


@dataclass(frozen=True, slots=True)
class ScorePdfInfo:
    """PDF path plus provenance from the ad2.1 render result."""

    piece_id: str
    pdf_path: Path
    source_path: Path
    source_sha256: str
    revision: str | None
    renderer: str
    geometry: dict[str, Any] | None = None
    page_svg_paths: tuple[Path, ...] = ()
    manifest_path: Path | None = None
    status: str = "success"

    def to_dict(self) -> dict[str, Any]:
        return {
            "piece_id": self.piece_id,
            "pdf_path": str(self.pdf_path),
            "source_path": str(self.source_path),
            "source_sha256": self.source_sha256,
            "revision": self.revision,
            "renderer": self.renderer,
            "status": self.status,
            # Passed through verbatim from ad2.1; no competing schema here.
            "geometry": self.geometry,
        }


def _valid_pdf(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 1000:
            return False
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False


def resolve_score_pdf(
    piece_id: str,
    source_path: str | Path,
    *,
    revision: str | None = None,
    cache_dir: str | Path | None = None,
) -> ScorePdfInfo:
    """Return the ad2.1 PDF for one catalog piece, rendering it if needed."""
    source = Path(source_path).expanduser()
    if not source.is_file():
        raise ScorePdfError(
            f"Score source is missing: {source}. "
            "Re-add the piece with Add New Piece or choose another score."
        )
    if source.stat().st_size == 0 or source.suffix.lower() not in _ALLOWED_SOURCE_SUFFIXES:
        raise ScorePdfError(
            f"Unsupported or empty score source: {source}. "
            "Add a non-empty .musicxml, .xml or .mxl file."
        )

    # ``render_score_pdf`` validates identity and never serves a stale PDF after
    # a failed render. Diagnostics are surfaced rather than swallowed.
    result = render_score_pdf(source, out_dir=cache_dir)
    if result.status in ("success", "cache_hit") and result.pdf_path and _valid_pdf(result.pdf_path):
        identity = result.identity
        return ScorePdfInfo(
            piece_id=piece_id,
            pdf_path=result.pdf_path,
            source_path=source,
            source_sha256=getattr(identity, "source_sha256", ""),
            revision=revision,
            renderer="gradus.score_pdf (Verovio)",
            geometry=result.geometry,
            page_svg_paths=result.page_svg_paths,
            manifest_path=result.manifest_path,
            status=result.status,
        )
    detail = "; ".join(result.diagnostics) or "no diagnostic was reported"
    raise ScorePdfError(
        f"Score PDF renderer failed for {source.name}: {detail}. "
        "Install Verovio/librsvg (see gradus-ad2.1) or add a valid score, then reopen the piece."
    )
