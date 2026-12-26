"""Unit tests for Deepgram TTS sentence-boundary chunking and speech sanitization."""

from __future__ import annotations

from dessq.voice.deepgram import sanitize_for_speech, split_text_for_tts


def test_split_text_for_tts_respects_aura2_limit() -> None:
    sentence = "Employee E102 has 12 annual leave days remaining for fiscal year 2026. "
    long_text = sentence * 60  # > 4,000 chars
    chunks = split_text_for_tts(long_text, max_chars=1800)
    assert len(chunks) >= 3
    assert all(len(c) <= 1800 for c in chunks)
    assert all(c.endswith(".") for c in chunks)


def test_split_text_for_tts_handles_single_huge_sentence() -> None:
    long_runon = " ".join(["token"] * 600)
    chunks = split_text_for_tts(long_runon, max_chars=500)
    assert len(chunks) >= 2
    assert all(len(c) <= 500 for c in chunks)


def test_sanitize_for_speech_strips_markdown_keeps_redactions() -> None:
    raw = "**Policy [HR-001 §1.2]**\n- Email: [REDACTED_EMAIL]\n- Remaining: `12` days"
    spoken = sanitize_for_speech(raw)
    assert "*" not in spoken
    assert "`" not in spoken
    assert "[REDACTED_EMAIL]" in spoken
    assert "12 days." in spoken
