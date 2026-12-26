"""Voice API routes: full voice turns, standalone STT/TTS, and archived corpus access."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response

from dessq.api.schemas import TTSRequest, VoiceTurnResponse
from dessq.errors import Component
from dessq.observability.tracing import trace_scope, trace_span

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])


@router.post("/turn", response_model=VoiceTurnResponse)
async def voice_turn(
    request: Request,
    audio: Annotated[UploadFile, File()],
    session_id: Annotated[str | None, Form()] = None,
    tts_model: Annotated[str | None, Form()] = None,
    include_audio_base64: Annotated[bool, Form()] = True,
) -> VoiceTurnResponse:
    state = request.app.state
    raw_bytes = await audio.read()
    content_type = audio.content_type or "audio/webm"
    incoming_trace_id = request.headers.get("X-Trace-Id")

    async with trace_scope(
        channel="voice",
        session_id=session_id,
        trace_id=incoming_trace_id,
        query_preview=f"[voice upload: {audio.filename or 'audio'}, {len(raw_bytes)} bytes]",
    ) as ctx:
        await state.trace_repo.start_trace(ctx)
        try:
            async with trace_span(Component.API_GATEWAY, "POST /api/v1/voice/turn"):
                result = await state.voice_pipeline.handle_voice_turn(
                    audio_bytes=raw_bytes,
                    content_type=content_type,
                    session_id=session_id,
                    tts_model=tts_model,
                    include_audio_base64=include_audio_base64,
                )
            return VoiceTurnResponse(**result)
        finally:
            await state.trace_repo.save_trace(ctx)


@router.post("/stt")
async def speech_to_text(
    request: Request, audio: Annotated[UploadFile, File()]
) -> dict[str, Any]:
    state = request.app.state
    raw_bytes = await audio.read()
    content_type = audio.content_type or "audio/webm"
    async with trace_scope(channel="voice", query_preview="[stt]") as ctx:
        await state.trace_repo.start_trace(ctx)
        try:
            stt = await state.deepgram.transcribe(raw_bytes, content_type=content_type)
            return {
                "trace_id": ctx.trace_id,
                "transcript": stt.transcript,
                "confidence": stt.confidence,
                "duration_seconds": stt.duration_seconds,
                "provider": stt.provider,
                "model": stt.model,
                "request_id": stt.request_id,
                "words": stt.word_timings,
            }
        finally:
            await state.trace_repo.save_trace(ctx)


@router.post("/tts")
async def text_to_speech(request: Request, payload: TTSRequest) -> Response:
    state = request.app.state
    async with trace_scope(channel="voice", query_preview=payload.text[:120]) as ctx:
        await state.trace_repo.start_trace(ctx)
        try:
            tts = await state.deepgram.synthesize(payload.text, model=payload.model)
            return Response(
                content=tts.audio_bytes,
                media_type=tts.mime_type,
                headers={
                    "X-Trace-Id": ctx.trace_id,
                    "X-TTS-Model": tts.model,
                    "X-TTS-Chunks": str(tts.chunk_count),
                },
            )
        finally:
            await state.trace_repo.save_trace(ctx)


@router.get("/recordings")
async def list_recordings(
    request: Request,
    direction: str | None = Query(default=None, pattern="^(inbound|outbound)$"),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    items = await request.app.state.voice_archive.list_recordings(direction=direction, limit=limit)
    return {"count": len(items), "recordings": items}


@router.get("/recordings/{recording_id}/audio")
async def get_recording_audio(request: Request, recording_id: str) -> FileResponse:
    rec = await request.app.state.voice_archive.get_recording(recording_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Recording not found")
    path = request.app.state.voice_archive.resolve_path(rec["file_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Audio file missing from storage")
    return FileResponse(path=str(path), media_type=rec["mime_type"], filename=path.name)
