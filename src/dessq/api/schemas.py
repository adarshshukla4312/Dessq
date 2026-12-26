"""Pydantic v2 request and response contracts for Dessq API endpoints."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000, description="Employee HR/IT query.")
    session_id: str | None = Field(default=None, max_length=128)


class ChatResponse(BaseModel):
    trace_id: str | None
    session_id: str | None = None
    status: str
    answer: str
    routed_model: str | None = None
    complexity_tier: str | None = None
    complexity_score: float = 0.0
    domain_scope: str | None = None
    guardrail_verdict: str | None = None
    guardrails: dict[str, Any] = Field(default_factory=dict)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    tickets_created: list[dict[str, Any]] = Field(default_factory=list)
    pii_redactions: list[dict[str, Any]] = Field(default_factory=list)
    spans: list[dict[str, Any]] = Field(default_factory=list)


class VoiceTurnResponse(ChatResponse):
    transcript: str
    stt_confidence: float
    stt_duration_seconds: float | None = None
    stt_provider: str
    stt_model: str
    tts_provider: str
    tts_model: str
    tts_chunks: int
    inbound_recording_id: str
    outbound_recording_id: str
    audio_mime_type: str
    audio_url: str
    audio_base64: str | None = None


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)
    model: str | None = Field(default=None, description="Optional Deepgram Aura-2 voice ID override.")


class IngestRequest(BaseModel):
    force: bool = False
