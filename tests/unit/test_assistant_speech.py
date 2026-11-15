from gradus.assistant.speech import transcribe_audio_placeholder, transcript_to_assistant_request


def test_text_speech_share_command():
    # Text path would use same AssistantRequest pipeline; speech just maps transcript
    tr = transcribe_audio_placeholder(None, fake_transcript="Look at measures 11 through 12", confidence=0.95)
    req_kwargs, clar = transcript_to_assistant_request(tr.transcript, tr.confidence, {"request_id":"r1","session_id":"s1"})
    assert clar is None
    assert req_kwargs["text"] == "Look at measures 11 through 12"


def test_uncertain_measure_transcript_resolves_safely():
    tr = transcribe_audio_placeholder(None, fake_transcript="Look at measures 11 through 12", confidence=0.4)
    req_kwargs, clar = transcript_to_assistant_request(tr.transcript, tr.confidence, {"request_id":"r1","session_id":"s1"})
    assert req_kwargs is None
    assert "Uncertain" in clar
    assert "measure" in clar.lower()


def test_speech_misrecognition_not_authorize_durable():
    tr = transcribe_audio_placeholder(None, fake_transcript="Remember that I prefer short sessions", confidence=0.3)
    req_kwargs, clar = transcript_to_assistant_request(tr.transcript, tr.confidence, {"request_id":"r1","session_id":"s1"})
    assert req_kwargs is None
    assert "not authorized" in clar.lower()


def test_audio_lifecycle_default_no_retained():
    tr = transcribe_audio_placeholder(b"fake_audio_bytes", fake_transcript="hello", confidence=0.9)
    assert tr.audio_retained is False
