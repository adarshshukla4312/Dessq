"""Persists inbound and outbound voice recordings for auditing and provider benchmarking."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg_pool import AsyncConnectionPool

from dessq.errors import Component, VoicePipelineError
from dessq.observability.tracing import sql_trace_comment, trace_span

_MIME_TO_EXT = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "m4a",
    "audio/flac": "flac",
    "audio/aac": "aac",
}


class VoiceArchiveService:
    """Archives raw audio files on disk with indexed metadata in observability.voice_recordings."""

    def __init__(
        self,
        pool: AsyncConnectionPool,
        base_dir: Path,
        *,
        r2_mirror: Any = None,
        d1_mirror: Any = None,
    ) -> None:
        self._pool = pool
        self._base_dir = Path(base_dir)
        self._base_dir.mkdir(parents=True, exist_ok=True)
        self._r2_mirror = r2_mirror
        self._d1_mirror = d1_mirror

    def _extension_for_mime(self, mime_type: str, fallback: str = "bin") -> str:
        clean = mime_type.split(";", 1)[0].strip().lower()
        return _MIME_TO_EXT.get(clean, fallback)

    def resolve_path(self, stored_path: str) -> Path:
        """Resolve a stored relative path (or legacy container path) against base_dir."""
        p = Path(stored_path)
        if p.is_absolute():
            if p.exists():
                return p
            # Fallback if row holds an absolute path from another mount root (e.g. /app/data/voice_recordings/...)
            parts = p.parts
            if len(parts) >= 2:
                candidate = self._base_dir / parts[-2] / parts[-1]
                if candidate.exists():
                    return candidate
            return p
        return self._base_dir / p

    async def save_audio(
        self,
        *,
        trace_id: str | None,
        direction: str,
        audio_bytes: bytes,
        mime_type: str,
        provider: str,
        model: str,
        duration_seconds: float | None = None,
        upstream_request_id: str | None = None,
        transcript: str | None = None,
        confidence: float | None = None,
        word_timings: list[dict[str, Any]] | None = None,
        guardrail_verdict: str | None = None,
    ) -> dict[str, Any]:
        if not audio_bytes:
            raise VoicePipelineError(
                component=Component.VOICE_ARCHIVE,
                error_code="EMPTY_AUDIO_PAYLOAD",
                message="Cannot archive an empty audio buffer.",
                http_status=400,
            )

        recording_id = str(uuid.uuid4())
        date_folder = datetime.now(UTC).strftime("%Y-%m-%d")
        target_dir = self._base_dir / date_folder
        target_dir.mkdir(parents=True, exist_ok=True)

        ext = self._extension_for_mime(mime_type, fallback="mp3" if direction == "outbound" else "webm")
        prefix = trace_id or recording_id
        suffix = "in" if direction == "inbound" else "out"
        filename = f"{prefix}_{recording_id[:8]}_{suffix}.{ext}"
        file_path = target_dir / filename
        rel_path = f"{date_folder}/{filename}"
        sha256 = hashlib.sha256(audio_bytes).hexdigest()

        async with trace_span(
            Component.VOICE_ARCHIVE,
            f"archive_{direction}",
            {"direction": direction, "byte_size": len(audio_bytes), "mime_type": mime_type},
        ) as span:
            file_path.write_bytes(audio_bytes)
            async with self._pool.connection() as conn:
                await conn.execute(
                    sql_trace_comment()
                    + """
                    INSERT INTO observability.voice_recordings (
                        recording_id, trace_id, direction, file_path, mime_type,
                        byte_size, sha256, duration_seconds, provider, model,
                        upstream_request_id, transcript, confidence, word_timings,
                        guardrail_verdict
                    ) VALUES (
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s::jsonb,
                        %s
                    )
                    """,
                    (
                        recording_id,
                        trace_id,
                        direction,
                        rel_path,
                        mime_type,
                        len(audio_bytes),
                        sha256,
                        duration_seconds,
                        provider,
                        model,
                        upstream_request_id,
                        transcript,
                        confidence,
                        json.dumps(word_timings) if word_timings is not None else None,
                        guardrail_verdict,
                    ),
                )
            span.attributes["recording_id"] = recording_id
            span.attributes["file_path"] = rel_path
            r2_key = None
            if self._r2_mirror is not None and self._r2_mirror.enabled:
                r2_key = self._r2_mirror.enqueue_audio(
                    sha256=sha256,
                    audio_bytes=audio_bytes,
                    mime_type=mime_type,
                )
                if r2_key:
                    span.attributes["r2_key"] = r2_key
            if self._d1_mirror is not None and self._d1_mirror.enabled:
                self._d1_mirror.enqueue_voice_recording(
                    {
                        "recording_id": recording_id,
                        "trace_id": trace_id,
                        "direction": direction,
                        "file_path": rel_path,
                        "r2_key": r2_key,
                        "mime_type": mime_type,
                        "byte_size": len(audio_bytes),
                        "sha256": sha256,
                        "duration_seconds": duration_seconds,
                        "provider": provider,
                        "model": model,
                        "upstream_request_id": upstream_request_id,
                        "transcript": transcript,
                        "confidence": confidence,
                        "word_timings": word_timings,
                        "guardrail_verdict": guardrail_verdict,
                        "created_at": datetime.now(UTC).isoformat(),
                    }
                )
            return {
                "recording_id": recording_id,
                "trace_id": trace_id,
                "direction": direction,
                "file_path": rel_path,
                "r2_key": r2_key,
                "mime_type": mime_type,
                "byte_size": len(audio_bytes),
                "sha256": sha256,
            }

    async def update_transcription(
        self,
        *,
        recording_id: str,
        provider: str,
        model: str,
        transcript: str,
        confidence: float | None,
        duration_seconds: float | None,
        upstream_request_id: str | None,
        word_timings: list[dict[str, Any]] | None,
        guardrail_verdict: str | None = None,
    ) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                sql_trace_comment()
                + """
                UPDATE observability.voice_recordings
                SET provider = %s,
                    model = %s,
                    transcript = %s,
                    confidence = %s,
                    duration_seconds = %s,
                    upstream_request_id = %s,
                    word_timings = %s::jsonb,
                    guardrail_verdict = COALESCE(%s, guardrail_verdict)
                WHERE recording_id = %s
                """,
                (
                    provider,
                    model,
                    transcript,
                    confidence,
                    duration_seconds,
                    upstream_request_id,
                    json.dumps(word_timings) if word_timings is not None else None,
                    guardrail_verdict,
                    recording_id,
                ),
            )
        if self._d1_mirror is not None and self._d1_mirror.enabled:
            row = await self.get_recording(recording_id)
            if row is not None:
                r2_key = None
                if self._r2_mirror is not None and self._r2_mirror.enabled:
                    from dessq.voice.r2_store import build_voice_r2_key

                    r2_key = build_voice_r2_key(
                        str(row["sha256"]),
                        str(row["mime_type"]),
                        prefix=self._r2_mirror._prefix,
                    )
                self._d1_mirror.enqueue_voice_recording({**row, "r2_key": r2_key})

    async def list_recordings(
        self, *, direction: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        params: list[Any] = []
        where_sql = ""
        if direction:
            where_sql = "WHERE direction = %s"
            params.append(direction)
        params.append(max(1, min(limit, 200)))
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                sql_trace_comment()
                + f"""
                SELECT recording_id::text, trace_id::text, direction, file_path, mime_type,
                       byte_size, sha256, duration_seconds, provider, model,
                       upstream_request_id, transcript, confidence, guardrail_verdict, created_at
                FROM observability.voice_recordings
                {where_sql}
                ORDER BY created_at DESC
                LIMIT %s
                """,
                params,
            )
            rows = await cur.fetchall()
            cols = [d.name for d in cur.description]
        items = []
        for row in rows:
            d = dict(zip(cols, row, strict=True))
            if d.get("created_at") is not None:
                d["created_at"] = d["created_at"].isoformat()
            items.append(d)
        return items

    async def get_recording(self, recording_id: str) -> dict[str, Any] | None:
        try:
            uuid.UUID(recording_id)
        except ValueError:
            return None
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                sql_trace_comment()
                + """
                SELECT recording_id::text, trace_id::text, direction, file_path, mime_type,
                       byte_size, sha256, duration_seconds, provider, model,
                       upstream_request_id, transcript, confidence, word_timings,
                       guardrail_verdict, created_at
                FROM observability.voice_recordings
                WHERE recording_id = %s
                """,
                (recording_id,),
            )
            row = await cur.fetchone()
            if not row:
                return None
            cols = [d.name for d in cur.description]
            d = dict(zip(cols, row, strict=True))
            if d.get("created_at") is not None:
                d["created_at"] = d["created_at"].isoformat()
            return d
