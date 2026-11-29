"""End-to-end orchestration for score extraction.

This module should eventually become the narrowest high-level API exposed by the
package. It is responsible for connecting IO, normalization, validation,
feature extraction, aggregation, and export-oriented data shaping.

Implementation target:

- accept a path to one supported score file,
- load and validate the score,
- normalize into `ScoreIR`,
- build shared analysis views,
- run configured extractor families,
- return a structured extraction result with diagnostics.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from gradus.aggregation.measure_summary import summarize_measures
from gradus.aggregation.piece_summary import summarize_piece
from gradus.difficulty_analysis.registry import resolve_profiles
from gradus.difficulty_analysis.overview import OverviewOptions
from gradus.features import extract_all
from gradus.features.base import FeatureRecord
from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.schema import ScoreIR
from gradus.normalize.converters import build_score_ir
from gradus.output.json_export import to_json_payload
from gradus.validation.sanity_checks import run_sanity_checks


DEFAULT_PROFILE_IDS = ("difficulty_aspects",)


@dataclass(slots=True)
class ExtractionResult:
    """Structured result for one score extraction run."""

    score: ScoreIR
    features: list[FeatureRecord]
    piece_summary: dict[str, object]
    measure_summaries: list[dict[str, object]]

    def to_json_payload(self) -> dict[str, object]:
        """Return a JSON-serializable payload for this result."""

        return to_json_payload(
            self.score,
            features=self.features,
            piece_summary=self.piece_summary,
            measure_summaries=self.measure_summaries,
            analysis_profiles=[],
        )


@dataclass(slots=True)
class AnalysisResult:
    """Structured result for one extraction plus difficulty-profile analysis."""

    extraction: ExtractionResult
    analysis_profiles: list[object]

    def to_json_payload(self) -> dict[str, object]:
        return to_json_payload(
            self.extraction.score,
            features=self.extraction.features,
            piece_summary=self.extraction.piece_summary,
            measure_summaries=self.extraction.measure_summaries,
            analysis_profiles=[
                profile.to_payload()
                for profile in self.analysis_profiles
            ],
        )

    def to_gradus_payload(
        self,
        *,
        recommendation_context: object | None = None,
        cards: list[object] | None = None,
        max_hotspots: int = 5,
    ) -> dict[str, object]:
        """Build Gradus practice payload without mutating the score payload."""
        from gradus.pedagogy.payload import build_gradus_payload

        return build_gradus_payload(
            self,
            recommendation_context=recommendation_context,  # type: ignore[arg-type]
            cards=cards,  # type: ignore[arg-type]
            max_hotspots=max_hotspots,
        )


def extract_score(path: str | Path) -> ExtractionResult:
    """Extract a normalized score representation and features from one file.

    The single-file path intentionally stays narrow: load raw MusicXML-family
    input, normalize into `ScoreIR`, run direct v0 feature families, then build
    lightweight summaries for JSON export.
    """

    document = load_musicxml_document(path)
    score = build_score_ir(document)
    score.diagnostics.extend(run_sanity_checks(score))

    features = extract_all(score)
    piece_summary = summarize_piece(features)
    measure_summaries = summarize_measures(features)

    return ExtractionResult(
        score=score,
        features=features,
        piece_summary=piece_summary,
        measure_summaries=measure_summaries,
    )


def analyze_score(
    path: str | Path,
    *,
    profile_ids: tuple[str, ...] = DEFAULT_PROFILE_IDS,
    overview_options: OverviewOptions | None = None,
    explain_events: bool = False,
) -> AnalysisResult:
    """Extract one score and apply registered difficulty profiles."""

    extraction = extract_score(path)
    profiles = resolve_profiles(profile_ids)
    analysis_profiles = [
        profile.analyze(extraction, overview_options)
        if profile.profile_id in ("difficulty_overview", "difficulty_aspects")
        else profile.analyze(extraction)
        for profile in profiles
    ]
    if explain_events:
        # Post-processing layer — does not change scores.
        # Difficulty events are a compatibility layer over the deprecated
        # difficulty_overview profile. They only run when that profile was
        # explicitly requested; canonical difficulty_aspects analyses are left
        # untouched.
        def _is_overview_profile(p):
            pid = getattr(p, "profile_id", None)
            if pid == "difficulty_overview":
                return True
            if isinstance(p, dict) and p.get("profile_id") == "difficulty_overview":
                return True
            try:
                pl = p.to_payload() if hasattr(p, "to_payload") else None
                if isinstance(pl, dict) and pl.get("profile_id") == "difficulty_overview":
                    return True
            except Exception:
                return False
            return False
        overview_profile_present = any(_is_overview_profile(p) for p in analysis_profiles)
        if overview_profile_present:
            try:
                from gradus.difficulty_analysis.events.pipeline import explain_events_for_extraction

                unwrapped: dict[str, object] | None = None
                for p in analysis_profiles:
                    try:
                        pl = p.to_payload()  # type: ignore[union-attr]
                        if isinstance(pl, dict) and pl.get("profile_id") == "difficulty_overview":
                            unwrapped = pl
                            break
                    except Exception:
                        continue
                events_payload = explain_events_for_extraction(
                    extraction,
                    unwrapped,
                    options=overview_options,
                )

                # Attach to overview payload in-place (non-breaking)
                for p in analysis_profiles:
                    try:
                        pl = p.to_payload()  # type: ignore[union-attr]
                        if isinstance(pl, dict) and pl.get("profile_id") == "difficulty_overview":
                            if hasattr(p, "payload") and isinstance(getattr(p, "payload"), dict):
                                p.payload["difficulty_events"] = events_payload  # type: ignore[attr-defined]
                            break
                    except Exception:
                        continue
            except Exception as exc:  # noqa: BLE001
                # Never fail analysis because events failed
                for p in analysis_profiles:
                    try:
                        pl = p.to_payload()  # type: ignore[union-attr]
                        if isinstance(pl, dict) and pl.get("profile_id") == "difficulty_overview" and hasattr(p, "payload"):
                            p.payload["difficulty_events_error"] = str(exc)  # type: ignore[attr-defined]
                            break
                    except Exception:
                        continue

    return AnalysisResult(
        extraction=extraction,
        analysis_profiles=analysis_profiles,
    )
