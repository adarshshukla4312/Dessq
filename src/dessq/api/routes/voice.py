"""Voice API routes: full voice turns, live STT streaming, standalone STT/TTS, and archived corpus."""

from __future__ import annotations

import asyncio
import json
from typing import Annotated, Any
from urllib.parse import urlencode, urlparse

import websockets
from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, Response

from dessq.api.schemas import TTSRequest, VoiceTurnResponse
from dessq.errors import Component
from dessq.observability.logging import get_logger
from dessq.observability.tracing import trace_scope, trace_span

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])
logger = get_logger("dessq.voice.stream")


def _origin_allowed(origin: str | None, host: str | None, allowed_origins: list[str]) -> bool:
    if not origin:
        return True
    normalized = origin.rstrip("/")
    if any(a.rstrip("/") == normalized for a in allowed_origins):
        return True
    parsed = urlparse(normalized)
    if host and parsed.netloc == host:
        return True
    if parsed.hostname in ("localhost", "127.0.0.1"):
        return True
    return False


@router.websocket("/stt/stream")
async def stream_speech_to_text(websocket: WebSocket) -> None:
    """Proxy live linear16 PCM mic audio to Deepgram Nova-3 for real-time interim captions."""
    state = websocket.app.state
    settings = state.settings

    origin = websocket.headers.get("origin")
    host = websocket.headers.get("host")
    if not _origin_allowed(origin, host, settings.cors_origin_list):
        await websocket.close(code=1008, reason="Origin not allowed")
        return

    api_key = settings.deepgram_api_key.get_secret_value().strip()
    if not api_key:
        await websocket.accept()
        await websocket.send_json({"type": "error", "message": "Live transcription isn't configured."})
        await websocket.close(code=1011)
        return

    raw_sr = websocket.query_params.get("sample_rate", "16000")
    try:
        sample_rate = max(8000, min(48000, int(raw_sr)))
    except ValueError:
        sample_rate = 16000

    await websocket.accept()

    ws_base = (
        settings.deepgram_base_url.rstrip("/")
        .replace("https://", "wss://")
        .replace("http://", "ws://")
    )
    qs = urlencode(
        {
            "model": settings.deepgram_stt_model,
            "encoding": "linear16",
            "sample_rate": str(sample_rate),
            "channels": "1",
            "interim_results": "true",
            "punctuate": "true",
            "smart_format": "true",
            "endpointing": "300",
            "utterance_end_ms": "1000",
        }
    )
    dg_url = f"{ws_base}/v1/listen?{qs}"

    try:
        async with websockets.connect(
            dg_url,
            additional_headers={"Authorization": f"Token {api_key}"},
            open_timeout=10,
            ping_interval=10,
            ping_timeout=10,
        ) as dg_ws:
            await websocket.send_json({"type": "ready", "model": settings.deepgram_stt_model})

            async def client_to_dg() -> None:
                try:
                    while True:
                        message = await websocket.receive()
                        if message.get("type") == "websocket.disconnect":
                            break
                        audio_chunk = message.get("bytes")
                        if audio_chunk:
                            await dg_ws.send(audio_chunk)
                            continue
                        text_msg = message.get("text")
                        if text_msg:
                            try:
                                payload = json.loads(text_msg)
                            except ValueError:
                                continue
                            msg_type = payload.get("type")
                            if msg_type == "CloseStream":
                                await dg_ws.send(json.dumps({"type": "CloseStream"}))
                                break
                            if msg_type == "KeepAlive":
                                await dg_ws.send(json.dumps({"type": "KeepAlive"}))
                except WebSocketDisconnect:
                    pass
                except Exception as exc:
                    logger.debug("stt_client_forward_stopped", error=str(exc))
                finally:
                    try:
                        await dg_ws.send(json.dumps({"type": "CloseStream"}))
                    except Exception:
                        pass

            async def dg_to_client() -> None:
                try:
                    async for raw in dg_ws:
                        if not isinstance(raw, str):
                            continue
                        try:
                            data = json.loads(raw)
                        except ValueError:
                            continue
                        msg_type = data.get("type")
                        if msg_type == "Results":
                            alts = data.get("channel", {}).get("alternatives", [])
                            if not alts:
                                continue
                            alt = alts[0]
                            transcript = str(alt.get("transcript", "")).strip()
                            is_final = bool(data.get("is_final", False))
                            speech_final = bool(data.get("speech_final", False))
                            confidence = float(alt.get("confidence", 0.0) or 0.0)
                            if transcript or speech_final:
                                await websocket.send_json(
                                    {
                                        "type": "transcript",
                                        "text": transcript,
                                        "is_final": is_final,
                                        "speech_final": speech_final,
                                        "confidence": round(confidence, 4),
                                    }
                                )
                        elif msg_type == "UtteranceEnd":
                            await websocket.send_json({"type": "utterance_end"})
                except websockets.ConnectionClosed:
                    pass
                except Exception as exc:
                    logger.debug("stt_deepgram_forward_stopped", error=str(exc))

            c2d = asyncio.create_task(client_to_dg())
            d2c = asyncio.create_task(dg_to_client())
            done, pending = await asyncio.wait(
                {c2d, d2c},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*done, *pending, return_exceptions=True)
    except Exception as exc:
        logger.warning("stt_stream_failed", error=str(exc))
        try:
            await websocket.send_json(
                {"type": "error", "message": "Live captions couldn't connect."}
            )
        except Exception:
            pass
    finally:
        try:
            await websocket.close()
        except Exception:
            pass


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
