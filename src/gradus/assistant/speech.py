"""Push-to-talk transcription adapter — text/speech share same command pipeline.

Displays transcript; resolves uncertain score refs before dependent actions.
Speech misrecognition must not authorize unrelated durable change.
Default no retained raw audio.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class TranscriptionResult:
    transcript: str
    confidence: float  # 0..1
    is_uncertain: bool
    audio_retained: bool = False


def transcribe_audio_placeholder(audio_bytes: bytes | None, *, fake_transcript: str = "", confidence: float = 0.9) -> TranscriptionResult:
    """Placeholder transcription — in real impl would call STT provider.

    No raw audio retained by default.
    """
    # Simulate STT: if audio_bytes provided but no transcript, return empty uncertain
    text = fake_transcript.strip() if fake_transcript else ""
    is_uncertain = confidence < 0.6
    return TranscriptionResult(transcript=text, confidence=confidence, is_uncertain=is_uncertain, audio_retained=False)


def transcript_to_assistant_request(transcript: str, confidence: float, base_request_kwargs: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Convert transcript to AssistantRequest kwargs, with safety checks.

    Returns (request_kwargs, clarification) where clarification is needed if uncertain.
    Uncertain measure transcript resolves safely — does not authorize unrelated durable change.
    """
    if not transcript or not transcript.strip():
        return None, "Empty transcript — please try again."

    low = transcript.lower()
    # If uncertain and contains sensitive durable action (remember/save), require confirmation
    if confidence < 0.6 and any(kw in low for kw in ("remember", "save", "delete", "forget")):
        return None, f"Uncertain transcript ({confidence:.2f}) contains potential save/delete; not authorized. Please confirm: '{transcript}'"

    # If uncertain and contains measure reference, require resolution before dependent actions
    import re
    measure_like = re.search(r"measure", low)
    if confidence < 0.6 and measure_like:
        return None, f"Uncertain measure reference ({confidence:.2f}); please confirm measure: '{transcript}'"

    # Otherwise build request
    req = dict(base_request_kwargs)
    req["text"] = transcript
    return req, None
