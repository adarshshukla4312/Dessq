"""Replay archived inbound voice recordings against STT providers for benchmarking.

Usage:
    uv run python scripts/replay_voice_eval.py --provider deepgram --limit 20
"""

from __future__ import annotations

import argparse
import asyncio
import json
from difflib import SequenceMatcher

from dessq.config import get_settings
from dessq.db.pool import create_app_pool
from dessq.voice.archive import VoiceArchiveService
from dessq.voice.deepgram import DeepgramVoiceClient


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower().strip(), b.lower().strip()).ratio()


async def _run(limit: int) -> None:
    settings = get_settings()
    pool = await create_app_pool(settings.database_url)
    archive = VoiceArchiveService(pool, settings.voice_recordings_dir)
    deepgram = DeepgramVoiceClient(settings)
    try:
        rows = await archive.list_recordings(direction="inbound", limit=limit)
        report = []
        for row in rows:
            path = archive.resolve_path(row["file_path"])
            if not path.exists():
                report.append({"recording_id": row["recording_id"], "status": "missing_file"})
                continue
            audio_bytes = path.read_bytes()
            stt = await deepgram.transcribe(audio_bytes, content_type=row["mime_type"])
            baseline = row.get("transcript") or ""
            report.append(
                {
                    "recording_id": row["recording_id"],
                    "trace_id": row["trace_id"],
                    "baseline_model": row["model"],
                    "replay_model": stt.model,
                    "baseline_transcript": baseline,
                    "replay_transcript": stt.transcript,
                    "agreement": round(_similarity(baseline, stt.transcript), 4) if baseline else None,
                    "confidence": round(stt.confidence, 4),
                    "duration_s": stt.duration_seconds,
                }
            )
        print(json.dumps({"replayed": len(report), "results": report}, indent=2))
    finally:
        await pool.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark STT providers on archived voice queries.")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    asyncio.run(_run(limit=args.limit))


if __name__ == "__main__":
    main()
