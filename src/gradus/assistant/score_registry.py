"""Score revision registry — durable content revision key.

The bundle's path/title-derived score_id is not sufficient as durable
application revision key. This adds content revision and namespaces
occurrence refs by analysis run.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import uuid
from dataclasses import dataclass, fields
from fractions import Fraction
from pathlib import Path
from typing import Any

from gradus.normalize.schema import ScoreIR


def _canonicalize(value: Any) -> Any:
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value):
        return {f.name: _canonicalize(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, dict):
        return {str(k): _canonicalize(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_canonicalize(v) for v in value]
    if isinstance(value, set):
        return sorted(_canonicalize(v) for v in value)
    return value


def _hash_score_content(score: ScoreIR) -> str:
    # Deterministic serialization of all analysis-relevant score content,
    # including articulation, beam, slur and grouping information.
    payload = _canonicalize(score)
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class ScoreRevision:
    revision: str
    score_id: str | None
    content_hash: str


class ScoreRegistry:
    """In-memory registry mapping content hash -> ScoreIR + revision.

    Persistent registry can be added later; for now we need stable
    revision keys for adapter caching and occurrence namespace.
    """

    def __init__(self) -> None:
        self._by_revision: dict[str, ScoreIR] = {}
        self._by_hash: dict[str, str] = {}

    def register(self, score: ScoreIR) -> ScoreRevision:
        content_hash = _hash_score_content(score)
        rev = self._by_hash.get(content_hash)
        if rev is None:
            rev = f"rev_{ANALYZER_VERSION}_{CONFIG_HASH}_{content_hash}"
            self._by_hash[content_hash] = rev
            self._by_revision[rev] = score
        # score_id fallback
        sid = str(score.source_path) if score.source_path is not None else (score.title or "unnamed")
        return ScoreRevision(revision=rev, score_id=sid, content_hash=content_hash)

    def get(self, revision: str) -> ScoreIR | None:
        return self._by_revision.get(revision)

    def content_hash(self, score: ScoreIR) -> str:
        return _hash_score_content(score)


# Analyzer versioning — simple constant for now, hash config
ANALYZER_VERSION = "gradus-score-understanding@0.1"
CONFIG_HASH = hashlib.sha256(b"default-config").hexdigest()[:12]


def new_analysis_run_id() -> str:
    return f"run_{uuid.uuid4().hex[:12]}"
