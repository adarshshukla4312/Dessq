"""Unified Voice Pipeline routing spoken queries through the exact same guardrailed agent."""

from __future__ import annotations

import base64
from typing import Any

from dessq.agent.graph import HelpdeskAgent
from dessq.errors import Component, VoicePipelineError
from dessq.observability.tracing import get_current_trace
from dessq.voice.archive import VoiceArchiveService
from dessq.voice.deepgram import DeepgramVoiceClient


class VoicePipeline:
    """Orchestrates archive -> Deepgram Nova-3 STT -> HelpdeskAgent -> Aura-2 TTS -> archive."""

    def __init__(
        self,
        *,
        deepgram: DeepgramVoiceClient,
        archive: VoiceArchiveService,
        agent: HelpdeskAgent,
    ) -> None:
        self._deepgram = deepgram
        self._archive = archive
        self._agent = agent

    async def handle_voice_turn(
        self,
        *,
        audio_bytes: bytes,
        content_type: str = "audio/webm",
        session_id: str | None = None,
        tts_model: str | None = None,
        include_audio_base64: bool = True,
    ) -> dict[str, Any]:
        if not audio_bytes:
            raise VoicePipelineError(
                component=Component.VOICE_ARCHIVE,
                error_code="EMPTY_AUDIO_UPLOAD",
                message="Uploaded audio payload is empty.",
                http_status=400,
            )

        ctx = get_current_trace()
        trace_id = ctx.trace_id if ctx else None

        # Step 1: Always persist raw inbound audio BEFORE calling STT so we build an auditable corpus
        inbound = await self._archive.save_audio(
            trace_id=trace_id,
            direction="inbound",
            audio_bytes=audio_bytes,
            mime_type=content_type,
            provider=self._deepgram.provider_name,
            model=self._deepgram.stt_model,
        )

        # Step 2: Transcribe with Deepgram Nova-3
        stt = await self._deepgram.transcribe(audio_bytes, content_type=content_type)
        if not stt.transcript:
            await self._archive.update_transcription(
                recording_id=inbound["recording_id"],
                provider=stt.provider,
                model=stt.model,
                transcript="",
                confidence=stt.confidence,
                duration_seconds=stt.duration_seconds,
                upstream_request_id=stt.request_id,
                word_timings=stt.word_timings,
                guardrail_verdict="empty_transcript",
            )
            raise VoicePipelineError(
                component=Component.VOICE_STT_DEEPGRAM,
                error_code="EMPTY_TRANSCRIPT",
                message="No intelligible speech was detected in the audio recording.",
                http_status=422,
                upstream_request_id=stt.request_id,
            )

        if ctx:
            ctx.query_preview = stt.transcript[:180]

        # Step 3: Route transcribed speech through the EXACT SAME guardrailed LangGraph agent
        agent_result = await self._agent.run(
            user_message=stt.transcript,
            session_id=session_id,
            channel="voice",
        )

        await self._archive.update_transcription(
            recording_id=inbound["recording_id"],
            provider=stt.provider,
            model=stt.model,
            transcript=stt.transcript,
            confidence=stt.confidence,
            duration_seconds=stt.duration_seconds,
            upstream_request_id=stt.request_id,
            word_timings=stt.word_timings,
            guardrail_verdict=agent_result.get("guardrail_verdict"),
        )

        # Step 4: Synthesize ONLY the PII-redacted / guarded final answer via Deepgram Aura-2
        tts = await self._deepgram.synthesize(agent_result["answer"], model=tts_model)
        outbound = await self._archive.save_audio(
            trace_id=trace_id,
            direction="outbound",
            audio_bytes=tts.audio_bytes,
            mime_type=tts.mime_type,
            provider=tts.provider,
            model=tts.model,
            upstream_request_id=",".join(tts.request_ids) if tts.request_ids else None,
            transcript=agent_result["answer"],
            guardrail_verdict=agent_result.get("guardrail_verdict"),
        )

        return {
            **agent_result,
            "transcript": stt.transcript,
            "stt_confidence": stt.confidence,
            "stt_duration_seconds": stt.duration_seconds,
            "stt_provider": stt.provider,
            "stt_model": stt.model,
            "tts_provider": tts.provider,
            "tts_model": tts.model,
            "tts_chunks": tts.chunk_count,
            "inbound_recording_id": inbound["recording_id"],
            "outbound_recording_id": outbound["recording_id"],
            "audio_mime_type": tts.mime_type,
            "audio_url": f"/api/v1/voice/recordings/{outbound['recording_id']}/audio",
            "audio_base64": (
                base64.b64encode(tts.audio_bytes).decode("ascii") if include_audio_base64 else None
            ),
        }
