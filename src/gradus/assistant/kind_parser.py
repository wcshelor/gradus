"""Hard-coded kind parser — maps natural language to catalog/dimension.

Tolerant, returns normalized_kind or None with caveat. Never invents fingering.
"""
from __future__ import annotations

import re

from gradus.score_understanding.models import CATALOG_OBJECT_IDS, OBJECT_DIMENSIONS

# Lexical map: phrase -> catalog id
_KIND_SYNONYMS: dict[str, str] = {
    "hand shift": "hand_shift",
    "hand_shift": "hand_shift",
    "hand expansion": "hand_expansion_contraction",
    "hand contraction": "hand_expansion_contraction",
    "leap": "leap_to_chord",
    "leap to chord": "leap_to_chord",
    "chord landing": "chord_landing",
    "wide broken chord": "wide_broken_chord",
    "repeated position": "repeated_position_pattern",
    "arpeggio": "arpeggiated_accompaniment",
    "arpeggiated": "arpeggiated_accompaniment",
    "broken chord": "broken_chord_accompaniment",
    "alberti": "alberti_bass",
    "scale": "ascending_scalar_run",
    "scalar run": "ascending_scalar_run",
    "sequenc": "sequence",
    "syncopation": "syncopation",
    "polyrhythm": "polyrhythm",
    "melody with accompaniment": "melody_with_accompaniment",
    "octave": "octaves",
    "thumb under": "thumb_under_scale_passage",  # deprecated_physical — will be blocked
    "repeated finger": "repeated_finger_substitution_candidate",
    # dimensions
    "hand movement": "hand_movement_position",
    "finger dexterity": "finger_dexterity",
    "layers": "layers_coordination",
    "rhythm": "rhythm_timing",
    "expression": "expression_sound_control",
    "notation": "notation_reading",
}

# Build lower-case lookup for fast match
_NORMALIZED_LOOKUP = {k.lower(): v for k, v in _KIND_SYNONYMS.items()}
# Also include direct catalog ids lower-cased
for cid in CATALOG_OBJECT_IDS:
    _NORMALIZED_LOOKUP[cid.lower()] = cid
    _NORMALIZED_LOOKUP[cid.lower().replace("_", " ")] = cid
    _NORMALIZED_LOOKUP[cid.lower().replace("_", "-")] = cid
# Dimensions
_DIM_SET = set()
for dims in OBJECT_DIMENSIONS.values():
    _DIM_SET.update(dims)
for d in _DIM_SET:
    _NORMALIZED_LOOKUP[d.lower()] = d
    _NORMALIZED_LOOKUP[d.lower().replace("_", " ")] = d

# Deprecated physical that must not be emitted as part claim without caveat
_DEPRECATED_PHYSICAL = {"thumb_under_scale_passage", "repeated_finger_substitution_candidate"}


def normalize_kind_phrase(phrase: str) -> tuple[str | None, str | None]:
    """Map phrase to normalized_kind or None.

    Returns (kind, caveat) where caveat explains unknown/blocked.
    Lookup is hard-coded lexical, not LLM inference.
    """
    if not phrase or not phrase.strip():
        return None, "empty phrase"
    low = phrase.strip().lower()
    # Direct lookup
    if low in _NORMALIZED_LOOKUP:
        kind = _NORMALIZED_LOOKUP[low]
        if kind in _DEPRECATED_PHYSICAL:
            return None, f"blocked deprecated physical kind {kind!r} (no fingering inference)"
        return kind, None
    # Substring scan: longest match wins
    best: str | None = None
    best_key: str | None = None
    for key, kind in _NORMALIZED_LOOKUP.items():
        if key in low:
            if best_key is None or len(key) > len(best_key):
                best = kind
                best_key = key
    if best is not None:
        if best in _DEPRECATED_PHYSICAL:
            return None, f"blocked deprecated physical kind {best!r}"
        return best, None
    return None, f"unknown kind phrase {phrase!r}"


def contains_difficulty_intent(text: str) -> bool:
    low = text.lower()
    markers = ["difficult", "hard", "tricky", "mark", "flag", "annotate", "tackle", "struggle"]
    return any(m in low for m in markers)


def extract_kind_candidate(text: str) -> str | None:
    """Extract candidate substring that likely contains a kind phrase.

    Heuristic: look after 'as ' or 'kind' or last comma.
    Used by orchestrator hard-coded pre-parse.
    """
    low = text.lower()
    # patterns like "as hand shift" or "as hand_shift" or "flag as ..."
    m = re.search(r"\bas\s+([a-z_ \-]+)", text, re.IGNORECASE)
    if m:
        return m.group(1).strip().strip(". ,")
    m2 = re.search(r"kind\s+([a-z_ \-]+)", text, re.IGNORECASE)
    if m2:
        return m2.group(1).strip().strip(". ,")
    # fallback: last few words after flag/mark
    m3 = re.search(r"(?:flag|mark|annotate).*?(hand[^\.,]+|leap[^\.,]+|chord[^\.,]+|arpeggio[^\.,]+|scale[^\.,]+|syncopat[^\.,]+)", text, re.IGNORECASE)
    if m3:
        return m3.group(1).strip()
    return None
