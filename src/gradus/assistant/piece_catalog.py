"""Piece catalog and pre-analysis cache for the assistant GUI.

Discovers supported scores under a directory, loads each once, and caches its
SemanticBundle by content revision. No archive imports.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.assistant.score_registry import ScoreRegistry, ANALYZER_VERSION, CONFIG_HASH
from gradus.score_understanding import build_semantic_bundle
from gradus.score_understanding.models import SemanticBundle
from gradus.normalize.schema import ScoreIR


_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


@dataclass(slots=True)
class PieceRecord:
    piece_id: str
    title: str
    composer: str | None
    source_path: Path
    score: ScoreIR | None = None
    revision: str | None = None
    bundle: SemanticBundle | None = None
    measure_count: int = 0
    measure_labels: list[str] = field(default_factory=list)


class PieceCatalog:
    def __init__(
        self,
        score_dir: str | Path | None = None,
        cache_dir: str | Path = "artifacts/runs/assistant/pieces",
        registry: ScoreRegistry | None = None,
    ) -> None:
        # Resolve bundled repository data independently of the shell's cwd.
        self.score_dir = Path(score_dir) if score_dir is not None else _REPOSITORY_ROOT / "data/scores/reference"
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.registry = registry or ScoreRegistry()
        self._pieces: dict[str, PieceRecord] = {}
        self._discovered = False

    def _slug(self, path: Path) -> str:
        import re
        s = path.stem.lower()
        s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
        return s or "piece"

    def discover(self) -> list[PieceRecord]:
        if self._discovered:
            return list(self._pieces.values())
        files = sorted(self.score_dir.glob("*.musicxml")) + sorted(self.score_dir.glob("*.xml"))
        seen: set[str] = set()
        for f in files:
            pid = self._slug(f)
            # ensure uniqueness
            base = pid
            i = 2
            while pid in seen:
                pid = f"{base}_{i}"
                i += 1
            seen.add(pid)
            # lazy: create record with filename-derived title; load on demand
            rec = PieceRecord(piece_id=pid, title=f.stem.replace("_", " "), composer=None, source_path=f)
            self._pieces[pid] = rec
        self._discovered = True
        return list(self._pieces.values())

    def list_pieces(self) -> list[dict[str, Any]]:
        self.discover()
        out = []
        for rec in self._pieces.values():
            # lightweight load for title/composer/measure count if not loaded
            if rec.score is None:
                try:
                    self.load(rec.piece_id)
                except Exception:
                    pass
            out.append({
                "piece_id": rec.piece_id,
                "title": rec.title,
                "composer": rec.composer,
                "source_path": str(rec.source_path),
                "measure_count": rec.measure_count,
                "measure_labels": rec.measure_labels,
                "revision": rec.revision,
            })
        return out

    def is_loaded(self, piece_id: str) -> bool:
        """Report whether this catalog already holds the normalized score."""
        self.discover()
        rec = self._pieces.get(piece_id)
        return rec is not None and rec.score is not None

    def has_cached_bundle(self, piece_id: str) -> bool:
        """Report whether score-understanding output can be reused as-is."""
        rec = self.load(piece_id)
        if rec.bundle is not None:
            return True
        cache_file = self.cache_dir / f"{rec.piece_id}.json"
        if not cache_file.exists():
            return False
        try:
            data = json.loads(cache_file.read_text())
            return bool(data.get("revision") == rec.revision and data.get("bundle"))
        except Exception:
            return False

    def load(self, piece_id: str, progress: Callable[[str], None] | None = None) -> PieceRecord:
        self.discover()
        rec = self._pieces.get(piece_id)
        if rec is None:
            raise KeyError(piece_id)
        if rec.score is not None:
            return rec
        from gradus.io.musicxml import load_musicxml_document
        from gradus.normalize.converters import build_score_ir

        doc = load_musicxml_document(rec.source_path)
        if progress is not None:
            progress("score_loaded")
        score = build_score_ir(doc)
        if progress is not None:
            progress("score_normalized")
        rec.score = score
        rec.title = score.title or rec.title
        rec.composer = score.composer
        rec.measure_count = len(score.measures)
        rec.measure_labels = [m.measure_number for m in score.measures]
        rev = self.registry.register(score)
        rec.revision = rev.revision
        return rec

    def preanalyze(
        self,
        piece_id: str,
        progress: Callable[[str, float], None] | None = None,
    ) -> PieceRecord:
        """Load (or reuse) a semantic bundle, optionally reporting sub-steps."""
        rec = self.load(piece_id)
        if rec.bundle is not None:
            return rec
        # try cache file
        cache_file = self.cache_dir / f"{piece_id}.json"
        if cache_file.exists():
            try:
                data = json.loads(cache_file.read_text())
                if data.get("revision") == rec.revision:
                    bundle = SemanticBundle.from_dict(data["bundle"])
                    rec.bundle = bundle
                    return rec
            except Exception:
                pass
        bundle = build_semantic_bundle(rec.score, stage_callback=progress)
        rec.bundle = bundle
        try:
            cache_file.write_text(json.dumps({"revision": rec.revision, "bundle": bundle.to_dict()}))
        except Exception:
            pass
        return rec

    def get_score(self, piece_id: str) -> ScoreIR:
        return self.preanalyze(piece_id).score  # type: ignore

    def get_bundle(self, piece_id: str) -> SemanticBundle:
        return self.preanalyze(piece_id).bundle  # type: ignore

    def get_revision(self, piece_id: str) -> str:
        return self.preanalyze(piece_id).revision  # type: ignore

    def add_uploaded(self, filename: str, content: bytes) -> PieceRecord:
        suffix = Path(filename).suffix.lower()
        if suffix not in {".musicxml", ".xml", ".mxl"}:
            raise ValueError(
                f"Unsupported MusicXML-family file '{filename}'. "
                "Expected one of: .musicxml, .xml, .mxl."
            )
        upload_dir = self.cache_dir.parent / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        base = self._slug(Path(filename))
        pid = base
        i = 2
        while pid in self._pieces or (upload_dir / f"{pid}{suffix}").exists():
            pid = f"{base}_{i}"
            i += 1
        destination = upload_dir / f"{pid}{suffix}"
        destination.write_bytes(content)
        rec = PieceRecord(
            piece_id=pid,
            title=Path(filename).stem.replace("_", " "),
            composer=None,
            source_path=destination,
        )
        self._pieces[pid] = rec
        self._discovered = True
        try:
            return self.load(pid)
        except Exception:
            self._pieces.pop(pid, None)
            try:
                destination.unlink(missing_ok=True)
            except OSError:
                pass
            raise
