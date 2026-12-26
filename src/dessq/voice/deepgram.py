"""Deepgram Nova-3 STT and Aura-2 TTS async client with sentence-boundary chunking."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from dessq.config import Settings
from dessq.errors import Component, ConfigurationError, UpstreamProviderError
from dessq.observability.tracing import trace_span


@dataclass(frozen=True)
class STTResult:
    transcript: str
    confidence: float
    duration_seconds: float | None
    word_timings: list[dict[str, Any]]
    model: str
    provider: str
    request_id: str | None


@dataclass(frozen=True)
class TTSResult:
    audio_bytes: bytes
    mime_type: str
    model: str
    provider: str
    chunk_count: int
    request_ids: list[str]


def sanitize_for_speech(text: str) -> str:
    """Convert Markdown decorations into natural spoken prose without altering redacted tokens."""
    out_chars: list[str] = []
    for ch in text:
        if ch in ("*", "`", "#"):
            continue
        out_chars.append(ch)
    cleaned = "".join(out_chars)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    normalized_lines: list[str] = []
    for line in lines:
        if line.startswith("- ") or line.startswith("• "):
            line = line[2:].strip()
        if line and line[-1] not in ".!?:;":
            line = line + "."
        normalized_lines.append(line)
    return " ".join(normalized_lines).strip()


def split_text_for_tts(text: str, *, max_chars: int = 1800) -> list[str]:
    """Split text cleanly along sentence boundaries to stay strictly below Aura-2's 2,000-char REST limit."""
    stripped = text.strip()
    if not stripped:
        return []
    if len(stripped) <= max_chars:
        return [stripped]

    sentences: list[str] = []
    current: list[str] = []
    for idx, ch in enumerate(stripped):
        current.append(ch)
        is_terminator = ch in ".!?"
        next_is_space = idx + 1 >= len(stripped) or stripped[idx + 1].isspace()
        if is_terminator and next_is_space:
            piece = "".join(current).strip()
            if piece:
                sentences.append(piece)
            current = []
    if current:
        tail = "".join(current).strip()
        if tail:
            sentences.append(tail)

    chunks: list[str] = []
    buf = ""
    for sentence in sentences:
        if len(sentence) > max_chars:
            # Word-boundary fallback for exceptionally long run-on sentences
            if buf:
                chunks.append(buf)
                buf = ""
            words = sentence.split()
            wbuf = ""
            for word in words:
                candidate = f"{wbuf} {word}".strip() if wbuf else word
                if len(candidate) <= max_chars:
                    wbuf = candidate
                else:
                    if wbuf:
                        chunks.append(wbuf)
                    wbuf = word[:max_chars]
            if wbuf:
                chunks.append(wbuf)
            continue

        candidate = f"{buf} {sentence}".strip() if buf else sentence
        if len(candidate) <= max_chars:
            buf = candidate
        else:
            if buf:
                chunks.append(buf)
            buf = sentence
    if buf:
        chunks.append(buf)
    return chunks


class DeepgramVoiceClient:
    """Async REST client for Deepgram Nova-3 STT and Aura-2 TTS."""

    provider_name = "deepgram"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        api_key = settings.deepgram_api_key.get_secret_value().strip()
        if not api_key:
            raise ConfigurationError(
                component=Component.VOICE_STT_DEEPGRAM,
                error_code="DEEPGRAM_API_KEY_MISSING",
                message="DEEPGRAM_API_KEY is required for Deepgram STT/TTS.",
            )
        self._api_key = api_key
        self._base_url = settings.deepgram_base_url.rstrip("/")
        self.stt_model = settings.deepgram_stt_model
        self.tts_model = settings.deepgram_tts_model
        self.tts_max_chars = min(settings.deepgram_tts_max_chars, 1900)
        self._external_client = client

    async def transcribe(self, audio_bytes: bytes, *, content_type: str = "audio/webm") -> STTResult:
        url = f"{self._base_url}/v1/listen"
        params = {
            "model": self.stt_model,
            "smart_format": "true",
            "punctuate": "true",
        }
        headers = {
            "Authorization": f"Token {self._api_key}",
            "Content-Type": content_type,
        }

        async with trace_span(
            Component.VOICE_STT_DEEPGRAM,
            "transcribe",
            {"model": self.stt_model, "byte_size": len(audio_bytes), "content_type": content_type},
        ) as span:
            client = self._external_client or httpx.AsyncClient(timeout=45.0)
            try:
                resp = await client.post(url, params=params, headers=headers, content=audio_bytes)
                req_id = resp.headers.get("dg-request-id") or resp.headers.get("x-request-id")
                span.upstream_status = resp.status_code
                span.upstream_request_id = req_id

                if resp.status_code >= 400:
                    raise UpstreamProviderError(
                        component=Component.VOICE_STT_DEEPGRAM,
                        error_code=f"DEEPGRAM_STT_HTTP_{resp.status_code}",
                        message=f"Deepgram STT returned HTTP {resp.status_code}",
                        upstream_status=resp.status_code,
                        upstream_request_id=req_id,
                        retryable=resp.status_code in (429, 502, 503, 504),
                        detail={"body_preview": resp.text[:300]},
                    )

                body = resp.json()
                metadata = body.get("metadata", {})
                channels = body.get("results", {}).get("channels", [])
                alt = channels[0]["alternatives"][0] if channels and channels[0].get("alternatives") else {}
                transcript = str(alt.get("transcript", "")).strip()
                confidence = float(alt.get("confidence", 0.0))
                duration = metadata.get("duration")
                words = [
                    {
                        "word": w.get("word"),
                        "start": w.get("start"),
                        "end": w.get("end"),
                        "confidence": w.get("confidence"),
                    }
                    for w in alt.get("words", [])
                ]
                span.attributes["transcript_chars"] = len(transcript)
                span.attributes["confidence"] = round(confidence, 4)
                span.attributes["duration_s"] = duration
                return STTResult(
                    transcript=transcript,
                    confidence=confidence,
                    duration_seconds=float(duration) if duration is not None else None,
                    word_timings=words,
                    model=self.stt_model,
                    provider=self.provider_name,
                    request_id=metadata.get("request_id") or req_id,
                )
            except httpx.HTTPError as exc:
                raise UpstreamProviderError(
                    component=Component.VOICE_STT_DEEPGRAM,
                    error_code="DEEPGRAM_STT_NETWORK_ERROR",
                    message=f"Deepgram STT request failed: {type(exc).__name__}",
                    retryable=True,
                    detail={"reason": str(exc)},
                ) from exc
            finally:
                if self._external_client is None:
                    await client.aclose()

    async def synthesize(self, text: str, *, model: str | None = None) -> TTSResult:
        tts_model = model or self.tts_model
        spoken_text = sanitize_for_speech(text)
        chunks = split_text_for_tts(spoken_text, max_chars=self.tts_max_chars)
        if not chunks:
            raise UpstreamProviderError(
                component=Component.VOICE_TTS_DEEPGRAM,
                error_code="EMPTY_TTS_TEXT",
                message="No speakable text provided for TTS synthesis.",
                http_status=400,
            )

        url = f"{self._base_url}/v1/speak"
        params = {"model": tts_model, "encoding": "mp3"}
        headers = {
            "Authorization": f"Token {self._api_key}",
            "Content-Type": "application/json",
        }

        async with trace_span(
            Component.VOICE_TTS_DEEPGRAM,
            "synthesize",
            {"model": tts_model, "text_chars": len(spoken_text), "chunks": len(chunks)},
        ) as span:
            client = self._external_client or httpx.AsyncClient(timeout=45.0)
            audio_parts: list[bytes] = []
            request_ids: list[str] = []
            try:
                for chunk in chunks:
                    resp = await client.post(
                        url, params=params, headers=headers, json={"text": chunk}
                    )
                    req_id = resp.headers.get("dg-request-id") or resp.headers.get("x-request-id")
                    if req_id:
                        request_ids.append(req_id)
                    span.upstream_status = resp.status_code
                    span.upstream_request_id = req_id

                    if resp.status_code >= 400:
                        raise UpstreamProviderError(
                            component=Component.VOICE_TTS_DEEPGRAM,
                            error_code=f"DEEPGRAM_TTS_HTTP_{resp.status_code}",
                            message=f"Deepgram TTS returned HTTP {resp.status_code}",
                            upstream_status=resp.status_code,
                            upstream_request_id=req_id,
                            retryable=resp.status_code in (429, 502, 503, 504),
                            detail={"body_preview": resp.text[:300]},
                        )
                    audio_parts.append(resp.content)

                combined = b"".join(audio_parts)
                span.attributes["output_bytes"] = len(combined)
                span.attributes["chunk_count"] = len(chunks)
                return TTSResult(
                    audio_bytes=combined,
                    mime_type="audio/mpeg",
                    model=tts_model,
                    provider=self.provider_name,
                    chunk_count=len(chunks),
                    request_ids=request_ids,
                )
            except httpx.HTTPError as exc:
                raise UpstreamProviderError(
                    component=Component.VOICE_TTS_DEEPGRAM,
                    error_code="DEEPGRAM_TTS_NETWORK_ERROR",
                    message=f"Deepgram TTS request failed: {type(exc).__name__}",
                    retryable=True,
                    detail={"reason": str(exc)},
                ) from exc
            finally:
                if self._external_client is None:
                    await client.aclose()
