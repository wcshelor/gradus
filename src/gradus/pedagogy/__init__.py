"""Gradus pedagogical practice layer — UI-neutral backend/domain contracts.

Entry points:
  from gradus.pedagogy import build_gradus_payload
  from gradus.pedagogy.hotspots import generate_hotspots
  from gradus.pedagogy.factors import guess_factors_for_features
  from gradus.pedagogy.feedback import ingest_feedback
  from gradus.pedagogy.cards import create_card, apply_log
  from gradus.pedagogy.recommendations import rank_recommendations
  from gradus.pedagogy.drills import spec_for

New payloads are additive; existing extraction/analysis payloads remain
backward-compatible unless gradus output is explicitly requested.
"""

from gradus.pedagogy.models import (
    GRADUS_SCHEMA,
    GRADUS_SCHEMA_VERSION,
    DifficultyFactor,
    DrillSpec,
    DrillType,
    EvidenceRef,
    FeedbackEvent,
    FeedbackKind,
    GradusRecommendationContext,
    HotspotOrigin,
    HotspotStatus,
    LearnerProfileSnapshot,
    LogMode,
    PracticeCard,
    PracticeHotspot,
    PracticeLog,
    UncertaintyMeta,
)
from gradus.pedagogy.payload import build_gradus_payload, build_gradus_payload_from_dict
from gradus.pedagogy.taxonomy import TAXONOMY, TAXONOMY_VERSION

__all__ = [
    "GRADUS_SCHEMA",
    "GRADUS_SCHEMA_VERSION",
    "TAXONOMY",
    "TAXONOMY_VERSION",
    "DifficultyFactor",
    "DrillSpec",
    "DrillType",
    "EvidenceRef",
    "FeedbackEvent",
    "FeedbackKind",
    "GradusRecommendationContext",
    "HotspotOrigin",
    "HotspotStatus",
    "LearnerProfileSnapshot",
    "LogMode",
    "PracticeCard",
    "PracticeHotspot",
    "PracticeLog",
    "UncertaintyMeta",
    "build_gradus_payload",
    "build_gradus_payload_from_dict",
]
