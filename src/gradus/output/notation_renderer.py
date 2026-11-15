"""Verovio adapter and content cache for isolated notation.

Lazy Verovio import only when SVG rendering requested. Cache identity based on
source content hash, resolved membership, bounds, builder version, renderer version and options,
not solely on occurrence ID.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol


RENDERER_VERSION_FALLBACK = "unknown"
SVG_PRESENTATION_VERSION = "shared-voice-heads-3"


def with_white_background(svg: str) -> str:
    """Give notation its own opaque paper, independent of the viewer theme."""
    # Cached music can be reused across detector labels/occurrence IDs. Keep
    # that incidental ID out of the visible title so reused previews cannot
    # mislabel a newly assessed object.
    svg = re.sub(r'(?<=>)Object mo:[^<]*(?=<)', 'Isolated musical excerpt', svg)
    if 'data-gradus-paper="white"' in svg:
        return svg
    root = re.search(r"<svg\b[^>]*>", svg)
    if root is None:
        raise ValueError("Renderer output has no SVG root")
    viewbox = re.search(r'viewBox=[\"\']([^\"\']+)[\"\']', root.group())
    x, y, width, height = "0", "0", "100%", "100%"
    if viewbox:
        x, y, width, height = viewbox.group(1).replace(",", " ").split()
    paper = (f'<rect data-gradus-paper="white" x="{x}" y="{y}" '
             f'width="{width}" height="{height}" fill="#ffffff"/>')
    return svg[:root.end()] + paper + svg[root.end():]


class Renderer(Protocol):
    def render(self, musicxml: str) -> str:
        ...


@dataclass(frozen=True, slots=True)
class RenderResult:
    status: str  # "success" | "cache_hit" | "render_failed" | "unsupported" | "invalid_path"
    svg: str | None
    svg_path: Path | None
    cache_key: str | None
    cache_hit: bool
    renderer_version: str | None
    diagnostics: tuple[str, ...]
    timings: dict[str, float]


def _repository_artifacts_root() -> Path:
    try:
        from gradus.paths import repository_root
        return (repository_root() / "artifacts").resolve()
    except Exception:
        return Path("artifacts").resolve()


def _ensure_inside_artifacts(path: Path) -> Path:
    artifacts = _repository_artifacts_root()
    try:
        resolved = path.resolve()
    except Exception:
        resolved = path
    # allow paths inside artifacts even via symlink that resolves outside? Use relative_to check after resolve
    try:
        resolved.relative_to(artifacts)
    except ValueError:
        raise ValueError(f"Path escapes artifacts: {path} (resolved {resolved}) not inside {artifacts}")
    # Also reject path traversal attempts like ".."
    if ".." in path.parts:
        # still check after resolve, but also reject raw ".." segments that could escape via symlink trick? Keep strict
        try:
            # Check if normalized still inside
            pass
        except Exception:
            pass
    return resolved


def _verovio_version_and_toolkit():
    try:
        import verovio  # type: ignore

        tk = verovio.toolkit()
        # getVersion returns string like "6.3.0-..."
        try:
            ver = tk.getVersion()
        except Exception:
            ver = getattr(verovio, "__version__", RENDERER_VERSION_FALLBACK)
        return ver, tk, None
    except Exception as exc:
        return None, None, str(exc)


def verovio_available() -> tuple[bool, str | None, str | None]:
    ver, _, err = _verovio_version_and_toolkit()
    if ver is not None:
        return True, ver, None
    return False, None, err


class VerovioRenderer:
    """Lazy Verovio renderer; one toolkit per instance."""

    def __init__(self, options: dict[str, Any] | None = None):
        self.options = options or {}
        self._toolkit = None
        self._version: str | None = None
        self._init_error: str | None = None
        self._init_time: float | None = None

    def _ensure_init(self):
        if self._toolkit is not None:
            return
        start = time.monotonic()
        ver, tk, err = _verovio_version_and_toolkit()
        self._init_time = time.monotonic() - start
        if tk is None:
            self._init_error = err or "verovio not available"
            raise RuntimeError(self._init_error)
        self._toolkit = tk
        self._version = ver
        # Apply options
        try:
            # sensible defaults for piano
            defaults = {"pageWidth": 2100, "pageHeight": 2970, "scale": 40,
                        "adjustPageHeight": True, "adjustPageWidth": True, "breaks": "none"}
            defaults.update(self.options)
            self._toolkit.setOptions(defaults)
        except Exception:
            pass

    @property
    def version(self) -> str | None:
        if self._version is None:
            try:
                self._ensure_init()
            except Exception:
                return None
        return self._version

    @property
    def init_time(self) -> float | None:
        return self._init_time

    def render(self, musicxml: str) -> str:
        return self.render_with_selection(musicxml, ())

    def render_with_selection(self, musicxml: str, selected_ids) -> str:
        from .shared_notation import prepare_engraving, color_shared_heads, note_positions
        _, positions = note_positions(musicxml)
        equivalents = {n.get('id'): {candidate.get('id') for candidate in notes}
                       for notes in positions.values() for n in notes}
        musicxml, visual_ids, revealed = prepare_engraving(musicxml, set(selected_ids))
        self._ensure_init()
        assert self._toolkit is not None
        # Verovio expects MusicXML string; loadData returns bool
        ok = self._toolkit.loadData(musicxml)
        if not ok:
            raise RuntimeError(f"Verovio loadData failed: {self._toolkit.getLog()[:500]}" if hasattr(self._toolkit, "getLog") else "loadData failed")
        if self._toolkit.getPageCount() != 1:
            raise RuntimeError("Excerpt spans multiple pages; refusing to return an incomplete preview")
        svg = self._toolkit.renderToSVG(1)
        if not svg or "<svg" not in svg:
            raise RuntimeError("Verovio produced no SVG")
        svg = color_shared_heads(svg, visual_ids, selected_ids, equivalents, revealed)
        return svg


class FakeRenderer:
    """Injectable fake for cache/error tests."""

    def __init__(self, svg_template: str = "<svg>fake</svg>", fail: bool = False, version: str = "fake-1.0"):
        self.svg_template = svg_template
        self.fail = fail
        self.version = version
        self.calls = 0

    def render(self, musicxml: str) -> str:
        self.calls += 1
        if self.fail:
            raise RuntimeError("fake renderer failure")
        # include hash of musicxml length to differentiate
        h = hashlib.sha256(musicxml.encode()).hexdigest()[:6]
        return self.svg_template.replace("fake", f"fake-{h}")


def build_cache_key(
    *,
    source_hash: str,
    resolved_written_ids: list[str],
    display_bounds: tuple[int, int] | dict,
    builder_version: str,
    renderer_version: str,
    options: dict[str, Any] | None = None,
) -> str:
    parts = [
        SVG_PRESENTATION_VERSION,
        source_hash or "",
        ",".join(sorted(resolved_written_ids)),
        f"{display_bounds}" if not isinstance(display_bounds, dict) else f"{display_bounds.get('min_measure_index')}-{display_bounds.get('max_measure_index')}",
        builder_version or "",
        renderer_version or "",
        str(sorted((options or {}).items())),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def render_excerpt(
    excerpt_result,
    *,
    output_dir: Path | str | None = None,
    cache_dir: Path | str | None = None,
    renderer: Renderer | None = None,
    options: dict[str, Any] | None = None,
    force: bool = False,
) -> RenderResult:
    """Render an excerpt (ExcerptResult) to SVG with caching.

    excerpt_result: ExcerptResult from object_notation (must have musicxml, manifest, status success)
    output_dir: where to write svg artifact (must be inside artifacts)
    cache_dir: optional separate cache directory (also inside artifacts); if None uses output_dir
    renderer: injected renderer; if None tries Verovio lazy
    """
    import time as _time

    t0 = _time.monotonic()
    diagnostics: list[str] = []
    if excerpt_result is None or excerpt_result.musicxml is None or excerpt_result.status != "success":
        diag = f"excerpt status {getattr(excerpt_result, 'status', None)!r} not renderable"
        diagnostics.append(diag)
        return RenderResult(
            status="unsupported",
            svg=None,
            svg_path=None,
            cache_key=None,
            cache_hit=False,
            renderer_version=None,
            diagnostics=tuple(diagnostics),
            timings={"total": _time.monotonic() - t0},
        )
    manifest = excerpt_result.manifest or {}
    source_hash = manifest.get("source_hash") or ""
    resolved_ids = manifest.get("resolved_written_ids") or []
    display_bounds = manifest.get("display_bounds") or {}
    builder_version = manifest.get("builder_version") or ""
    # Determine renderer version
    rver: str | None = None
    if renderer is not None and hasattr(renderer, "version"):
        try:
            rver = getattr(renderer, "version")  # may be property
            if callable(rver):
                rver = rver()
            # if still None try attribute
            if rver is None and hasattr(renderer, "version"):
                rver = getattr(renderer, "version")
        except Exception:
            rver = None
        if rver is None and hasattr(renderer, "version"):
            # fallback for FakeRenderer version attr
            try:
                rver = str(getattr(renderer, "version"))
            except Exception:
                rver = "fake"
    if rver is None:
        ok, ver, err = verovio_available()
        if ok:
            rver = ver
        else:
            # renderer not available; give installation instruction
            diag = "Verovio not available; install with `pip install gradus[notation]` (requires verovio>=6,<7)"
            if err:
                diag += f": {err[:200]}"
            diagnostics.append(diag)
            return RenderResult(
                status="render_failed",
                svg=None,
                svg_path=None,
                cache_key=None,
                cache_hit=False,
                renderer_version=None,
                diagnostics=tuple(diagnostics),
                timings={"total": _time.monotonic() - t0},
            )
    # Build cache key (must not depend solely on occurrence_id)
    ckey = build_cache_key(
        source_hash=source_hash,
        resolved_written_ids=list(resolved_ids),
        display_bounds=display_bounds if isinstance(display_bounds, dict) else tuple(display_bounds) if isinstance(display_bounds, tuple) else {},
        builder_version=builder_version,
        renderer_version=rver or "",
        options={**(options or {}), "excerpt_mode": manifest.get("view_mode", "isolated"),
                 "highlight_color": manifest.get("highlight_color")},
    )
    # Resolve output/cache paths
    # Use content-hash filename, not raw occurrence_id
    safe_name = f"object_{ckey}.svg"
    # output_dir may be review's notation/ dir
    if output_dir is not None:
        out_dir = Path(output_dir)
        try:
            _ensure_inside_artifacts(out_dir / safe_name)
        except ValueError as ve:
            diagnostics.append(str(ve))
            return RenderResult(
                status="invalid_path",
                svg=None,
                svg_path=None,
                cache_key=ckey,
                cache_hit=False,
                renderer_version=rver,
                diagnostics=tuple(diagnostics),
                timings={"total": _time.monotonic() - t0},
            )
        svg_path = out_dir / safe_name
    else:
        svg_path = None
    cache_path: Path | None = None
    if cache_dir is not None:
        cd = Path(cache_dir)
        try:
            _ensure_inside_artifacts(cd / safe_name)
        except ValueError as ve:
            diagnostics.append(str(ve))
            return RenderResult(
                status="invalid_path",
                svg=None,
                svg_path=None,
                cache_key=ckey,
                cache_hit=False,
                renderer_version=rver,
                diagnostics=tuple(diagnostics),
                timings={"total": _time.monotonic() - t0},
            )
        cache_path = cd / safe_name
    else:
        cache_path = svg_path
    # Check cache hit (without engraving)
    t_lookup_start = _time.monotonic()
    if cache_path is not None and cache_path.is_file() and cache_path.stat().st_size >= 10 and not force:
        try:
            raw_cached = cache_path.read_text(encoding="utf-8")
            svg_cached = with_white_background(raw_cached)
            if "<svg" in svg_cached:
                if svg_cached != raw_cached:
                    temporary = cache_path.with_suffix(".tmp.svg")
                    temporary.write_text(svg_cached, encoding="utf-8")
                    temporary.replace(cache_path)
                timings = {"lookup": _time.monotonic() - t_lookup_start, "total": _time.monotonic() - t0}
                # if output_dir differs from cache, copy
                if svg_path is not None and cache_path != svg_path:
                    try:
                        svg_path.parent.mkdir(parents=True, exist_ok=True)
                        # atomic copy? simple read/write
                        svg_path.write_text(svg_cached, encoding="utf-8")
                    except Exception as e:
                        diagnostics.append(f"cache copy failed: {e}")
                return RenderResult(
                    status="cache_hit",
                    svg=svg_cached,
                    svg_path=svg_path or cache_path,
                    cache_key=ckey,
                    cache_hit=True,
                    renderer_version=rver,
                    diagnostics=tuple(diagnostics),
                    timings=timings,
                )
        except Exception as e:
            diagnostics.append(f"cache read failed: {e}")
    lookup_time = _time.monotonic() - t_lookup_start
    # Need to render
    if renderer is None:
        # lazy Verovio
        renderer = VerovioRenderer(options=options)
        # version already determined but re-evaluate via renderer
        try:
            rver = renderer.version  # type: ignore
        except Exception:
            rver = rver
    t_engrave_start = _time.monotonic()
    try:
        if hasattr(renderer, 'render_with_selection'):
            raw_svg = renderer.render_with_selection(excerpt_result.musicxml, excerpt_result.manifest.get('resolved_written_ids', ()))
        else:
            raw_svg = renderer.render(excerpt_result.musicxml)
        svg = with_white_background(raw_svg)
    except Exception as exc:
        diagnostics.append(f"render failed: {type(exc).__name__}: {exc}"[:500])
        return RenderResult(
            status="render_failed",
            svg=None,
            svg_path=None,
            cache_key=ckey,
            cache_hit=False,
            renderer_version=rver,
            diagnostics=tuple(diagnostics),
            timings={"lookup": lookup_time, "total": _time.monotonic() - t0},
        )
    engrave_time = _time.monotonic() - t_engrave_start
    # Write atomically
    write_time = 0.0
    if cache_path is not None:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_path.with_suffix(".tmp.svg")
            tmp.write_text(svg, encoding="utf-8")
            tmp.rename(cache_path)
            write_time = _time.monotonic() - t_engrave_start - engrave_time
        except Exception as e:
            diagnostics.append(f"cache write failed: {e}")
            # still return svg but no path
            return RenderResult(
                status="render_failed",
                svg=svg,
                svg_path=None,
                cache_key=ckey,
                cache_hit=False,
                renderer_version=rver,
                diagnostics=tuple(diagnostics),
                timings={"lookup": lookup_time, "engrave": engrave_time, "total": _time.monotonic() - t0},
            )
        if svg_path is not None and svg_path != cache_path:
            try:
                svg_path.parent.mkdir(parents=True, exist_ok=True)
                # atomic copy via write+rename
                tmp2 = svg_path.with_suffix(".tmp.svg")
                tmp2.write_text(svg, encoding="utf-8")
                tmp2.rename(svg_path)
            except Exception as e:
                diagnostics.append(f"output copy failed: {e}")
    elif svg_path is not None:
        try:
            svg_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = svg_path.with_suffix(".tmp.svg")
            tmp.write_text(svg, encoding="utf-8")
            tmp.rename(svg_path)
            write_time = _time.monotonic() - t_engrave_start - engrave_time
        except Exception as e:
            diagnostics.append(f"write failed: {e}")
            return RenderResult(
                status="render_failed",
                svg=svg,
                svg_path=None,
                cache_key=ckey,
                cache_hit=False,
                renderer_version=rver,
                diagnostics=tuple(diagnostics),
                timings={"lookup": lookup_time, "engrave": engrave_time, "total": _time.monotonic() - t0},
            )
    timings = {"lookup": lookup_time, "engrave": engrave_time, "write": write_time, "total": _time.monotonic() - t0}
    return RenderResult(
        status="success",
        svg=svg,
        svg_path=svg_path or cache_path,
        cache_key=ckey,
        cache_hit=False,
        renderer_version=rver,
        diagnostics=tuple(diagnostics),
        timings=timings,
    )
